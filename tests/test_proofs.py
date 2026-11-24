"""Proof checkers as unit runs: a theorem counts only as the declared statement, proven on allowed axioms."""
import json
import os
import sys
import textwrap
import unittest

import test_pipeline as fixtures

import run_capture
import vrecord

STATEMENT = "∀ (c : Cart), total c = (c.items.map price).sum"
# Stands in for `lake build` plus a `#print axioms` dump: kept outside the checkout, like a probe.
CHECKER = textwrap.dedent("""\
    import json, os
    from pathlib import Path
    status = Path("status.txt").read_text().strip()
    body = "" if status == "pass" else "<failure message='unsolved goals'/>"
    Path("out").mkdir(exist_ok=True)
    Path("out/junit.xml").write_text("<testsuites><testsuite name='lean'>"
                                     "<testcase classname='Cart' name='total_correct'>" + body + "</testcase>"
                                     "</testsuite></testsuites>")
    Path("out/proofs.json").write_text(json.dumps({
        "format": "feature-verify-proofs/1", "checker": "lean4",
        "theorems": [{"name": "total_correct", "statement": os.environ.get("PROOF_STATEMENT", %r),
                      "axioms": json.loads(os.environ.get("PROOF_AXIOMS", '["propext", "Quot.sound"]'))}]}))
    raise SystemExit(0 if status == "pass" else 1)
""") % STATEMENT


