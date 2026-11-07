"""`record.py merge --dry-run` and the effect every merge prints.

A merge cannot be taken back: statements, expectations and budgets are frozen, levels only grow and
a failure stays cited. The dry run lets an agent see a fragment's refusal or its effect on the
verdicts and the gate before anything is written; text that would leave the gate failed for good is
refused while it can still be reworded.
"""
import json
import time
import unittest

import test_pipeline as fixtures
from test_pipeline import EXPECTED, quiet, record, vrecord


class MergePreview(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out, self.scratch, self.repo = self.fixture.out, self.fixture.scratch, self.fixture.repo
        self.full_run, self.merge = self.fixture.full_run, self.fixture.merge
        self.merge_criterion, self.criterion = self.fixture.merge_criterion, self.fixture.criterion

    def dry_run(self, fragment):
        path = self.scratch / f"frag-{time.time_ns()}.json"
        path.write_text(json.dumps(fragment))
        return quiet(record.main, "merge", str(self.out), str(path), "--dry-run")

    def recorded(self):
        return (self.out / vrecord.RECORD).read_bytes()

    def test_a_dry_run_writes_nothing_and_shows_the_effect(self):
        self.full_run()
        plan = {"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                              "levels": ["unit", "e2e", "visual", "video"], "expected": EXPECTED}]}
        before = self.recorded()
        code, output = self.dry_run(plan)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.recorded(), before)
        self.assertIn("dry run: 1 fragment(s) would merge", output)
        self.assertIn("nothing was written", output)
        self.assertIn("AC-001 (new) Unverified · unit missing (no evidence cited)", output)
        self.assertIn("  + AC-001 has no declared verdict", output)
        # The real merge prints the same effect, then saves.
        code, merged = self.merge(plan)
        self.assertEqual(code, 0, merged)
        self.assertNotEqual(self.recorded(), before)
        self.assertIn("AC-001 (new) Unverified", merged)

    def test_the_effect_names_verdict_moves_and_resolved_violations(self):
        self.full_run()
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                                                   "levels": ["unit", "e2e", "visual", "video"],
                                                   "expected": EXPECTED}]})[0], 0)
        before = self.recorded()
        code, output = self.dry_run({"criteria": [self.criterion()],
                                     "limitations": ["AC-001 (Partial): e2e needs two passing runs"]})
        self.assertEqual(code, 0, output)
        self.assertEqual(self.recorded(), before)
        self.assertIn("AC-001 Unverified → Verified · unit ok · e2e ok · visual ok · video ok", output)
        self.assertIn("  − AC-001 has no declared verdict", output)
        self.assertIn("  − no reviewed visual evidence", output)

    def test_a_refused_dry_run_says_why_like_a_merge(self):
        self.full_run()
        self.assertEqual(self.merge_criterion()[0], 0)
        before = self.recorded()
        code, output = self.dry_run({"criteria": [{"id": "AC-001", "statement": "Another statement"}]})
        self.assertEqual(code, 1, output)
        self.assertIn("statement is recorded and cannot change", output)
        self.assertNotIn("dry run:", output)
        self.assertEqual(self.recorded(), before)

    def test_frozen_text_that_would_leak_into_the_summary_is_refused(self):
        repo = str(self.repo)
        for fragment, field in (
                ({"id": "AC-001", "statement": f"The cart in {repo} shows the total", "levels": ["unit"]},
                 "statement"),
                ({"id": "AC-001", "statement": "The cart shows the total", "levels": ["unit", "visual"],
                  "expected": {"visual": "total 1,200 as in ART-003"}}, "expected[visual]")):
            before = self.recorded()
            for merge in (self.dry_run, self.merge):
                code, output = merge({"criteria": [fragment]})
                self.assertEqual(code, 1, output)
                self.assertIn(f"AC-001: {field} would show a client", output)
                self.assertIn("reword it before merging", output)
                self.assertEqual(self.recorded(), before)

    def test_mutable_text_that_leaks_is_merged_and_shown_as_a_gate_violation(self):
        # The feature line can still be corrected by a later merge, so it is not refused; the effect says so.
        code, output = self.merge({"meta": {"feature": f"cart total in {self.repo}"}})
        self.assertEqual(code, 0, output)
        self.assertIn("  + summary.html would expose a local path in meta feature", output)
        code, output = self.merge({"meta": {"feature": "cart total"}})
        self.assertEqual(code, 0, output)
        self.assertIn("  − summary.html would expose a local path in meta feature", output)


if __name__ == "__main__":
    unittest.main()
