"""Use-case movies preserve every checkpoint, source ownership and honest gaps."""
import copy
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import unicodedata

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures
import test_scenarios as scenario_fixtures

import render
import scenarios
import use_case_video as movie
import video_scenes
import vrecord

FFMPEG = shutil.which("ffmpeg")
SUBTITLES = bool(FFMPEG) and video_scenes.has_subtitles(FFMPEG, 30)


def context():
    plan = capture_fixtures.plan()
    checkpoints = [{"id": cp["id"], "correlation_id": "order-42", "actual": cp["expected"]["after"],
                    **({"evidence": ["ART-004"]} if cp["system"] == "db" else
                       {"video": {"artifact": "ART-003", "start_s": 0, "end_s": 1}})}
                   for cp in plan["checkpoints"]]
    return {"plan": plan, "run": {"id": "RUN-001", "label": "head", "commit": "a" * 40},
            "state": "after", "status": "ok", "problems": [],
            "checkpoints": [{"id": cp["id"], "status": "ok", "problems": []} for cp in plan["checkpoints"]],
            "manifest": {"correlation_id": "order-42", "systems": {"shop": "v1", "db": "v1", "admin": "v1"},
                         "checkpoints": checkpoints}}


def shown(scenes):
    """Every text a viewer can read in these scenes."""
    return "\n".join(item["text"] for scene in scenes for item in scene["items"] if item["draw"] == "text")


def marks(scene):
    return [item["status"] for item in scene["items"] if item["draw"] == "icon"]


def sections(scenes):
    return [(scene.get("checkpoint"), scene["section"]) for scene in scenes]


