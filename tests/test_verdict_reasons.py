"""Report the actual use-case gaps behind otherwise passing criteria."""
import copy
import html
import json
import pickle
import unittest

import test_hardening as hardening
import test_perf_evaluation as perf_fixtures
import test_pipeline as fixtures
import test_scenarios as scenario_fixtures

import contract_check
import record as record_cli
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
                  "levels": {"unit": vrecord.Outcome("ok", ""), "e2e": vrecord.Outcome("failed", "test failed", "test_failed")},
                  "use_cases": {"UC-001": {"status": "Failed", "problems": ["CP-002: actual mismatch"]}}}
        reason = render.verdict_reason(criterion, result)
        self.assertIn("e2e: test failed", reason)
        self.assertIn("UC-001: CP-002: actual mismatch", reason)

    def test_existing_scope_and_conservative_verdict_reasons_are_preserved(self):
        criterion = {"id": "AC-001", "rationale": "outside this release"}
        self.assertEqual(render.verdict_reason(criterion, {"computed": "NotApplicable"}), "outside this release")
        self.assertEqual(render.verdict_reason(criterion, {"computed": "Verified", "effective": "Verified"}), "")
        self.assertIn("declared Partial", render.verdict_reason(criterion, {"computed": "Verified", "effective": "Partial"}))
        self.assertEqual(render.verdict_reason({"id": "AC-001"}, {"computed": "Unverified", "effective": "Unverified", "levels": {}}),
                         "no required levels")


    def test_the_gate_and_a_merge_name_the_use_case_that_holds_a_verdict_back(self):
        # Every level is ok here: the gate once explained this with an empty pair of parentheses.
        fixture = self.scenario()
        record = vrecord.load(fixture.out)
        evaluation = vrecord.evaluate_all(fixture.out, record)[0]
        declared = copy.deepcopy(record)
        declared["criteria"][0]["verdict"] = "Verified"
        found = list(contract_check.record_violations(declared, evaluation, {}))
        status = evaluation["AC-001"]["use_cases"]["UC-001"]["status"]
        self.assertIn(f"AC-001 declares Verified but the evidence supports Partial (UC-001 is {status})", found)
        self.assertTrue(record_cli.level_summary("AC-001", evaluation["AC-001"]).endswith(f" · UC-001 is {status}"))
        evaluation["AC-001"]["use_cases"] = {}
        self.assertIn("AC-001 declares Verified but the evidence supports Partial (no planned use case covers it)",
                      contract_check.record_violations(declared, evaluation, {}))

    def test_one_rule_decides_what_use_cases_hold_back(self):
        for use_cases, gap in ((None, None), ({}, "uncovered"), ({"UC-001": {"status": "Verified"}}, None),
                               ({"UC-001": {"status": "Partial"}}, "open"),
                               ({"UC-001": {"status": "Failed", "failed_criteria": ["AC-002"]}}, "open"),
                               ({"UC-001": {"status": "Failed", "failed_criteria": ["AC-001"]}}, "failed")):
            with self.subTest(use_cases=use_cases):
                result = {} if use_cases is None else {"use_cases": use_cases}
                self.assertEqual(vrecord.use_case_gap("AC-001", result), gap)


