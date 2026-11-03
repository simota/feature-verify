"""Batch video captions keep single-video semantics without cross-product scans."""
import copy
import unittest
from unittest import mock

import test_pipeline as fixtures  # adds the production scripts to sys.path

import narrate
import render


def fixture(lang="en"):
    artifacts = [
        {"id": "ART-001", "kind": "video"},
        {"id": "ART-002", "kind": "video"},
        {"id": "ART-003", "kind": "video"},
        {"id": "ART-004", "kind": "keyframe", "derived_from": "ART-001", "at_s": 0},
        {"id": "ART-005", "kind": "keyframe", "derived_from": "ART-001", "at_s": 0},
        {"id": "ART-006", "kind": "keyframe", "derived_from": "ART-001", "at_s": 3},
        {"id": "ART-007", "kind": "keyframe", "derived_from": "ART-002", "at_s": 2,
         "video_duration_s": 6},
        {"id": "ART-008", "kind": "keyframe", "derived_from": "ART-001", "at_s": 1,
         "sheet": True, "video_duration_s": 9},
        {"id": "ART-009", "kind": "keyframe", "derived_from": "ART-001", "at_s": 4,
         "video_duration_s": 12},
        {"id": "ART-010", "kind": "keyframe", "derived_from": "ART-001", "video_duration_s": 7},
        {"id": "ART-011", "kind": "output", "derived_from": "ART-001", "at_s": 5,
         "video_duration_s": 15},
    ]
    criteria = [
        {"id": "AC-002", "statement": "Second criterion", "observations": [
            {"artifact": "ART-007", "observed": "Second video", "state": "before"},
            {"artifact": "ART-006", "observed": "Later\n  result", "matches": False},
        ]},
        {"id": "AC-001", "statement": "First <criterion>", "observations": [
            {"artifact": "ART-004", "observed": "Ready --> <ok>", "state": "after"},
            {"artifact": "ART-004", "observed": "Ready --> <ok>", "state": "after"},
            {"artifact": "ART-005", "observed": "Ready --> <ok>", "state": "after"},
            {"artifact": "ART-005", "observed": "Previous\tresult", "state": "before"},
            {"artifact": "ART-008", "observed": "Contact sheet must not speak"},
            {"artifact": "ART-009", "observed": "Broken frame must not speak"},
            {"artifact": "ART-010", "observed": "No timestamp must not speak"},
            {"artifact": "ART-011", "observed": "Not a keyframe must not speak"},
            {"artifact": "ART-999", "observed": "Unknown artifact must not speak"},
        ]},
        {"id": "AC-003", "statement": "No observations"},
    ]
    return {"meta": {"lang": lang}, "artifacts": artifacts, "criteria": criteria}


class CountedList(list):
    def __init__(self, values):
        super().__init__(values)
        self.visits = 0

    def __iter__(self):
        for item in super().__iter__():
            self.visits += 1
            yield item


class VideoCues(unittest.TestCase):
    def test_batch_matches_single_video_order_deduplication_timing_and_language(self):
        for lang in ("en", "ja", "other"):
            with self.subTest(lang=lang):
                record = fixture(lang)
                before = copy.deepcopy(record)
                broken = {"ART-009": "altered"}
                videos = ["ART-002", "ART-001", "ART-003", "ART-999"]
                expected = {vid: narrate.cue_lines(record, vid, broken) for vid in videos}
                actual = narrate.cue_lines_for_videos(record, iter(videos), broken)
                self.assertEqual(list(actual), videos)
                self.assertEqual(actual, expected)
                self.assertEqual(record, before)
                self.assertEqual(actual["ART-003"], [])
                self.assertEqual(actual["ART-999"], [])
        lined = narrate.cue_lines_for_videos(fixture(), ["ART-001", "ART-002"], {"ART-009"})
        self.assertEqual(lined["ART-001"], [
            (0.0, 3, ["AC-002: Second criterion", "AC-001: First <criterion>",
                      "AC-001 (After): Ready --> <ok>", "AC-001 (Before): Previous result"]),
            (3, 15, ["AC-002 (After): Later result"]),
        ])
        self.assertEqual(lined["ART-002"], [
            (0.0, 2, ["AC-002: Second criterion"]),
            (2, 6, ["AC-002 (Before): Second video"]),
        ])

    def test_last_cue_keeps_duration_from_broken_frames_sheets_and_other_artifacts(self):
        for duration_artifact in ("ART-008", "ART-009", "ART-011"):
            with self.subTest(artifact=duration_artifact):
                record = fixture()
                for artifact in record["artifacts"]:
                    if artifact["id"] != duration_artifact:
                        artifact.pop("video_duration_s", None)
                broken = {"ART-009"}
                expected = narrate.cue_lines(record, "ART-001", broken)
                actual = narrate.cue_lines_for_videos(record, ["ART-001"], broken)["ART-001"]
                self.assertEqual(actual, expected)
                duration = next(a["video_duration_s"] for a in record["artifacts"]
                                if a["id"] == duration_artifact)
                self.assertEqual(actual[-1][1], duration)

    def test_no_requested_video_does_not_read_artifacts_or_observations(self):
        record = {"meta": {}, "artifacts": None, "criteria": None}
        self.assertEqual(narrate.cue_lines_for_videos(record, []), {})