class Story(unittest.TestCase):
    def test_one_scene_per_passing_checkpoint_between_an_opening_and_a_closing(self):
        scenes = movie.story(context(), {"status": "Partial"}, "en")
        self.assertEqual(sections(scenes), [(None, "intro"), ("CP-001", "footage"), ("CP-002", "values"),
                                            ("CP-003", "footage"), (None, "summary")])
        for word in ("After", "Use-case review UC-001", "Place and inspect an order", "As expected 3 / 3",
                     "Check the same order in shop"):
            self.assertIn(word, shown(scenes[:1]))
        for word in ("As expected 3 / 3", "Partial", "RUN-001", "a" * 12, "Shop v1", "declared checkpoints only"):
            self.assertIn(word, shown(scenes[-1:]))

    def test_a_failed_checkpoint_shows_its_footage_then_the_differing_fields_first_and_why(self):
        ctx = context()
        ctx["plan"]["checkpoints"][0]["expected"]["after"] = {"a": 1, "b": "x", "count": 0, "active": False, "gone": None}
        ctx["manifest"]["checkpoints"][0]["actual"] = {"a": 1, "b": "x", "count": "0", "active": 0}
        ctx["checkpoints"][0].update(status="failed", problems=["actual does not equal the planned value"])
        ctx["status"] = "failed"
        scenes = movie.story(ctx, {"status": "Failed"}, "en")
        self.assertEqual(sections(scenes)[1:3], [("CP-001", "footage"), ("CP-001", "values")])
        rows = movie.field_rows(ctx["plan"]["checkpoints"][0]["expected"]["after"],
                                ctx["manifest"]["checkpoints"][0]["actual"], movie.TEXT["en"])
        self.assertEqual([(row["name"], row["expected"], row["actual"]) for row in rows],
                         [("active", "false", "0"), ("count", "0", '"0"'), ("gone", "null", "[(absent)]"),
                          ("a", "1", "1"), ("b", '"x"', '"x"')])
        self.assertIn("actual does not equal the planned value", shown(scenes[2:3]))
        self.assertIn("Not as expected", shown(scenes[2:3]))
        self.assertIn("Failed", shown(scenes[:1]))
        self.assertEqual(marks(scenes[-1])[2:], ["failed", "ok", "ok"])

    def test_an_uncaptured_checkpoint_says_so_and_null_is_a_captured_value(self):
        ctx = context()
        ctx["manifest"]["checkpoints"] = ctx["manifest"]["checkpoints"][:1]
        ctx["manifest"]["checkpoints"][0]["actual"] = None
        for result in ctx["checkpoints"][1:]:
            result.update(status="missing", problems=[scenarios.NOT_CAPTURED])
        ctx["status"] = "missing"
        scenes = movie.story(ctx, {"status": "Unverified"}, "en")
        self.assertIn("null", shown(scenes[1:2]))
        self.assertNotIn("NOT CAPTURED", shown(scenes[1:2]))
        for scene in scenes[2:4]:
            self.assertEqual(scene["section"], "values")
            self.assertIn("NOT CAPTURED", shown([scene]))
            self.assertNotIn("$", shown([scene]))
        self.assertIn("No recording of this screen", shown(scenes[3:4]))
        self.assertIn("NOT CAPTURED 1 / 3", shown(scenes[:1]))

    def test_the_base_movie_uses_the_before_expectations(self):
        ctx = context()
        ctx["run"]["label"], ctx["state"] = "base", "before"
        ctx["manifest"]["checkpoints"][1]["actual"] = {"state": "missing", "same_order": True}
        scenes = movie.story(ctx, {"status": "Unverified"}, "en")
        self.assertIn("Before", shown(scenes))
        self.assertNotIn("After", shown(scenes))
        self.assertIn('"missing"', shown(scenes[2:3]))
        self.assertNotIn('"pending"', shown(scenes[2:3]))

    def test_footage_says_what_to_look_at_then_what_was_seen_mismatches_first(self):
        ctx = context()
        ctx["manifest"]["checkpoints"][0]["video"].update(start_s=0.25, end_s=2.75)
        ctx["checkpoints"][0]["reviews"] = [
            {"at_s": 0.6, "status": "ok", "expected": "one order", "observed": "one order in the list"},
            {"at_s": 0.9, "status": "failed", "expected": "one order", "observed": "two orders in the total"}]
        scene = movie.story(ctx, {"status": "Failed"}, "en")[1]
        phases = [(item["span"][0], item["text"]) for item in scene["items"] if item["draw"] == "text" and item["span"]]
        self.assertEqual(phases, [("play", "Look at"), ("play", "one order"),
                                  ("result", "Not as expected"), ("result", "two orders in the total"),
                                  ("result", "As expected"), ("result", "one order in the list")])
        self.assertEqual((scene["clips"][0]["start_s"], scene["clips"][0]["end_s"]), (0.25, 2.75))
        self.assertGreaterEqual(scene["result_s"], 2 * 2)

    def test_a_long_value_shows_its_differences_and_counts_the_rest(self):
        ctx = context()
        expected = {f"field{i:03d}": i for i in range(40)}
        ctx["plan"]["checkpoints"][1]["expected"]["after"] = expected
        ctx["manifest"]["checkpoints"][1]["actual"] = {**expected, "field030": -1}
        ctx["checkpoints"][1]["status"] = "failed"
        scene = next(s for s in movie.story(ctx, {"status": "Failed"}, "en") if s.get("checkpoint") == "CP-002")
        self.assertIn("field030", shown([scene]))
        self.assertIn("35 more fields, 0 of them differing", shown([scene]))
        ctx["manifest"]["checkpoints"][1]["actual"] = {key: -1 for key in expected}
        scene = next(s for s in movie.story(ctx, {"status": "Failed"}, "en") if s.get("checkpoint") == "CP-002")
        self.assertIn("35 more fields, 35 of them differing", shown([scene]))

    def test_many_checkpoints_and_reasons_are_counted_with_failures_listed_first(self):
        ctx = context()
        ctx["plan"]["checkpoints"] = [{**ctx["plan"]["checkpoints"][1], "id": f"CP-{i:03d}", "description": f"check {i}"}
                                      for i in range(1, 13)]
        ctx["checkpoints"] = [{"id": f"CP-{i:03d}", "status": "failed" if i == 12 else "ok",
                               "problems": [f"reason {n}" for n in range(5)] if i == 12 else []} for i in range(1, 13)]
        ctx["manifest"]["checkpoints"] = []
        scenes = movie.story(ctx, {"status": "Failed"}, "en")
        self.assertIn("5 more: see the dashboard", shown(scenes[-1:]))
        self.assertIn("check 12", shown(scenes[-1:]))
        self.assertIn("3 more: see the dashboard", shown(scenes[12:13]))

    def test_pages_last_their_reading_time_and_the_repeating_ones_are_capped(self):
        scenes = movie.story(context(), {"status": "Partial"}, "en")
        values = scenes[2]
        self.assertGreaterEqual(values["duration_s"], movie.MIN_PAGE_SECONDS)
        self.assertLessEqual(scenes[0]["duration_s"], movie.OPENING_SECONDS)
        self.assertLessEqual(scenes[-1]["duration_s"], movie.CLOSING_SECONDS)
        self.assertGreater(movie.page_seconds(["日本語の文章" * 20]), movie.page_seconds(["日本語の文章" * 10]))

    def test_no_text_leaves_the_frame_or_covers_the_footage(self):
        words = ("長い説明文がとても長く続いていく、", "a long English sentence that keeps going ", "W" * 12, "{\\pos}")
        for lang in ("ja", "en"):
            for word in words:
                ctx = context()
                ctx["plan"]["title"] = word * 30
                for index, cp in enumerate(ctx["plan"]["checkpoints"]):
                    cp["description"] = word * 20
                    cp["expected"]["after"] = {word * 5: word * 30}
                    ctx["manifest"]["checkpoints"][index]["actual"] = {word * 5: word * 31}
                    ctx["checkpoints"][index].update(status="failed", problems=[word * 30] * 4)
                ctx["checkpoints"][0]["reviews"] = [{"at_s": 0, "status": "ok", "expected": word * 40, "observed": word * 40}]
                for scene in movie.story(ctx, {"status": "Failed"}, lang):
                    for item in (item for item in scene["items"] if item["draw"] == "text"):
                        width = video_scenes.text_width(item["text"]) * item["size"]
                        left = item["x"] - {4: 0, 5: width / 2, 6: width}[item["align"]]
                        half = item["size"] * 0.7
                        with self.subTest(lang=lang, section=scene["section"], text=item["text"][:20]):
                            self.assertGreaterEqual(left, 0)
                            self.assertLessEqual(left + width, movie.WIDTH)
                            self.assertGreaterEqual(item["y"] - half, 0)
                            self.assertLessEqual(item["y"] + half, movie.HEIGHT)
                            for clip in scene.get("clips", []):
                                _, top, _, height = clip["box"]
                                self.assertTrue(item["y"] + half <= top + 12 or item["y"] - half >= top + height)

    def test_japanese_and_english_labels_cover_the_same_information(self):
        self.assertEqual(set(movie.TEXT["ja"]), set(movie.TEXT["en"]))
        for lang in ("ja", "en"):
            self.assertIn(movie.TEXT[lang]["ok"], shown(movie.story(context(), {"status": "Partial"}, lang)))

    def test_field_names_read_as_paths_and_odd_keys_stay_quoted(self):
        for path, name in (('$["order"]["items"][0]["名前"]', "order.items[0].名前"), ("$", "$"), ("$[2]", "[2]"),
                           ('$["a b"]["c"]', '["a b"].c')):
            self.assertEqual(movie.field_name(path), name)

    def test_oversized_values_are_refused(self):
        ctx = context()
        ctx["manifest"]["checkpoints"][1]["actual"] = "W" * 200_001
        with self.assertRaisesRegex(vrecord.RecordError, "too large"):
            movie.story(ctx, {"status": "Partial"}, "en")


