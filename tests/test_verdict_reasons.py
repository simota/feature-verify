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


if __name__ == "__main__":
    unittest.main()
