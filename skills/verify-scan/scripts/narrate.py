#!/usr/bin/env python3
"""Captions and a spoken narration for a recorded video.

    python3 narrate.py OUT ART-NNN [--voice NAME] [--timeout SECONDS]

A video says nothing about what a reader should look for. Its captions are
built from the record: an opening cue naming each criterion whose observations
cite the video's keyframes, then, at each cited keyframe's `at_s`, what the
observation saw there (`observed`), each line headed by its criterion ID and
whether the video shows the app before or after the change. A keyframe whose
bytes changed since capture says nothing. `render.py` lays the same captions
over every player on the dashboard, from the record at render time, so they
never fall behind the observations. Shown captions put each line on its own
and show at most PLAYER_LINES at a time at the bottom (`paged`).

This script speaks those captions (macOS `say`, else `espeak-ng` or `espeak`)
and lets ffmpeg mux the speech and the captions with the video into a copy
(the narration is the first audio track and the one marked default, so a
player plays it; the video's own audio, if any, is re-encoded after it),
registered as a `narration` artifact with `derived_from` set to the video. The
video stream is copied, never re-encoded, and the video is never replaced: the
narration is a presentation of reviewed evidence, never evidence itself, and
no observation can cite it. Its `cues_sha256` is the digest of the captions it
speaks; when later observations change them, the dashboard says the narration
is out of date — run this again after the last observations merge.

- `--voice NAME`: the synthesizer's voice. By default a voice of the record's
  language (`meta.lang`) when the synthesizer has one, else its default
- Each cue is spoken from its time, or after the previous one ends when that
  is later, so cues never talk over each other; speech that runs past the end
  of the video prints a warning

Every call to the synthesizer and ffmpeg has --timeout seconds (default 120).
Like keyframes.py, ffmpeg reads a copy whose SHA-256 is checked against the
record before and after.

Exit codes: 0 narrated, 1 refused (nothing cites the video's keyframes yet,
the video changed, a container other than .webm/.mp4/.mov, or an invalid
--timeout), 2 unreadable record, 3 no synthesizer, a synthesizer that wrote no
audio or an unreadable/incomplete WAV, ffmpeg missing or failed (record "narration not made: <reason>" in
limitations; the dashboard still shows the captions).
"""
import argparse
import contextlib
from fractions import Fraction
import hashlib
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
from keyframes import VIDEO_FORMATS, ffmpeg, ffmpeg_failed, recorded_video, validate_video  # noqa: E402
from vrecord import (RecordError, artifact_problems, locked, register_artifact, registering,  # noqa: E402
                     safe_artifact_path, save, sha256_file, wait_for_own_children)

# A last cue with no video length to end at stays on screen this long.
CUE_SECONDS = 4.0
# Lines a caption shows at once in a dashboard player or a narrated video (paged).
PLAYER_LINES = 2
STATE = {"ja": {"before": "変更前", "after": "変更後"}, "en": {"before": "Before", "after": "After"}}
# `say` voices tried first per language; the first one installed is used.
SAY_VOICES = {"ja": ("Kyoko", "Otoya"), "en": ("Samantha", "Alex", "Daniel")}
SAY_VOICE_LINE = re.compile(r"^(.+?)\s+([a-z]{2,3})_[A-Za-z0-9]+\s+#")
# Container → (audio codec, caption codec, captions given to ffmpeg as) the muxer accepts. WebM
# stores the WebVTT as written: re-encoding it decodes `&lt;` back into `<`, which a player then
# reads as a tag. MP4 and MOV need mov_text, which ffmpeg encodes from ASS: read from WebVTT, a
# brace would be stored as `\{`, so those captions are given as ASS (`ass`).
CODECS = {".webm": ("libopus", "copy", "webvtt"), ".mp4": ("aac", "mov_text", "ass"),
          ".mov": ("aac", "mov_text", "ass")}
