"""One movie shows a use case before and after the change, from two intact comparable attempts."""
import copy
from unittest import mock
import unittest

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures
import test_scenarios as scenario_fixtures
import test_use_case_video as movie_tests

import before_after_video as compare
import render
import scenarios
import validation
import video_scenes
import vrecord

shown = movie_tests.shown


def pair():
    after = movie_tests.context()
    before = copy.deepcopy(after)
    before["run"].update(id="RUN-003", label="base", commit="b" * 40)
    before["state"] = "before"
    for checkpoint in before["manifest"]["checkpoints"]:
        checkpoint["actual"] = {"state": "missing", "same_order": True}
    return before, after


class Story(unittest.TestCase):
    def test_every_checkpoint_shows_both_states_in_one_scene(self):
        before, after = pair()
        before["checkpoints"][0]["reviews"] = [{"at_s": 1, "status": "ok", "expected": "x", "observed": "no status label"}]
        after["checkpoints"][0]["reviews"] = [{"at_s": 1, "status": "ok", "expected": "a status label", "observed": "Pending shown"}]
        scenes = compare.story(before, after, "en")
        self.assertEqual(movie_tests.sections(scenes), [(None, "intro"), ("CP-001", "footage"), ("CP-002", "values"),
                                                        ("CP-003", "footage"), (None, "summary")])
        clips = scenes[1]["clips"]
        self.assertEqual([clip["box"] for clip in clips], [compare.PANELS["before"], compare.PANELS["after"]])
        for text in ("Before", "After", "a status label", "no status label", "Pending shown"):
            self.assertIn(text, shown(scenes[1:2]))
        for text in ('"missing"', '"pending"', "Changed"):
            self.assertIn(text, shown(scenes[2:3]))
        for text in ("no status label", "Pending shown", "RUN-003", "RUN-001"):
            self.assertIn(text, shown(scenes[-1:]))

    def test_a_checkpoint_the_base_never_reached_is_named_and_not_called_a_change(self):
        before, after = pair()
        before["manifest"]["checkpoints"] = before["manifest"]["checkpoints"][:1]
        scenes = compare.story(before, after, "en")
        self.assertIn("Not captured on both sides", shown(scenes[2:3]))
        self.assertNotIn("Changed", shown(scenes[2:3]))
        self.assertEqual([clip["box"] for clip in scenes[3]["clips"]], [compare.PANELS["after"]])
        self.assertIn("Not reached before the change", shown(scenes[3:4]))

    def test_unchanged_values_say_so_and_a_failed_head_checkpoint_stays_failed(self):
        before, after = pair()
        before["manifest"]["checkpoints"][1]["actual"] = after["manifest"]["checkpoints"][1]["actual"]
        after["checkpoints"][1]["status"] = after["status"] = "failed"
        scenes = compare.story(before, after, "en")
        self.assertIn("No change", shown(scenes[2:3]))
        self.assertIn("Not as expected", shown(scenes[2:3]))
        self.assertIn("Not as expected 2 / 3", shown(scenes[:1]))
        self.assertEqual(movie_tests.marks(scenes[-1]), ["failed", "ok", "ok"])

    def test_labels_cover_both_languages_and_text_stays_inside_the_frame(self):
        self.assertEqual(set(compare.TEXT["ja"]), set(compare.TEXT["en"]))
        for lang in ("ja", "en"):
            before, after = pair()
            for context in (before, after):
                for index, checkpoint in enumerate(context["plan"]["checkpoints"]):
                    checkpoint["description"] = "とても長い確認項目の説明 with English words " * 10
                    context["checkpoints"][index]["reviews"] = [{"at_s": 1, "status": "ok", "expected": "長い期待 " * 60,
                                                                 "observed": "長い観察 " * 60}]
            for scene in compare.story(before, after, lang):
                for item in (item for item in scene["items"] if item["draw"] == "text"):
                    width = video_scenes.text_width(item["text"]) * item["size"]
                    left = item["x"] - {4: 0, 5: width / 2, 6: width}[item["align"]]
                    self.assertGreaterEqual(left, 0)
                    self.assertLessEqual(left + width, video_scenes.WIDTH)
                    self.assertLessEqual(item["y"] + item["size"] * 0.7, video_scenes.HEIGHT)
                    for clip in scene.get("clips", []):
                        _, top, _, height = clip["box"]
                        self.assertTrue(item["y"] + item["size"] * 0.7 <= top or item["y"] - item["size"] * 0.7 >= top + height)