class Pacing(unittest.TestCase):
    def covered(self, pieces, start, end):
        self.assertEqual((pieces[0][0], pieces[-1][1]), (start, end))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(pieces, pieces[1:])))

    def test_ordinary_footage_keeps_its_recorded_speed(self):
        self.assertEqual(video_scenes.clip_pace(1.0, 9.0), [(1.0, 9.0, 1.0)])

    def test_short_footage_is_slowed_to_at_most_half_speed(self):
        for length, rate in ((2.4, 0.75), (1.5, 0.5), (0.4, 0.5)):
            self.assertEqual(video_scenes.clip_pace(2.0, 2.0 + length), [(2.0, 2.0 + length, rate)])

    def test_only_long_unchanged_stretches_are_shortened(self):
        pieces = video_scenes.clip_pace(1.0, 21.0, [(0.0, 2.0), (5.0, 15.0), (19.0, 30.0)])
        self.covered(pieces, 1.0, 21.0)
        fast = [piece for piece in pieces if piece[2] > 1]
        self.assertEqual([piece[:2] for piece in fast], [(5.8, 14.2)])
        self.assertAlmostEqual(video_scenes.paced_seconds(pieces), 20 - 8.4 + video_scenes.STILL_SKIP_SECONDS)
        self.assertEqual(video_scenes.speed_note(pieces, movie.TEXT["en"]), "Unchanged 8.4 s shortened")

    def test_the_first_frame_waits_for_its_caption_and_the_last_for_its_result(self):
        pieces = [video_scenes.clip_pace(0, 4)]
        self.assertEqual(video_scenes.scene_timing({"watch_s": 2, "result_s": 1}, pieces),
                         (1.2, 5.2, 5.2 + video_scenes.MIN_HOLD_SECONDS))
        self.assertEqual(video_scenes.scene_timing({"watch_s": 9, "result_s": 5}, pieces), (5.0, 9.0, 14.0))

    def test_japanese_text_gets_more_time_per_character_than_latin_text(self):
        self.assertGreater(video_scenes.reading_seconds("確" * 40), video_scenes.reading_seconds("a" * 40))


