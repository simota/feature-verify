"""Use-case movies preserve every checkpoint, source ownership and honest gaps."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures

import render
import scenarios
import use_case_video as movie
import vrecord

FFMPEG = shutil.which("ffmpeg")


def context():
    plan = capture_fixtures.plan()
    checkpoints = [{"id": cp["id"], "correlation_id": "order-42", "actual": cp["expected"]["after"],
                    **({"evidence": ["ART-004"]} if cp["system"] == "db" else
                       {"video": {"artifact": "ART-003", "start_s": 0, "end_s": 1}})}
                   for cp in plan["checkpoints"]]
    return {"plan": plan, "run": {"id": "RUN-001", "label": "head", "commit": "a" * 40},
            "status": "ok", "problems": [],
            "checkpoints": [{"id": cp["id"], "status": "ok", "problems": []} for cp in plan["checkpoints"]],
            "manifest": {"correlation_id": "order-42", "systems": {"shop": "v1", "db": "v1", "admin": "v1"},
                         "checkpoints": checkpoints}}


def story_text(segments):
    return "\n".join("\n".join([*s["card"]["title"], *s["card"]["lines"], s["card"]["footer"]])
                     for s in segments if s["kind"] == "card")


class Story(unittest.TestCase):
    def test_all_ordered_checkpoints_have_typed_expected_actual_and_scoped_results(self):
        ctx = context()
        ctx["plan"]["checkpoints"][1]["expected"]["after"] = {"count": 0, "active": False, "note": "", "value": None}
        ctx["manifest"]["checkpoints"][1]["actual"] = {"count": 1, "active": False, "note": "", "value": None}
        ctx["checkpoints"][1].update(status="failed", problems=["actual differs from expected"])
        ctx["status"] = "failed"
        segments = movie.story(ctx, {"status": "Failed", "problems": ["a database check failed"]}, "a" * 64, "en")
        text = story_text(segments)
        for word in ('"count": 0', '"count": 1', '"active": false', '"note": ""', '"value": null', "order-42",
                     "a database check failed", "Failed", "only the declared", "RUN-001"):
            self.assertIn(word, text)
        order = [segment["checkpoint"] for segment in segments if "checkpoint" in segment]
        self.assertEqual(list(dict.fromkeys(order)), ["CP-001", "CP-002", "CP-003"])
        self.assertEqual([segment["checkpoint"] for segment in segments if segment["kind"] == "clip"], ["CP-001", "CP-003"])

    def test_missing_checkpoints_are_shown_and_null_is_not_missing(self):
        ctx = context()
        ctx["manifest"]["checkpoints"] = [ctx["manifest"]["checkpoints"][0]]
        ctx["manifest"]["checkpoints"][0]["actual"] = None
        ctx["checkpoints"][1].update(status="missing", problems=["not reached"])
        ctx["checkpoints"][2].update(status="missing", problems=["not reached"])
        text = story_text(movie.story(ctx, {"status": "Unverified"}, "b" * 64, "en"))
        self.assertIn("Actual:\nnull", text)
        self.assertIn("Actual:\nNOT CAPTURED", text)
        self.assertIn("not reached", text)
        self.assertIn("CP-003", text)

    def test_long_values_paginate_without_dropping_end_values(self):
        ctx = context()
        ctx["manifest"]["checkpoints"][1]["actual"] = {"rows": [f"row-{i:04d}" for i in range(100)]}
        segments = movie.story(ctx, {"status": "Unverified"}, "a" * 64, "en")
        text = story_text(segments)
        self.assertIn("row-0000", text)
        self.assertIn("row-0099", text)
        self.assertGreater(sum(s.get("checkpoint") == "CP-002" for s in segments), 5)
        self.assertTrue(all(len(s["card"]["lines"]) <= movie.PAGE_LINES for s in segments if s["kind"] == "card"))

    def test_wide_text_uses_safe_monospace_columns_and_short_json_stays_together(self):
        cards = movie.pages("W" * 100, ["W" * 300], movie.TEXT["en"])
        self.assertTrue(all(len(line) <= movie.TITLE_WIDTH for card in cards for line in card["title"]))
        self.assertTrue(all(len(line) <= movie.LINE_WIDTH for card in cards for line in card["lines"]))
        value = {"same_order": True, "state": "pending"}
        self.assertNotIn("\n", movie.display_json(value))
        self.assertEqual(json.loads(movie.display_json(value)), value)

    def test_decoded_duration_includes_the_last_frame(self):
        result = SimpleNamespace(stdout="frame=60\nout_time_us=2458333\nprogress=end\n")
        with mock.patch.object(movie, "run_ffmpeg", return_value=result):
            self.assertEqual(movie.decoded_duration("ffmpeg", Path("source.webm"), 1), 2.5)

    def test_ass_markup_and_control_characters_cannot_hide_captured_text(self):
        text = r"{\an8\alpha&HFF&}hidden\Nnot-a-line"
        safe = movie.ass_text(text)
        self.assertNotIn(r"{\an8", safe)
        self.assertNotIn(r"\N", safe)
        self.assertNotIn("{", safe)
        self.assertEqual(safe, r"\u007b\u005can8\u005calpha&HFF&\u007dhidden\u005cNnot-a-line")
        self.assertEqual(movie.ass_text("value\u202eevil"), r"value\u202eevil")
        self.assertNotEqual(movie.ass_text("{"), movie.ass_text(r"\u007b"))

    def test_ffmpeg_errors_and_missing_glyphs_refuse_a_movie(self):
        for returncode, message in ((1, "encoder failed"), (0, "fontselect: failed to find any fallback with glyph 0x65E5")):
            with self.subTest(message=message), mock.patch.object(movie, "ffmpeg", return_value=SimpleNamespace(
                    returncode=returncode, stderr=message, stdout="")):
                with self.assertRaises(vrecord.RecordError) as raised:
                    movie.run_ffmpeg("ffmpeg", [], 1)
                self.assertEqual(raised.exception.code, 3)

    def test_successful_japanese_fallback_is_not_a_missing_font(self):
        message = ("Glyph 0x65E5 not found, selecting one more font for (DejaVu Sans, 400, 0)\n"
                   "fontselect: (DejaVu Sans, 400, 0) -> /fonts/NotoSansCJK.ttf, 0, NotoSansCJK")
        result = SimpleNamespace(returncode=0, stderr=message, stdout="")
        with mock.patch.object(movie, "ffmpeg", return_value=result):
            self.assertIs(movie.run_ffmpeg("ffmpeg", [], 1), result)

    def test_interval_beyond_decoded_end_is_refused_before_any_movie_is_written(self):
        with tempfile.TemporaryDirectory() as name:
            scratch = Path(name)
            source = scratch / "source.mp4"
            source.write_bytes(b"source")
            with mock.patch.object(movie, "decoded_duration", return_value=1):
                with self.assertRaisesRegex(vrecord.RecordError, "after the decoded video"):
                    movie.encode("ffmpeg", scratch, [{"kind": "clip", "artifact": "ART-001", "start_s": 0,
                                                       "end_s": 2}], {"ART-001": source}, 1)
            self.assertFalse((scratch / "review.mp4").exists())


class ReviewVideos(unittest.TestCase):
    setUp = capture_fixtures.ScenarioCapture.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    @staticmethod
    def fake_encode(binary, scratch, segments, sources, timeout):
        target = scratch / "review.mp4"
        target.write_bytes(b"\x00\x00\x00\x18ftypmp42review fixture")
        ids = list(dict.fromkeys(segment["checkpoint"] for segment in segments if "checkpoint" in segment))
        chapters = [{"checkpoint": cid, "start_s": 3 + index * 4, "end_s": 7 + index * 4}
                    for index, cid in enumerate(ids)]
        return target, chapters, 20

    def generate(self):
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=self.fake_encode):
            return fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")

    def test_registers_presentation_beside_intact_raw_video_and_all_source_bindings(self):
        self.assertEqual(self.capture()[0], 0)
        before = vrecord.load(self.out)
        raw = {a["id"]: a["sha256"] for a in before["artifacts"]}
        code, message = self.generate()
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        video = record["artifacts"][-1]
        self.assertEqual((video["kind"], video["use_case"], video["run"]), ("review_video", "UC-001", "RUN-001"))
        self.assertEqual([c["checkpoint"] for c in video["chapters"]], ["CP-001", "CP-002", "CP-003"])
        run = record["runs"][0]
        for key in ("source_artifact", "manifest_artifact"):
            self.assertIn(run["scenario"][key], video["sources"])
        self.assertEqual(raw, {a["id"]: a["sha256"] for a in record["artifacts"] if a["id"] in raw})
        self.assertEqual(vrecord.artifact_problems(self.out, record), {})
        self.assertEqual(video["input_sha256"], scenarios.use_case_input_digest(self.out, record, "UC-001", "RUN-001"))

    def test_dashboard_shows_movie_role_and_expected_actual_links_in_both_languages(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.generate()[0], 0)
        for lang, heading in (("en", "Verification by use case"), ("ja", "ユースケースごとの検証")):
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
            self.assertEqual(code, 0, message)
            page = (self.out / "dashboard.html").read_text()
            for part in (heading, 'id="use-cases"', 'id="UC-001"', 'class="uc-movie"', 'CP-002',
                         'Db', 'same_order', 'pending', 'evidence/review_video/', '#t=7', 'order-'):
                self.assertIn(part, page)
            self.assertEqual(page.count("<script"), 1)
        record = vrecord.load(self.out)
        arts, tests = render.citations(record)
        for cp in record["runs"][0]["scenario"]["manifest"]["checkpoints"]:
            for aid in [*cp.get("evidence", []), cp.get("video", {}).get("artifact")]:
                if aid:
                    self.assertIn("UC-001", arts[aid])
        self.assertIn("UC-001", tests[("RUN-001", "journey::order")])

    def test_later_attempt_makes_the_existing_movie_stale(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.generate()[0], 0)
        self.assertEqual(self.capture()[0], 0)
        record = vrecord.load(self.out)
        video = next(a for a in record["artifacts"] if a["kind"] == "review_video")
        self.assertNotEqual(video["input_sha256"], scenarios.use_case_input_digest(self.out, record, "UC-001", "RUN-001"))
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        self.assertIn("This movie no longer matches", (self.out / "dashboard.html").read_text())

    def test_new_evidence_during_encoding_registers_no_outdated_movie(self):
        self.assertEqual(self.capture()[0], 0)
        def encode(*args):
            self.assertEqual(self.capture()[0], 0)
            return self.fake_encode(*args)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 1, message)
        self.assertIn("changed while generating", message)
        self.assertFalse(any(a["kind"] == "review_video" for a in vrecord.load(self.out)["artifacts"]))

    def test_missing_checkpoint_remains_visible_in_saved_review(self):
        self.assertEqual(self.capture("missing-db")[0], 0)
        generated = []
        def encode(binary, scratch, segments, sources, timeout):
            generated.extend(segments)
            return self.fake_encode(binary, scratch, segments, sources, timeout)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 0, message)
        text = story_text(generated)
        self.assertIn("CP-002", text)
        self.assertIn("NOT CAPTURED", text)
        self.assertIn("Unverified", text)

    def test_passing_automated_use_case_without_visual_reviews_does_not_burn_verified(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.capture()[0], 0)
        base = fixtures.Pipeline.base_worktree(self)
        self.assertEqual(self.capture(label="base", cwd=base)[0], 0)
        fragment = self.tmp / "checks.json"
        fragment.write_text(json.dumps({"criteria": [{"id": "AC-001", "checks": [
            {"run": "RUN-001", "level": "e2e", "test": "journey::order", "proof": True}]}]}))
        code, message = fixtures.quiet(fixtures.record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        evaluation, broken, invalid = vrecord.evaluate_all(self.out, record, include_use_cases=False)
        self.assertEqual(evaluation["AC-001"]["effective"], "Verified")
        raw = scenarios.evaluate_use_cases(self.out, record, evaluation=evaluation, broken=broken,
                                           invalid=invalid, require_video=False)
        self.assertEqual(raw["UC-001"]["status"], "Verified")
        generated = []
        def encode(binary, scratch, segments, sources, timeout):
            generated.extend(segments)
            return self.fake_encode(binary, scratch, segments, sources, timeout)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 0, message)
        text = story_text(generated)
        self.assertIn("no reviewed after raw-video keyframe", text)
        ending = text[text.index("Verification summary"):]
        self.assertIn("separately): Partial", ending)
        self.assertNotIn("separately): Verified", ending)

    def test_changed_raw_source_and_missing_encoder_leave_no_successful_movie(self):
        self.assertEqual(self.capture()[0], 0)
        with mock.patch.object(movie.shutil, "which", return_value=None):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 3, message)
        record = vrecord.load(self.out)
        video = next(a for a in record["artifacts"] if a["kind"] == "video")
        vrecord.safe_artifact_path(self.out, video["path"]).write_bytes(b"changed")
        code, message = self.generate()
        self.assertEqual(code, 1, message)
        self.assertFalse(any(a["kind"] == "review_video" for a in vrecord.load(self.out)["artifacts"]))


@unittest.skipUnless(FFMPEG, "ffmpeg not installed")
class RealReviewVideo(unittest.TestCase):
    capture = capture_fixtures.ScenarioCapture.capture

    def setUp(self):
        real_suite = capture_fixtures.SCENARIO_SUITE.replace("import json, os, sys", "import json, os, sys, subprocess")
        old = '(result / (name + ".webm")).write_bytes(b"\\x1a\\x45\\xdf\\xa3video" + name.encode())'
        new = ('subprocess.run([' + repr(FFMPEG) + ', "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", '
               '"color=c=" + ("blue" if name == "shop" else "green") + ":s=320x180:r=24:d=2.5", '
               '"-c:v", "libvpx", "-threads", "1", str(result / (name + ".webm"))], check=True)')
        self.assertIn(old, real_suite)
        real_suite = real_suite.replace(old, new)
        with mock.patch.object(capture_fixtures, "SCENARIO_SUITE", real_suite):
            capture_fixtures.ScenarioCapture.setUp(self)

    def test_real_cli_builds_decodable_video_with_every_chapter(self):
        code, message = self.capture()
        self.assertEqual(code, 0, message)
        code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001", "--timeout", "30")
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        video = record["artifacts"][-1]
        self.assertEqual(video["kind"], "review_video")
        self.assertEqual([c["checkpoint"] for c in video["chapters"]], ["CP-001", "CP-002", "CP-003"])
        path = vrecord.safe_artifact_path(self.out, video["path"])
        self.assertGreater(path.stat().st_size, 10_000)
        duration = movie.decoded_duration(FFMPEG, path, 30)
        self.assertAlmostEqual(duration, video["video_duration_s"], delta=0.1)
        self.assertTrue(all(c["start_s"] < c["end_s"] < duration for c in video["chapters"]))
        self.assertEqual(vrecord.artifact_problems(self.out, record), {})


if __name__ == "__main__":
    unittest.main()
