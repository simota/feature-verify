#!/usr/bin/env python3
"""Shared picture, pacing and encoding of the generated movies (internal helper).

use_case_video.py and before_after_video.py describe a movie as scenes; this module draws and encodes
them. A scene shows one thing: a title page, one checkpoint's footage, one table or a summary. Text is
wrapped by its measured width, stays on screen for its reading time and never covers the footage, which
sits between a header and a footer band.

Footage pacing (`clip_pace`): the first and last frames are held; an interval too short to follow plays
at 0.75x or 0.5x; a stretch in which the picture does not change is shortened; an empty page before the
first content is skipped. Everything else plays at its recorded speed, and the picture says when its
speed is not the recorded one. Recordings compared in one scene share one rate with nothing shortened or
skipped (`shared_pace`), so the seconds of both sides mean the same.

ffmpeg with libx264, subtitles/libass and fonts for the text is required; every call is bounded.
"""
import math
import os
from pathlib import Path
import re
import shutil
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from keyframes import VIDEO_FORMATS, ffmpeg, ffmpeg_failed  # noqa: E402
from vrecord import RecordError, finite_number, sha256_file  # noqa: E402

FPS = 30
WIDTH, HEIGHT = 1920, 1080
MARGIN = 56
HEADER_HEIGHT, FOOTER_HEIGHT = 96, 120
STAGE = (0, HEADER_HEIGHT, WIDTH, HEIGHT - HEADER_HEIGHT - FOOTER_HEIGHT)

LEAD_SECONDS = 1.2
MIN_HOLD_SECONDS = 2.0
MIN_PLAY_SECONDS = 3.0
SLOW_RATES = (0.75, 0.5)
STILL_SECONDS = 2.5
STILL_KEEP_SECONDS = 0.8
STILL_SKIP_SECONDS = 0.4
STILL_NOISE = 0.0001
BLANK_SEARCH_SECONDS = 3.0
BLANK_CONTRAST = 6
WIDE_CHARS_PER_SECOND = 7
NARROW_CHARS_PER_SECOND = 17

FONT, FONT_SCALE = ("Hiragino Sans", 1.0) if sys.platform == "darwin" else ("Noto Sans CJK JP", 1.2)
COLOR_TAGS = "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
COLOURS = {"background": "0F172A", "surface": "1E293B", "line": "334155", "text": "F8FAFC", "muted": "A3B1C6",
           "before": "64748B", "after": "2563EB", "ok": "34D399", "failed": "F87171", "weak": "FBBF24",
           "missing": "94A3B8", "white": "FFFFFF", "changed": "FBBF24"}
CLOSING = "、。，．,.!?！？)]）」』】〉》〕｝}:;：；・ー"
ICONS = {"ok": "m 10 52 l 24 38 l 42 56 l 78 20 l 92 34 l 42 84",
         "failed": "m 14 28 l 28 14 l 50 36 l 72 14 l 86 28 l 64 50 l 86 72 l 72 86 l 50 64 l 28 86 l 14 72 l 36 50",
         "weak": "m 42 10 l 58 10 l 56 62 l 44 62 m 43 74 l 57 74 l 57 88 l 43 88",
         "missing": "m 14 42 l 86 42 l 86 58 l 14 58"}


def ass_text(text):
    """A lossless visible escape form, with no untrusted ASS override syntax.

    libass ignores format characters in an override block, so WORD_JOINER is
    not an escape. Encode braces AND backslashes, keeping a literal '\\u007b'
    distinguishable from an original opening brace.
    """
    return "".join(("\\u%04x" % ord(char) if ord(char) <= 0xffff else "\\U%08x" % ord(char))
                   if char in "{}\\" or unicodedata.category(char) in ("Cc", "Cf", "Cs", "Zl", "Zp")
                   else char for char in str(text))


def display_width(text):
    return sum(0 if unicodedata.combining(char) else
               2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in ass_text(text))


def wrapped(text, width):
    """Wrap also CJK/long JSON tokens losslessly, using display cells rather than byte lengths."""
    result = []
    for paragraph in str(text).split("\n"):
        line, count = "", 0
        for char in paragraph:
            size = display_width(char)
            while line and count + size > width:
                boundary = line.rfind(" ")
                if boundary > len(line) // 2:
                    result.append(line[:boundary + 1])
                    line = line[boundary + 1:]
                    count = display_width(line)
                else:
                    result.append(line)
                    line, count = "", 0
            line += char
            count += size
        result.append(line)
    return result


