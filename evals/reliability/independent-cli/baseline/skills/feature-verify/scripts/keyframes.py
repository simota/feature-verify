#!/usr/bin/env python3
"""Extract reviewable keyframes from a captured video.

    python3 keyframes.py OUT ART-NNN [--every SECONDS | --scene THRESHOLD] [--max FRAMES]
                         [--no-sheet] [--timeout SECONDS]

An agent cannot watch a video; it can read still images. This samples frames
from the video artifact with ffmpeg and registers each one as a `keyframe`
artifact with `derived_from` pointing at the video, so a `video` observation
cites frames whose origin is checkable.

- `--every SECONDS` (default 1): one frame per interval, the one on screen at
  each multiple of SECONDS (never a later frame labelled with that time)
- `--scene THRESHOLD` (0 < THRESHOLD < 1): the first frame, then a frame
  wherever the picture changes by more than THRESHOLD, so a short toast or a
  page transition is not skipped between two interval samples. UI changes
  score about 0.01-0.05 (full-screen cuts near 1); start at 0.02. Fewer than
  three frames prints a warning

Each frame records `at_s`, its presentation time read from ffmpeg and rounded
to milliseconds (not inferred from its index), its `width`/`height`, and
`video_duration_s`. When
--max is reached well before the end of the video, a warning says so: the
state after may be missing, so raise --max or --every. Unless `--no-sheet` is
given, a contact sheet (all frames tiled in order, `sheet: true`, `frames`
listing their IDs) is registered too, so the whole sequence can be reviewed
in one image read; cite the single frames that show the state before, the
transition and the state after. At most FRAMES (default 12) frames are taken,
within --timeout seconds (default 120) per ffmpeg call. ffmpeg runs outside
the record lock, on a copy whose SHA-256 is checked against the record both
before and after extraction.

Exit codes: 0 extracted, 1 refused, 2 unreadable record, 3 ffmpeg missing or
failed (record "keyframes not extracted: <reason>" in limitations).
"""
import argparse
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (RecordError, artifact_problems, load, locked, register_artifact,  # noqa: E402
                     registering, safe_artifact_path, save, sha256_file, wait_for_own_children)

# Metadata and decoder messages may contain these field names too. Only read the
# showinfo frame records and the input's own Duration header, never substrings.
PTS_TIME = re.compile(r"^\[Parsed_showinfo_[0-9]+ @ [^\]\r\n]+\][ \t]+(?:\[info\][ \t]+)?n:[ \t]*([0-9]+)"
                      r"[ \t]+pts:[ \t]*\S+[ \t]+pts_time:[ \t]*(\S+)", re.MULTILINE)
TIME_VALUE = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
DURATION_HEADERS = re.compile(r"^(?:\[info\] )?  Duration:[^\r\n]*", re.MULTILINE)
DURATION = re.compile(r"^(?:\[info\] )?  Duration:[ \t]*([0-9]+):([0-5][0-9]):([0-5][0-9](?:\.[0-9]+)?),",
                      re.MULTILINE)
FFMPEG_ERRORS = re.compile(
    r"^(?:\[(?!(?:trace|debug|verbose|info|warning|error|fatal|panic)\])[^\]\r\n]+\][ \t]+)*"
    r"\[(?:error|fatal|panic)\]", re.MULTILINE | re.IGNORECASE)
# Containers a recorded video can be. ffmpeg picks the demuxer from the content, not the suffix:
# without this, a playlist or manifest saved as .webm (DASH, HLS, concat) would make it read
# other local files and register their frames as this video's keyframes.
VIDEO_FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"
SHEET_COLUMNS = 4
SHEET_WIDTH = 320


def recorded_video(out, video_id):
    record = load(out)
    video = next((a for a in record["artifacts"] if a["id"] == video_id), None)
    if not video or video["kind"] != "video":
        raise RecordError(f"{video_id} is not a recorded video artifact")
    broken = artifact_problems(out, record)
    if video["id"] in broken:
        raise RecordError(broken[video["id"]])
    return record, video


