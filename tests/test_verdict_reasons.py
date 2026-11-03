"""Report the actual use-case gaps behind otherwise passing criteria."""
import html
import unittest

import test_pipeline as fixtures
import test_scenarios as scenario_fixtures

import render
import vrecord


class VerdictReasons(unittest.TestCase):
    def scenario(self):
        fixture = scenario_fixtures.Scenarios()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.attempts()
        fixture.review()
        return fixture

    def test_missing_review_movies_explain_partial_in_summary_and_dashboard(self):
        fixture = self.scenario()
        record = vrecord.load(fixture.out)
        evaluation = vrecord.evaluate_all(fixture.out, record)[0]
        result = evaluation["AC-001"]
        self.assertEqual(result["computed"], "Partial")
        self.assertTrue(all(status == "ok" for status, _ in result["levels"].values()))
        reason = render.verdict_reason(record["criteria"][0], result)
        self.assertIn("UC-001:", reason)
        for problem in result["use_cases"]["UC-001"]["problems"]:
            self.assertIn(problem, reason)
        self.assertNotIn("no required levels", reason)
        self.assertIn(reason, "\n".join(render.summary_lines(record, evaluation)))
        code, message = fixtures.quiet(render.main, str(fixture.out))
        self.assertEqual(code, 0, message)
        self.assertIn(html.escape(reason, quote=True), (fixture.out / "dashboard.html").read_text())

    def test_required_use_case_without_a_plan_explains_coverage_gap(self):
        fixture = self.scenario()
        record = vrecord.load(fixture.out)
        record["use_cases"] = []
        evaluation = vrecord.evaluate_all(fixture.out, record)[0]
        result = evaluation["AC-001"]
        self.assertEqual(result["computed"], "Partial")
        self.assertEqual(result["use_cases"], {})
        self.assertIn("not covered by a planned use case", render.verdict_reason(record["criteria"][0], result))

    def test_level_and_use_case_problems_are_both_reported(self):
        criterion = {"id": "AC-001", "levels": ["unit", "e2e"]}
        result = {"computed": "Failed", "effective": "Failed",
                  "levels": {"unit": ("ok", ""), "e2e": ("failed", "test failed")},
                  "use_cases": {"UC-001": {"status": "Failed", "problems": ["CP-002: actual mismatch"]}}}
        reason = render.verdict_reason(criterion, result)
        self.assertIn("e2e: test failed", reason)
        self.assertIn("UC-001: CP-002: actual mismatch", reason)

    def test_existing_scope_and_conservative_verdict_reasons_are_preserved(self):
        criterion = {"id": "AC-001", "rationale": "outside this release"}
        self.assertEqual(render.verdict_reason(criterion, {"computed": "NotApplicable"}), "outside this release")
        self.assertEqual(render.verdict_reason(criterion, {"computed": "Verified", "effective": "Verified"}), "")
        self.assertIn("declared Partial", render.verdict_reason(criterion, {"computed": "Verified", "effective": "Partial"}))
        self.assertEqual(render.verdict_reason({}, {"computed": "Unverified", "effective": "Unverified", "levels": {}}),
                         "no required levels")