# An invisible joiner that keeps `{\` and `\n` in caption text from reading as ASS override codes.
WORD_JOINER = "\u2060"
ASS_HEADER = ("[Script Info]", "ScriptType: v4.00+", "PlayResX: 384", "PlayResY: 288", "ScaledBorderAndShadow: yes",
              "YCbCr Matrix: None", "", "[V4+ Styles]",
              "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
              "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
              "Alignment, MarginL, MarginR, MarginV, Encoding",
              "Style: Default,Arial,16,&Hffffff,&Hffffff,&H0,&H0,0,0,0,0,100,100,0,0,1,1,0,2,10,10,10,1", "",
              "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text")
LANGUAGE_TAG = {"ja": "jpn", "en": "eng"}


def cues(record, video_id, broken=()):
    """(start, end, text) in time order, from the observations citing the video's single keyframes.
    A keyframe in BROKEN (vrecord.artifact_problems) no longer shows what was observed: it says nothing."""
    return [(start, end, " / ".join(lines)) for start, end, lines in cue_lines(record, video_id, broken)]


def cue_lines_for_videos(record, video_ids, broken=()):
    """Build several videos' cues without scanning the whole record for each one.

    These views live only for this call. Keep every derived artifact for duration
    metadata, including broken frames and contact sheets; only intact individual
    frames contribute observations. The existing single-video builder owns cue
    ordering, deduplication and timing for both paths.
    """
    views = {vid: {"meta": record["meta"], "artifacts": [], "criteria": []} for vid in video_ids}
    if not views:
        return {}
    frame_videos = {}
    for artifact in record["artifacts"]:
        vid = artifact.get("derived_from")
        if vid not in views:
            continue
        views[vid]["artifacts"].append(artifact)
        if (artifact["kind"] == "keyframe" and not artifact.get("sheet")
                and artifact.get("at_s") is not None and artifact["id"] not in broken):
            frame_videos[artifact["id"]] = vid
    for criterion in record["criteria"]:
        observations = {}
        for observation in criterion.get("observations", []):
            vid = frame_videos.get(observation["artifact"])
            if vid is not None:
                observations.setdefault(vid, []).append(observation)
        for vid, items in observations.items():
            views[vid]["criteria"].append({**criterion, "observations": items})
    return {vid: cue_lines(view, vid, broken) for vid, view in views.items()}


def cue_lines(record, video_id, broken=()):
    """The cues as (start, end, lines): one line per criterion heading or observed frame."""
    lang = record["meta"].get("lang", "ja")
    labels = STATE.get(lang, STATE["en"])
    frames = {a["id"]: a for a in record["artifacts"] if a.get("derived_from") == video_id
              and a["kind"] == "keyframe" and not a.get("sheet") and a.get("at_s") is not None
              and a["id"] not in broken}
    duration = video_duration(record, video_id)
    spoken, opening = {}, []
    for c in record["criteria"]:
        for obs in c.get("observations", []):
            frame = frames.get(obs["artifact"])
            if not frame:
                continue
            line = f'{c["id"]} ({labels[obs.get("state", "after")]}): {one_line(obs["observed"])}'
            spoken.setdefault(frame["at_s"], [])
            if line not in spoken[frame["at_s"]]:
                spoken[frame["at_s"]].append(line)
            heading = f'{c["id"]}: {one_line(c.get("statement", ""))}'
            if heading not in opening:
                opening.append(heading)
    if not spoken:
        return []
    timeline = sorted(spoken.items())
    if timeline[0][0] > 0:
        timeline.insert(0, (0.0, opening))
    else:
        timeline[0] = (0.0, opening + timeline[0][1])
    result = []
    for i, (start, lines) in enumerate(timeline):
        if i + 1 < len(timeline):
            end = timeline[i + 1][0]
        else:
            end = duration if duration and duration > start else start + CUE_SECONDS
        result.append((start, end, lines))
    return result


def video_duration(record, video_id):
    """The video's length as keyframes.py read it from ffmpeg, or None."""
    return max((a["video_duration_s"] for a in record["artifacts"] if a.get("derived_from") == video_id
                and a.get("video_duration_s")), default=None)


def one_line(text):
    # A lone surrogate (a non-UTF-8 name, kept by the record as \udcXX) is spelled as its escape, as the
    # page shows it: encoded strictly, it would crash the caption track, its digest and the speech.
    return " ".join(str(text).split()).encode("utf-8", "backslashreplace").decode("utf-8")


