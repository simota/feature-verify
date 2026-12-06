#!/usr/bin/env python3
"""Present the demo run's one continuous recording as a client-ready happy-path demo with subtitles.

    python3 demo_video.py OUT [--timeout SECONDS]

The demo run (run_capture.py --demo-results) records every planned use case's happy path in one
continuous screen recording and says where each use case and checkpoint happens on it. This script
re-encodes that recording whole, never cut or stitched: 1920x1080 (letterboxed), 30 fps, H.264
High, yuv420p, faststart, no audio. It burns in subtitles built from the record: each use case's
title at the top while it plays, each checkpoint's description at the bottom while it happens, with
the captured actual value of each database, API or worker checkpoint. The same cues are saved as a
WebVTT file (a `captions` artifact) that the dashboard uses as the player's caption track.

A demo_video is derived presentation, never evidence. It is refused while the latest demo run has a
problem (not a clean passing head run, a checkpoint whose actual differs from the planned after
value, a recording that is not its own, ...). Its input digest lets the gate reject an obsolete demo.

ffmpeg with libx264, subtitles/libass and fonts for the record's text is required.
Exit codes: 0 saved, 1 refused, 2 unreadable record, 3 ffmpeg/font/decoding failure.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenarios  # noqa: E402
from keyframes import VIDEO_FORMATS  # noqa: E402
from use_case_video import (ass_text, decoded_duration, has_subtitles, progress, publish_encoded,  # noqa: E402
                            run_ffmpeg, wrapped)
from vrecord import (RecordError, evaluate_all, finite_number, load, locked, parse_json,  # noqa: E402
                     register_artifact, registering, safe_artifact_path, save, sha256_file,
                     wait_for_own_children)

WIDTH, HEIGHT, FPS = 1920, 1080, 30
CAPTION_WIDTH = 64          # display cells per subtitle line at 46px on a 1920px frame, inside its margins
CAPTION_LINES = 3           # lines shown at once; longer text pages through its time
MIN_CAPTION_S = 2.5         # a short checkpoint keeps its caption up long enough to read
TOLERANCE_S = 0.1           # decoded durations differ by frame rounding only

TEXT = {
    "en": {"demo": "Happy-path demo", "actual": "Actual", "end": "End of demo"},
    "ja": {"demo": "正常系デモ", "actual": "実測値", "end": "デモ終了"},
}


def cues(record, manifest, duration, lang="ja"):
    """Subtitle cues on the recording's own timeline: a title track (the use case playing) and a
    caption track (the checkpoint happening, with a non-UI checkpoint's captured actual value)."""
    labels = TEXT.get(lang, TEXT["en"])
    plans = {plan["id"]: plan for plan in record.get("use_cases", [])}
    cases = manifest["use_cases"]
    found = []
    first, last = cases[0]["start_s"], cases[-1]["end_s"]
    feature = record["meta"].get("feature", "")
    if first >= 1:
        found.append({"track": "title", "start_s": 0.0, "end_s": first,
                      "lines": [f'{labels["demo"]}: {feature}' if feature else labels["demo"]]})
    timeline = [(case, checkpoint) for case in cases for checkpoint in case["checkpoints"]]
    for index, case in enumerate(cases, 1):
        plan = plans[case["use_case"]]
        found.append({"track": "title", "start_s": case["start_s"], "end_s": min(case["end_s"], duration),
                      "lines": [f'{index}/{len(cases)} {plan["id"]}: {plan["title"]}']})
    # Valid manifests have finite, nondecreasing starts, including simultaneous
    # checkpoints. Reuse the lookahead position rather than copying every suffix.
    # Keep malformed direct inputs on the original scan to preserve error order.
    finite_starts = all(type(cp) is dict and finite_number(cp.get("start_s")) for _, cp in timeline)
    next_position, previous_start = 0, None
    for position, (case, checkpoint) in enumerate(timeline):
        plan = plans[case["use_case"]]
        planned = next(cp for cp in plan["checkpoints"] if cp["id"] == checkpoint["id"])
        system = next(s for s in plan["systems"] if s["id"] == planned["system"])
        start = checkpoint["start_s"]
        end = max(checkpoint["end_s"], start + MIN_CAPTION_S)
        if finite_starts:
            if previous_start is None or start < previous_start:
                next_position = position + 1
            else:
                next_position = max(next_position, position + 1)
            limit = end
            while next_position < len(timeline):
                candidate = timeline[next_position][1]["start_s"]
                if candidate > start:
                    limit = candidate
                    break
                next_position += 1
            previous_start = start
        else:
            later = [cp["start_s"] for _, cp in timeline[position + 1:] if cp["start_s"] > start]
            limit = later[0] if later else end
        end = min(end, limit, duration)
        end = max(end, min(checkpoint["end_s"], duration))
        lines = wrapped(f'{planned["id"]} {planned["description"]}', CAPTION_WIDTH)
        if system["kind"] not in scenarios.UI_KINDS:
            actual = readable(checkpoint["actual"])
            lines += wrapped(f'{system["name"]} {labels["actual"]}: {actual}', CAPTION_WIDTH)
        pages = [lines[i:i + CAPTION_LINES] for i in range(0, len(lines), CAPTION_LINES)]
        step = (end - start) / len(pages)
        found.extend({"track": "caption", "start_s": start + i * step, "end_s": start + (i + 1) * step, "lines": page}
                     for i, page in enumerate(pages))
    # Caption lookups are complete; do not retain this index beside the final cue list.
    del timeline
    if duration - last >= 1:
        found.append({"track": "title", "start_s": last, "end_s": duration, "lines": [labels["end"]]})
    return [cue for cue in found if cue["end_s"] > cue["start_s"]]


def readable(value):
    """An actual value as a viewer reads it: an object's fields as `key: value`, each value still JSON so
    true, "true", 0 and null stay distinct. Braces would show as escapes in burned-in text."""
    def one(item):
        return json.dumps(item, ensure_ascii=False, sort_keys=True)
    if isinstance(value, dict) and value:
        return ", ".join(f"{key}: {one(value[key])}" for key in sorted(value))
    return one(value)


def ass_stamp(seconds):
    centis = round(seconds * 100)
    return f"{centis // 360000}:{centis // 6000 % 60:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}"


def vtt_stamp(seconds):
    millis = round(seconds * 1000)
    return f"{millis // 3600000:02d}:{millis // 60000 % 60:02d}:{millis // 1000 % 60:02d}.{millis % 1000:03d}"


def ass_file(found):
    """Burned-in subtitles: an opaque, readable box at the top (title) and bottom (caption)."""
    style = ("Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
             "Alignment, MarginL, MarginR, MarginV, Encoding")
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {WIDTH}", f"PlayResY: {HEIGHT}", "WrapStyle: 2",
             "ScaledBorderAndShadow: yes", "", "[V4+ Styles]", style,
             "Style: Title,Noto Sans CJK JP,34,&H00FFFFFF,&H00FFFFFF,&H40000000,&H40000000,1,0,0,0,100,100,0,0,3,10,0,7,48,48,36,1",
             "Style: Caption,Noto Sans CJK JP,46,&H00FFFFFF,&H00FFFFFF,&H33000000,&H33000000,0,0,0,0,100,100,0,0,3,14,0,2,96,96,56,1",
             "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    for cue in found:
        style_name = "Title" if cue["track"] == "title" else "Caption"
        text = "\\N".join(ass_text(line) for line in cue["lines"])
        lines.append(f"Dialogue: 0,{ass_stamp(cue['start_s'])},{ass_stamp(cue['end_s'])},{style_name},,0,0,0,,{text}")
    return "\n".join(lines) + "\n"


def vtt_file(found):
    """The same cues as WebVTT, for the dashboard's player and for a client's own player."""
    def escape(text):
        return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("-->", "--&gt;")
    blocks = ["WEBVTT", ""]
    for index, cue in enumerate(sorted(found, key=lambda c: (c["start_s"], c["track"] != "title")), 1):
        settings = " line:0 align:start position:2%" if cue["track"] == "title" else ""
        blocks += [str(index), f"{vtt_stamp(cue['start_s'])} --> {vtt_stamp(cue['end_s'])}{settings}",
                   *(escape(line) for line in cue["lines"]), ""]
    return "\n".join(blocks)


def encode(binary, scratch, source, subtitles, duration, timeout):
    """Re-encode the whole recording once, with the subtitles burned in: no cut, no join."""
    if not has_subtitles(binary, timeout):
        raise RecordError("ffmpeg has no subtitles filter; install an ffmpeg built with libass", code=3)
    scratch = scratch.resolve()
    captions = scratch / "demo.ass"
    captions.write_text(subtitles, encoding="utf-8")
    working, target = scratch / "demo-encoding.mp4", scratch / "happy-path-demo.mp4"
    filters = [f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:out_color_matrix=bt709:out_range=tv",
               f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:color=0x10151c", "setsar=1", f"fps={FPS}",
               # Only the generated basename enters filtergraph syntax; the encoder runs in SCRATCH.
               "subtitles=" + captions.name]
    result = run_ffmpeg(binary, ["-protocol_whitelist", "file,pipe", "-format_whitelist", VIDEO_FORMATS,
                                 "-i", str(source.resolve()), "-map", "0:v:0", "-an", "-map_metadata", "-1",
                                 "-vf", ",".join(filters), "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                                 "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
                                 "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                                 "-movflags", "+faststart", "-threads", "0", "-progress", "pipe:1", str(working)],
                        timeout, cwd=scratch)
    publish_encoded(working, target, expected_bytes=progress(result, "total_size"))
    decoded = decoded_duration(binary, target, timeout)
    if abs(decoded - duration) > TOLERANCE_S:
        raise RecordError(f"the demo ({decoded:g}s) does not contain the whole recording ({duration:g}s)", code=3)
    return target, decoded


def selected(out, record):
    """The demo run to present, its digest, and the bound manifest read back from its hashed copy."""
    evaluation, broken, invalid = evaluate_all(out, record, include_use_cases=False)
    run, problems = scenarios.demo_run(record, broken, invalid)
    if run is None:
        raise RecordError("no demo run; record every use case in one continuous recording with "
                          "run_capture.py --demo-results (reference/cross-application.md)")
    if problems:
        raise RecordError(f"{run['id']}: " + "; ".join(problems))
    arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
    captured = parse_json(safe_artifact_path(out, arts[run["demo"]["manifest_artifact"]]["path"])
                          .read_text(encoding="utf-8"))
    if not scenarios.exact_equal(captured, run["demo"]["manifest"]):
        raise RecordError(f"{run['id']}: recorded demo manifest disagrees with its captured JSON")
    return run, scenarios.demo_input_digest(record, run), arts[run["demo"]["manifest"]["video"]]


def create(out, timeout):
    binary = shutil.which("ffmpeg")
    if not binary:
        raise RecordError("ffmpeg not found; demo video was not created", code=3)
    with tempfile.TemporaryDirectory(prefix="feature-verify-demo-") as name:
        scratch = Path(name)
        with locked(out):
            record = load(out)
            run, digest, video = selected(out, record)
            frozen = scratch / ("recording" + Path(video["path"]).suffix)
            shutil.copyfile(safe_artifact_path(out, video["path"]), frozen)
            if sha256_file(frozen) != video["sha256"]:
                raise RecordError(f"{video['id']}: demo recording changed while being copied")
        manifest = run["demo"]["manifest"]
        duration = decoded_duration(binary, frozen, timeout)
        if manifest["use_cases"][-1]["end_s"] > duration + TOLERANCE_S:
            raise RecordError(f"{run['id']}: the demo manifest ends after the recording ({duration:g}s)")
        found = cues(record, manifest, duration, record["meta"].get("lang", "ja"))
        movie, length = encode(binary, scratch, frozen, ass_file(found), duration, timeout)
        captions = scratch / "happy-path-demo.vtt"
        captions.write_text(vtt_file(found), encoding="utf-8")
        with locked(out):
            record = load(out)
            current, current_digest, _ = selected(out, record)
            if current["id"] != run["id"] or current_digest != digest:
                raise RecordError("the demo run or its evidence changed while generating the demo; run demo_video.py again")
            with registering(out, record):
                head = record["meta"].get("head")
                track = register_artifact(out, record, captions, "captions", commit=head)
                entry = register_artifact(out, record, movie, "demo_video", commit=head, runs=[run["id"]],
                                          input_sha256=digest, sources=scenarios.demo_sources(run),
                                          captions=track["id"],
                                          chapters=[{"use_case": case["use_case"],
                                                     "start_s": round(case["start_s"], 6),
                                                     "end_s": round(min(case["end_s"], length), 6)}
                                                    for case in manifest["use_cases"]],
                                          video_duration_s=round(length, 6))
                save(out, record)
        return entry


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--timeout", type=float, default=1800)
    args = parser.parse_args(argv)
    try:
        if not finite_number(args.timeout) or args.timeout <= 0:
            raise RecordError("--timeout must be finite and greater than zero")
        entry = create(args.out, args.timeout)
        print(f'{entry["id"]} demo_video {", ".join(entry["runs"])}: {entry["path"]} '
              f'sha256:{entry["sha256"][:12]} captions {entry["captions"]}')
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
