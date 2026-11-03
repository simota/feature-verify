"""Large suites keep their exact evidence semantics without rescanning every case per check."""
import copy
import os
import unittest
from unittest import mock

import test_hardening as hardening
import test_pipeline as fixtures

vrecord = fixtures.vrecord


class IndexedChecks(unittest.TestCase):
    setUp = hardening.EvidenceGate.setUp
    add_run = hardening.EvidenceGate.add_run
    criterion = hardening.EvidenceGate.criterion
    result = hardening.EvidenceGate.result

    def test_sparse_checks_normalize_only_relevant_captured_cases(self):
        count, checks = 200, 60

        def xml(failed=False):
            return "<testsuite>" + "".join(
                f"<testcase classname='cart' name='total_{i}' file='tests/cart_{i}.py'>"
                + ("<failure message='total missing'/>" if failed else "") + "</testcase>"
                for i in range(count)) + "</testsuite>"

        head = self.add_run(level="e2e", xml=xml())
        self.add_run(level="e2e", xml=xml())
        self.add_run(level="e2e", label="base", failed=True, xml=xml(True))
        self.data["criteria"] = [
            {"id": f"AC-{i + 1:03d}", "statement": f"total {i} is correct", "levels": ["e2e"],
             "checks": [{"run": head["id"], "test": f"cart::total_{i}", "level": "e2e", "proof": True}],
             "verdict": "Verified"}
            for i in range(checks)]
        with mock.patch.object(vrecord, "case_identity", wraps=vrecord.case_identity) as identities:
            evaluation, broken, invalid = vrecord.evaluate_all(self.out, self.data)
        self.assertEqual(broken, {})
        self.assertEqual(invalid, {})
        self.assertEqual(len(evaluation), checks)
        for result in evaluation.values():
            self.assertEqual(result["computed"], "Verified", result)
            self.assertEqual(result["falsified"], [True])
            self.assertEqual(result["before"], [[("RUN-003", "failed")]])
        # A work-count bound is stable across machines: unrelated suite cases need no
        # identity normalization, even though their captured XML is still checked.
        self.assertLessEqual(identities.call_count, checks * len(self.data["runs"]))

    def test_duplicate_selector_spellings_do_not_make_one_case_ambiguous(self):
        head = self.add_run(xml="<testsuite><testcase classname='cart' name='total' file='cart'/></testsuite>")
        self.criterion(head)
        self.assertEqual(self.result()["computed"], "Verified")
        self.assertIs(vrecord.find_case(head, "cart::total"), head["junit"]["cases"][0])

    def test_identical_duplicate_cases_remain_ambiguous(self):
        case = "<testcase classname='cart' name='total' file='cart'/>"
        head = self.add_run(xml=f"<testsuite>{case}{case}</testsuite>")
        self.criterion(head)
        result = self.result()
        self.assertEqual(result["computed"], "Unverified")
        self.assertIn("matches 2 cases", result["checks"][0][1])
        self.assertIsNone(vrecord.find_case(head, "cart::total"))

    def test_raw_path_selectors_share_normalized_repeat_and_base_identities(self):
        def xml(path, failed=False):
            return (f"<testsuite><testcase classname='cart' name='total' file='{path}'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")

        head = self.add_run(level="e2e", xml=xml("./tests//cart.py"))
        self.add_run(level="e2e", xml=xml("tests/cart.py"))
        self.add_run(level="e2e", label="base", failed=True, xml=xml(self.out / "tests/cart.py", True))
        self.criterion(head, proof=True)["checks"][0]["test"] = "./tests//cart.py::total"
        result = self.result()
        self.assertEqual(result["computed"], "Verified", result)
        self.assertEqual(result["before"], [[("RUN-003", "failed")]])

    def test_raw_path_selector_keeps_aliased_duplicate_repeat_ambiguous(self):
        absolute = str(self.out / "tests/cart.py")
        head = self.add_run(level="e2e", xml=(
            f"<testsuite><testcase classname='cart' name='total' file='{absolute}'/></testsuite>"))
        repeat = self.add_run(level="e2e", xml=(
            "<testsuite><testcase classname='cart' name='total' file='./tests//cart.py'/>"
            "<testcase classname='cart' name='total' file='tests/cart.py'/></testsuite>"))
        self.criterion(head)["checks"][0]["test"] = absolute + "::total"
        # Neither raw spelling matches the citation, but both normalize to its identity.
        self.assertIsNone(vrecord.find_case(repeat, absolute + "::total"))
        result = self.result()
        self.assertEqual(result["computed"], "Unverified", result)
        self.assertIn("ambiguous in " + repeat["id"], result["checks"][0][1])

    def test_raw_path_selector_counts_uncited_failure_in_another_checkout(self):
        def xml(root, failed=False):
            return (f"<testsuite><testcase classname='cart' name='total' file='{root}/tests/cart.py'>"
                    + ("<failure/>" if failed else "") + "</testcase></testsuite>")

        head_root, repeat_root, base_root = (self.out / name for name in ("head", "repeat", "base"))
        head = self.add_run(level="e2e", cwd=str(head_root), xml=xml(head_root))
        self.add_run(level="e2e", cwd=str(repeat_root), xml=xml(repeat_root))
        self.add_run(level="e2e", label="base", cwd=str(base_root), failed=True, xml=xml(base_root, True))
        selector = str(head_root / "tests/cart.py") + "::total"
        self.criterion(head, proof=True)["checks"][0]["test"] = selector
        before = self.result()
        self.assertEqual(before["computed"], "Verified", before)
        self.assertEqual(before["before"], [[("RUN-003", "failed")]])

        failed = self.add_run(level="e2e", cwd=str(repeat_root), failed=True, xml=xml(repeat_root, True))
        self.assertIsNone(vrecord.find_case(failed, selector))
        after = self.result()
        self.assertEqual(after["computed"], "Failed", after)
        self.assertIn(failed["id"], after["checks"][0][1])

    def test_unknown_selector_needs_no_case_normalization(self):
        head = self.add_run()
        self.criterion(head)["checks"][0]["test"] = "cart::missing"
        with mock.patch.object(vrecord, "case_identity", wraps=vrecord.case_identity) as identities:
            result = self.result()
        self.assertEqual(result["computed"], "Unverified", result)
        self.assertIn("not in", result["checks"][0][1])
        identities.assert_not_called()

    def test_index_sees_suite_and_message_restored_from_legacy_junit(self):
        xml = "<testsuite hostname='chromium'><testcase classname='cart' name='total'>{}</testcase></testsuite>"
        head = self.add_run(level="e2e", xml=xml.format(""))
        repeat = self.add_run(level="e2e", xml=xml.format(""))
        base = self.add_run(level="e2e", label="base", failed=True, xml=xml.format("<failure message='missing'/>"))
        for run in (head, repeat, base):
            run["junit"] = vrecord.without_fields(run["junit"], ("message", "suite"))
        self.criterion(head, proof=True)["checks"][0]["test"] = "chromium::cart::total"
        result = self.result()
        self.assertEqual(result["computed"], "Verified", result)
        self.assertIn("(missing)", result["checks"][0][1])

    def test_new_head_failure_is_not_hidden_by_a_previous_evaluation(self):
        head = self.add_run()
        self.criterion(head)
        self.assertEqual(self.result()["computed"], "Verified")
        failed = self.add_run(failed=True)
        result = self.result()
        self.assertEqual(result["computed"], "Failed")
        self.assertIn(failed["id"], result["checks"][0][1])
        # The uncited failure still counts when the cited run itself cannot be found.
        self.data["criteria"][0]["checks"][0]["run"] = "RUN-999"
        self.assertEqual(self.result()["computed"], "Failed")
        clean = [head, failed]
        self.assertEqual(vrecord.failure_named_by_selector("cart::total", clean), [failed["id"]])

    def test_equal_length_tampering_is_rechecked_between_evaluations(self):
        head = self.add_run(xml=(
            "<testsuite><testcase classname='cart' name='total'/>"
            "<testcase classname='cart' name='other'/></testsuite>"))
        self.criterion(head)
        self.assertEqual(self.result()["computed"], "Verified")
        artifact = next(a for a in self.data["artifacts"] if a["id"] == head["junit_artifact"])
        path = self.out / artifact["path"]
        stat = path.stat()
        # Even a case excluded from the sparse index remains part of the hashed evidence.
        path.write_bytes(path.read_bytes().replace(b"other", b"rogue"))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        evaluation, broken, invalid = vrecord.evaluate_all(self.out, copy.deepcopy(self.data))
        self.assertIn(artifact["id"], broken)
        self.assertIn(head["id"], invalid)
        self.assertEqual(evaluation["AC-001"]["computed"], "Unverified")


if __name__ == "__main__":
    unittest.main()