def rounded_units(seconds, scale):
    """Keep normal float rounding; use exact arithmetic only on overflow."""
    value = seconds * scale
    return round(value) if type(value) is int or math.isfinite(value) else round(Fraction(seconds) * scale)


def stamp(seconds):
    # Multiplying a finite timestamp by 1000 can overflow a float. The fallback
    # keeps extreme-but-valid records renderable without changing old captions.
    millis = rounded_units(seconds, 1000)
    return f"{millis // 3_600_000:02d}:{millis // 60_000 % 60:02d}:{millis // 1000 % 60:02d}.{millis % 1000:03d}"


def webvtt(timed):
    """The cues as a WebVTT file; cue text is plain text, so markup and the arrow cannot be injected."""
    blocks = ["WEBVTT"]
    for i, (start, end, text) in enumerate(timed, 1):
        text = text.replace("-->", "→").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        blocks.append(f"{i}\n{stamp(start)} --> {stamp(end)}\n{text}")
    return "\n\n".join(blocks) + "\n"


def paged(lined):
    """Displayed cues from cue_lines: each heading or observation on its own line, at most PLAYER_LINES
    of them at a time, so a long cue takes turns at the bottom instead of covering the video. Display
    only: the narration speaks, and its digest covers, webvtt(cues(...))."""
    def boundary(start, end, index, count):
        offset = (end - start) * index
        if type(offset) is int or math.isfinite(offset):
            return start + offset / count
        # Divide before multiplying only when the original operation would
        # overflow; ordinary captions retain their existing rounding.
        return end if index == count else start + (end - start) * (index / count)

    timed = []
    for start, end, lines in lined:
        pages = [lines[i:i + PLAYER_LINES] for i in range(0, len(lines), PLAYER_LINES)]
        for i, page in enumerate(pages):
            begin = boundary(start, end, i, len(pages))
            finish = boundary(start, end, i + 1, len(pages))
            timed.append((begin, finish,
                          "\n".join(page)))
    return timed


def player_captions(lined):
    """WebVTT for a page's player or a narrated WebM, from cue_lines (see paged)."""
    return webvtt(paged(lined))


def ass(timed):
    """The cues as an ASS script, the form mov_text is encoded from with no escape added to a brace.
    The header is the one ffmpeg writes for WebVTT (without its Default style, the first caption is
    drawn at size 0). `{\\` (an override block) and `\\n`/`\\N` (a line break) are split by
    WORD_JOINER, so each cue shows its text as written; a newline (paged) is a line break."""
    def stamp_cs(seconds):
        centis = rounded_units(seconds, 100)
        return f"{centis // 360_000}:{centis // 6000 % 60:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}"
    lines = [*ASS_HEADER]
    for start, end, text in timed:
        text = re.sub(r"\\(?=[nN])", "\\\\" + WORD_JOINER, text.replace("{\\", "{" + WORD_JOINER + "\\"))
        text = text.replace("\n", "\\N")
        lines.append(f"Dialogue: 0,{stamp_cs(start)},{stamp_cs(end)},Default,,0,0,0,,{text}")
    return "\n".join(lines) + "\n"


def cues_digest(captions):
    return hashlib.sha256(captions.encode("utf-8")).hexdigest()


def synthesizer(voice, lang, timeout):
    """(name, voice, function writing a WAV of a text file) for the first speech synthesizer found."""
    say = shutil.which("say")
    if say:
        if voice is None:
            voice = default_say_voice(say, lang, timeout)

        def speak(text_file, wav):
            return [say, *(["-v", voice] if voice else []), "--file-format=WAVE", "--data-format=LEI16@22050",
                    "-o", str(wav), "-f", str(text_file)]
        return "say", voice, speak
    espeak = shutil.which("espeak-ng") or shutil.which("espeak")
    if espeak:
        voice = voice or lang

        def speak(text_file, wav):
            return [espeak, "-v", voice, "-w", str(wav), "-f", str(text_file)]
        return Path(espeak).name, voice, speak
    raise RecordError("no speech synthesizer found (say, espeak-ng or espeak)", code=3)


