#!/usr/bin/env python3
"""Extract reviewable keyframes from a captured video.

    python3 keyframes.py OUT ART-NNN [--every SECONDS] [--max FRAMES] [--timeout SECONDS]

An agent cannot watch a video; it can read still images. This samples one
frame every SECONDS (default 1) from the video artifact with ffmpeg, up to
FRAMES (default 12), within --timeout seconds (default 120), and registers each frame as a `keyframe` artifact with
`derived_from` pointing at the video, so a `video` observation cites frames
whose origin is checkable. Review the frames in order; the observation states
what the sequence shows (state before, the transition, state after).

Exit codes: 0 extracted, 1 refused, 2 unreadable record, 3 ffmpeg missing or
failed (record "keyframes not extracted: <reason>" in limitations).
"""
import argparse
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (RecordError, artifact_problems, load, locked, register_artifact,  # noqa: E402
                     registering, safe_artifact_path, save, sha256_file)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("video")
    parser.add_argument("--every", type=float, default=1.0)
    parser.add_argument("--max", type=int, default=12)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        if not math.isfinite(args.every) or args.every <= 0 or args.max <= 0:
            raise RecordError("--every and --max must be positive and finite")
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            raise RecordError("--timeout must be positive and finite")
        with locked(args.out):
            record = load(args.out)
            video = next((a for a in record["artifacts"] if a["id"] == args.video), None)
            if not video or video["kind"] != "video":
                raise RecordError(f"{args.video} is not a recorded video artifact")
            broken = artifact_problems(args.out, record)
            if video["id"] in broken:
                raise RecordError(broken[video["id"]])
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise RecordError("ffmpeg not found", code=3)
            with tempfile.TemporaryDirectory() as scratch:
                pattern = Path(scratch) / "frame-%03d.png"
                source = Path(scratch) / ("source" + Path(video["path"]).suffix)
                shutil.copyfile(safe_artifact_path(args.out, video["path"]), source)
                if sha256_file(source) != video["sha256"]:
                    raise RecordError("video changed while being copied for extraction")
                try:
                    proc = subprocess.run([ffmpeg, "-nostdin", "-v", "error",
                                           "-protocol_whitelist", "file,pipe", "-i", str(source),
                                           "-vf", f"fps=1/{args.every}", "-frames:v", str(args.max), str(pattern)],
                                          capture_output=True, text=True, timeout=args.timeout)
                except (OSError, subprocess.TimeoutExpired) as exc:
                    raise RecordError(f"ffmpeg failed: {exc}", code=3) from exc
                frames = sorted(Path(scratch).glob("frame-*.png"))
                if proc.returncode != 0 or not frames:
                    raise RecordError(f"ffmpeg failed: {proc.stderr.strip()[:300] or 'no frames'}", code=3)
                with registering(args.out, record):
                    entries = [register_artifact(args.out, record, frame, "keyframe", derived_from=video["id"],
                                                 run=video.get("run"), commit=video.get("commit"),
                                                 at_s=round(index * args.every, 2))
                               for index, frame in enumerate(frames)]
                    save(args.out, record)
            for entry in entries:
                print(f"{entry['id']} t={entry['at_s']}s {entry['path']}")
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