class NextMoves(unittest.TestCase):
    """Why a level falls short, as a cause the report explains in the reader's language with what to do."""

    def test_every_cause_is_worded_in_both_languages(self):
        for lang in ("ja", "en"):
            self.assertEqual(set(render.TEXT[lang]["causes"]), set(vrecord.CAUSE_CODES))
            for code, (what, step, _) in render.TEXT[lang]["causes"].items():
                self.assertTrue(what and step, (lang, code))

    def test_the_notes_the_evaluator_writes_have_their_cause(self):
        cases = {"cart::total passed in 1 e2e run(s); 2 are required": "e2e_repeats",
                 "cart::total was never shown to fail without the feature (no failing base/mutant run)": "no_counterexample",
                 "cart::total did not pass in RUN-003; skipped is not a pass": "skipped",
                 "cart::total is flaky: failed in RUN-002": "test_failed",
                 "cart::nope is not in RUN-001's results; cite it as classname::name": "selector",
                 "RUN-004 is not a clean run at the pinned head": "not_clean",
                 "no before visual at the pinned base to compare with": "no_before",
                 "no after video at the pinned head cited": "no_after",
                 "ART-003: observed 'a', expected 'b'": "mismatch",
                 "no evidence cited": "not_cited",
                 "ART-009 is a contact sheet; cite the single keyframes it shows": "contact_sheet",
                 "no budget declared; merge one in PLAN, before the first perf run": "no_budget",
                 "something new": "other"}
        for note, code in cases.items():
            self.assertEqual(vrecord.note_cause(note), code, note)

    def test_attention_and_chat_say_what_to_do_next(self):
        fixture = fixtures.Pipeline()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.assertEqual(fixture.run_suite("unit", "head")[0], 0)
        self.assertEqual(fixture.run_suite("e2e", "head")[0], 0)     # one e2e pass of the two required
        fixture.merge({"criteria": [{"id": "AC-001", "statement": "The cart shows the total", "levels": ["unit", "e2e"]}]})
        fixture.merge({"criteria": [{"id": "AC-001", "verdict": "Partial", "checks": [
            {"run": "RUN-001", "test": "cart::test_total", "level": "unit"},
            {"run": "RUN-002", "test": "cart.test_total", "level": "e2e"}]}]})
        code, text = fixtures.quiet(render.main, str(fixture.out))
        self.assertEqual(code, 0, text)
        self.assertIn("→ 次の一手: 同じテストを head でもう一度、リトライなしで実行します", text)
        page = (fixture.out / "dashboard.html").read_text()          # the record's language: ja
        self.assertIn("安定した通過が 2 回に届いていません", page)
        self.assertIn("次の一手: 同じテストを head でもう一度、リトライなしで実行します", page)
        self.assertIn("run_capture.py &lt;out&gt; --level e2e --label head", page)
        self.assertIn('<details class="raw"><summary>注記</summary>', page)
        code, text = fixtures.quiet(render.main, str(fixture.out), "--lang", "en")
        self.assertEqual(code, 0, text)
        self.assertIn("→ next: Run the same test once more at head, without retries", text)


    def test_markdown_for_a_pull_request_keeps_scope_gate_and_digest(self):
        fixture = fixtures.Pipeline()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.assertEqual(fixture.run_suite("unit", "head")[0], 0)
        fixture.merge({"criteria": [{"id": "AC-001", "statement": "The cart | total", "levels": ["unit", "e2e"],
                                     "verdict": "Partial", "checks": [
                                         {"run": "RUN-001", "test": "cart::test_total", "level": "unit"}]}]})
        code, text = fixtures.quiet(render.main, str(fixture.out), "--markdown", "--lang", "en")
        self.assertEqual(code, 0, text)
        digest = __import__("hashlib").sha256((fixture.out / "verification.json").read_bytes()).hexdigest()
        self.assertIn("### Verification: cart total", text)
        self.assertIn(r"| AC-001 | The cart \| total | Partial | e2e: No evidence is cited |", text)
        self.assertIn("- Gate (as rendered, without the output-set and stamp checks): ", text)
        self.assertIn("<details><summary>Open violations</summary>", text)
        self.assertIn(f"SHA-256 of verification.json: `{digest}`", text)
        self.assertIn("python3 <skill>/scripts/contract_check.py .", text)
        self.assertIn("> This conclusion covers the declared acceptance criteria and the recorded build", text)
        self.assertNotIn(str(fixture.repo), text)
        self.assertNotIn("AC-001 Partial:", text)                   # the chat lines are replaced, not added
        self.assertEqual(render.md_cell("a | b `c`"), "a \\| b \\`c\\`")


if __name__ == "__main__":
    unittest.main()
