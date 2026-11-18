#!/usr/bin/env python3
"""Measure video caption and narration lookup on deterministic synthetic records.

Run this same script in separate processes with each revision's --scripts and
identical parameters. These are isolated render.video_tracks helper timings, not
complete report rendering, video encoding, application or production timings.
Fixture construction, caption expectations and input/output digests are outside
the measured sections. No video files, browser or external packages are needed.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import sys

from benchmark import positive
from benchmark_scenarios import fingerprint, measure


def caption_digest(timeline, opening, duration):
    """Encode the fixture's integer-second cues independently of narrate.py."""
    if not timeline:
        return hashlib.sha256(b"").hexdigest()
    timed = sorted(timeline.items())
    if timed[0][0]:
        timed.insert(0, (0, opening))
    else:
        timed[0] = (0, opening + timed[0][1])

    def stamp(seconds):
        return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}.000"

    blocks = ["WEBVTT"]
    for index, (start, lines) in enumerate(timed):
        end = timed[index + 1][0] if index + 1 < len(timed) else duration
        blocks.append(f"{index + 1}\n{stamp(start)} --> {stamp(end)}\n" + " / ".join(lines))
    return hashlib.sha256(("\n\n".join(blocks) + "\n").encode("utf-8")).hexdigest()


def fixture(video_count, frame_count):
    """Include repeated observations, excluded frames and all narration states."""
    record = {"meta": {"lang": "en"}, "artifacts": [], "criteria": []}
    broken, expected = {}, {}
    uncited = 0
    for index in range(video_count):
        video_id = f"VIDEO-{index + 1:05d}"
        criterion_id = f"AC-{index + 1:05d}"
        statement = f"Verify synthetic video {index + 1}"
        heading = f"{criterion_id}: {statement}"
        duration = frame_count * 2 + 5
        cited = index % 10 != 9
        uncited += not cited
        record["artifacts"].append({"id": video_id, "kind": "video",
                                    "path": f"evidence/video/{video_id}.webm"})
        observations, timeline = [], {}
        for frame_index in range(frame_count):
            frame_id = f"{video_id}-FRAME-{frame_index + 1:05d}"
            at_s = frame_index * 2 + (0 if index % 3 == 0 else 2)
            record["artifacts"].append({"id": frame_id, "kind": "keyframe",
                                        "derived_from": video_id, "at_s": at_s,
                                        "video_duration_s": duration,
                                        "path": f"evidence/keyframe/{frame_id}.png"})
            is_broken = index % 7 == 0 and frame_index == frame_count - 1
            if is_broken:
                broken[frame_id] = "synthetic altered frame"
            if cited:
                observed = f"Frame {frame_index + 1}: status is ready"
                observation = {"artifact": frame_id, "state": "after", "observed": observed}
                observations.append(observation)
                if frame_index % 5 == 0:
                    observations.append(dict(observation))
                if not is_broken:
                    timeline[at_s] = [f"{criterion_id} (After): {observed}"]

        # A cited contact sheet must never become a timed cue. It still carries
        # duration metadata, as real keyframe extractions do.
        sheet_id = f"{video_id}-SHEET"
        record["artifacts"].append({"id": sheet_id, "kind": "keyframe", "sheet": True,
                                    "derived_from": video_id, "at_s": 0,
                                    "video_duration_s": duration,
                                    "path": f"evidence/keyframe/{sheet_id}.png"})
        if cited:
            observations.append({"artifact": sheet_id, "state": "after",
                                 "observed": "The contact sheet is not a spoken frame"})
        record["criteria"].append({"id": criterion_id, "statement": statement,
                                   "observations": observations})

        digest = caption_digest(timeline, [heading], duration)
        stale_digest = hashlib.sha256(f"previous captions for {video_id}".encode()).hexdigest()
        newest_current = index % 2 == 0
        for revision, cues_hash in ((1, digest), (2, digest if newest_current else stale_digest),
                                   (3, digest)):
            narration_id = f"{video_id}-NARRATION-{revision}"
            record["artifacts"].append({"id": narration_id, "kind": "narration",
                                        "derived_from": video_id, "cues_sha256": cues_hash,
                                        "path": f"evidence/narration/{narration_id}.webm"})
            if revision == 3:
                broken[narration_id] = "synthetic altered newest narration"
        expected[video_id] = {"narration": f"{video_id}-NARRATION-2",
                              "captions": bool(timeline),
                              "current": bool(timeline) and newest_current}
    return record, broken, expected, uncited


def benchmark(args):
    sys.path.insert(0, str(args.scripts.resolve()))
    import render

    record, broken, expected, uncited = fixture(args.videos, args.frames)
    arts = {artifact["id"]: artifact for artifact in record["artifacts"]}
    input_digest = fingerprint([record, list(arts), broken])

    # Assertions use fixture expectations, not the implementation under test;
    # otherwise a changed implementation could silently redefine its own input.
    tracks = render.video_tracks(record, arts, broken)
    if set(tracks) != set(expected):
        raise RuntimeError("The caption tracks do not cover every synthetic video")
    for video_id, want in expected.items():
        captions, narration, current = tracks[video_id]
        if (bool(captions) != want["captions"] or current != want["current"]
                or narration is None or narration["id"] != want["narration"]):
            raise RuntimeError(f"Unexpected caption or narration selection for {video_id}")

    timing, output_digest = measure(lambda: render.video_tracks(record, arts, broken), args.samples)
    if fingerprint([record, list(arts), broken]) != input_digest:
        raise RuntimeError("The benchmark mutated its input record")
    print(json.dumps({
        "synthetic": True, "fixture_version": 1,
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "videos": args.videos,
        "frames_per_video": args.frames, "keyframes": args.videos * args.frames,
        "contact_sheets": args.videos, "artifacts": len(arts),
        "criteria": len(record["criteria"]),
        "observations": sum(len(criterion["observations"]) for criterion in record["criteria"]),
        "narrations": args.videos * 3, "broken_artifacts": len(broken),
        "uncited_videos": uncited,
        "current_narrations": sum(track[2] for track in tracks.values()),
        "stale_narrations": sum(bool(track[0]) and not track[2] for track in tracks.values()),
        "narrations_without_captions": sum(not track[0] for track in tracks.values()),
        "samples": args.samples,
        "scope": "render.video_tracks only; no complete report or video encoding",
        "input_digest": input_digest, "video_tracks_digest": output_digest,
        "video_tracks": timing,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--videos", type=positive, default=200)
    parser.add_argument("--frames", type=positive, default=20)
    parser.add_argument("--samples", type=positive, default=7)
    benchmark(parser.parse_args())


if __name__ == "__main__":
    main()
