"""Reports must explain their scope and remain usable when shared outside the dashboard."""
import contextlib
from html.parser import HTMLParser
import io
import os
import unittest

import test_pipeline as fixtures
import test_demo_video as demo_fixtures

import render
import summary
import vrecord
from vrecord import Outcome


class ConclusionStates(unittest.TestCase):
    def tally(self, **counts):
        return dict.fromkeys(vrecord.VERDICTS, 0) | counts

    def test_all_out_of_scope_is_not_reported_as_verified(self):
        tone, lines = render.conclusion(self.tally(NotApplicable=3), {}, [])
        self.assertEqual(tone, "neutral")
        self.assertIn(("na_body", 3), lines)
        self.assertNotIn("good_body", dict(lines))
        # Every report language must be able to explain the same conclusion.
        for module in (render, summary):
            for lang in ("ja", "en"):
                with self.subTest(report=module.__name__, lang=lang):
                    self.assertTrue(module.TEXT[lang][tone])
                    self.assertTrue(render.counted(module.TEXT[lang], "na_body", 3))

    def test_empty_plan_and_incomplete_evidence_still_need_attention(self):
        for counts, expected in (({}, ("empty", 0)),
                                 ({"Partial": 1, "NotApplicable": 1}, ("open_body", 1)),
                                 ({"Unverified": 2}, ("open_body", 2))):
            with self.subTest(counts=counts):
                tone, lines = render.conclusion(self.tally(**counts), {}, [])
                self.assertEqual(tone, "warn")
                self.assertIn(expected, lines)
                self.assertNotIn("good_body", dict(lines))

    def test_gate_and_broken_evidence_cannot_be_hidden_by_out_of_scope(self):
        for broken, gate, tone, reason in (
                ({}, ["open gate issue"], "warn", ("gate_body", 1)),
                ({"ART-001": "changed"}, [], "bad", ("bad_broken", 1)),
                ({"ART-001": "changed"}, ["open gate issue"], "bad", ("bad_broken", 1))):
            with self.subTest(broken=broken, gate=gate):
                actual, lines = render.conclusion(self.tally(NotApplicable=2), broken, gate)
                self.assertEqual(actual, tone)
                self.assertIn(reason, lines)
                self.assertNotIn("good_body", dict(lines))

    def test_failures_take_priority_and_verified_counts_exclude_out_of_scope(self):
        tone, lines = render.conclusion(self.tally(Failed=1, Verified=2, NotApplicable=3), {}, [])
        self.assertEqual(tone, "bad")
        self.assertIn(("bad_failed", 1), lines)
        tone, lines = render.conclusion(self.tally(Verified=2, NotApplicable=3), {}, [])
        self.assertEqual(tone, "good")
        self.assertIn(("good_body", 2), lines)


class SharedReportText(unittest.TestCase):
    def setUp(self):
        self.record = {
            "meta": {"feature": "Cart <script> & **total**", "head": "a" * 40, "base": "b" * 40},
            "criteria": [
                {"id": "AC-001", "statement": "Show **total** | <img src=x>\nwithout rounding"},
                {"id": "AC-002", "statement": "Preserve customer currency", "verdict": "Partial"},
                {"id": "AC-003", "statement": "Exclude archived orders", "verdict": "NotApplicable",
                 "rationale": "Agreed release scope"},
            ],
        }
        self.evaluation = {
            "AC-001": {"effective": "Verified", "computed": "Verified", "levels": {"unit": Outcome("ok", "passed")}},
            "AC-002": {"effective": "Partial", "computed": "Partial", "levels": {
                "unit": Outcome("weak", "cart::currency was never shown to fail without the feature", "no_counterexample")}},
            "AC-003": {"effective": "NotApplicable", "computed": "NotApplicable", "levels": {}},
        }

    def test_markdown_carries_every_requirement_including_verified_and_out_of_scope(self):
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                report = render.pr_markdown(self.record, self.evaluation, [], "c" * 64, render.TEXT[lang])
                for criterion in self.record["criteria"]:
                    self.assertIn(criterion["id"], report)
                    self.assertIn(render.md_cell(criterion["statement"]), report)
                self.assertIn(r"Show \*\*total\*\* \| &lt;img src=x&gt; without rounding", report)
                self.assertNotIn("<script>", report)
                self.assertNotIn("<img src=x>", report)
                self.assertIn("Verified", report)
                self.assertIn("NotApplicable", report)

    def test_markdown_explains_the_next_step_in_the_selected_language(self):
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                t = render.TEXT[lang]
                report = render.pr_markdown(self.record, self.evaluation, [], "c" * 64, t)
                self.assertIn(t["next"], report)
                self.assertIn(render.md_cell(t["causes"]["no_counterexample"][1]), report)

    def test_chat_summary_localizes_actions_and_keeps_requirements_on_one_line(self):
        self.record["criteria"][1]["statement"] = "Preserve currency\n| without replacing the total"
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                t = render.TEXT[lang]
                lines = render.summary_lines(self.record, self.evaluation, t)
                pending = next(line for line in lines if "AC-002" in line)
                self.assertIn("Preserve currency | without replacing the total", pending)
                self.assertIn(t["causes"]["no_counterexample"][1], pending)
                self.assertNotIn("\n", pending)
                if lang == "ja":
                    self.assertNotIn(render.TEXT["en"]["causes"]["no_counterexample"][1], pending)

    def test_report_languages_have_the_same_message_keys(self):
        for module in (render, summary):
            with self.subTest(report=module.__name__):
                self.assertEqual(set(module.TEXT["ja"]), set(module.TEXT["en"]))


