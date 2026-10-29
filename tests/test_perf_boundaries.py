"""Budget boundaries must not acquire or lose a regression through float rounding."""
import json
import math
import sys
import unittest

import test_pipeline as fixtures


class PerformanceBoundaries(unittest.TestCase):
    def result(self, head, base, budget, direction="lower"):
        return fixtures.vrecord.perf_metric(
            "cost", {"max_regression": budget, "direction": direction}, head, base)

    def test_a_regression_exactly_at_the_decimal_budget_is_allowed(self):
        for head, base, budget, direction in (
                (11, 10, 0.1, "lower"), (21, 20, 0.05, "lower"),
                (13, 10, 0.3, "lower"), (0.11, 0.1, 0.1, "lower"),
                (0.13, 0.1, 0.3, "lower"), (7, 10, 0.3, "higher"),
                (0.7, 1, 0.3, "higher")):
            for repeats in (5, 6):
                with self.subTest(head=head, base=base, budget=budget, direction=direction, repeats=repeats):
                    status, note, _ = self.result([head] * repeats, [base] * repeats, budget, direction)
                    self.assertEqual(status, "ok", note)

    def test_a_regression_just_beyond_the_budget_still_fails(self):
        for head, base, budget, direction in (
                (math.nextafter(11.0, math.inf), 10, 0.1, "lower"),
                (math.nextafter(7.0, -math.inf), 10, 0.3, "higher"),
                (math.nextafter(1.0, math.inf), 1, 0, "lower")):
            with self.subTest(head=head, base=base, budget=budget, direction=direction):
                status, note, _ = self.result([head] * 5, [base] * 5, budget, direction)
                self.assertEqual(status, "failed", note)

    def test_large_integer_regressions_are_not_rounded_away(self):
        base = 2 ** 53
        for repeats in (5, 6):
            for head, direction in ((base + 1, "lower"), (base - 1, "higher")):
                with self.subTest(repeats=repeats, direction=direction):
                    status, note, _ = self.result([head] * repeats, [base] * repeats, 0, direction)
                    self.assertEqual(status, "failed", note)

    def test_a_derived_metric_keeps_its_regression_until_the_budget_is_compared(self):
        rule = {"derive": "bytes / wall_s", "max_regression": 0}
        base = [{"wall_s": 1, "metrics": {"bytes": 2 ** 53}}] * 5
        head = [{"wall_s": 1, "metrics": {"bytes": 2 ** 53 + 1}}] * 5
        status, note, detail = fixtures.vrecord.perf_metric(
            "rate", rule, fixtures.vrecord.metric_values(head, "rate", rule),
            fixtures.vrecord.metric_values(base, "rate", rule))
        self.assertEqual(status, "failed", note)
        json.dumps(detail, allow_nan=False)  # Internal exact values never leak into report data.

    def test_derived_limits_and_relative_budgets_use_the_same_decimal_values(self):
        for numerator, denominator, limit in ((1, 10, 0.1), (3, 10, 0.3), (10 ** 308, 1, 1e308)):
            for direction in ("lower", "higher"):
                with self.subTest(numerator=numerator, denominator=denominator, direction=direction):
                    rule = {"derive": "rows / wall_s", "max_regression": 0,
                            "direction": direction, "limit": limit}
                    samples = [{"wall_s": denominator, "metrics": {"rows": numerator}}] * 5
                    values = fixtures.vrecord.metric_values(samples, "rate", rule)
                    status, note, detail = fixtures.vrecord.perf_metric("rate", rule, values, values)
                    self.assertEqual(status, "ok", note)
                    json.dumps(detail, allow_nan=False)

    def test_derived_absolute_limit_detects_a_difference_that_float_division_erases(self):
        rule = {"derive": "bytes / wall_s", "max_regression": 0.1, "limit": 2 ** 53}
        samples = [{"wall_s": 1, "metrics": {"bytes": 2 ** 53 + 1}}] * 5
        values = fixtures.vrecord.metric_values(samples, "rate", rule)
        status, note, detail = fixtures.vrecord.perf_metric("rate", rule, values, [None] * 5)
        self.assertEqual(status, "failed", note)
        self.assertIn("past the limit", note)
        json.dumps(detail, allow_nan=False)

    def test_a_derived_value_just_past_the_supported_range_is_not_rounded_back_into_it(self):
        maximum = int(sys.float_info.max)
        rule = {"derive": "rows / wall_s", "max_regression": 0}
        samples = [{"wall_s": 0.5, "metrics": {"rows": maximum // 2 + 1}}] * 5
        values = fixtures.vrecord.metric_values(samples, "rate", rule)
        self.assertEqual(values, [None] * 5)
        status, note, detail = fixtures.vrecord.perf_metric("rate", rule, values, values)
        self.assertEqual(status, "weak", note)
        json.dumps(detail, allow_nan=False)

    def test_base_spread_equal_to_budget_is_not_noise_beyond_it(self):
        for base, budget in (([0.27, 0.27, 0.3, 0.3, 0.3], 0.1),
                             ([0.1, 0.1, 0.3, 0.4, 0.4], 1)):
            with self.subTest(base=base, budget=budget):
                status, note, _ = self.result([0.3] * 5, base, budget)
                self.assertEqual(status, "ok", note)

    def test_a_regression_at_the_noisy_base_boundary_is_inconclusive(self):
        status, note, _ = self.result([7] * 5, [3, 3, 4, 5, 5], 0.25)
        self.assertEqual(status, "weak", note)


if __name__ == "__main__":
    unittest.main()
