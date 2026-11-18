"""`contract_check.py --json`: the gate's verdicts and violations as one object for CI or a
reviewer's tooling, with the digest of the record it judged."""
import hashlib
import json
import unittest

import test_pipeline as fixtures
from test_pipeline import contract_check, quiet, render, vrecord


class GateJson(unittest.TestCase):
    """`contract_check.py --json`: the gate's result for CI or a reviewer's tooling."""

    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out

    def gate(self, *extra):
        code, output = quiet(contract_check.main, str(self.out), "--json", *extra)
        return code, json.loads(output)

    def test_a_passing_gate_reports_each_verdict_and_the_digest_it_judged(self):
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)
        quiet(render.main, str(self.out))
        code, report = self.gate()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["format"], "feature-verify-gate/1")
        self.assertTrue(report["ok"])
        self.assertEqual(report["violations"], [])
        self.assertEqual(report["record_sha256"],
                         hashlib.sha256((self.out / vrecord.RECORD).read_bytes()).hexdigest())
        self.assertEqual(report["verdicts"], {"Verified": 1})
        self.assertEqual(report["head"], vrecord.load(self.out)["meta"]["head"])
        [criterion] = report["criteria"]
        self.assertEqual((criterion["id"], criterion["declared"], criterion["computed"], criterion["effective"]),
                         ("AC-001", "Verified", "Verified", "Verified"))
        self.assertEqual(criterion["levels"]["unit"]["status"], "ok")

    def test_a_failing_gate_lists_the_same_violations_as_the_lines(self):
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion(verdict="Partial")[0], 0)
        code, report = self.gate("--no-render")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        lines = quiet(contract_check.main, str(self.out), "--no-render")[1].splitlines()
        self.assertEqual(["VIOLATION " + v for v in report["violations"]], lines)
        self.assertIn("AC-001 is Partial; name it in limitations or decisions", report["violations"])
        self.assertEqual(report["criteria"][0]["effective"], "Partial")
        self.assertEqual(report["criteria"][0]["computed"], "Verified")

    def test_an_unreadable_output_directory_exits_2_without_json(self):
        code, output = quiet(contract_check.main, str(self.fixture.scratch / "absent"), "--json")
        self.assertEqual(code, 2)
        self.assertIn("unreadable", output)



if __name__ == "__main__":
    unittest.main()
