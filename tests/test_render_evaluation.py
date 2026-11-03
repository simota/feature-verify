"""A report reuses one evidence evaluation without retaining it across renders."""
import os
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_erd
import test_scenarios

import erd
import render
import scenarios
import vrecord


class ScenarioRender(unittest.TestCase):
    def setUp(self):
        self.fixture = test_scenarios.Scenarios()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.complete()
        self.out = self.fixture.out

    def test_one_scenario_evaluation_preserves_the_gate_and_rendered_verdicts(self):
        record = vrecord.load(self.out)
        expected, broken, _ = vrecord.evaluate_all(self.out, record)
        expected_gate = list(render.record_violations(record, expected, broken, out=self.out))
        with mock.patch.object(scenarios, "evaluate_use_cases", wraps=scenarios.evaluate_use_cases) as evaluated, \
                mock.patch.object(render, "hero", wraps=render.hero) as hero:
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        self.assertEqual(evaluated.call_count, 1)
        self.assertEqual(hero.call_args.args[1], expected)
        self.assertEqual(hero.call_args.args[5], expected_gate)
        self.assertIn('id="UC-001"', (self.out / "dashboard.html").read_text())

    def test_required_use_cases_still_cap_verdicts_when_no_plan_is_present(self):
        record = vrecord.load(self.out)
        record["use_cases"] = []
        self.assertTrue(record["meta"]["require_use_cases"])
        vrecord.save(self.out, record)
        raw = vrecord.evaluate_all(self.out, record, include_use_cases=False)[0]
        expected = vrecord.evaluate_all(self.out, record)[0]
        self.assertEqual(raw["AC-001"]["effective"], "Verified")
        self.assertEqual(expected["AC-001"]["effective"], "Partial")
        with mock.patch.object(render, "hero", wraps=render.hero) as hero:
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        self.assertEqual(hero.call_args.args[1], expected)
        self.assertIn("no use-case plans recorded", (self.out / "dashboard.html").read_text())

    def test_a_plan_with_no_known_criterion_still_has_a_report_section(self):
        record = vrecord.load(self.out)
        record["criteria"] = []
        vrecord.save(self.out, record)
        with mock.patch.object(scenarios, "evaluate_use_cases", wraps=scenarios.evaluate_use_cases) as evaluated:
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        self.assertEqual(evaluated.call_count, 1)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn('id="UC-001"', page)
        self.assertIn("unknown criterion AC-001", page)


class SchemaRender(unittest.TestCase):
    def setUp(self):
        self.fixture = test_erd.SnapshotCapture()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        for label in ("head", "base"):
            code, message = self.fixture.dump(label)
            self.assertEqual(code, 0, message)
        self.out = self.fixture.out

    def test_one_snapshot_read_serves_the_gate_navigation_and_diagrams(self):
        with mock.patch.object(erd, "snapshots", wraps=erd.snapshots) as snapshots:
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        self.assertEqual(snapshots.call_count, 1)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn('href="#schema"', page)
        self.assertIn('id="schema-orders"', page)
        self.assertEqual(page.count('<svg class="erd-svg"'), 2)
        self.assertIn("orders.amount: type: integer → bigint", page)

    def test_the_next_render_detects_same_size_and_mtime_schema_tampering(self):
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        artifact = next(a for a in record["artifacts"] if a["kind"] == "output"
                        and a["commit"] == record["meta"]["head"])
        path = self.out / artifact["path"]
        before = path.stat()
        original = path.read_bytes()
        changed = original.replace(b"bigint", b"sneaky")
        self.assertNotEqual(original, changed)
        self.assertEqual(len(original), len(changed))
        path.write_bytes(changed)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("no longer matches its captured SHA-256", page)
        self.assertIn("schema snapshot of orders has no after pair", page)
        self.assertEqual(page.count('<svg class="erd-svg"'), 1)
        self.assertNotIn("orders.amount: type: integer → bigint", page)


if __name__ == "__main__":
    unittest.main()