class Selection(unittest.TestCase):
    @staticmethod
    def attempt(run_id, label, status="ok", device=None, usable=True):
        return {"run_id": run_id, "run": {"id": run_id, "label": label}, "status": status, "integrity_ok": usable,
                "manifest": {"device": device} if device else {}, "checkpoints": [{"evidence_ok": usable}]}

    def chosen(self, *attempts):
        found = scenarios.comparison_attempts(list(attempts))
        return found and tuple(attempt["run_id"] for attempt in found)

    def test_the_latest_passing_head_is_paired_with_the_latest_usable_base(self):
        a = self.attempt
        self.assertEqual(self.chosen(a("H1", "head"), a("H2", "head"), a("H3", "head", "failed"), a("B1", "base"),
                                     a("B2", "base"), a("B3", "base", usable=False)), ("B2", "H2"))
        self.assertEqual(self.chosen(a("H1", "head", "failed"), a("B1", "base")), ("B1", "H1"))
        self.assertIsNone(self.chosen(a("H1", "head"), a("M1", "mutant")))

    def test_only_attempts_on_the_same_device_are_compared(self):
        a = self.attempt
        self.assertEqual(self.chosen(a("H1", "head", device="desktop"), a("H2", "head", device="mobile"),
                                     a("B1", "base", device="desktop")), ("B1", "H1"))
        self.assertIsNone(self.chosen(a("H1", "head", device="mobile"), a("B1", "base")))


