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
import vrecord

FFMPEG = shutil.which("ffmpeg")
SUBTITLES = bool(FFMPEG) and movie.has_subtitles(FFMPEG, 30)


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


def comparison_cells(segments, checkpoint):
    """All laid-out comparison rows, including continuations on later cards."""
    return [row for segment in segments if segment.get("section") == "comparison"
            and segment.get("checkpoint") == checkpoint for row in segment["card"]["rows"]]


def field_pair(rows, field):
    """Read a short named field's paired cells, not independent text matches."""
    index = next(i for i, row in enumerate(rows) if row.get("path", "").endswith(" | " + field))
    return rows[index + 1]


class Story(unittest.TestCase):
    def test_all_ordered_checkpoints_have_typed_expected_actual_and_scoped_results(self):
        ctx = context()
        ctx["plan"]["checkpoints"][1]["expected"]["after"] = {"count": 0, "active": False, "note": "", "value": None}
        ctx["manifest"]["checkpoints"][1]["actual"] = {"count": 1, "active": False, "note": "", "value": None}
        ctx["checkpoints"][1].update(status="failed", problems=["actual differs from expected"])
        ctx["status"] = "failed"
        segments = movie.story(ctx, {"status": "Failed", "problems": ["a database check failed"]}, "a" * 64, "en")
        text = story_text(segments)
        for word in ("order-42",
                     "a database check failed", "Failed", "only the declared", "RUN-001"):
            self.assertIn(word, text)
        rows = comparison_cells(segments, "CP-002")
        for key, expected, actual, status in (("count", "0", "1", "different"),
                                              ("active", "false", "false", "equal"),
                                              ("note", '""', '""', "equal"),
                                              ("value", "null", "null", "equal")):
            pair = field_pair(rows, '$["' + key + '"]')
            self.assertEqual((pair["expected"], pair["actual"], pair["status"]), (expected, actual, status))
        self.assertTrue(all(s["card"]["columns"] == ["Expected", "Actual"]
                            for s in segments if s.get("section") == "comparison"))
        order = [segment["checkpoint"] for segment in segments if "checkpoint" in segment]
        self.assertEqual(list(dict.fromkeys(order)), ["CP-001", "CP-002", "CP-003"])
        self.assertEqual([segment["checkpoint"] for segment in segments if segment["kind"] == "clip"], ["CP-001", "CP-003"])

    def test_missing_checkpoints_are_shown_and_null_is_not_missing(self):
        ctx = context()
        ctx["manifest"]["checkpoints"] = [ctx["manifest"]["checkpoints"][0]]
        ctx["manifest"]["checkpoints"][0]["actual"] = None
        ctx["checkpoints"][1].update(status="missing", problems=["not reached"])
        ctx["checkpoints"][2].update(status="missing", problems=["not reached"])
        segments = movie.story(ctx, {"status": "Unverified"}, "b" * 64, "en")
        text = story_text(segments)
        pair = field_pair(comparison_cells(segments, "CP-001"), "$")
        self.assertEqual(pair["actual"], "null")
        for checkpoint in ("CP-002", "CP-003"):
            cells = [row for row in comparison_cells(segments, checkpoint) if "actual" in row]
            self.assertTrue(cells)
            self.assertTrue(all(row["actual"] == "NOT CAPTURED" and row["status"] == "missing" for row in cells))
        self.assertIn("Actual: NOT CAPTURED", text)
        self.assertIn("not reached", text)
        self.assertIn("CP-003", text)

    def test_intro_repeats_recorded_result_counts_and_run_without_hiding_gaps(self):
        ctx = context()
        extra = copy.deepcopy(ctx["plan"]["checkpoints"][-1])
        extra["id"] = "CP-004"
        ctx["plan"]["checkpoints"].append(extra)
        ctx["checkpoints"][1]["status"] = "failed"
        ctx["checkpoints"][2]["status"] = "weak"
        ctx["status"] = "failed"
        ctx["review_problems"] = ["CP-003: no reviewed after raw-video keyframe within its segment"]
        segments = movie.story(ctx, {"status": "Failed"}, "a" * 64, "en")
        intro = [s for s in segments if s.get("section") == "intro"]
        self.assertEqual(segments[0], intro[0])
        for segment in intro:
            card = segment["card"]
            self.assertEqual(card["layout"], "summary")
            self.assertEqual(card["status"], "Failed")
            self.assertEqual(card["result"], "Failed")
            self.assertEqual(card["counts"], {"ok": 1, "failed": 1, "weak": 1, "missing": 1})
            self.assertEqual(card["run_id"], "RUN-001")
            self.assertEqual(card["total"], "Checkpoints: 4")
            self.assertEqual(card["count_labels"]["missing"], "NOT CAPTURED")
        text = story_text(intro)
        for value in ("UC-001", ctx["plan"]["title"], "After (head)",
                      "Shop (ui)", "Db (database)", "Admin (admin)",
                      "no reviewed after raw-video keyframe"):
            self.assertIn(value, text)
        ending = story_text([s for s in segments if s.get("section") == "summary"])
        for value in ("only the declared", "Entity / correlation", "Commit:", "Braces and backslashes"):
            self.assertIn(value, ending)

    def test_each_checkpoint_says_what_to_check_shows_it_then_what_happened(self):
        ctx = context()
        statements = {"AC-001": "A placed order reaches every system"}
        segments = movie.story(ctx, {"status": "Partial"}, "a" * 64, "en", statements=statements)
        recorded = {cp["id"] for cp in ctx["manifest"]["checkpoints"] if cp.get("video")}
        self.assertTrue(recorded and recorded != {cp["id"] for cp in ctx["plan"]["checkpoints"]})
        main = [s for s in segments if "checkpoint" in s]
        self.assertEqual(list(dict.fromkeys(s["checkpoint"] for s in main)),
                         [cp["id"] for cp in ctx["plan"]["checkpoints"]])
        for checkpoint in ctx["plan"]["checkpoints"]:
            cid = checkpoint["id"]
            order = list(dict.fromkeys(s.get("section", s["kind"]) for s in main if s["checkpoint"] == cid))
            self.assertEqual(order, ["lead", "clip", "comparison", "outcome"] if cid in recorded
                             else ["lead", "comparison", "outcome"])
            lead = story_text([s for s in main if s["checkpoint"] == cid and s.get("section") == "lead"])
            for value in (checkpoint["description"], "AC-001: " + statements["AC-001"], "Expected:",
                          '$["state"] = ' + json.dumps(checkpoint["expected"]["after"]["state"])):
                self.assertIn(value, lead)
            self.assertNotIn("\\u007b", movie.ass_text(lead))
            self.assertIn("Result: ok / PASS",
                          story_text([s for s in main if s["checkpoint"] == cid and s.get("section") == "outcome"]))
        last_main = max(i for i, s in enumerate(segments) if "checkpoint" in s)
        self.assertEqual({s["detail_of"] for s in segments[last_main + 1:] if "detail_of" in s},
                         {cp["id"] for cp in ctx["plan"]["checkpoints"]})
        self.assertFalse(any("detail_of" in s for s in segments[:last_main]))
        self.assertIn("AC-001: " + statements["AC-001"], story_text([s for s in segments if s.get("section") == "intro"]))
        self.assertIn(statements["AC-001"], story_text([s for s in segments if s.get("section") == "summary"]))
        self.assertEqual(segments[-1]["section"], "summary")

    def test_comparison_explains_differences_without_replacing_recorded_verdicts(self):
        ctx = context()
        ctx["checkpoints"][0]["status"] = "weak"
        ctx["manifest"]["checkpoints"][1]["actual"] = {"state": "different", "same_order": True}
        ctx["status"] = "weak"
        before = copy.deepcopy(ctx)
        segments = movie.story(ctx, {"status": "Partial"}, "a" * 64, "en")
        self.assertEqual(ctx, before)
        for checkpoint, verdict, difference in (("CP-001", "weak", "equal"), ("CP-002", "ok", "different")):
            cards = [s["card"] for s in segments if checkpoint in (s.get("checkpoint"), s.get("detail_of"))
                     and s["kind"] == "card"]
            self.assertTrue(all(card["status"] == verdict for card in cards))
            self.assertEqual(field_pair(comparison_cells(segments, checkpoint), '$["state"]')["status"], difference)
        self.assertEqual(segments[0]["card"]["status"], "Partial")

    def test_before_keeps_unreached_checkpoints_and_uses_before_expectations(self):
        ctx = context()
        ctx["run"]["label"] = "base"
        ctx["manifest"]["checkpoints"] = [ctx["manifest"]["checkpoints"][0]]
        ctx["manifest"]["checkpoints"][0]["actual"] = {"state": "missing", "same_order": True}
        ctx["status"] = "weak"
        for result in ctx["checkpoints"][1:]:
            result.update(status="missing", problems=["checkpoint was not captured"])
        segments = movie.story(ctx, {"status": "Unverified"}, "a" * 64, "en")
        self.assertIn("Before (base)", story_text(segments))
        self.assertNotIn("After (head)", story_text(segments))
        self.assertEqual(segments[0]["card"]["counts"], {"ok": 1, "failed": 0, "weak": 0, "missing": 2})
        order = [s["checkpoint"] for s in segments if "checkpoint" in s]
        self.assertEqual(list(dict.fromkeys(order)), ["CP-001", "CP-002", "CP-003"])
        self.assertEqual([s["checkpoint"] for s in segments if s["kind"] == "clip"], ["CP-001"])
        for checkpoint in ("CP-001", "CP-002", "CP-003"):
            pair = field_pair(comparison_cells(segments, checkpoint), '$["state"]')
            self.assertEqual(pair["expected"], '"missing"')
            self.assertEqual(pair["actual"], '"missing"' if checkpoint == "CP-001" else "NOT CAPTURED")

    def test_checkpoint_metadata_contains_reviewed_time_sources_ac_and_unchanged_interval(self):
        ctx = context()
        ctx["manifest"]["checkpoints"][0]["video"].update(start_s=0.25, end_s=2.75)
        ctx["checkpoints"][0]["reviews"] = [{"at_s": 0.625, "artifact": "ART-012", "status": "failed",
                                             "expected": "one order", "observed": "two orders"}]
        segments = movie.story(ctx, {"status": "Failed"}, "a" * 64, "en")
        details = story_text([s for s in segments if "CP-001" in (s.get("checkpoint"), s.get("detail_of"))])
        for value in ("CP-001", "1 / 3", "Shop (ui)", "AC-001", "ok / PASS", "ART-003",
                      "ART-012", "0.625s", "failed / FAIL", "one order", "two orders", "0.25s - 2.75s"):
            self.assertIn(value, details)
        clip = next(s for s in segments if s["kind"] == "clip" and s["checkpoint"] == "CP-001")
        self.assertEqual((clip["start_s"], clip["end_s"]), (0.25, 2.75))
        self.assertEqual(clip["overlay"][0]["start_s"], 0)
        self.assertEqual(clip["overlay"][-1]["end_s"], 2.5)
        self.assertTrue(all(len(panel["lines"]) <= movie.OVERLAY_LINES for panel in clip["overlay"]))

    def test_final_summary_retains_all_failures_effective_ac_and_provenance(self):
        ctx = context()
        ctx["checkpoints"][1].update(status="failed", problems=["database actual differs"])
        ctx["checkpoints"][2].update(status="missing", problems=["admin was not reached"])
        ctx["status"] = "failed"
        digest = "0123456789abcdef" * 4
        segments = movie.story(ctx, {"status": "Failed", "problems": ["insufficient passing repeats"],
                                     "before_gaps": ["RUN-002: baseline stopped early"]}, digest, "en",
                               {"AC-001": {"computed": "Verified", "effective": "Partial"}})
        ending = story_text([s for s in segments if s.get("section") == "summary"])
        for value in ("UC-001", "Failed", "CP-001: ok / PASS", "CP-002: failed / FAIL",
                      "CP-003: missing / NOT CAPTURED", "AC-001: Partial", "database actual differs",
                      "admin was not reached", "insufficient passing repeats", "baseline stopped early",
                      "RUN-001", "Commit: " + "a" * 40, "order-42", digest, "Derived review"):
            self.assertIn(value, ending)
        self.assertNotIn("AC-001: Verified", ending)

    def test_final_summary_includes_effective_level_check_and_observation_reasons(self):
        criteria = {"AC-001": {"effective": "Partial", "levels": {"video": ("weak", "review missing")},
                                "checks": [("weak", "only one passing repeat"), ("ok", "passed")],
                                "observations": [("failed", "wrong order visible")]}}
        segments = movie.story(context(), {"status": "Partial"}, "a" * 64, "en", criteria)
        ending = story_text([s for s in segments if s.get("section") == "summary"])
        for reason in ("AC-001 / video", "review missing", "only one passing repeat", "wrong order visible"):
            self.assertIn(reason, ending)
        self.assertIn("AC-001: Partial", ending)

    def test_reviewed_frame_timestamps_retain_the_recorded_precision(self):
        ctx = context()
        ctx["manifest"]["checkpoints"][0]["video"].update(start_s=12345.120001, end_s=12346.120009)
        ctx["checkpoints"][0]["reviews"] = [{"at_s": 12345.123456789, "artifact": "ART-012", "status": "ok",
                                             "expected": "one order", "observed": "one order"}]
        segments = movie.story(ctx, {"status": "Partial"}, "a" * 64, "en")
        details = story_text([s for s in segments if "CP-001" in (s.get("checkpoint"), s.get("detail_of"))])
        for value in ("12345.123456789s", "12345.120001s", "12346.120009s"):
            self.assertIn(value, details)
        clip = next(s for s in segments if s["kind"] == "clip" and s["checkpoint"] == "CP-001")
        self.assertIn("12345.123456789s", clip["label"])
        self.assertEqual((clip["start_s"], clip["end_s"]), (12345.120001, 12346.120009))

    def test_japanese_and_english_labels_cover_the_same_information(self):
        self.assertEqual(set(movie.TEXT["ja"]), set(movie.TEXT["en"]))
        for lang in ("ja", "en"):
            labels = movie.TEXT[lang]
            segments = movie.story(context(), {"status": "Partial"}, "a" * 64, lang)
            self.assertEqual(segments[0]["card"]["count_labels"],
                             {key: labels[key] for key in ("ok", "failed", "weak", "missing")})
            self.assertEqual(segments[0]["card"]["result"], movie.status_text("Partial", labels))
            comparison = next(s["card"] for s in segments if s.get("section") == "comparison")
            self.assertEqual(comparison["columns"], [labels["expected"], labels["actual"]])
            self.assertEqual(comparison["note"], labels["comparison_note"])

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

    def test_long_comparison_keys_and_values_survive_every_wrapped_page(self):
        key = "長いキー with  spaces " * 50
        left = "日本語の文章 English words with  double spaces and ending  " * 30
        right = left + "\t\r\u2028\u2029\u202e\\N{\\pos(1,1)}最後"
        cards = movie.comparison_pages("CP-001 / Expected / Actual", {key: left}, {key: right}, movie.TEXT["en"], "failed")
        self.assertGreater(len(cards), 5)
        rows = [row for card in cards for row in card["rows"]]
        paths = "".join(row["path"] for row in rows if "path" in row and not row["path"].endswith(" | Continued"))
        self.assertIn('$[' + json.dumps(key, ensure_ascii=False) + ']', paths)
        cells = [row for row in rows if "expected" in row and row["expected"] != "object (1)"]
        self.assertEqual(json.loads("".join(row["expected"] for row in cells)), left)
        self.assertEqual(json.loads("".join(row["actual"] for row in cells)), right)
        for row in rows:
            for name in ("path", "expected", "actual"):
                if name in row:
                    width = movie.LINE_WIDTH if name == "path" else movie.COMPARE_WIDTH
                    self.assertLessEqual(movie.display_width(row[name]), width)
        self.assertTrue(all(card["status"] == "failed" for card in cards))

    def test_long_comparison_heading_moves_to_complete_paginated_body(self):
        title = "長いチェックポイント名称 with  spaces " * 100
        cards = movie.comparison_pages(title, {"key": False}, {"key": 0}, movie.TEXT["en"], "failed")
        self.assertTrue(all(len(card["title"]) <= 2 for card in cards))
        self.assertTrue(all(movie.display_width(line) <= movie.TITLE_WIDTH for card in cards for line in card["title"]))
        body = "".join(row["path"] for card in cards for row in card["rows"] if "path" in row)
        self.assertIn(title, body)
        self.assertTrue(all(len(card["rows"]) <= movie.PAGE_LINES for card in cards))

    def test_wrapping_preserves_spaces_controls_and_long_japanese_english(self):
        samples = ["日本語の長文。" * 80, "English  words " * 80 + "  ",
                   "\x00\t\r\u2028\u2029\u202e\u2060\ud800" * 20,
                   "\\N{\\pos(0,0)}" * 50,
                   "\u0301" * 50 + " xxxxx" + "{" * 60]
        for original in samples:
            with self.subTest(sample=repr(original[:30])):
                lines = movie.wrapped(original, movie.COMPARE_WIDTH)
                self.assertEqual("".join(lines), original)
                self.assertTrue(all(movie.display_width(line) <= movie.COMPARE_WIDTH for line in lines), lines)
                safe = "".join(movie.ass_text(line) for line in lines)
                self.assertEqual(safe, movie.ass_text(original))
                self.assertFalse(any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") for c in safe))

    def test_generated_ass_keeps_untrusted_text_outside_every_override(self):
        original = '{\\alpha&HFF&}invisible?\\N\r\t\u2028\u202e\ud800'
        cards = movie.pages("Untrusted text", [original], movie.TEXT["en"], "weak")
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "safe.ass"
            card = cards[0]
            movie.subtitle_file(path, card["title"], card["lines"], card["footer"], card["duration_s"], card=card)
            ass = path.read_text(encoding="utf-8")
        dialogue = [line.split(",", 9)[9] for line in ass.splitlines() if line.startswith("Dialogue: 1,")]
        payloads = [re.sub(r"^\{[^}]*\}", "", line) for line in dialogue]
        self.assertIn(movie.ass_text(original), "".join(payloads))
        self.assertTrue(all("{" not in text and "}" not in text and r"\N" not in text for text in payloads))
        self.assertNotIn("\\alpha&HFF&", ass)

    def test_dense_cards_get_more_reading_time_and_every_duration_uses_full_frames(self):
        short = movie.pages("Short", ["one line"], movie.TEXT["en"])[0]
        dense = movie.pages("Dense", ["W" * 60 for _ in range(movie.PAGE_LINES)], movie.TEXT["en"])[0]
        self.assertGreater(dense["duration_s"], short["duration_s"])
        self.assertGreater(dense["duration_s"], 6)
        for card in (short, dense):
            self.assertGreaterEqual(card["duration_s"], movie.MIN_CARD_SECONDS)
            self.assertAlmostEqual(card["duration_s"] * movie.FPS, round(card["duration_s"] * movie.FPS))
        self.assertGreaterEqual(dense["duration_s"], sum(movie.display_width(line) for line in dense["lines"]) / 18)

    def test_oversized_text_and_page_counts_refuse_instead_of_omitting_content(self):
        with mock.patch.object(movie, "MAX_TEXT", 10):
            with self.assertRaisesRegex(vrecord.RecordError, "complete review"):
                movie.pages("Heading", ["W" * 11], movie.TEXT["en"])
            with self.assertRaisesRegex(vrecord.RecordError, "complete review"):
                movie.comparison_pages("CP-001", "W" * 11, "", movie.TEXT["en"], "ok")
        with mock.patch.object(movie, "MAX_PAGES", 1):
            with self.assertRaisesRegex(vrecord.RecordError, "too many text pages"):
                movie.story(context(), {"status": "Partial"}, "a" * 64, "en")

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

    def test_ffmpeg_without_libass_is_named_before_any_segment_is_encoded(self):
        filters = SimpleNamespace(stdout=" T.. drawbox           V->V       Draw a colored box on the input video.\n")
        with tempfile.TemporaryDirectory() as name, mock.patch.object(movie, "ffmpeg", return_value=filters), \
                mock.patch.object(movie, "run_ffmpeg") as run:
            with self.assertRaisesRegex(vrecord.RecordError, "no subtitles filter.*libass"):
                movie.encode("ffmpeg", Path(name), [], {}, 1)
        run.assert_not_called()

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

    def generated_story(self, run_id="RUN-001"):
        segments = []
        def encode(binary, scratch, parts, sources, timeout):
            segments.extend(parts)
            return self.fake_encode(binary, scratch, parts, sources, timeout)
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
        shared, _, _ = vrecord.evaluate_all(self.out, record)
        shared_status = shared["AC-001"]["use_cases"]["UC-001"]["status"]
        self.assertEqual(shared_status, "Partial")
        self.assertEqual(shared["AC-001"]["effective"], "Partial")
        generated = []
        def encode(binary, scratch, segments, sources, timeout):
            generated.extend(segments)
            return self.fake_encode(binary, scratch, segments, sources, timeout)
        with mock.patch.object(movie.shutil, "which", return_value="ffmpeg"), mock.patch.object(movie, "encode", side_effect=encode):
            code, message = fixtures.quiet(movie.main, str(self.out), "UC-001", "--run", "RUN-001")
        self.assertEqual(code, 0, message)
        text = story_text(generated)
        self.assertIn("no reviewed after raw-video keyframe", text)
        ending = story_text([s for s in generated if s.get("section") == "summary"])
        self.assertEqual(generated[0]["card"]["status"], shared_status)
        self.assertEqual(generated[0]["card"]["result"], shared_status)
        self.assertIn("AC-001: Partial", ending)
        self.assertNotIn("AC-001: Verified", ending)
        self.assertTrue(all(s["card"]["status"] == shared_status
                            for s in generated if s.get("section") == "summary"))
        self.assertIn("Evaluation snapshot before this movie is saved.", text)

    def test_intro_uses_shared_evaluation_and_counts_the_selected_attempt(self):
        self.assertEqual(self.capture("missing-db")[0], 0)
        record = vrecord.load(self.out)
        evaluated, _, _ = vrecord.evaluate_all(self.out, record)
        expected_status = evaluated["AC-001"]["use_cases"]["UC-001"]["status"]
        attempt = scenarios.review_context(self.out, record, "UC-001", "RUN-001")
        expected_counts = {status: sum(cp["status"] == status for cp in attempt["checkpoints"])
                           for status in ("ok", "failed", "weak", "missing")}
        segments = self.generated_story()
        self.assertEqual(segments[0]["card"]["status"], expected_status)
        self.assertEqual(segments[0]["card"]["counts"], expected_counts)
        self.assertEqual(segments[0]["card"]["counts"]["missing"], 1)
        saved = vrecord.load(self.out)["artifacts"][-1]
        ending = story_text([s for s in segments if s.get("section") == "summary"])
        for value in (record["runs"][0]["commit"], record["runs"][0]["scenario"]["manifest"]["correlation_id"],
                      saved["input_sha256"], "RUN-001", "Derived review"):
            self.assertIn(value, ending)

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
        self.assertEqual(segments[0]["card"]["result"], "Failed")
        self.assertEqual(segments[0]["card"]["counts"], {"ok": 0, "failed": 3, "weak": 0, "missing": 0})
        self.assertTrue(all(s["card"]["status"] == "failed" for s in segments if s.get("detail_of")))
        ending = story_text([s for s in segments if s.get("section") == "summary"])
        self.assertIn("AC-001: Failed", ending)
        self.assertIn("actual does not equal the planned expected JSON value", ending)
        self.assertNotIn("AC-001: Verified", ending)

    def test_partial_base_review_contains_every_checkpoint_without_inventing_actual(self):
        base = fixtures.Pipeline.base_worktree(self)
        self.assertEqual(self.capture("missing-db", label="base", cwd=base)[0], 0)
        segments = self.generated_story()
        self.assertIn("Before (base)", story_text(segments))
        self.assertNotIn("After (head)", story_text(segments))
        self.assertEqual(segments[0]["card"]["counts"], {"ok": 2, "failed": 0, "weak": 0, "missing": 1})
        record = vrecord.load(self.out)
        self.assertEqual([c["checkpoint"] for c in record["artifacts"][-1]["chapters"]],
                         ["CP-001", "CP-002", "CP-003"])
        cells = comparison_cells(segments, "CP-002")
        self.assertEqual(field_pair(cells, '$["state"]')["expected"], '"missing"')
        self.assertTrue(all(row["actual"] == "NOT CAPTURED" for row in cells if "actual" in row))
        self.assertIn("CP-002: checkpoint was not captured", story_text(segments))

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
        def fail(binary, scratch, segments, sources, timeout):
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
