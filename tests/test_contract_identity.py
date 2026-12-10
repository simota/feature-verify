"""Fixed contracts survive capture, merge, dry-run and persistence unchanged."""
import json
import itertools
from decimal import Decimal
import unittest

import test_pipeline as pipeline
import test_probes as probes

vrecord = pipeline.vrecord
LOW = 1.801439850948199e16
HIGH = 18014398509481992
MID = 18014398509481991
OPERATIONS = ("resend", "annotate", "preview", "binary_alias", "remove_limit", "atomic_refusal")
SEQUENCE_LENGTH = 3


class ContractTransactions(unittest.TestCase):
    def fixture(self, budget):
        fixture = probes.Probes()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.perf_criterion(budget)
        return fixture

    def capture(self, fixture, head, base):
        # These custom metrics are exact input data, not timing measurements.
        # Execute the probe and let the real recorder hash every completed run.
        fixture.probe.write_text(
            'import json\nfrom pathlib import Path\nPath("out").mkdir(exist_ok=True)\n'
            'head = Path("status.txt").read_text().strip() == "pass"\n'
            'Path("out/metrics.json").write_text(json.dumps({"cost": '
            + repr(head) + ' if head else ' + repr(base) + '}))\n')
        for label in ("base", "head"):
            code, message = fixture.timed(label)
            self.assertEqual(code, 0, message)
        code, message = fixture.cite("RUN-002")
        self.assertEqual(code, 0, message)
        self.assertEqual(vrecord.artifact_problems(fixture.out, vrecord.load(fixture.out)), {})

    def fragment(self, fixture, name, data):
        path = fixture.scratch / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    def test_numeric_reexpression_cannot_release_a_captured_failure(self):
        # Both absolute directions and relative budgets have the same numeric
        # contract. A one-off fix of the original limit example is insufficient.
        cases = (
            ("limit", "lower", LOW, HIGH, MID, MID),
            ("limit", "higher", HIGH, LOW, MID, MID),
            ("max_regression", "lower", LOW, HIGH, HIGH, 1),
            ("max_regression", "higher", LOW, HIGH, 1 - MID, 1),
        )
        for field, direction, before, after, head, base in cases:
            with self.subTest(field=field, direction=direction):
                rule = {"max_regression": 1, "direction": direction, field: before}
                fixture = self.fixture({"cost": rule})
                self.capture(fixture, head, base)
                self.assertEqual(fixture.evaluate()["computed"], "Failed")
                saved = (fixture.out / vrecord.RECORD).read_bytes()
                fragment = self.fragment(fixture, "change.json", {"criteria": [
                    {"id": "AC-001", "budget": {"cost": {**rule, field: after}}}]})
                for options in (("--dry-run",), ()):
                    code, message = pipeline.quiet(pipeline.record.main, "merge", str(fixture.out),
                                                   fragment, *options)
                    self.assertEqual(code, 1, message)
                    self.assertIn("budget is recorded and cannot change", message)
                    self.assertEqual((fixture.out / vrecord.RECORD).read_bytes(), saved)
                    self.assertEqual(fixture.evaluate()["computed"], "Failed")

    def test_later_fragment_rejection_rolls_back_earlier_changes(self):
        fixture = self.fixture({"cost": {"max_regression": 1, "limit": LOW}})
        before = (fixture.out / vrecord.RECORD).read_bytes()
        first = self.fragment(fixture, "first.json", {"decisions": ["Keep the original contract"]})
        second = self.fragment(fixture, "second.json", {"criteria": [{"id": "AC-001", "budget": {
            "cost": {"max_regression": 1, "limit": HIGH}}}]})
        for options in (("--dry-run",), ()):
            code, message = pipeline.quiet(pipeline.record.main, "merge", str(fixture.out),
                                           first, second, *options)
            self.assertEqual(code, 1, message)
            self.assertEqual((fixture.out / vrecord.RECORD).read_bytes(), before)
            self.assertEqual(vrecord.load(fixture.out)["decisions"], [])

    def test_equal_decimal_resend_and_dry_run_keep_the_verdict(self):
        fixture = self.fixture({"cost": {"max_regression": 0, "limit": 1}})
        self.capture(fixture, 1, 1)
        original = fixture.evaluate()
        self.assertEqual(original["computed"], "Verified")
        before = (fixture.out / vrecord.RECORD).read_bytes()
        fragment = self.fragment(fixture, "same.json", {"criteria": [{"id": "AC-001", "budget": {
            "cost": {"limit": 1.0, "max_regression": -0.0}}}], "decisions": ["Same decimal budget"]})
        code, message = pipeline.quiet(pipeline.record.main, "merge", str(fixture.out), fragment, "--dry-run")
        self.assertEqual(code, 0, message)
        self.assertEqual((fixture.out / vrecord.RECORD).read_bytes(), before)
        code, message = pipeline.quiet(pipeline.record.main, "merge", str(fixture.out), fragment)
        self.assertEqual(code, 0, message)
        loaded = vrecord.load(fixture.out)
        self.assertEqual(loaded["decisions"], ["Same decimal budget"])
        self.assertEqual(fixture.evaluate()["computed"], original["computed"])
        self.assertEqual(vrecord.artifact_problems(fixture.out, loaded), {})

    def test_all_three_step_sequences_preserve_the_fixed_budget(self):
        fixture = self.fixture({"cost": {"max_regression": 1, "limit": LOW}})
        path = fixture.out / vrecord.RECORD
        initial = path.read_bytes()
        decimal_limit = Decimal(str(LOW))
        for sequence in itertools.product(OPERATIONS, repeat=SEQUENCE_LENGTH):
            # Independent traces all start at the same persisted PLAN state.
            path.write_bytes(initial)
            decisions = []
            with self.subTest(sequence=sequence):
                for index, operation in enumerate(sequence):
                    saved = path.read_bytes()
                    fragments = []
                    options = ()
                    accepted = operation in ("resend", "annotate", "preview")
                    if operation in ("annotate", "preview", "atomic_refusal"):
                        marker = "step " + str(index)
                        fragments.append({"decisions": [marker]})
                        if operation == "annotate":
                            decisions.append(marker)
                        if operation == "preview":
                            options = ("--dry-run",)
                    if operation in ("resend", "binary_alias", "atomic_refusal", "remove_limit"):
                        rule = {"max_regression": 1}
                        if operation != "remove_limit":
                            rule["limit"] = int(decimal_limit) if operation == "resend" else HIGH
                        fragments.append({"criteria": [{"id": "AC-001", "budget": {"cost": rule}}]})
                    files = [self.fragment(fixture, "state-" + str(i) + ".json", data)
                             for i, data in enumerate(fragments)]
                    code, message = pipeline.quiet(pipeline.record.main, "merge", str(fixture.out),
                                                   *files, *options)
                    self.assertEqual(code, 0 if accepted else 1, (sequence, index, message))
                    if not accepted or options:
                        self.assertEqual(path.read_bytes(), saved, (sequence, index))
                    loaded = vrecord.load(fixture.out)
                    self.assertEqual(loaded["decisions"], decisions, (sequence, index))
                    rule = loaded["criteria"][0]["budget"]["cost"]
                    self.assertEqual(set(rule), {"max_regression", "limit"})
                    self.assertEqual(Decimal(str(rule["limit"])), decimal_limit, (sequence, index))
                    self.assertEqual(Decimal(str(rule["max_regression"])), Decimal(1))


if __name__ == "__main__":
    unittest.main()