class Causes(unittest.TestCase):
    """The evaluator names each cause where it judges; no report reads one back out of a note."""

    def setUp(self):
        self.gate = hardening.EvidenceGate()
        self.addCleanup(self.gate.doCleanups)
        self.gate.setUp()

    def cause(self):
        return self.gate.result()["levels"]["unit"].cause

    def suite(self, name, outcome=""):
        return f"<testsuite><testcase classname='cart' name='{name}'>{outcome}</testcase></testsuite>"

    def test_an_outcome_short_of_ok_cannot_be_made_without_a_known_cause(self):
        for status, cause in (("weak", None), ("failed", None), ("missing", "nonsense"), ("ok", "skipped")):
            with self.subTest(status=status, cause=cause), self.assertRaises(ValueError):
                vrecord.Outcome(status, "note", cause)

    def test_an_outcome_is_the_pair_that_recorded_movie_digests_hash(self):
        outcome = vrecord.Outcome("weak", "was skipped", "skipped")
        self.assertEqual(json.dumps(outcome), '["weak", "was skipped"]')
        self.assertEqual(outcome, ("weak", "was skipped"))
        for rebuilt in (copy.deepcopy(outcome), pickle.loads(pickle.dumps(outcome))):
            self.assertEqual((rebuilt, rebuilt.cause), (outcome, "skipped"))

    def test_a_flaky_cited_run_is_a_failed_test(self):
        self.gate.criterion(self.gate.add_run(xml=self.suite("total", "<flakyFailure/>")))
        self.assertEqual(self.gate.result()["levels"]["unit"].status, "failed")
        self.assertEqual(self.cause(), "test_failed")

    def test_the_words_of_a_test_name_do_not_choose_the_cause(self):
        for name in ("stock is past the limit", "item is missing", "a skip: skipped is not a pass",
                     "total: observed 1, expected 2", "order failed in RUN-999"):
            with self.subTest(name=name):
                run = self.gate.add_run(xml=self.suite(name))
                self.gate.criterion(run, proof=True)["checks"][0]["test"] = f"cart::{name}"
                self.assertEqual(self.cause(), "no_counterexample")

    def test_an_imprecise_citation_is_not_reported_as_a_failed_test(self):
        # Its remedy is to cite precisely; a failed test's remedy is to start over in a new directory.
        self.gate.add_run(xml=self.suite("total", "<failure/>"), failed=True)
        run = self.gate.add_run(xml="<testsuite><testcase classname='cart' name='total'/>"
                                    "<testcase classname='order' name='total'/></testsuite>")
        check = self.gate.criterion(run)["checks"][0]
        check["test"] = "total"
        level = self.gate.result()["levels"]["unit"]
        self.assertEqual((level.status, level.cause), ("missing", "selector"), level.note)
        self.assertIn("a case it matches failed in RUN-001", level.note)
        check["run"] = "RUN-999"
        level = self.gate.result()["levels"]["unit"]
        self.assertEqual((level.status, level.cause), ("missing", "unknown_citation"), level.note)

    def test_an_unknown_picture_is_not_reported_as_an_imprecise_test_name(self):
        criterion = self.gate.criterion(self.gate.add_run())
        criterion.update(levels=["unit", "visual"], expected={"visual": "total"}, observations=[
            {"artifact": "ART-999", "level": "visual", "expected": "total", "observed": "total", "matches": True}])
        self.assertEqual(self.gate.result()["levels"]["visual"].cause, "unknown_citation")

    def test_a_damaged_file_is_told_apart_from_a_run_that_cannot_count(self):
        run = self.gate.add_run(timed_out=True, exit_code=None)
        self.gate.criterion(run)
        self.assertEqual(self.cause(), "unusable_run")
        run = self.gate.add_run()
        self.gate.data["runs"] = [run]
        self.gate.criterion(run)
        log = next(a for a in self.gate.data["artifacts"] if a["id"] == run["log"])
        (self.gate.out / log["path"]).write_text("tampered")
        self.assertEqual(self.cause(), "broken")

    def test_perf_causes(self):
        base, head = [10] * 5, [10] * 5
        for bases, heads, host, cause in ((base, [20] * 5, "one", "budget"), (base, [10, None, 10, 10, 10], "one", "perf_value"),
                                          (base, head, "two", "perf_samples"), (base, head[:3], "one", "perf_samples"),
                                          ([0] * 5, head, "one", "perf_base"), (None, head, "one", "perf_base")):
            with self.subTest(bases=bases, heads=heads, host=host):
                runs = [perf_fixtures.perf_run("RUN-002", "head", heads, host)]
                if bases:
                    runs.append(perf_fixtures.perf_run("RUN-001", "base", bases))
                outcome, _ = perf_fixtures.PerformanceEvaluation().evaluate(runs)
                self.assertEqual(outcome.cause, cause, outcome.note)
        runs = {"RUN-002": perf_fixtures.perf_run("RUN-002", "head", head)}
        outcome = vrecord._perf_status({"run": "RUN-002", "level": "perf"}, {}, {"meta": {"head": "head"}}, runs, {}, [])
        self.assertEqual(outcome.cause, "no_budget")


class NextMoves(unittest.TestCase):
    """Why a level falls short, as a cause the report explains in the reader's language with what to do."""

    def test_every_cause_is_worded_in_both_languages(self):
        for lang in ("ja", "en"):
            self.assertEqual(set(render.TEXT[lang]["causes"]), set(vrecord.CAUSES))
            for code, (what, step, _) in render.TEXT[lang]["causes"].items():
                self.assertTrue(what and step, (lang, code))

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