def default_say_voice(say, lang, timeout):
    """An installed voice of the language, preferring a known natural one; None keeps the system's."""
    try:
        listing = subprocess.run([say, "-v", "?"], capture_output=True, text=True, errors="replace",
                                 timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    voices = [(m[1], m[2]) for m in map(SAY_VOICE_LINE.match, listing.splitlines()) if m]
    names = [name for name, language in voices if language == lang]
    return next((name for name in SAY_VOICES.get(lang, ()) if name in names), names[0] if names else None)


def run(command, timeout, what):
    try:
        proc = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RecordError(f"{what} failed: {exc}", code=3) from exc
    if proc.returncode != 0:
        raise RecordError(f"{what} failed: {proc.stderr.strip()[:300]}", code=3)


def speak_all(timed, speak, scratch, timeout):
    """One WAV per cue, then a single track with each cue placed at its time (or after the previous
    one ends), padded with silence. Returns the track and when its speech ends."""
    clips = []
    for i, (_, _, text) in enumerate(timed):
        text_file, wav = scratch / f"cue-{i:03d}.txt", scratch / f"cue-{i:03d}.wav"
        text_file.write_text(text, encoding="utf-8")
        run(speak(text_file, wav), timeout, "speech synthesis")
        clips.append(wav)
    track, params, position = scratch / "narration.wav", None, 0
    with contextlib.ExitStack() as stack:
        for (start, _, _), clip in zip(timed, clips):
            try:
                with wave.open(str(clip), "rb") as reader:
                    shape = (reader.getnchannels(), reader.getsampwidth(), reader.getframerate())
                    frames = reader.getnframes()
                    # The header is only a claim: read one more frame so a partial final frame
                    # in the data chunk is detected as well as a truncated payload.
                    audio = reader.readframes(frames + 1)
            except (OSError, EOFError, wave.Error, RuntimeError) as exc:
                raise RecordError(f"speech synthesis wrote no readable WAV: {str(exc) or type(exc).__name__}",
                                  code=3) from exc
            if shape[2] <= 0:
                raise RecordError("speech synthesis wrote no readable WAV: sample rate must be positive", code=3)
            frame_bytes = shape[0] * shape[1]
            # wave's reader accepts widths and inconsistent format fields its writer cannot
            # encode. Validate before opening joined, whose close() must not mask this error.
            if not 1 <= shape[1] <= 4 or frame_bytes > 0xffff or shape[2] * frame_bytes > 0xffffffff:
                raise RecordError("speech synthesis wrote no readable WAV: unsupported PCM format", code=3)
            if not frames:
                # A sandboxed `say` exits 0 with an empty WAV: a silent narration would pass as made.
                raise RecordError("speech synthesis wrote no audio", code=3)
            if len(audio) != frames * frame_bytes:
                raise RecordError("speech synthesis wrote incomplete audio", code=3)
            begin = max(position, rounded_units(start, shape[2]))
            # PCM WAV has 32-bit RIFF/data sizes. Reject an impossible gap
            # before allocating silence or opening a writer with that size.
            if (begin + frames) * frame_bytes > 0xffffffff - 36:
                raise RecordError("narration timeline is too long for a WAV audio track", code=3)
            if params is None:
                # Opening the writer before the first valid clip makes its close() raise
                # '# channels not specified', hiding the actual synthesis error.
                params = shape
                joined = stack.enter_context(wave.open(str(track), "wb"))
                joined.setparams((*shape, 0, "NONE", "not compressed"))
            elif shape != params:
                raise RecordError("speech synthesis wrote cues in different audio formats", code=3)
            silence = (begin - position) * frame_bytes
            while silence:
                size = min(silence, max(1, 65536 // frame_bytes) * frame_bytes)
                joined.writeframes(b"\x00" * size)
                silence -= size
            joined.writeframes(audio)
            position = begin + frames
    return track, position / params[2]


def mux(binary, source, track, captions, lang, target, timeout):
    audio, subtitle, form = CODECS[source.suffix.lower()]
    # Stream copy never asks the video decoder to inspect damaged packets.
    # Validate the complete source first, then retain its original video bytes.
    validate_video(binary, source, timeout)
    proc = ffmpeg(binary, ["-v", "level+info", "-xerror", "-y", "-protocol_whitelist", "file,pipe",
                           "-format_whitelist", VIDEO_FORMATS, "-i", str(source),
                           "-f", "wav", "-i", str(track), "-f", form, "-i", str(captions),
                           "-map", "0:v", "-map", "1:a", "-map", "0:a?", "-map", "2:s",
                           "-c:v", "copy", "-c:a", audio, "-c:s", subtitle,
                           # The narration is the track a player picks: the video's own audio keeps
                           # its default flag otherwise (MP4, MOV), and the narration goes unheard.
                           "-disposition:a", "0", "-disposition:a:0", "default",
                           "-metadata:s:a:0", f"language={LANGUAGE_TAG.get(lang, 'und')}",
                           "-metadata:s:s:0", f"language={LANGUAGE_TAG.get(lang, 'und')}", str(target)], timeout)
    if ffmpeg_failed(proc) or not target.is_file() or not target.stat().st_size:
        raise RecordError(f"ffmpeg could not add the narration: {proc.stderr.strip()[:300]}", code=3)


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("video")
    parser.add_argument("--voice")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise RecordError("--timeout must be positive and finite")
        with tempfile.TemporaryDirectory() as scratch_name:
            scratch = Path(scratch_name)
            with locked(args.out):
                record, video = recorded_video(args.out, args.video)
                suffix = Path(video["path"]).suffix.lower()
                if suffix not in CODECS:
                    raise RecordError(f"{args.video}: cannot narrate a {suffix or 'suffixless'} video")
                broken = artifact_problems(args.out, record)
                timed = cues(record, video["id"], broken)
                if not timed and cues(record, video["id"]):
                    frames = {a["id"] for a in record["artifacts"] if a.get("derived_from") == video["id"]}
                    cited = frames & {o["artifact"] for c in record["criteria"] for o in c.get("observations", [])}
                    raise RecordError(f"every keyframe of {args.video} the observations cite changed since capture: "
                                      + "; ".join(broken[art] for art in sorted(cited & broken.keys())))
                if not timed:
                    raise RecordError(f"no observation cites a keyframe of {args.video}: run keyframes.py and "
                                      "merge the observations first")
                lang = record["meta"].get("lang", "ja")
                source = scratch / ("source" + suffix)
                shutil.copyfile(safe_artifact_path(args.out, video["path"]), source)
            if sha256_file(source) != video["sha256"]:
                raise RecordError("video changed while being copied for narration")
            binary = shutil.which("ffmpeg")
            if not binary:
                raise RecordError("ffmpeg not found", code=3)
            tool, voice, speak = synthesizer(args.voice, lang, args.timeout)
            track, spoken_until = speak_all(timed, speak, scratch, args.timeout)
            captions = webvtt(timed)
            given = scratch / ("captions." + CODECS[suffix][2])
            shown = paged(cue_lines(record, video["id"], broken))
            given.write_text(webvtt(shown) if CODECS[suffix][2] == "webvtt" else ass(shown), encoding="utf-8")
            target = scratch / (Path(video["path"]).stem.split("-", 2)[-1] + "-narrated" + suffix)
            mux(binary, source, track, given, lang, target, args.timeout)
            with locked(args.out):
                record, current = recorded_video(args.out, args.video)
                if current["sha256"] != video["sha256"]:
                    raise RecordError(f"{args.video} changed in the record during narration")
                if cues(record, video["id"], artifact_problems(args.out, record)) != timed:
                    raise RecordError("observations changed during narration: run narrate.py again")
                with registering(args.out, record):
                    entry = register_artifact(args.out, record, target, "narration", derived_from=video["id"],
                                              run=video.get("run"), commit=video.get("commit"),
                                              cues_sha256=cues_digest(captions), tts=tool, voice=voice)
                    save(args.out, record)
        print(f"{entry['id']} narration of {args.video}: {len(timed)} cues, {tool}"
              + (f" ({voice})" if voice else "") + f" {entry['path']}")
        duration = video_duration(record, video["id"])
        if duration and spoken_until > duration + 0.5:
            print(f"warning: the narration runs to t={spoken_until:.1f}s, past the video's end at t={duration:g}s",
                  file=sys.stderr)
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
