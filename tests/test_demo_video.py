"""The happy-path demo plays every use case's passing head attempt, and the gate keeps it fresh."""
import copy
import json
from unittest import mock
import unittest

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures
import test_use_case_video as movie_tests

import contract_check
import demo_video
import render
import use_case_video
import vrecord


def gate(out):
    record = vrecord.load(out)
    evaluation, broken, _ = vrecord.evaluate_all(out, record)
    return list(contract_check.record_violations(record, evaluation, broken))


class DemoVideo(unittest.TestCase):
    setUp = capture_fixtures.ScenarioCapture.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    def generate(self):
        segments = []

        def encode(binary, scratch, parts, sources, timeout):
            segments.extend(parts)
            self.sources = sources
            return movie_tests.ReviewVideos.fake_encode(binary, scratch, parts, sources, timeout)
        with mock.patch.object(demo_video.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(demo_video, "encode", side_effect=encode):
            code, message = fixtures.quiet(demo_video.main, str(self.out))
        return code, message, segments

    def test_plays_each_checkpoint_of_the_latest_passing_head_attempt_in_order(self):
        self.assertEqual(self.capture("missing-db")[0], 0)
        self.assertEqual(self.capture()[0], 0)
        code, message, segments = self.generate()
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        demo = record["artifacts"][-1]
        self.assertEqual((demo["kind"], demo["runs"], demo["commit"]), ("demo_video", ["RUN-002"], record["meta"]["head"]))
        self.assertEqual([c["use_case"] for c in demo["chapters"]], ["UC-001"])
        run = record["runs"][-1]
        videos = [cp["video"]["artifact"] for cp in run["scenario"]["manifest"]["checkpoints"] if cp.get("video")]
        self.assertEqual([s["artifact"] for s in segments if s["kind"] == "clip"], videos)
        self.assertEqual(set(self.sources), set(videos))
        self.assertLessEqual({run["scenario"]["source_artifact"], *videos}, set(demo["sources"]))
        arts = {a["id"]: a for a in record["artifacts"]}
        self.assertTrue(all(arts[aid]["run"] == "RUN-002" for aid in demo["sources"]))
        cards = "\n".join(line for s in segments if s["kind"] == "card"
                          for line in [*s["card"]["title"], *s["card"]["lines"]])
        for text in ("Happy-path demo", "UC-001 > CP-002 (2/3)", '"state": "pending"', demo["input_sha256"]):
            self.assertIn(text, cards)
        self.assertEqual(vrecord.artifact_problems(self.out, record), {})

    def test_refuses_without_a_complete_passing_head_attempt(self):
        self.assertEqual(self.capture("missing-db")[0], 0)
        code, message, _ = self.generate()
        self.assertEqual(code, 1, message)
        self.assertIn("UC-001", message)
        self.assertFalse(any(a["kind"] == "demo_video" for a in vrecord.load(self.out)["artifacts"]))
        self.assertIn("no full happy-path demo video; UC-001 has no complete passing head attempt to play, "
                      "and demo_video.py needs one for every use case", gate(self.out))

    def test_gate_requires_a_fresh_demo_once_every_use_case_passes(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertTrue(any("no full happy-path demo video" in v for v in gate(self.out)))
        self.assertEqual(self.generate()[0], 0)
        self.assertFalse(any("demo video" in v for v in gate(self.out)))
        self.assertEqual(self.capture()[0], 0)
        self.assertTrue(any("demo video is stale" in v for v in gate(self.out)))

    def test_gate_rejects_a_demo_with_a_missing_or_wrong_commit(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.generate()[0], 0)
        original = vrecord.load(self.out)
        for commit in (None, original["meta"]["base"]):
            with self.subTest(commit=commit):
                record = copy.deepcopy(original)
                demo = record["artifacts"][-1]
                if commit is None:
                    del demo["commit"]
                else:
                    demo["commit"] = commit
                vrecord.save(self.out, record)
                self.assertTrue(any("demo video is stale" in v for v in gate(self.out)))

    def test_gate_requires_the_demo_to_keep_all_selected_run_sources(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.generate()[0], 0)
        original = vrecord.load(self.out)
        sources = original["artifacts"][-1]["sources"]
        # Empty logs are valid original evidence of a command with no console output.
        self.assertTrue(any(a["id"] in sources and a["kind"] == "log" and a["bytes"] == 0
                            for a in original["artifacts"]))
        self.assertFalse(any("demo video" in v for v in gate(self.out)))
        for missing in (None, *sources):
            with self.subTest(missing=missing):
                record = copy.deepcopy(original)
                record["artifacts"][-1]["sources"] = ([aid for aid in sources if aid != missing]
                                                        if missing else [])
                vrecord.save(self.out, record)
                self.assertTrue(any("demo video is stale" in v for v in gate(self.out)))

    def test_gate_rejects_extra_sources_from_another_attempt_or_a_presentation(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.capture()[0], 0)
        record = vrecord.load(self.out)
        run = record["runs"][-1]
        raw = next(a for a in record["artifacts"] if a["kind"] == "video" and a["run"] == run["id"])
        narration = vrecord.register_artifact(self.out, record, vrecord.safe_artifact_path(self.out, raw["path"]),
                                              "narration", run=run["id"], commit=run["commit"])
        vrecord.save(self.out, record)
        self.assertEqual(self.generate()[0], 0)
        original = vrecord.load(self.out)
        self.assertFalse(any("demo video" in v for v in gate(self.out)))
        for extra in (original["runs"][0]["log"], narration["id"], original["artifacts"][-1]["id"]):
            with self.subTest(extra=extra):
                record = copy.deepcopy(original)
                record["artifacts"][-1]["sources"].append(extra)
                vrecord.save(self.out, record)
                self.assertTrue(any("demo video is stale" in v for v in gate(self.out)))

    def test_gate_requires_a_chapter_for_every_use_case_in_plan_order(self):
        second = capture_fixtures.plan()
        second["id"], second["title"] = "UC-002", "Inspect another order"
        fragment = self.tmp / "second-plan.json"
        fragment.write_text(json.dumps({"use_cases": [second]}))
        code, message = fixtures.quiet(fixtures.record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 0, message)
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.capture(options=("--use-case", "UC-002"))[0], 0)
        code, message, segments = self.generate()
        self.assertEqual(code, 0, message)
        original = vrecord.load(self.out)
        demo = original["artifacts"][-1]
        self.assertEqual(demo["runs"], ["RUN-001", "RUN-002"])
        self.assertEqual([c["use_case"] for c in demo["chapters"]], ["UC-001", "UC-002"])
        self.assertEqual(list(dict.fromkeys(s["checkpoint"] for s in segments if "checkpoint" in s)),
                         ["UC-001", "UC-002"])
        self.assertFalse(any("demo video" in v for v in gate(self.out)))
        for ids in ([], ["UC-001"], ["UC-001", "UC-999"], ["UC-002", "UC-001"]):
            with self.subTest(chapters=ids):
                record = copy.deepcopy(original)
                record["artifacts"][-1]["chapters"] = [
                    {**chapter, "use_case": uid} for chapter, uid in zip(demo["chapters"], ids)]
                vrecord.save(self.out, record)
                self.assertTrue(any("demo video is stale" in v for v in gate(self.out)))

    def test_new_evidence_during_encoding_registers_no_outdated_demo(self):
        self.assertEqual(self.capture()[0], 0)

        def encode(*args):
            self.assertEqual(self.capture()[0], 0)
            return movie_tests.ReviewVideos.fake_encode(*args)
        with mock.patch.object(demo_video.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(demo_video, "encode", side_effect=encode):
            code, message = fixtures.quiet(demo_video.main, str(self.out))
        self.assertEqual(code, 1, message)
        self.assertIn("changed while generating", message)
        self.assertFalse(any(a["kind"] == "demo_video" for a in vrecord.load(self.out)["artifacts"]))

    def test_dashboard_shows_the_demo_with_a_jump_per_use_case_in_both_languages(self):
        self.assertEqual(self.capture()[0], 0)
        for lang, missing in (("en", "has not been generated"), ("ja", "未生成")):
            self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", lang)[0], 0)
            self.assertIn(missing, (self.out / "dashboard.html").read_text())
        self.assertEqual(self.generate()[0], 0)
        for lang, heading in (("en", "Happy-path demo"), ("ja", "正常系デモ")):
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
            self.assertEqual(code, 0, message)
            page = (self.out / "dashboard.html").read_text()
            for part in (heading, 'id="demo"', 'evidence/demo_video/', '#t=3">UC-001</a>'):
                self.assertIn(part, page)
            self.assertEqual(page.count("<script"), 1)
        record = vrecord.load(self.out)
        self.assertIn("UC-001", render.citations(record)[0][record["artifacts"][-1]["id"]])


@unittest.skipUnless(movie_tests.SUBTITLES, "ffmpeg with a subtitles filter (libass) not installed")
class RealDemoVideo(unittest.TestCase):
    setUp = movie_tests.RealReviewVideo.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    def test_real_cli_builds_a_decodable_demo_with_a_chapter_per_use_case(self):
        code, message = self.capture()
        self.assertEqual(code, 0, message)
        code, message = fixtures.quiet(demo_video.main, str(self.out), "--timeout", "30")
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        demo = record["artifacts"][-1]
        self.assertEqual(demo["kind"], "demo_video")
        path = vrecord.safe_artifact_path(self.out, demo["path"])
        duration = use_case_video.decoded_duration(movie_tests.FFMPEG, path, 30)
        self.assertAlmostEqual(duration, demo["video_duration_s"], delta=0.1)
        self.assertEqual([c["use_case"] for c in demo["chapters"]], ["UC-001"])
        self.assertTrue(0 < demo["chapters"][0]["start_s"] < demo["chapters"][0]["end_s"] < duration)
        self.assertEqual(vrecord.artifact_problems(self.out, record), {})


if __name__ == "__main__":
    unittest.main()
