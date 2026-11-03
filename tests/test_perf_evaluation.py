"""Perf comparisons avoid repeated statistics without weakening incomplete evidence."""
import json
import unittest
from unittest import mock

import test_pipeline as fixtures

vrecord = fixtures.vrecord


def perf_run(identifier, label, costs, host="one"):
    return {"id": identifier, "label": label, "level": "perf", "commit": label,
            "dirty": False, "command": ["probe"], "cwd_in_repo": ".", "host": {"node": host},
            "samples": [{"wall_s": 1, "metrics": {} if cost is None else {"cost": cost}}
                        for cost in costs]}


class PerformanceEvaluation(unittest.TestCase):
    def evaluate(self, runs, budget=None, cited="RUN-002", invalid=None):
        details = []
        result = vrecord._perf_status(
            {"run": cited, "level": "perf"},
            {"budget": budget or {"cost": {"max_regression": 0.1}}},
            {"meta": {"head": "head", "base": "base"}},
            {run["id"]: run for run in runs}, invalid or {}, details)
        json.dumps(details, allow_nan=False)
        return result, details

    def expected_metric(self, name, rule, head, base, head_ids=None, base_ids=None):
        status, note, detail = vrecord.perf_metric(name, rule, head, base)
        detail.update(status=status, note=note, head_runs=head_ids or ["RUN-002"],
                      base_runs=base_ids or ["RUN-001"])
        return (status, note), detail

    def test_complete_metrics_keep_their_details_with_one_statistics_pass_each(self):
        runs = [perf_run("RUN-001", "base", [10] * 5), perf_run("RUN-002", "head", [11] * 5)]
        budget = {"wall_s": {"max_regression": 0.1}, "cost": {"max_regression": 0.1},
                  "cost_per_s": {"max_regression": 0.1, "derive": "cost / wall_s"}}
        expected = [self.expected_metric(name, rule, [1 if name == "wall_s" else 11] * 5,
                                         [1 if name == "wall_s" else 10] * 5)
                    for name, rule in budget.items()]
        with mock.patch.object(vrecord, "perf_statistics", wraps=vrecord.perf_statistics) as statistics:
            result, details = self.evaluate(runs, budget)
        self.assertEqual(statistics.call_count, len(budget))
        self.assertEqual(result, ("ok", "; ".join(item[0][1] for item in expected)))
        self.assertEqual(details, [item[1] for item in expected])

    def test_complete_but_noisy_or_zero_base_comparisons_stay_weak(self):
        for base, head, reason in (([1, 1, 10, 20, 20], [10] * 5, "base varies"),
                                   ([0] * 5, [1] * 5, "base median is 0")):
            with self.subTest(base=base):
                runs = [perf_run("RUN-001", "base", base), perf_run("RUN-002", "head", head)]
                result, details = self.evaluate(runs)
                expected, detail = self.expected_metric("cost", {"max_regression": 0.1}, head, base)
                self.assertEqual(result, expected)
                self.assertEqual(details, [detail])
                self.assertEqual(result[0], "weak")
                self.assertIn(reason, result[1])

    def test_incomparable_runs_cannot_hide_a_regression_in_one_complete_group(self):
        for extra in (
                [perf_run("RUN-003", "head", [1] * 5, "two"),
                 perf_run("RUN-004", "base", [100] * 5, "two")],
                [perf_run("RUN-003", "head", [None] * 5),
                 perf_run("RUN-004", "base", [None] * 5)]):
            for name, rule in (("cost", {"max_regression": 0.1}),
                               ("rate", {"max_regression": 0.1, "derive": "cost / wall_s"})):
                with self.subTest(host=extra[0]["host"], metric=name):
                    runs = [perf_run("RUN-001", "base", [10] * 5),
                            perf_run("RUN-002", "head", [20] * 5), *extra]
                    result, details = self.evaluate(runs, {name: rule})
                    (_, note), detail = self.expected_metric(name, rule, [20] * 5, [10] * 5)
                    note += " (in RUN-002, RUN-001, timed on one machine)"
                    detail.update(note=note)
                    self.assertEqual(result, ("failed", note))
                    self.assertEqual(details, [detail])

    def test_a_partially_measured_run_is_kept_when_it_could_contradict_a_regression(self):
        runs = [perf_run("RUN-001", "base", [10] * 5), perf_run("RUN-002", "head", [20] * 5),
                perf_run("RUN-003", "head", [None, 1, 1, 1, 1])]
        result, details = self.evaluate(runs, {"rate": {"max_regression": 0.1,
                                                       "derive": "cost / wall_s"}})
        self.assertEqual(result[0], "weak")
        self.assertIn("a sample has no value", result[1])
        self.assertEqual(details[0]["head"], [20] * 5 + [None, 1, 1, 1, 1])
        self.assertEqual(details[0]["head_runs"], ["RUN-002", "RUN-003"])
        self.assertEqual(details[0]["status"], "weak")

    def test_a_derived_metric_missing_from_division_by_zero_still_uses_the_subset(self):
        missing = perf_run("RUN-003", "head", [1] * 5)
        for sample in missing["samples"]:
            sample["wall_s"] = 0
        runs = [perf_run("RUN-001", "base", [10] * 5), perf_run("RUN-002", "head", [20] * 5), missing]
        result, details = self.evaluate(runs, {"rate": {"max_regression": 0.1,
                                                       "derive": "cost / wall_s"}})
        self.assertEqual(result[0], "failed")
        self.assertIn("timed on one machine", result[1])
        self.assertEqual(details[0]["head"], [20] * 5)
        self.assertEqual(details[0]["head_runs"], ["RUN-002"])

    def test_an_absolute_failure_survives_missing_values_and_no_comparable_base(self):
        runs = [perf_run("RUN-002", "head", [None, 20])]
        result, details = self.evaluate(runs, {"cost": {"max_regression": 0.1, "limit": 15}})
        self.assertEqual(result, ("failed", "cost: the worst head sample 20 is past the limit 15"))
        self.assertEqual(details[0]["head"], [None, 20])
        self.assertEqual(details[0]["base"], [])
        self.assertEqual(details[0]["status"], "failed")

    def test_invalid_repetitions_do_not_dilute_a_failure_but_still_prevent_a_pass(self):
        for cost, expected in ((20, "failed"), (10, "weak")):
            with self.subTest(cost=cost):
                runs = [perf_run("RUN-001", "base", [10] * 5),
                        perf_run("RUN-002", "head", [cost] * 5),
                        perf_run("RUN-003", "head", [0] * 10, "two")]
                result, details = self.evaluate(runs, invalid={"RUN-003": "RUN-003 samples were changed"})
                self.assertEqual(result[0], expected)
                self.assertEqual(details[0]["head_runs"], ["RUN-002"])
                self.assertEqual(details[0]["head"], [cost] * 5)
                self.assertIn("worse than the budget" if expected == "failed" else "samples were changed",
                              result[1])

    def test_citing_a_base_or_dirty_run_does_not_hide_an_intact_failure(self):
        for cited in ("RUN-001", "RUN-003"):
            for cost, expected in ((20, "failed"), (10, "weak")):
                with self.subTest(cited=cited, cost=cost):
                    dirty = perf_run("RUN-003", "head", [0] * 10)
                    dirty["dirty"] = True
                    runs = [perf_run("RUN-001", "base", [10] * 5),
                            perf_run("RUN-002", "head", [cost] * 5), dirty]
                    result, details = self.evaluate(runs, cited=cited)
                    self.assertEqual(result[0], expected)
                    self.assertEqual(details[0]["head_runs"], ["RUN-002"])
                    self.assertIn("worse than the budget" if expected == "failed" else "not a clean run",
                                  result[1])


if __name__ == "__main__":
    unittest.main()