class Proofs(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out
        self.merge = self.fixture.merge
        self.base_worktree = self.fixture.base_worktree
        self.checker = self.fixture.scratch / "prove.py"
        self.checker.write_text(CHECKER)

    def prove(self, label="head", cwd=None, env=None, report=True):
        saved = dict(os.environ)
        os.environ.update(env or {})
        try:
            args = [str(self.out), "--level", "unit", "--label", label, "--junit", "out/junit.xml"]
            if report:
                args += ["--proof-report", "out/proofs.json"]
            if cwd:
                args += ["--cwd", str(cwd)]
            return fixtures.quiet(run_capture.main, *args, "--", sys.executable, str(self.checker))
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def plan(self, theorems=None):
        fragment = {"id": "AC-001", "statement": "The cart total is the sum of its item prices", "levels": ["unit"]}
        if theorems is not False:
            fragment["theorems"] = theorems or {"total_correct": STATEMENT}
        code, output = self.merge({"criteria": [fragment]})
        self.assertEqual(code, 0, output)

    def cite(self, run="RUN-001"):
        code, output = self.merge({"criteria": [{"id": "AC-001", "checks": [
            {"run": run, "test": "Cart::total_correct", "level": "unit", "proof": True}]}]})
        self.assertEqual(code, 0, output)

    def unit(self):
        evaluation = vrecord.evaluate(self.out, vrecord.load(self.out))[0]["AC-001"]
        return evaluation["levels"]["unit"]

    def falsify(self):
        code, output = self.prove("base", cwd=self.base_worktree())
        self.assertEqual(code, 0, output)

    def test_a_declared_theorem_on_allowed_axioms_is_ok(self):
        self.plan()
        code, output = self.prove()
        self.assertEqual(code, 0, output)
        run = vrecord.load(self.out)["runs"][0]
        self.assertEqual(run["proofs"], {"checker": "lean4", "theorems": [
            {"name": "total_correct", "statement": STATEMENT, "axioms": ["Quot.sound", "propext"]}]})
        self.falsify()
        self.cite()
        self.assertEqual(self.unit()[0], "ok", self.unit())

    def test_sorry_or_a_declared_axiom_is_not_a_proof(self):
        self.plan()
        self.assertEqual(self.prove(env={"PROOF_AXIOMS": '["propext", "sorryAx"]'})[0], 0)
        self.falsify()
        self.cite()
        status, note = self.unit()
        self.assertEqual(status, "weak")
        self.assertIn("depends on sorryAx: not a proof (allowed for lean4: propext, Classical.choice, Quot.sound)", note)
        self.assertEqual(vrecord.note_cause(note), "proof_audit")

    def test_a_proof_of_another_statement_proves_nothing_about_the_declared_one(self):
        self.plan()
        self.assertEqual(self.prove(env={"PROOF_STATEMENT": "∀ (c : Cart), total c = total c"})[0], 0)
        self.falsify()
        self.cite()
        status, note = self.unit()
        self.assertEqual(status, "weak")
        self.assertIn("not the declared statement", note)

    def test_wrapping_whitespace_is_not_a_different_statement(self):
        self.plan()
        self.assertEqual(self.prove(env={"PROOF_STATEMENT": STATEMENT.replace(", ", ",\n    ")})[0], 0)
        self.falsify()
        self.cite()
        self.assertEqual(self.unit()[0], "ok", self.unit())

    def test_a_reported_theorem_needs_a_declared_statement_fixed_before_the_first_proof_run(self):
        self.plan(theorems=False)
        self.assertEqual(self.prove()[0], 0)
        self.falsify()
        self.cite()
        status, note = self.unit()
        self.assertEqual(status, "weak")
        self.assertIn("theorem total_correct has no declared statement", note)
        code, output = self.merge({"criteria": [{"id": "AC-001", "theorems": {"total_correct": STATEMENT}}]})
        self.assertEqual(code, 1)
        self.assertIn("merge the theorems in PLAN, before the first proof run", output)

    def test_declared_theorems_cannot_change_and_need_the_unit_level(self):
        self.plan()
        code, output = self.merge({"criteria": [{"id": "AC-001", "theorems": {"total_correct": "True"}}]})
        self.assertEqual(code, 1)
        self.assertIn("theorems are recorded and cannot change", output)
        code, output = self.merge({"criteria": [{"id": "AC-002", "statement": "s", "levels": ["e2e"],
                                                 "theorems": {"t": "True"}}]})
        self.assertEqual(code, 1)
        self.assertIn("theorems belong to a criterion that lists unit in levels", output)

    def test_a_head_run_without_its_report_keeps_the_theorem_from_ok(self):
        self.plan()
        self.assertEqual(self.prove()[0], 0)
        self.assertEqual(self.prove(report=False)[0], 0)
        self.falsify()
        self.cite()
        status, note = self.unit()
        self.assertEqual(status, "weak")
        self.assertIn("RUN-002 recorded no proof report for theorem total_correct", note)

    def test_theorems_edited_in_the_record_disagree_with_the_captured_report(self):
        self.plan()
        self.assertEqual(self.prove()[0], 0)
        self.falsify()
        self.cite()
        with vrecord.locked(self.out):
            record = vrecord.load(self.out)
            record["runs"][0]["proofs"]["theorems"][0]["axioms"] = ["propext"]
            vrecord.save(self.out, record)
        status, note = self.unit()
        self.assertNotEqual(status, "ok")
        self.assertIn("recorded theorems disagree with the captured proof report", note)

    def test_a_stale_or_malformed_report_is_a_capture_problem_and_only_unit_runs_take_one(self):
        self.plan()
        self.checker.write_text(CHECKER.replace('Path("out/proofs.json").write_text', 'print'))
        code, output = self.prove()
        self.assertIn("problem: proof report:", output)
        self.assertNotIn("proofs", vrecord.load(self.out)["runs"][0])
        code, output = fixtures.quiet(run_capture.main, str(self.out), "--level", "e2e", "--label",
                                      "head", "--junit", "out/junit.xml", "--proof-report", "out/proofs.json",
                                      "--", sys.executable, str(self.checker))
        self.assertEqual(code, 1)
        self.assertIn("--proof-report belongs to a unit run", output)
        self.assertEqual(json.loads((self.out / "verification.json").read_text())["runs"][1:], [])


if __name__ == "__main__":
    unittest.main()