class Drawing(unittest.TestCase):
    def test_wrapping_preserves_spaces_controls_and_long_japanese_english(self):
        samples = ["日本語の長文。" * 80, "English  words " * 80 + "  ",
                   "\x00\t\r\u2028\u2029\u202e\u2060\ud800" * 20,
                   "\\N{\\pos(0,0)}" * 50,
                   "\u0301" * 50 + " xxxxx" + "{" * 60]
        for original in samples:
            with self.subTest(sample=repr(original[:30])):
                lines = video_scenes.wrapped(original, 36)
                self.assertEqual("".join(lines), original)
                self.assertTrue(all(video_scenes.display_width(line) <= 36 for line in lines), lines)
                safe = "".join(video_scenes.ass_text(line) for line in lines)
                self.assertEqual(safe, video_scenes.ass_text(original))
                self.assertFalse(any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in safe))

    def test_untrusted_text_stays_outside_every_override(self):
        original = '{\\alpha&HFF&}invisible?\\N\r\t\u2028\u202e\ud800'
        ass = video_scenes.ass_document([video_scenes.text_item(original, 10, 10, 20)], 0, 3)
        payload = re.sub(r"^\{[^}]*\}", "", next(line for line in ass.splitlines() if line.startswith("Dialogue: 2,")).split(",", 9)[9])
        self.assertEqual(payload, video_scenes.ass_text(original))
        self.assertFalse(set("{}") & set(payload))
        self.assertNotIn("\\alpha&HFF&", ass)

    def test_cut_text_ends_in_an_ellipsis_and_fits_its_box(self):
        for text in ("あ" * 200, "word " * 100):
            size, lines = video_scenes.fit(text, 500, (40, 30), 2)
            self.assertEqual((size, len(lines)), (30, 2))
            self.assertTrue(lines[-1].endswith("…"))
            self.assertTrue(all(video_scenes.text_width(line) * size <= 500 for line in lines))
        self.assertEqual(video_scenes.fit("short", 500, (40, 30)), (40, ["short"]))

    def test_decoded_duration_includes_the_last_frame(self):
        result = SimpleNamespace(stdout="frame=75\nout_time_us=2466666\nprogress=end\n", stderr="")
        with mock.patch.object(video_scenes, "run_ffmpeg", return_value=result):
            self.assertEqual(video_scenes.decoded_duration("ffmpeg", Path("source.webm"), 1), 2.5)

    def test_unchanged_stretches_are_read_from_the_decoder_and_may_reach_the_end(self):
        log = ("[freezedetect @ 0x1] [info] lavfi.freezedetect.freeze_start: 1.5\n"
               "[freezedetect @ 0x1] [info] lavfi.freezedetect.freeze_duration: 3\n"
               "[freezedetect @ 0x1] [info] lavfi.freezedetect.freeze_end: 4.5\n"
               "[freezedetect @ 0x1] [info] lavfi.freezedetect.freeze_start: 6\n")
        result = SimpleNamespace(stdout="frame=300\nprogress=end\n", stderr=log)
        with mock.patch.object(video_scenes, "run_ffmpeg", return_value=result):
            self.assertEqual(video_scenes.inspect_source("ffmpeg", Path("a.webm"), 1), (10.0, [(1.5, 4.5), (6.0, 10.0)]))

    def test_ass_markup_and_control_characters_cannot_hide_captured_text(self):
        text = r"{\an8\alpha&HFF&}hidden\Nnot-a-line"
        safe = video_scenes.ass_text(text)
        self.assertNotIn(r"{\an8", safe)
        self.assertNotIn(r"\N", safe)
        self.assertNotIn("{", safe)
        self.assertEqual(safe, r"\u007b\u005can8\u005calpha&HFF&\u007dhidden\u005cNnot-a-line")
        self.assertEqual(video_scenes.ass_text("value\u202eevil"), r"value\u202eevil")
        self.assertNotEqual(video_scenes.ass_text("{"), video_scenes.ass_text(r"\u007b"))

    def test_ffmpeg_errors_and_missing_glyphs_refuse_a_movie(self):
        for returncode, message in ((1, "encoder failed"), (0, "fontselect: failed to find any fallback with glyph 0x65E5")):
            with self.subTest(message=message), mock.patch.object(video_scenes, "ffmpeg", return_value=SimpleNamespace(
                    returncode=returncode, stderr=message, stdout="")):
                with self.assertRaises(vrecord.RecordError) as raised:
                    video_scenes.run_ffmpeg("ffmpeg", [], 1)
                self.assertEqual(raised.exception.code, 3)

    def test_successful_japanese_fallback_is_not_a_missing_font(self):
        message = ("Glyph 0x65E5 not found, selecting one more font for (DejaVu Sans, 400, 0)\n"
                   "fontselect: (DejaVu Sans, 400, 0) -> /fonts/NotoSansCJK.ttf, 0, NotoSansCJK")
        result = SimpleNamespace(returncode=0, stderr=message, stdout="")
        with mock.patch.object(video_scenes, "ffmpeg", return_value=result):
            self.assertIs(video_scenes.run_ffmpeg("ffmpeg", [], 1), result)

    def test_ffmpeg_without_libass_is_named_before_any_segment_is_encoded(self):
        filters = SimpleNamespace(stdout=" T.. drawbox           V->V       Draw a colored box on the input video.\n")
        with tempfile.TemporaryDirectory() as name, mock.patch.object(video_scenes, "ffmpeg", return_value=filters), \
                mock.patch.object(video_scenes, "run_ffmpeg") as run:
            with self.assertRaisesRegex(vrecord.RecordError, "no subtitles filter.*libass"):
                video_scenes.encode("ffmpeg", Path(name), [], {}, 1, movie.TEXT["en"])
        run.assert_not_called()

    def test_interval_beyond_decoded_end_is_refused_before_any_movie_is_written(self):
        with tempfile.TemporaryDirectory() as name:
            scratch = Path(name)
            scenes = [{"items": [], "clips": [{"artifact": "ART-001", "start_s": 0, "end_s": 2}]}]
            with mock.patch.object(video_scenes, "inspect_source", return_value=(1, [])):
                with self.assertRaisesRegex(vrecord.RecordError, "after the decoded video"):
                    video_scenes.encode("ffmpeg", scratch, scenes, {"ART-001": scratch / "source.mp4"}, 1, movie.TEXT["en"])
            self.assertFalse((scratch / "review.mp4").exists())