class DocumentStructure(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.elements = []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


class ReportOutput(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.full_run()
        code, output = self.fixture.merge_criterion()
        self.assertEqual(code, 0, output)
        self.out = self.fixture.out

    def test_markdown_stdout_can_be_pasted_without_local_generation_logs(self):
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                stdout, stderr = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    code = render.main([str(self.out), "--lang", lang, "--markdown"])
                self.assertEqual(code, 0, stderr.getvalue())
                report, notices = stdout.getvalue(), stderr.getvalue()
                self.assertTrue(report.startswith("### "), report[:200])
                self.assertNotIn("rendered ", report)
                self.assertNotIn(str(self.fixture.tmp), report)
                self.assertIn("The cart shows the total", report)
                self.assertIn(f"rendered {self.out / 'dashboard.html'}", notices)
                self.assertIn(f"rendered {self.out / 'summary.html'}", notices)
                self.assertTrue((self.out / "dashboard.html").is_file())
                self.assertTrue((self.out / "summary.html").is_file())
                code, output = fixtures.quiet(fixtures.contract_check.main, str(self.out))
                self.assertEqual(code, 0, output)

    def test_chat_output_reports_open_gate_issues_in_the_selected_language(self):
        code, output = self.fixture.merge({
            "criteria": [{"id": "AC-002", "statement": "Keep a selected currency",
                          "levels": ["unit"], "verdict": "Unverified"}],
        })
        self.assertEqual(code, 0, output)
        record = vrecord.load(self.out)
        evaluation, broken, _ = vrecord.evaluate_all(self.out, record)
        gate = list(fixtures.contract_check.record_violations(record, evaluation, broken, out=self.out))
        self.assertTrue(gate)
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                code, output = fixtures.quiet(render.main, str(self.out), "--lang", lang)
                self.assertEqual(code, 0, output)
                self.assertIn(render.counted(render.TEXT[lang], "gate_n", len(gate)), output)
                self.assertIn("Keep a selected currency", output)

    def test_both_reports_offer_a_focusable_main_landmark_and_skip_link(self):
        code, output = fixtures.quiet(render.main, str(self.out))
        self.assertEqual(code, 0, output)
        for filename in ("dashboard.html", "summary.html"):
            with self.subTest(report=filename):
                document = DocumentStructure((self.out / filename).read_text())
                mains = [attrs for tag, attrs in document.elements if tag == "main"]
                self.assertEqual(len(mains), 1)
                self.assertTrue(mains[0].get("id"), "the skip link needs a main landmark target")
                self.assertEqual(mains[0].get("tabindex"), "-1")
                target = "#" + mains[0]["id"]
                main_index = next(i for i, (tag, _) in enumerate(document.elements) if tag == "main")
                self.assertTrue(any(tag == "a" and attrs.get("href") == target
                                    for tag, attrs in document.elements[:main_index]),
                                "the skip link must precede the report content")


class DeliverableOutput(unittest.TestCase):
    def setUp(self):
        self.fixture = demo_fixtures.DemoVideo()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        # A recipient must be able to use the exact path, including repeated spaces.
        self.out = self.fixture.tmp / "検証  成果物"
        self.fixture.out.rename(self.out)
        self.fixture.out = self.out

    def report(self, lang="ja", markdown=False):
        stdout, stderr = io.StringIO(), io.StringIO()
        args = [os.path.relpath(self.out), "--lang", lang]
        if markdown:
            args.append("--markdown")
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = render.main(args)
        self.assertEqual(code, 0, stderr.getvalue())
        return stdout.getvalue(), stderr.getvalue()

    def create_demo(self):
        code, message = self.fixture.demo_run()
        self.assertEqual(code, 0, message)
        code, message = self.fixture.generate()
        self.assertEqual(code, 0, message)
        return self.out / vrecord.load(self.out)["artifacts"][-1]["path"]

    def demo_line(self, output, lang):
        lines = [line for line in output.splitlines()
                 if line.startswith(render.TEXT[lang]["demo_path"] + ": ")]
        self.assertEqual(len(lines), 1, output)
        return lines[0]

    def test_relative_output_keeps_exact_absolute_paths_and_names_the_missing_demo(self):
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                output, _ = self.report(lang)
                t = render.TEXT[lang]
                self.assertIn(t["deliverables"], output)
                for label, filename in (("dashboard_path", "dashboard.html"), ("summary_path", "summary.html"),
                                        ("specification_path", "test-specification.html"),
                                        ("report_path", "test-report.html")):
                    path = (self.out / filename).resolve()
                    self.assertTrue(path.is_file())
                    self.assertIn(f'{t[label]}: {path}', output.splitlines())
                line = self.demo_line(output, lang)
                self.assertIn(t["demo_missing"], line)
                self.assertNotIn(".mp4", line)
                self.assertNotIn("evidence/", line)

    def test_fresh_demo_uses_its_registered_path_and_markdown_keeps_paths_on_stderr(self):
        movie = self.create_demo().resolve()
        self.assertTrue(movie.is_file())
        for lang in ("ja", "en"):
            for markdown in (False, True):
                with self.subTest(lang=lang, markdown=markdown):
                    stdout, stderr = self.report(lang, markdown)
                    output = stderr if markdown else stdout
                    t = render.TEXT[lang]
                    for label, path in (("dashboard_path", self.out / "dashboard.html"),
                                        ("summary_path", self.out / "summary.html"),
                                        ("specification_path", self.out / "test-specification.html"),
                                        ("report_path", self.out / "test-report.html"), ("demo_path", movie)):
                        self.assertIn(f'{t[label]}: {path.resolve()}', output.splitlines())
                    if markdown:
                        self.assertTrue(stdout.startswith("### "), stdout)
                        self.assertNotIn(str(self.fixture.tmp.resolve()), stdout)
                        self.assertNotIn("rendered ", stdout)
                        self.assertNotIn(t["deliverables"], stdout)

    def test_new_demo_run_marks_the_previous_movie_stale_until_regenerated(self):
        old_movie = self.create_demo().resolve()
        code, message = self.fixture.demo_run()
        self.assertEqual(code, 0, message)
        for lang in ("ja", "en"):
            with self.subTest(state="stale", lang=lang):
                line = self.demo_line(self.report(lang)[0], lang)
                self.assertIn(str(old_movie), line)
                self.assertIn(render.TEXT[lang]["demo_stale"], line)
        code, message = self.fixture.generate()
        self.assertEqual(code, 0, message)
        new_movie = (self.out / vrecord.load(self.out)["artifacts"][-1]["path"]).resolve()
        self.assertNotEqual(old_movie, new_movie)
        self.assertTrue(old_movie.is_file())
        for lang in ("ja", "en"):
            with self.subTest(state="regenerated", lang=lang):
                line = self.demo_line(self.report(lang)[0], lang)
                self.assertEqual(line, f'{render.TEXT[lang]["demo_path"]}: {new_movie}')
                self.assertNotIn(str(old_movie), line)

    def test_failed_latest_demo_does_not_present_an_old_movie_as_current(self):
        movie = self.create_demo().resolve()
        code, message = self.fixture.demo_run(mode="mismatch")
        self.assertEqual(code, 0, message)
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                line = self.demo_line(self.report(lang)[0], lang)
                self.assertIn(str(movie), line)
                self.assertIn(render.TEXT[lang]["demo_stale"], line)

    def test_an_intact_current_movie_is_preferred_to_a_broken_later_copy(self):
        movie = self.create_demo().resolve()
        code, message = self.fixture.generate()
        self.assertEqual(code, 0, message)
        later = self.out / vrecord.load(self.out)["artifacts"][-1]["path"]
        self.assertNotEqual(movie, later.resolve())
        later.unlink()
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                line = self.demo_line(self.report(lang)[0], lang)
                self.assertEqual(line, f'{render.TEXT[lang]["demo_path"]}: {movie}')

    def test_deleted_demo_keeps_an_explicit_unavailable_entry(self):
        movie = self.create_demo().resolve()
        movie.unlink()
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                line = self.demo_line(self.report(lang)[0], lang)
                self.assertIn(render.TEXT[lang]["demo_unavailable"], line)
                self.assertNotEqual(line, f'{render.TEXT[lang]["demo_path"]}: {movie}')
                self.assertNotIn(render.TEXT[lang]["demo_missing"], line)


if __name__ == "__main__":
    unittest.main()