def ffmpeg(binary, arguments, timeout, cwd=None):
    try:
        return subprocess.run([binary, "-nostdin", "-hide_banner", "-nostats", *arguments],
                              capture_output=True, text=True, errors="replace", timeout=timeout, cwd=cwd,
                              env={**os.environ, "AV_LOG_FORCE_NOCOLOR": "1"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RecordError(f"ffmpeg failed: {exc}", code=3) from exc


def ffmpeg_failed(result):
    """A zero exit status does not guarantee that ffmpeg decoded every frame.

    Callers enable level-prefixed logs; match their actual log prefix, not a
    word such as 'error' or '[error]' in ordinary input metadata.
    """
    return result.returncode != 0 or bool(FFMPEG_ERRORS.search(result.stderr))


def validate_video(binary, source, timeout):
    """Decode a complete source before stream-copying it into a presentation."""
    result = ffmpeg(binary, ["-v", "level+info", "-xerror", "-protocol_whitelist", "file,pipe",
                             "-format_whitelist", VIDEO_FORMATS, "-i", str(source),
                             "-map", "0:v", "-an", "-sn", "-dn", "-progress", "pipe:1",
                             "-f", "null", "-"], timeout)
    frames = re.findall(r"^frame=\s*([0-9]+)\s*$", result.stdout, re.MULTILINE)
    if ffmpeg_failed(result) or not frames or not int(frames[-1]):
        raise RecordError("source video did not decode completely: " + result.stderr.strip()[-800:], code=3)


def extract(binary, source, scratch, args):
    """Frames in presentation order with their timestamps, read from ffmpeg's showinfo.

    Returns (frames, exact, duration): `exact` is False without a valid reported time for each
    frame and interval positions stand in for them; `duration` is the video's length in seconds
    as ffmpeg reports it, or None."""
    if args.scene is not None:
        # eq(n,0) keeps the opening state; vfr keeps the selected frames' own times. ffmpeg 5.1
        # added -fps_mode and later releases dropped -vsync, so -vsync is the fallback before 5.1.
        selections = [["-vf", f"select='eq(n\\,0)+gt(scene\\,{args.scene})',showinfo", option, "vfr"]
                      for option in ("-fps_mode", "-vsync")]
    else:
        # round=up: each tick shows the last frame presented at or before it. The default (near)
        # takes a frame up to half an interval later, labelled with the tick's earlier time.
        selections = [["-vf", f"fps=1/{args.every}:round=up,showinfo"]]
    for selection in selections:
        proc = ffmpeg(binary, ["-v", "level+info", "-xerror", "-protocol_whitelist", "file,pipe",
                               "-format_whitelist", VIDEO_FORMATS, "-i", str(source),
                               *selection, "-frames:v", str(args.max), str(scratch / "frame-%03d.png")],
                      args.timeout)
        if "Unrecognized option 'fps_mode'" not in proc.stderr:
            break
    # By number: past frame-999 the names stop sorting in time order (frame-1000 < frame-101).
    frames = sorted(scratch.glob("frame-*.png"), key=lambda frame: int(frame.stem.partition("-")[2]))
    if ffmpeg_failed(proc) or not frames:
        errors = [line for line in proc.stderr.splitlines() if "error" in line.lower()]
        raise RecordError(f"ffmpeg failed: {' '.join(errors)[:300] or 'no frames'}", code=3)
    # A metadata key can contain newlines and mimic complete log lines. The input
    # always has one Duration header (N/A when unknown); duplicates are ambiguous.
    headers = DURATION_HEADERS.findall(proc.stderr)
    match = DURATION.match(headers[0]) if len(headers) == 1 else None
    duration = round(int(match[1]) * 3600 + int(match[2]) * 60 + float(match[3]), 3) if match else None
    reported = PTS_TIME.findall(proc.stderr)
    # Check the whole sequence before dropping lookahead: forged records in input
    # or output metadata otherwise hide the genuine showinfo sequence's reset to 0.
    # Comparing strings also avoids converting untrusted, arbitrarily large integers.
    if any(number != str(index) for index, (number, _) in enumerate(reported)):
        reported = []
    if len(frames) == args.max and len(reported) > len(frames):
        # Stopped by -frames:v, ffmpeg may already have filtered a frame or more past the last one
        # written (H.264 does); showinfo logs in output order, so the first times are the frames'.
        reported = reported[:len(frames)]
    times = []
    if len(reported) == len(frames):
        for _, token in reported:
            # Do not discard an invalid/missing timestamp and shift later times forward,
            # including a lookahead record logged past --max. showinfo starts n at zero.
            if not TIME_VALUE.fullmatch(token):
                break
            at = float(token)
            if not math.isfinite(at) or at < 0:
                break
            times.append(round(at, 3))
        if len(times) == len(frames):
            return list(zip(frames, times)), True, duration
    # Without one timestamp per frame, an interval position is labelled as an estimate, never as exact.
    return [(frame, round(index * args.every, 2) if args.scene is None else None)
            for index, frame in enumerate(frames)], False, duration


def coverage_warning(frames, duration, args):
    """Frames that stop well before the end of the video, or a scene threshold that let almost
    nothing through (UI changes score far below full-screen cuts)."""
    if args.scene is not None and len(frames) < 3:
        return (f"warning: only {len(frames)} frame(s) passed --scene {args.scene:g}; a page change, toast or "
                f"spinner scores about 0.01-0.05, so lower it (e.g. --scene {args.scene / 2:g}) or use --every 0.25")
    last = frames[-1][1]
    step = args.every if args.scene is None else 0.5
    if duration is None or last is None or len(frames) < args.max or last + step >= duration:
        return None
    return (f"warning: frames stop at t={last:g}s of a {duration:g}s video (--max {args.max} reached); "
            "the end state may be missing: raise --max or --every")


def contact_sheet(binary, scratch, count, timeout):
    columns = min(SHEET_COLUMNS, count)
    rows = math.ceil(count / columns)
    sheet = scratch / "contact-sheet.png"
    proc = ffmpeg(binary, ["-v", "level+error", "-xerror", "-framerate", "1", "-i", str(scratch / "frame-%03d.png"),
                           "-vf", f"scale='min({SHEET_WIDTH},iw)':-2,tile={columns}x{rows}:padding=4:margin=4:color=white",
                           "-frames:v", "1", str(sheet)], timeout)
    if ffmpeg_failed(proc) or not sheet.is_file():
        raise RecordError(f"ffmpeg could not tile a contact sheet: {proc.stderr.strip()[:300]}", code=3)
    return sheet


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("video")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--every", type=float, default=1.0)
    mode.add_argument("--scene", type=float)
    parser.add_argument("--max", type=int, default=12)
    parser.add_argument("--no-sheet", action="store_true")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if not math.isfinite(args.every) or args.every <= 0 or args.max <= 0:
            raise RecordError("--every and --max must be positive and finite")
        if args.scene is not None and not 0 < args.scene < 1:
            raise RecordError("--scene must be between 0 and 1 (e.g. 0.02 for UI transitions)")
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise RecordError("--timeout must be positive and finite")
        with tempfile.TemporaryDirectory() as scratch_name:
            scratch = Path(scratch_name)
            with locked(args.out):
                _, video = recorded_video(args.out, args.video)
                binary = shutil.which("ffmpeg")
                if not binary:
                    raise RecordError("ffmpeg not found", code=3)
                source = scratch / ("source" + Path(video["path"]).suffix)
                shutil.copyfile(safe_artifact_path(args.out, video["path"]), source)
            if sha256_file(source) != video["sha256"]:
                raise RecordError("video changed while being copied for extraction")
            frames, exact, duration = extract(binary, source, scratch, args)
            sheet = None if args.no_sheet else contact_sheet(binary, scratch, len(frames), args.timeout)
            with locked(args.out):
                record, current = recorded_video(args.out, args.video)
                if current["sha256"] != video["sha256"]:
                    raise RecordError(f"{args.video} changed in the record during extraction")
                with registering(args.out, record) as allocator:
                    origin = {"derived_from": video["id"], "run": video.get("run"), "commit": video.get("commit"),
                              "video_duration_s": duration}
                    estimated = None if exact else True
                    entries = [register_artifact(args.out, record, frame, "keyframe", allocator=allocator, at_s=at,
                                                 at_s_estimated=estimated if at is not None else None, **origin)
                               for frame, at in frames]
                    if sheet:
                        entries.append(register_artifact(args.out, record, sheet, "keyframe", allocator=allocator,
                                                         sheet=True, frames=[e["id"] for e in entries], **origin))
                    save(args.out, record)
        for entry in entries:
            when = "sheet" if entry.get("sheet") else f"t={entry.get('at_s', '?')}s"
            print(f"{entry['id']} {when} {entry.get('width', '?')}x{entry.get('height', '?')} {entry['path']}")
        warning = coverage_warning(frames, duration, args)
        if warning:
            print(warning, file=sys.stderr)
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