class ReviewVideos(unittest.TestCase):
    setUp = capture_fixtures.ScenarioCapture.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    @staticmethod
    def fake_encode(binary, scratch, segments, sources, timeout, labels):
        target = scratch / "review.mp4"
        target.write_bytes(b"\x00\x00\x00\x18ftypmp42review fixture")
        ids = list(dict.fromkeys(segment["checkpoint"] for segment in segments if "checkpoint" in segment))
        chapters = [{"checkpoint": cid, "start_s": 3 + index * 4, "end_s": 7 + index * 4}
                    for index, cid in enumerate(ids)]
        return target, chapters, 20

    def generate(self):
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=self.fake_encode):
            return fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")

    def generated_story(self, run_id="RUN-001"):
        segments = []
        def encode(binary, scratch, parts, sources, timeout, labels):
            segments.extend(parts)
            return self.fake_encode(binary, scratch, parts, sources, timeout, labels)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", run_id)
        self.assertEqual(code, 0, message)
        return segments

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
        def encode(binary, scratch, segments, sources, timeout, labels):
            generated.extend(segments)
            return self.fake_encode(binary, scratch, segments, sources, timeout, labels)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 0, message)
        self.assertIn("NOT CAPTURED", shown(s for s in generated if s.get("checkpoint") == "CP-002"))
        self.assertIn("Unverified", shown(generated))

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
        shared, _, _ = vrecord.evaluate_all(self.out, record)
        shared_status = shared["AC-001"]["use_cases"]["UC-001"]["status"]
        self.assertEqual(shared_status, "Partial")
        self.assertEqual(shared["AC-001"]["effective"], "Partial")
        generated = []
        def encode(binary, scratch, segments, sources, timeout, labels):
            generated.extend(segments)
            return self.fake_encode(binary, scratch, segments, sources, timeout, labels)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 0, message)
        self.assertIn("No reviewed frame of this screen", shown(s for s in generated if s.get("checkpoint") == "CP-001"))
        self.assertIn(shared_status, shown(generated[-1:]))
        self.assertNotIn("Verified", shown(generated))

    def test_closing_page_uses_the_shared_evaluation_and_identifies_the_attempt(self):
        self.assertEqual(self.capture("missing-db")[0], 0)
        record = vrecord.load(self.out)
        evaluated, _, _ = vrecord.evaluate_all(self.out, record)
        segments = self.generated_story()
        ending = shown(segments[-1:])
        for value in (evaluated["AC-001"]["use_cases"]["UC-001"]["status"], record["runs"][0]["commit"][:12], "RUN-001", "2 / 3"):
            self.assertIn(value, ending)
        self.assertEqual(sorted(marks(segments[-1])[2:]), ["missing", "ok", "ok"])

    def test_failed_head_stays_failed_even_when_the_runner_exited_successfully(self):
        # A real recorded mismatch with intact evidence; no hand-written verdict.
        suite = capture_fixtures.SCENARIO_SUITE.replace('"missing" if before else "pending"',
                                                       '"missing" if before else "unexpected"')
        with mock.patch.object(capture_fixtures, "SCENARIO_SUITE", suite):
            capture_fixtures.ScenarioCapture.setUp(self)
        self.assertEqual(self.capture()[0], 0)
        record = vrecord.load(self.out)
        self.assertEqual(record["runs"][0]["exit_code"], 0)
        evaluated, _, _ = vrecord.evaluate_all(self.out, record)
        self.assertEqual(evaluated["AC-001"]["effective"], "Failed")
        segments = self.generated_story()
        self.assertIn("Not as expected 0 / 3", shown(segments[:1]))
        self.assertIn("Failed", shown(segments[:1]))
        self.assertEqual([s["section"] for s in segments if s.get("checkpoint") == "CP-001"], ["footage", "values"])
        self.assertIn("actual does not equal the planned expected JSON value", shown(segments))
        self.assertNotIn("Verified", shown(segments))

    def test_partial_base_review_contains_every_checkpoint_without_inventing_actual(self):
        base = fixtures.Pipeline.base_worktree(self)
        self.assertEqual(self.capture("missing-db", label="base", cwd=base)[0], 0)
        segments = self.generated_story()
        self.assertIn("Before", shown(segments))
        self.assertNotIn("After", shown(segments))
        self.assertIn("2 / 3", shown(segments[:1]))
        record = vrecord.load(self.out)
        self.assertEqual([c["checkpoint"] for c in record["artifacts"][-1]["chapters"]],
                         ["CP-001", "CP-002", "CP-003"])
        missing = [s for s in segments if s.get("checkpoint") == "CP-002"]
        self.assertIn('"missing"', shown(missing))
        self.assertIn("NOT CAPTURED", shown(missing))

    def test_changed_source_bytes_during_encoding_register_no_movie(self):
        self.assertEqual(self.capture()[0], 0)
        before = (self.out / "verification.json").read_bytes()
        record = vrecord.load(self.out)
        source = next(a for a in record["artifacts"] if a["kind"] == "video")
        def encode(*args):
            vrecord.safe_artifact_path(self.out, source["path"]).write_bytes(b"changed while encoding")
            return self.fake_encode(*args)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 1, message)
        self.assertIn("changed while generating", message)
        self.assertEqual((self.out / "verification.json").read_bytes(), before)
        self.assertFalse(list((self.out / "evidence" / "review_video").glob("*")))

    def test_encoder_failure_never_registers_an_incomplete_movie(self):
        self.assertEqual(self.capture()[0], 0)
        before = (self.out / "verification.json").read_bytes()
        def fail(binary, scratch, segments, sources, timeout, labels):
            (scratch / "review.mp4").write_bytes(b"incomplete encoder output")
            raise vrecord.RecordError("encoder failed", code=3)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=fail):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 3, message)
        self.assertIn("encoder failed", message)
        self.assertEqual((self.out / "verification.json").read_bytes(), before)
        self.assertFalse(list((self.out / "evidence" / "review_video").glob("*")))

    def test_failed_record_save_removes_the_unregistered_movie_copy(self):
        self.assertEqual(self.capture()[0], 0)
        before = (self.out / "verification.json").read_bytes()
        with mock.patch.object(movie, "save", side_effect=OSError("simulated save failure")):
            code, message = self.generate()
        self.assertEqual(code, 2, message)
        self.assertIn("simulated save failure", message)
        self.assertEqual((self.out / "verification.json").read_bytes(), before)
        self.assertFalse(list((self.out / "evidence" / "review_video").glob("*")))

    def test_foreign_run_evidence_is_refused_before_encoding(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.capture()[0], 0)
        record = vrecord.load(self.out)
        foreign = next(a for a in record["artifacts"] if a["kind"] == "video" and a["run"] == "RUN-002")
        record["runs"][0]["artifacts"].append(foreign["id"])
        vrecord.save(self.out, record)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode") as encode:
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 1, message)
        self.assertIn("does not belong to this recorded attempt", message)
        encode.assert_not_called()
        self.assertFalse(any(a["kind"] == "review_video" for a in vrecord.load(self.out)["artifacts"]))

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