def advance(char):
    """A character's width in ems, rounded up so that a fallback font does not overflow its box."""
    total = 0.0
    for drawn in ass_text(char):
        if unicodedata.combining(drawn):
            continue
        if unicodedata.east_asian_width(drawn) in ("W", "F", "A") or drawn in "MWmw@%&":
            total += 1.0
        elif drawn.isupper() or drawn in "_=+<>~#":
            total += 0.76
        elif drawn in "iljI.,:;'|! ()[]":
            total += 0.4
        else:
            total += 0.64
    return total


def text_width(text):
    return sum(map(advance, str(text)))


def flow_text(text, ems):
    """Wrap to lines of at most EMS, where closing punctuation may hang by one character, breaking at a
    space when the line has a late one."""
    lines, line, used = [], "", 0.0
    for char in str(text).replace("\n", " "):
        size = advance(char)
        if line and used + size > ems and not (char in CLOSING and used <= ems):
            boundary = line.rfind(" ")
            if char != " " and boundary > len(line) // 2:
                lines.append(line[:boundary])
                line = line[boundary + 1:]
            else:
                lines.append(line.rstrip())
                line = ""
            used = text_width(line)
            if char == " " and not line:
                continue
        line += char
        used += size
    lines.append(line)
    return lines


def fit(text, width, sizes, max_lines=1):
    """(size, lines) at the largest of SIZES that shows TEXT on one line, else on MAX_LINES; at the smallest,
    cut with an ellipsis."""
    for allowed in dict.fromkeys((1, max_lines)):
        for size in sizes:
            lines = flow_text(text, width / size)
            if len(lines) <= allowed:
                return size, lines
    lines = lines[:max_lines]
    while lines[-1] and text_width(lines[-1]) + 1 > width / size:
        lines[-1] = lines[-1][:-1]
    lines[-1] += "…"
    return size, lines


def whole_frames(seconds):
    return math.ceil(round(seconds * FPS, 6)) / FPS


def reading_seconds(*texts):
    """Time to find and read TEXTS: Japanese at about 7 characters a second, Latin text at about 17."""
    chars = [char for text in texts for char in str(text)]
    wide = sum(unicodedata.east_asian_width(char) in ("W", "F") for char in chars)
    return whole_frames(1.0 + wide / WIDE_CHARS_PER_SECOND + (len(chars) - wide) / NARROW_CHARS_PER_SECOND)


def clip_pace(start, end, stills=()):
    """[(source start, source end, rate)] covering START to END without a gap, on the source's own clock."""
    pieces, clock = [], start
    for still_start, still_end in stills:
        first, last = max(still_start, start), min(still_end, end)
        if last - first < STILL_SECONDS:
            continue
        first, last = first + STILL_KEEP_SECONDS, last - STILL_KEEP_SECONDS
        pieces.append((clock, first, 1.0))
        pieces.append((first, last, max(1.0, (last - first) / STILL_SKIP_SECONDS)))
        clock = last
    pieces.append((clock, end, 1.0))
    if len(pieces) == 1 and end - start < MIN_PLAY_SECONDS:
        rate = next((rate for rate in SLOW_RATES if (end - start) / rate >= MIN_PLAY_SECONDS), SLOW_RATES[-1])
        pieces = [(start, end, rate)]
    return pieces


def shared_pace(spans):
    """One pace for recordings compared side by side: both start together, run at one speed and keep every
    wait, because a cut or a slowed side would show a difference in time that the change did not make."""
    longest = max(end - start for start, end in spans)
    rate = 1.0 if longest >= MIN_PLAY_SECONDS else next((r for r in SLOW_RATES if longest / r >= MIN_PLAY_SECONDS), SLOW_RATES[-1])
    return [[(start, end, rate)] for start, end in spans]


def elapsed_items(clip, pieces, lead, play_end, labels):
    """The seconds each compared recording has run, on its own clock, then when it finished."""
    start, end, rate = pieces[0]
    seconds, (x, y) = end - start, clip["note_at"]
    speed = "" if rate == 1 else " · " + labels["slow"].format(rate=f"{rate:g}")

    def at(second):
        return (lead + second / rate) / play_end
    items = [text_item(labels["elapsed"].format(seconds=second) + speed, x, y, 26, "text", align=6,
                       span=("play", at(second) if second else 0, min(at(second + 1), at(seconds))))
             for second in range(math.ceil(seconds))]
    if at(seconds) < 0.95:
        items.append(text_item(labels["finished"].format(seconds=f"{seconds:.1f}"), x, y, 26, "changed", True, align=6,
                               span=("play", at(seconds), 1)))
    return items


