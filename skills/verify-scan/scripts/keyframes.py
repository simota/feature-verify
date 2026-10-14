#!/usr/bin/env python3
"""Extract reviewable keyframes from a captured video.

    python3 keyframes.py OUT ART-NNN [--every SECONDS] [--max FRAMES]

An agent cannot watch a video; it can read still images. This samples one
frame every SECONDS (default 1) from the video artifact with ffmpeg, up to
FRAMES (default 12), and registers each frame as a `keyframe` artifact with
`derived_from` pointing at the video, so a `video` observation cites frames
whose origin is checkable. Review the frames in order; the observation states
what the sequence shows (state before, the transition, state after).

Exit codes: 0 extracted, 1 refused, 2 unreadable record, 3 ffmpeg missing or
failed (record "keyframes not extracted: <reason>" in limitations).
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import RecordError, load, locked, register_artifact, save  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("video")
    parser.add_argument("--every", type=float, default=1.0)
    parser.add_argument("--max", type=int, default=12)
    args = parser.parse_args(argv)
    try:
        with locked(args.out):
            record = load(args.out)
            video = next((a for a in record["artifacts"] if a["id"] == args.video), None)
            if not video or video["kind"] != "video":
                raise RecordError(f"{args.video} is not a recorded video artifact")
            ffmpeg = shutil.which("ffmpeg")
            if not ffmpeg:
                raise RecordError("ffmpeg not found", code=3)
            with tempfile.TemporaryDirectory() as scratch:
                pattern = Path(scratch) / "frame-%03d.png"
                proc = subprocess.run([ffmpeg, "-v", "error", "-i", str(Path(args.out) / video["path"]),
                                       "-vf", f"fps=1/{args.every}", "-frames:v", str(args.max), str(pattern)],
                                      capture_output=True, text=True)
                frames = sorted(Path(scratch).glob("frame-*.png"))
                if proc.returncode != 0 or not frames:
                    raise RecordError(f"ffmpeg failed: {proc.stderr.strip()[:300] or 'no frames'}", code=3)
                for index, frame in enumerate(frames):
                    entry = register_artifact(args.out, record, frame, "keyframe", derived_from=video["id"],
                                              run=video.get("run"), commit=video.get("commit"),
                                              at_s=round(index * args.every, 2))
                    print(f"{entry['id']} t={entry['at_s']}s {entry['path']}")
            save(args.out, record)
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