class ReviewVideoSources(unittest.TestCase):
    def setUp(self):
        self.fixture = scenario_fixtures.Scenarios()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.attempts()
        self.fixture.review()
        self.out = self.fixture.out

    def movies(self):
        for run_id in ("RUN-002", "RUN-003"):
            with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), \
                    mock.patch.object(movie, "encode", side_effect=ReviewVideos.fake_encode):
                code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", run_id)
            self.assertEqual(code, 0, message)
        return vrecord.load(self.out)

    def test_silent_captures_generate_fresh_before_and_after_review_movies(self):
        record = self.movies()
        videos = [a for a in record["artifacts"] if a["kind"] == "review_video"]
        for video in videos:
            run = next(r for r in record["runs"] if r["id"] == video["run"])
            log = next(a for a in record["artifacts"] if a["id"] == run["log"])
            self.assertEqual((log["kind"], log["bytes"]), ("log", 0))
            self.assertIn(log["id"], video["sources"])
        result = scenarios.evaluate_use_cases(self.out, record)["UC-001"]
        self.assertEqual(result["status"], "Verified", result["problems"])
        self.assertEqual(result["videos_by_state"], {"after": [videos[0]["id"]], "before": [videos[1]["id"]]})

    def test_empty_logs_from_another_run_or_commit_cannot_be_movie_sources(self):
        record = vrecord.load(self.out)
        empty = self.fixture.tmp / "empty.log"
        empty.write_bytes(b"")
        wrong_commit = vrecord.register_artifact(self.out, record, empty, "log", run="RUN-002",
                                                 commit=record["meta"]["base"])
        vrecord.save(self.out, record)
        original = self.movies()
        video_id = next(a["id"] for a in original["artifacts"] if a["kind"] == "review_video" and a["run"] == "RUN-002")
        for aid in (original["runs"][0]["log"], wrong_commit["id"]):
            with self.subTest(source=aid):
                record = copy.deepcopy(original)
                video = next(a for a in record["artifacts"] if a["id"] == video_id)
                video["sources"].insert(0, aid)
                vrecord.save(self.out, record)
                result = scenarios.evaluate_use_cases(self.out, record)["UC-001"]
                self.assertEqual(result["videos_by_state"]["after"], [])
                self.assertTrue(any(aid + " belongs to another run or commit" in p for p in result["problems"]),
                                result["problems"])

    def test_empty_checkpoint_evidence_and_media_are_still_rejected(self):
        record = vrecord.load(self.out)
        run = record["runs"][1]
        for checkpoint in run["scenario"]["manifest"]["checkpoints"]:
            aid = checkpoint["video"]["artifact"] if checkpoint.get("video") else checkpoint["evidence"][0]
            artifact = next(a for a in record["artifacts"] if a["id"] == aid)
            path = vrecord.safe_artifact_path(self.out, artifact["path"])
            original = path.read_bytes()
            with self.subTest(kind=artifact["kind"]):
                try:
                    path.write_bytes(b"")
                    changed = copy.deepcopy(record)
                    empty = next(a for a in changed["artifacts"] if a["id"] == aid)
                    empty.update(bytes=0, sha256=vrecord.sha256_file(path))
                    attempt = scenarios.review_context(self.out, changed, "UC-001", run["id"])
                    self.assertNotEqual(attempt["status"], "ok")
                    self.assertTrue(any(aid + " is empty" in p for p in attempt["problems"]), attempt["problems"])
                finally:
                    path.write_bytes(original)
        # The same default protects screenshot/derived media callers of _owned.
        for kind in ("screenshot", "keyframe", "review_video"):
            empty = {"id": "ART-999", "kind": kind, "run": run["id"], "commit": run["commit"], "bytes": 0}
            self.assertEqual(scenarios._owned(empty, run, {}), "ART-999 is empty")


@unittest.skipUnless(SUBTITLES, "ffmpeg with a subtitles filter (libass) not installed")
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
        # Every frame is really drawn, encoded and decoded, but a movie as long as a viewer needs to read
        # it adds only more still frames. The pacing itself is Pacing's and ReviewEncoding's subject.
        for module, name, value in ((video_scenes, "WIDE_CHARS_PER_SECOND", 140), (video_scenes, "NARROW_CHARS_PER_SECOND", 340),
                                    (video_scenes, "MIN_HOLD_SECONDS", 0.5), (movie, "MIN_PAGE_SECONDS", 1.0)):
            patcher = mock.patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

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
        duration = video_scenes.decoded_duration(FFMPEG, path, 30)
        self.assertAlmostEqual(duration, video["video_duration_s"], delta=0.1)
        self.assertTrue(all(c["start_s"] < c["end_s"] < duration for c in video["chapters"]))
        self.assertEqual(vrecord.artifact_problems(self.out, record), {})


if __name__ == "__main__":
    unittest.main()
