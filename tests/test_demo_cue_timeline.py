"""Caption lookahead retains timeline order, overlap and direct-input error semantics."""
import copy
import unittest

import test_pipeline as fixtures

import demo_video


def fixture(starts, ends=None):
    starts = [float(start) for start in starts]
    ends = list(ends) if ends is not None else [start + .25 for start in starts]
    plan = {"id": "UC-001", "title": "Inspect the order",
            "systems": [{"id": "shop", "kind": "ui", "name": "Shop"}],
            "checkpoints": [{"id": f"CP-{index:03d}", "system": "shop", "description": f"Checkpoint {index}"}
                            for index in range(1, len(starts) + 1)]}
    case = {"use_case": plan["id"], "start_s": 0.0, "end_s": 10.0,
            "checkpoints": [{"id": cp["id"], "start_s": start, "end_s": end, "actual": {}}
                            for cp, start, end in zip(plan["checkpoints"], starts, ends)]}
    return {"meta": {"lang": "en"}, "use_cases": [plan]}, {"use_cases": [case]}


def caption_intervals(record, manifest, duration=20.0):
    return [(cue["start_s"], cue["end_s"]) for cue in demo_video.cues(record, manifest, duration, "en")
            if cue["track"] == "caption"]


class DemoCueTimeline(unittest.TestCase):
    def test_increasing_starts_clip_at_the_next_checkpoint(self):
        record, manifest = fixture((0, 1, 3, 4))
        original = copy.deepcopy((record, manifest))
        self.assertEqual(caption_intervals(record, manifest), [(0, 1), (1, 3), (3, 4), (4, 6.5)])
        self.assertEqual((record, manifest), original)

    def test_simultaneous_checkpoints_keep_their_order_and_next_later_start(self):
        record, manifest = fixture((0, 0, 1, 1))
        self.assertEqual(caption_intervals(record, manifest), [(0, 1), (0, 1), (1, 3.5), (1, 3.5)])
        captions = [cue for cue in demo_video.cues(record, manifest, 20.0, "en") if cue["track"] == "caption"]
        self.assertEqual([cue["lines"] for cue in captions],
                         [[f"CP-{index:03d} Checkpoint {index}"] for index in range(1, 5)])

    def test_a_decreasing_start_restarts_the_lookahead(self):
        record, manifest = fixture((3, 1, 2, 4))
        self.assertEqual(caption_intervals(record, manifest), [(3, 4), (1, 2), (2, 4), (4, 6.5)])

    def test_direct_unsorted_inputs_use_the_first_later_start_not_the_earliest_time(self):
        record, manifest = fixture((0, 4, 1, 2))
        self.assertEqual(caption_intervals(record, manifest), [(0, 2.5), (4, 6.5), (1, 2), (2, 4.5)])

    def test_the_original_checkpoint_end_is_never_shortened_by_an_overlap(self):
        record, manifest = fixture((0, 1, 3), (4.0, 1.25, 3.25))
        self.assertEqual(caption_intervals(record, manifest), [(0, 4), (1, 3), (3, 5.5)])

    def test_lookahead_crosses_use_cases_and_respects_the_recording_duration(self):
        record, manifest = fixture((0, 1))
        second_record, second_manifest = fixture((3, 4))
        second_record["use_cases"][0]["id"] = "UC-002"
        second_manifest["use_cases"][0].update(use_case="UC-002", start_s=3.0)
        record["use_cases"].extend(second_record["use_cases"])
        manifest["use_cases"].extend(second_manifest["use_cases"])
        self.assertEqual(caption_intervals(record, manifest, 6.0), [(0, 1), (1, 3), (3, 4), (4, 6)])

    def test_long_captions_page_without_losing_text_or_the_next_start(self):
        record, manifest = fixture((0, 2))
        record["use_cases"][0]["checkpoints"][0]["description"] = "x" * 400
        captions = [cue for cue in demo_video.cues(record, manifest, 20.0, "en") if cue["track"] == "caption"]
        self.assertGreater(len(captions), 2)
        self.assertEqual(captions[0]["start_s"], 0.0)
        self.assertEqual(captions[-2]["end_s"], 2.0)
        self.assertTrue(all(len(cue["lines"]) <= demo_video.CAPTION_LINES for cue in captions))
        self.assertEqual("".join(line for cue in captions for line in cue["lines"]).count("x"), 400)

    def test_a_later_missing_start_still_precedes_an_earlier_description_error(self):
        record, manifest = fixture((0, 1, 2))
        del record["use_cases"][0]["checkpoints"][0]["description"]
        del manifest["use_cases"][0]["checkpoints"][-1]["start_s"]
        with self.assertRaises(KeyError) as caught:
            demo_video.cues(record, manifest, 20.0, "en")
        self.assertEqual(caught.exception.args, ("start_s",))

    def test_a_later_invalid_start_still_precedes_an_earlier_description_error(self):
        record, manifest = fixture((0, 1, 2))
        del record["use_cases"][0]["checkpoints"][0]["description"]
        manifest["use_cases"][0]["checkpoints"][-1]["start_s"] = "invalid"
        with self.assertRaises(TypeError) as caught:
            demo_video.cues(record, manifest, 20.0, "en")
        self.assertEqual(str(caught.exception), "'>' not supported between instances of 'str' and 'float'")

    def test_invalid_later_checkpoint_does_not_make_the_guard_raise_first(self):
        record, manifest = fixture((0, 1, 2))
        record["use_cases"][0]["checkpoints"][0]["system"] = "missing"
        manifest["use_cases"][0]["checkpoints"][-1] = None
        with self.assertRaises(StopIteration):
            demo_video.cues(record, manifest, 20.0, "en")

    def test_dict_subclass_does_not_introduce_get_calls_or_change_error_order(self):
        class ItemAccessOnly(dict):
            def get(self, *args, **kwargs):
                raise AssertionError("The original caption scan never calls checkpoint.get")

        for missing_system in (False, True):
            record, manifest = fixture((0, 1, 2))
            checkpoints = manifest["use_cases"][0]["checkpoints"]
            checkpoints[-1] = ItemAccessOnly(checkpoints[-1])
            with self.subTest(missing_system=missing_system):
                if missing_system:
                    record["use_cases"][0]["checkpoints"][0]["system"] = "missing"
                    with self.assertRaises(StopIteration):
                        demo_video.cues(record, manifest, 20.0, "en")
                else:
                    self.assertEqual(caption_intervals(record, manifest), [(0, 1), (1, 2), (2, 4.5)])

    def test_nonfinite_direct_inputs_keep_the_original_comparison_semantics(self):
        for start, first_end in ((float("nan"), 2.0), (float("inf"), 2.5), (float("-inf"), 2.0)):
            with self.subTest(start=start):
                record, manifest = fixture((0, start, 2))
                self.assertEqual(caption_intervals(record, manifest), [(0, first_end), (2, 4.5)])


if __name__ == "__main__":
    unittest.main()