def paced_seconds(pieces):
    return sum((end - start) / rate for start, end, rate in pieces)


def text_item(text, x, y, size, colour="text", bold=False, align=4, span=None):
    return {"draw": "text", "text": str(text), "x": x, "y": y, "size": size, "colour": colour, "bold": bold,
            "align": align, "span": span}


def box_item(x, y, width, height, colour, alpha="00", radius=0, span=None):
    return {"draw": "box", "x": x, "y": y, "width": width, "height": height, "colour": colour, "alpha": alpha,
            "radius": radius, "span": span}


def icon_item(status, x, y, size, span=None):
    """A status mark centred on Y, drawn as a shape so that it needs no glyph."""
    return {"draw": "icon", "status": status, "x": x, "y": y, "size": size, "colour": status, "span": span}


def block(text, x, y, width, sizes, max_lines=1, **style):
    """TEXT fitted into WIDTH as line items, the lines together centred on Y."""
    size, lines = fit(text, width, sizes, max_lines)
    top = y - (len(lines) - 1) * size * 0.7
    return [text_item(line, x, round(top + index * size * 1.4), size, **style) for index, line in enumerate(lines)]


def chip(text, x, y, colour, size=26):
    """A filled label centred on Y, and its right edge."""
    width = round(text_width(text) * size) + 36
    return [box_item(x, y - 24, width, 48, colour, radius=10),
            text_item(text, x + width // 2, y, size, "white", True, 5)], x + width


def header(chips, title, index, total):
    """The band every checkpoint scene shares: progress, which state this is, the checkpoint and its position."""
    items, x, gap = [], MARGIN, 8
    width = (WIDTH - gap * (total - 1)) / total
    for step in range(total):
        items.append(box_item(round(step * (width + gap)), 0, max(1, round(width)), 8,
                              "after" if step < index else "line"))
    for text, colour in chips:
        drawn, right = chip(text, x, 54, colour)
        items += drawn
        x = right + 24
    items += block(title, x, 54, WIDTH - x - 200, (38, 34, 30), bold=True)
    items.append(text_item(f"{index} / {total}", WIDTH - MARGIN, 54, 30, "muted", align=6))
    return items


def resolve(span, play_end, total):
    """A span (phase, from, to) in seconds: fractions of the footage ("play") or of what follows ("result")."""
    if span is None:
        return 0.0, total
    phase, first, last = span
    low, high = (0.0, play_end) if phase == "play" else (play_end, total)
    return low + (high - low) * first, low + (high - low) * last


def rounded(width, height, radius):
    r = min(radius, width // 2, height // 2)
    if not r:
        return f"m 0 0 l {width} 0 l {width} {height} l 0 {height}"
    k = round(r * 0.45)
    return (f"m {r} 0 l {width - r} 0 b {width - k} 0 {width} {k} {width} {r} l {width} {height - r} "
            f"b {width} {height - k} {width - k} {height} {width - r} {height} l {r} {height} "
            f"b {k} {height} 0 {height - k} 0 {height - r} l 0 {r} b 0 {k} {k} 0 {r} 0")


def ass_colour(name):
    rgb = COLOURS[name]
    return rgb[4:6] + rgb[2:4] + rgb[0:2]


def ass_stamp(seconds):
    centis = round(seconds * 100)
    return f"{centis // 360000}:{centis // 6000 % 60:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}"


def ass_document(items, play_end, total):
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {WIDTH}", f"PlayResY: {HEIGHT}", "WrapStyle: 2",
             "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
             "Alignment, MarginL, MarginR, MarginV, Encoding",
             f"Style: Default,{FONT},32,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
             "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for item in items:
        start, end = resolve(item["span"], play_end, total)
        if end <= start:
            continue
        colour = f"\\1c&H{ass_colour(item['colour'])}&"
        if item["draw"] == "text":
            layer, body = 2, ass_text(item["text"])
            override = (f"\\an{item['align']}\\pos({item['x']},{item['y']})\\fs{round(item['size'] * FONT_SCALE)}"
                        f"\\b{int(item['bold'])}{colour}")
        elif item["draw"] == "box":
            layer, body = 0, rounded(item["width"], item["height"], item["radius"])
            override = f"\\an7\\pos({item['x']},{item['y']})\\p1{colour}\\1a&H{item['alpha']}&"
        else:
            layer, size = 1, item["size"]
            body = re.sub(r"\d+", lambda number: str(round(int(number[0]) * size / 100)), ICONS[item["status"]])
            override = f"\\an7\\pos({item['x']},{item['y'] - size // 2})\\p1{colour}"
        if start > 0 and item["draw"] != "box":
            override += "\\fad(150,0)"
        lines.append(f"Dialogue: {layer},{ass_stamp(start)},{ass_stamp(end + (0.05 if end >= total else 0))},"
                     f"Default,,0,0,0,,{{{override}}}{body}")
    return "\n".join(lines) + "\n"


def run_ffmpeg(binary, arguments, timeout, cwd=None):
    options = {} if cwd is None else {"cwd": cwd}
    result = ffmpeg(binary, ["-v", "level+info", "-xerror", "-y", "-threads", "1", "-filter_threads", "1", *arguments],
                    timeout, **options)
    # Some decoders log damaged frames but return zero, even with -xerror.
    # Never turn error-concealed or duplicated source frames into successful evidence.
    if ffmpeg_failed(result):
        raise RecordError("ffmpeg could not build the review video: " + result.stderr.strip()[-800:], code=3)
    # libass first logs a missing glyph in the primary font, then may find a
    # suitable CJK fallback. Only the final failure means text is unreadable.
    if re.search(r"failed to find any fallback", result.stderr, re.IGNORECASE):
        raise RecordError("a font cannot display the review text; install fonts for its language and try again", code=3)
    return result


def progress(result, field):
    values = re.findall(r"^" + re.escape(field) + r"=\s*(\d+)\s*$", result.stdout, re.MULTILINE)
    return int(values[-1]) if values else 0


def has_subtitles(binary, timeout):
    # Without libass the filter graph fails to parse "subtitles=/path" with a
    # misleading "No option name" error, so name the missing build option instead.
    return bool(re.search(r"^\s*\S+\s+subtitles\s", ffmpeg(binary, ["-filters"], timeout).stdout, re.MULTILINE))


def decode(binary, source, timeout, *filters):
    """(decoded seconds, ffmpeg's result), from frames rather than an untrusted container tag."""
    result = run_ffmpeg(binary, ["-protocol_whitelist", "file,pipe", "-format_whitelist", VIDEO_FORMATS,
                                 "-i", str(source), "-map", "0:v:0", "-an",
                                 "-vf", ",".join(["setpts=PTS-STARTPTS", f"fps={FPS}", *filters]),
                                 "-progress", "pipe:1", "-f", "null", "-"], timeout)
    # null muxer's progress ends at the last frame's PTS, excluding the frame
    # itself. Count normalized, decoded frames to include the actual end state.
    duration = progress(result, "frame") / FPS
    if duration <= 0:
        raise RecordError("source video contains no decodable frames", code=3)
    return duration, result


def decoded_duration(binary, source, timeout):
    return decode(binary, source, timeout)[0]


def inspect_source(binary, source, timeout):
    """(decoded seconds, stretches in which the picture does not change), on the recording's own clock."""
    duration, result = decode(binary, source, timeout, f"freezedetect=n={STILL_NOISE}:d={STILL_SECONDS}")
    stills = []
    for edge, at_s in re.findall(r"freezedetect\.freeze_(start|end): *([0-9.]+)", result.stderr):
        if edge == "start":
            stills.append((float(at_s), duration))
        else:
            stills[-1] = (stills[-1][0], float(at_s))
    return duration, stills


def blank_seconds(binary, source, start, end, timeout):
    """How long the interval first shows an empty, single-coloured page; 0 when that is all it shows."""
    result = run_ffmpeg(binary, ["-protocol_whitelist", "file,pipe", "-format_whitelist", VIDEO_FORMATS,
                                 "-ss", str(start), "-t", f"{min(end - start, BLANK_SEARCH_SECONDS):.6f}",
                                 "-i", str(source), "-map", "0:v:0", "-an",
                                 "-vf", f"fps={FPS}:start_time=0,signalstats,metadata=print:file=-", "-f", "null", "-"], timeout)
    levels = [[float(value) for value in re.findall(rf"signalstats\.{key}=([0-9.]+)", result.stdout)]
              for key in ("YMIN", "YMAX")]
    return next((frame / FPS for frame, (low, high) in enumerate(zip(*levels)) if high - low > BLANK_CONTRAST), 0.0)


def publish_encoded(source, target, expected_bytes=None):
    """Publish only a complete encoder output; readers never use a file still being finalized."""
    if not source.is_file() or not source.stat().st_size:
        raise RecordError("ffmpeg did not write a complete video file", code=3)
    if expected_bytes and source.stat().st_size != expected_bytes:
        raise RecordError("ffmpeg output size differs from its completed encode", code=3)
    checksum = sha256_file(source)
    staging = target.with_name(target.name + ".partial")
    with source.open("rb") as incoming, staging.open("xb") as outgoing:
        shutil.copyfileobj(incoming, outgoing)
        outgoing.flush()
        os.fsync(outgoing.fileno())
    if sha256_file(staging) != checksum or sha256_file(source) != checksum:
        raise RecordError("video file changed while being finalized", code=3)
    staging.replace(target)


def speed_note(pieces, labels):
    """What a viewer must know about this footage's clock; empty when it plays as recorded."""
    shortened = sum(end - start for start, end, rate in pieces if rate > 1)
    if shortened:
        return labels["still"].format(seconds=f"{shortened:.1f}")
    rate = pieces[0][2]
    return "" if rate == 1 else labels["slow"].format(rate=f"{rate:g}")


def clip_filter(index, clip, pieces, lead):
    """One recording's filter chain: its interval on the scene's clock, fitted into its box, both ends held."""
    _, _, width, height = clip["box"]
    origin, finish = pieces[0][0], pieces[-1][1]
    clock = "+".join(f"clip(T-{start - origin:.6f},0,{end - start:.6f})/{rate:.6f}" for start, end, rate in pieces)
    return (f"[{index}:v:0]trim=duration={finish - origin:.6f},setpts='({clock})/TB',fps={FPS}:start_time=0,"
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"
            ":out_color_matrix=bt709:out_range=tv,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x{COLOURS['surface']},setsar=1,format=yuv420p,"
            f"tpad=start_mode=clone:start_duration={lead:.6f}:stop_mode=clone:stop=-1[clip{index}]")


def scene_timing(scene, paces):
    """(lead, end of footage, scene length): the first frame waits until its caption can have been read."""
    if not paces:
        return 0.0, 0.0, whole_frames(scene["duration_s"])
    longest = max(paced_seconds(pieces) for pieces in paces)
    lead = whole_frames(max(LEAD_SECONDS, scene["watch_s"] - longest))
    play_end = whole_frames(lead + longest)
    return lead, play_end, whole_frames(play_end + max(MIN_HOLD_SECONDS, scene["result_s"]))


def inspected_sources(binary, scenes, sources, timeout):
    """Each used recording's inspection by artifact, after checking every interval against its decoded length."""
    found = {}
    for clip in (clip for scene in scenes for clip in scene.get("clips", ())):
        aid, start, end = clip["artifact"], clip["start_s"], clip["end_s"]
        if aid not in sources:
            raise RecordError(f"{aid}: source recording is missing or not intact")
        if not finite_number(start) or not finite_number(end) or not 0 <= start < end:
            raise RecordError("source video interval must have finite 0 <= start_s < end_s")
        if aid not in found:
            found[aid] = inspect_source(binary, sources[aid], timeout)
        if end > found[aid][0] + 1 / FPS:
            raise RecordError(f"{aid}: checkpoint interval ends after the decoded video ({end:g}s > {found[aid][0]:g}s)")
    return found


def encode(binary, scratch, scenes, sources, timeout, labels):
    """(movie, chapter times, seconds): every scene in order, each chapter spanning its checkpoint's scenes."""
    # Resolve PATH entries relative to the caller before changing the encoder's
    # cwd. shutil.which can itself return a relative path (e.g. PATH=bin).
    executable = shutil.which(binary)
    if executable is not None:
        binary = os.path.abspath(executable)
    scratch = scratch.resolve()
    inspected = inspected_sources(binary, scenes, sources, timeout)
    if not has_subtitles(binary, timeout):
        raise RecordError("ffmpeg has no subtitles filter; install an ffmpeg built with libass", code=3)
    outputs, chapters, clock = [], [], 0.0
    for index, scene in enumerate(scenes):
        captions = scratch / f"segment-{index:04d}.ass"
        target = scratch / f"segment-{index:04d}.mp4"
        working = scratch / f"encoding-{index:04d}.mp4"
        clips = scene.get("clips", ())
        blanks = [blank_seconds(binary, sources[clip["artifact"]], clip["start_s"], clip["end_s"], timeout) for clip in clips]
        if len(clips) > 1:
            paces = shared_pace([(clip["start_s"] + min(blanks), clip["end_s"]) for clip in clips])
        else:
            paces = [clip_pace(clip["start_s"] + blank, clip["end_s"], inspected[clip["artifact"]][1])
                     for clip, blank in zip(clips, blanks)]
        lead, play_end, total = scene_timing(scene, paces)
        items = list(scene["items"])
        for clip, pieces in zip(clips, paces):
            note, (x, y) = speed_note(pieces, labels), clip["note_at"]
            if len(clips) > 1:
                items += elapsed_items(clip, pieces, lead, play_end, labels)
            elif note:
                items.append(text_item(note, x, y, 24, "muted", align=6, span=("play", 0, 1)))
        captions.write_text(ass_document(items, play_end, total), encoding="utf-8")
        inputs = ["-f", "lavfi", "-i", f"color=c=0x{COLOURS['background']}:s={WIDTH}x{HEIGHT}:r={FPS}"]
        graph, stage = [], "[0:v:0]"
        for number, (clip, pieces) in enumerate(zip(clips, paces), 1):
            inputs += ["-protocol_whitelist", "file,pipe", "-format_whitelist", VIDEO_FORMATS,
                       "-ss", f"{pieces[0][0]:.6f}", "-i", str(sources[clip["artifact"]].resolve())]
            graph += [clip_filter(number, clip, pieces, lead),
                      f"{stage}[clip{number}]overlay={clip['box'][0]}:{clip['box'][1]}[stage{number}]"]
            stage = f"[stage{number}]"
        # Only the generated basename enters filtergraph syntax. The temporary
        # parent path can contain commas, quotes, brackets or colons; pass it
        # as cwd instead of trying to escape it through two filter parsers.
        graph.append(f"{stage}{COLOR_TAGS},subtitles={captions.name}[out]")
        result = run_ffmpeg(binary, [*inputs, "-filter_complex_threads", "1", "-filter_complex", ";".join(graph),
                                     "-map", "[out]", "-an", "-map_metadata", "-1", "-t", f"{total:.9f}",
                                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                                     "-pix_fmt", "yuv420p", "-r", str(FPS), "-threads", "1",
                                     # Every segment carries the same chroma siting. A VP8 source keeps
                                     # "center" while generated cards get "left"; when the concatenated
                                     # stream switches, ffmpeg reconfigures the filter graph mid-stream,
                                     # restarts setpts' STARTPTS and the final decode check fails.
                                     "-chroma_sample_location", "left",
                                     "-progress", "pipe:1", str(working)], timeout, cwd=scratch)
        frames = progress(result, "frame")
        if frames != round(total * FPS):
            raise RecordError("ffmpeg did not encode the complete scene", code=3)
        publish_encoded(working, target, expected_bytes=progress(result, "total_size"))
        until = clock + frames / FPS
        cid = scene.get("checkpoint")
        if cid:
            if chapters and chapters[-1]["checkpoint"] == cid:
                chapters[-1]["end_s"] = round(until, 6)
            else:
                chapters.append({"checkpoint": cid, "start_s": round(clock, 6), "end_s": round(until, 6)})
        outputs.append(f"file '{target.name}'\nduration {frames / FPS:.6f}\n")
        clock = until
    concat = scratch / "segments.txt"
    concat.write_text("".join(outputs), encoding="utf-8")
    target = scratch / "review.mp4"
    working = scratch / "review-encoding.mp4"
    run_ffmpeg(binary, ["-protocol_whitelist", "file,pipe", "-f", "concat", "-safe", "1",
                        "-i", str(concat), "-map", "0:v:0", "-an", "-c:v", "copy", "-map_metadata", "-1",
                        "-movflags", "+faststart", str(working)], timeout)
    publish_encoded(working, target)
    decoded = decoded_duration(binary, target, timeout)
    if abs(decoded - clock) > 2 / FPS + 0.001:
        raise RecordError("the completed review movie does not contain the full checkpoint timeline", code=3)
    return target, chapters, round(clock, 6)