class Movie(unittest.TestCase):
    def setUp(self):
        self.fixture = scenario_fixtures.Scenarios()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.attempts()
        self.fixture.review()
        self.out = self.fixture.out

    def generate(self, *options):
        with mock.patch.object(compare.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(compare, "encode", side_effect=movie_tests.ReviewVideos.fake_encode):
            return fixtures.quiet(compare.main, str(self.out), "UC-001", *options)

    def gate(self):
        record = vrecord.load(self.out)
        evaluation, broken, _ = vrecord.evaluate_all(self.out, record)
        return [v for v in fixtures.contract_check.record_violations(record, evaluation, broken) if "before/after" in v]

    def test_the_gate_and_the_dashboard_follow_the_movie_from_missing_to_fresh_to_stale(self):
        self.assertIn("no before/after video", self.gate()[0])
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 0)
        self.assertIn(render.TEXT["en"]["uc_compare_none"], (self.out / "dashboard.html").read_text())
        code, message = self.generate()
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        movie = record["artifacts"][-1]
        self.assertEqual((movie["kind"], movie["use_case"], movie["runs"]), ("before_after_video", "UC-001", ["RUN-003", "RUN-002"]))
        for run_id in movie["runs"]:
            run = next(run for run in record["runs"] if run["id"] == run_id)
            self.assertIn(run["scenario"]["manifest_artifact"], movie["sources"])
        self.assertEqual(self.gate(), [])
        for lang in ("en", "ja"):
            self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", lang)[0], 0)
            page = (self.out / "dashboard.html").read_text()
            for part in (render.TEXT[lang]["uc_compare_scope"], movie["path"] + "#t=7", 'class="uc-compare"'):
                self.assertIn(part, page)
            self.assertEqual(page.count("<script"), 1)
        self.assertEqual(self.fixture.capture()[0], 0)
        self.assertIn("before/after video is stale", self.gate()[0])
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 0)
        self.assertNotIn(movie["path"] + "#t=7", (self.out / "dashboard.html").read_text())

    def test_saving_other_presentations_does_not_make_it_stale(self):
        self.assertEqual(self.generate()[0], 0)
        self.fixture.movies()
        self.assertEqual(self.gate(), [])

    def test_named_runs_are_shown_and_a_run_of_the_wrong_side_is_refused(self):
        self.assertEqual(self.generate("--after", "RUN-001", "--before", "RUN-003")[0], 0)
        self.assertEqual(vrecord.load(self.out)["artifacts"][-1]["runs"], ["RUN-003", "RUN-001"])
        for options in (("--after", "RUN-003"), ("--before", "RUN-001"), ("--after", "RUN-099")):
            code, message = self.generate(*options)
            self.assertEqual(code, 1, message)
            self.assertIn("attempt of UC-001", message)

    def test_evidence_changed_while_encoding_registers_nothing(self):
        before = (self.out / "verification.json").read_bytes()
        source = next(a for a in vrecord.load(self.out)["artifacts"] if a["kind"] == "video" and a["run"] == "RUN-003")

        def encode(*args):
            vrecord.safe_artifact_path(self.out, source["path"]).write_bytes(b"changed while encoding")
            return movie_tests.ReviewVideos.fake_encode(*args)
        with mock.patch.object(compare.shutil, "which", return_value="ffmpeg"), mock.patch.object(compare, "encode", side_effect=encode):
            code, message = fixtures.quiet(compare.main, str(self.out), "UC-001")
        self.assertEqual(code, 1, message)
        self.assertEqual((self.out / "verification.json").read_bytes(), before)
        self.assertFalse(list((self.out / "evidence" / "before_after_video").glob("*")))

    def test_a_record_with_a_malformed_movie_is_invalid(self):
        self.assertEqual(self.generate()[0], 0)
        record = vrecord.load(self.out)
        for change in ({"runs": ["RUN-003"]}, {"runs": None}, {"use_case": "x"}, {"chapters": None}, {"input_sha256": "0"}):
            changed = copy.deepcopy(record)
            changed["artifacts"][-1].update(change)
            with self.subTest(change=change), self.assertRaises(vrecord.RecordError):
                validation.validate_record(changed)


class WithoutBase(unittest.TestCase):
    setUp = capture_fixtures.ScenarioCapture.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    def test_a_use_case_without_a_base_attempt_is_refused_with_the_next_step(self):
        self.assertEqual(self.capture()[0], 0)
        with mock.patch.object(compare.shutil, "which", return_value="ffmpeg"):
            code, message = fixtures.quiet(compare.main, str(self.out), "UC-001")
            self.assertEqual(code, 1, message)
            self.assertIn("run_capture.py --use-case", message)
            code, message = fixtures.quiet(compare.main, str(self.out), "UC-009")
            self.assertEqual(code, 1, message)
            self.assertIn("not a planned use case", message)


@unittest.skipUnless(movie_tests.SUBTITLES, "ffmpeg with a subtitles filter (libass) not installed")
class RealMovie(unittest.TestCase):
    setUp = movie_tests.RealReviewVideo.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    def test_real_cli_builds_one_decodable_movie_from_both_attempts(self):
        self.assertEqual(self.capture()[0], 0)
        base = fixtures.Pipeline.base_worktree(self)
        self.assertEqual(self.capture("missing-db", label="base", cwd=base)[0], 0)
        code, message = fixtures.quiet(compare.main, str(self.out), "UC-001", "--timeout", "60")
        self.assertEqual(code, 0, message)
        video = vrecord.load(self.out)["artifacts"][-1]
        self.assertEqual([c["checkpoint"] for c in video["chapters"]], ["CP-001", "CP-002", "CP-003"])
        path = vrecord.safe_artifact_path(self.out, video["path"])
        self.assertAlmostEqual(video_scenes.decoded_duration(movie_tests.FFMPEG, path, 30), video["video_duration_s"], delta=0.1)


if __name__ == "__main__":
    unittest.main()