class VideoTracks(unittest.TestCase):
    def test_narration_selection_tracks_mapping_order_and_caption_freshness(self):
        record = fixture()
        broken = {"ART-009", "ART-014"}
        current = narrate.cues_digest(narrate.webvtt(narrate.cues(record, "ART-001", broken)))
        old = {"id": "ART-013", "kind": "narration", "derived_from": "ART-001", "cues_sha256": "old"}
        fresh = {"id": "ART-012", "kind": "narration", "derived_from": "ART-001", "cues_sha256": current}
        damaged = {"id": "ART-014", "kind": "narration", "derived_from": "ART-001", "cues_sha256": "broken"}
        # The mapping can omit all keyframes; captions still come from the full record.
        arts = {a["id"]: a for a in [record["artifacts"][0], old, fresh, damaged,
                                    record["artifacts"][1], record["artifacts"][2]]}
        tracks = render.video_tracks(record, arts, broken)
        self.assertEqual(list(tracks), ["ART-001", "ART-002", "ART-003"])
        self.assertEqual(tracks["ART-001"], (
            narrate.player_captions(narrate.cue_lines(record, "ART-001", broken)), fresh, True))
        self.assertIn("&lt;ok&gt;", tracks["ART-001"][0])
        self.assertEqual(tracks["ART-002"][1:], (None, False))
        self.assertEqual(tracks["ART-003"], ("", None, False))
        arts[old["id"]] = arts.pop(old["id"])
        self.assertEqual(render.video_tracks(record, arts, broken)["ART-001"][1:], (old, False))

    def test_later_call_reflects_changed_observations_artifacts_and_broken_set(self):
        record = fixture()
        arts = {a["id"]: a for a in record["artifacts"]}
        before = render.video_tracks(record, arts, {"ART-009"})
        record["criteria"][0]["observations"][1]["observed"] = "Changed observation"
        record["artifacts"][5]["at_s"] = 4.5
        after = render.video_tracks(record, arts, {"ART-004", "ART-005"})
        self.assertNotEqual(before["ART-001"][0], after["ART-001"][0])
        self.assertIn("Changed observation", after["ART-001"][0])
        self.assertIn("00:00:04.500", after["ART-001"][0])
        self.assertIn("Broken frame must not speak", after["ART-001"][0])
        self.assertNotIn("Ready", after["ART-001"][0])

    def test_record_entries_are_scanned_once_and_each_video_builds_cues_once(self):
        artifacts, criteria = [], []
        for number in range(50):
            video, frame = f"ART-{number * 2 + 1:03d}", f"ART-{number * 2 + 2:03d}"
            artifacts.extend([{"id": video, "kind": "video"},
                              {"id": frame, "kind": "keyframe", "derived_from": video, "at_s": 1}])
            criteria.append({"id": f"AC-{number + 1:03d}", "statement": "Feature works",
                             "observations": CountedList([{"artifact": frame, "observed": "Expected result"}])})
        arts = {a["id"]: a for a in artifacts}
        record = {"meta": {}, "artifacts": CountedList(artifacts), "criteria": CountedList(criteria)}
        with mock.patch.object(narrate, "cue_lines", wraps=narrate.cue_lines) as cues:
            tracks = render.video_tracks(record, arts, {})
        self.assertEqual(len(tracks), 50)
        self.assertTrue(all(captions for captions, _, _ in tracks.values()))
        self.assertEqual(cues.call_count, len(tracks))
        self.assertEqual(record["artifacts"].visits, len(artifacts))
        self.assertEqual(record["criteria"].visits, len(criteria))
        self.assertTrue(all(c["observations"].visits == 1 for c in criteria))


if __name__ == "__main__":
    unittest.main()
