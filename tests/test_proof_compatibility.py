"""Proof auditing preserves unit statuses, evidence checks and error precedence."""
import json
import unittest

import test_hardening as hardening

vrecord = hardening.vrecord
STATEMENT = "The cart total equals the sum of its item prices"


class ProofCompatibility(unittest.TestCase):
    setUp = hardening.EvidenceGate.setUp
    add_run = hardening.EvidenceGate.add_run
    criterion = hardening.EvidenceGate.criterion
    result = hardening.EvidenceGate.result

    def report(self, run, name="total", statement=STATEMENT, axioms=None):
        path = self.out / "proof-report.json"
        path.write_text(json.dumps({"format": vrecord.PROOF_FORMAT, "checker": "lean4",
                                    "theorems": [{"name": name, "statement": statement,
                                                  "axioms": ["propext"] if axioms is None else axioms}]}), encoding="utf-8")
        artifact = vrecord.register_artifact(self.out, self.data, path, "other",
                                             run=run["id"], commit=run["commit"])
        run["proofs_artifact"] = artifact["id"]
        run["proofs"] = vrecord.parse_proofs(path)
        path.unlink()

    def audit(self, criterion, status=("ok", "passed"), invalid=None):
        runs = {r["id"]: r for r in self.data["runs"]}
        check = criterion["checks"][0]
        index = vrecord._CaseIndex(runs, {}, (check["test"],))
        return vrecord._proof_status(check, criterion, self.data, runs, invalid or {}, index, status)

    def test_ordinary_unit_checks_keep_their_status_without_proof_reports(self):
        count = 120
        xml = "<testsuite>" + "".join(
            f"<testcase classname='cart' name='item_{i}'/>" for i in range(count)) + "</testsuite>"
        first = self.add_run(xml=xml)
        self.add_run(xml=xml)
        criterion = self.criterion(first)
        criterion["checks"][0]["test"] = "cart::item_119"
        self.assertEqual(self.result()["computed"], "Verified")
        status = ("ok", "passed in RUN-001, RUN-002")
        self.assertEqual(self.audit(criterion, status), status)

    def test_an_unrelated_proof_run_does_not_make_an_ordinary_test_a_theorem(self):
        first = self.add_run()
        other = self.add_run(xml="<testsuite><testcase classname='proof' name='identity'/></testsuite>")
        self.report(other, "identity", "x equals x")
        criterion = self.criterion(first)
        self.assertEqual(self.result()["computed"], "Verified")
        self.assertEqual(self.audit(criterion), ("ok", "passed"))

    def test_an_undeclared_same_name_in_another_class_still_requires_a_statement(self):
        first = self.add_run()
        proof = self.add_run(xml="<testsuite><testcase classname='proof' name='total'/></testsuite>")
        self.report(proof)
        self.criterion(first)
        self.assertEqual(self.result()["checks"][0], (
            "weak", "theorem total has no declared statement; merge theorems in PLAN, before the first proof run"))

    def test_a_declared_theorem_still_names_the_first_head_without_a_report(self):
        first = self.add_run()
        second = self.add_run()
        proof = self.add_run()
        self.report(proof)
        self.criterion(proof, theorems={"total": STATEMENT})
        self.assertEqual(self.result()["checks"][0], (
            "weak", f"{first['id']} recorded no proof report for theorem total; capture it with --proof-report"))
        self.report(first)
        self.assertEqual(self.result()["checks"][0], (
            "weak", f"{second['id']} recorded no proof report for theorem total; capture it with --proof-report"))

    def test_a_declared_theorem_checks_a_reportless_same_name_in_another_class(self):
        first = self.add_run()
        self.report(first)
        other = self.add_run(xml="<testsuite><testcase classname='other' name='total'/></testsuite>")
        self.criterion(first, theorems={"total": STATEMENT})
        self.assertEqual(self.result()["checks"][0], (
            "weak", f"{other['id']} recorded no proof report for theorem total; capture it with --proof-report"))

    def test_missing_theorem_inside_a_report_keeps_its_exact_error(self):
        first = self.add_run()
        self.report(first, "other", "another statement")
        self.criterion(first, theorems={"total": STATEMENT})
        self.assertEqual(self.result()["checks"][0], ("weak", "RUN-001's proof report has no theorem total"))

    def test_invalid_dirty_old_and_base_runs_do_not_create_an_undeclared_theorem(self):
        first = self.add_run()
        candidates = [self.add_run() for _ in range(3)] + [self.add_run(label="base")]
        for run in candidates:
            self.report(run)
        candidates[0]["dirty"] = True
        candidates[1]["commit"] = "c" * 40
        criterion = self.criterion(first)
        self.assertEqual(self.audit(criterion, invalid={candidates[2]["id"]: "unusable evidence"}),
                         ("ok", "passed"))

    def test_failed_and_missing_check_statuses_take_precedence_over_proof_auditing(self):
        first = self.add_run()
        self.report(first)
        criterion = self.criterion(first)
        for status in (("failed", "the cited test failed"), ("missing", "the cited case is ambiguous")):
            with self.subTest(status=status):
                self.assertEqual(self.audit(criterion, status), status)

    def test_ordinary_weak_status_is_unchanged(self):
        first = self.add_run()
        criterion = self.criterion(first)
        status = ("weak", "the test was never shown to fail without the feature")
        self.assertEqual(self.audit(criterion, status), status)

    def test_the_next_evaluation_sees_a_new_proof_report(self):
        first = self.add_run()
        self.criterion(first)
        self.assertEqual(self.result()["computed"], "Verified")
        self.report(first)
        result = self.result()
        self.assertEqual(result["computed"], "Unverified")
        self.assertEqual(result["checks"][0], (
            "weak", "theorem total has no declared statement; merge theorems in PLAN, before the first proof run"))

    def test_undeclared_proof_keeps_later_tampered_evidence_invalid(self):
        first = self.add_run()
        self.report(first)
        later_proof = self.add_run()
        self.report(later_proof)
        later_junit = self.add_run()
        self.criterion(first)
        artifacts = {artifact["id"]: artifact for artifact in self.data["artifacts"]}
        damaged = {later_proof["id"]: later_proof["proofs_artifact"],
                   later_junit["id"]: later_junit["junit_artifact"]}
        for artifact_id in damaged.values():
            path = self.out / artifacts[artifact_id]["path"]
            # Harmless trailing whitespace still changes captured evidence.
            # An undeclared theorem does not excuse damage to later evidence.
            path.write_bytes(path.read_bytes() + b"\n")
        evaluated, broken, invalid = vrecord.evaluate_all(self.out, self.data)
        self.assertEqual(evaluated["AC-001"]["checks"][0], (
            "weak", "theorem total has no declared statement; merge theorems in PLAN, before the first proof run"))
        self.assertEqual(set(broken), set(damaged.values()))
        self.assertEqual(set(invalid), set(damaged))
        for run_id, artifact_id in damaged.items():
            self.assertEqual(invalid[run_id], broken[artifact_id])
        self.assertNotIn(first["id"], invalid)

    def test_declared_audit_keeps_head_and_statement_before_axiom_error_order(self):
        first = self.add_run()
        self.report(first)
        wrong_statement = self.add_run()
        self.report(wrong_statement, statement="A different proposition", axioms=["sorryAx"])
        wrong_axiom = self.add_run()
        self.report(wrong_axiom, axioms=["sorryAx"])
        self.criterion(first, theorems={"total": STATEMENT})
        self.assertEqual(self.result()["checks"][0], (
            "weak", f"theorem total in {wrong_statement['id']} states 'A different proposition', not the declared statement"))
        # The first head is valid in both orders. The next problematic head,
        # rather than the cited run or sorted run ID, determines the message.
        self.data["runs"] = [first, wrong_axiom, wrong_statement]
        self.assertEqual(self.result()["checks"][0], (
            "weak", f"theorem total in {wrong_axiom['id']} depends on sorryAx: not a proof "
                    "(allowed for lean4: propext, Classical.choice, Quot.sound)"))


if __name__ == "__main__":
    unittest.main()
