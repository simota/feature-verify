"""A fixed performance budget keeps its decimal meaning across JSON spellings.

The oracle uses Decimal equality, independently of the evaluator's Fraction
arithmetic. This is a deterministic finite input campaign, not a proof over all
binary64 values. ``generation_metadata`` describes the exact campaign for an
external evidence runner without requiring a new test dependency.
"""
import copy
from decimal import Decimal
import hashlib
import json
import math
import random
import struct
import sys
import unittest

import test_pipeline as fixtures

record = fixtures.record
vrecord = fixtures.vrecord

SEED = 20261204
BOUNDARY_STEPS = 32
RANDOM_CASES = 1024


def number_cases(seed=SEED, boundary_steps=BOUNDARY_STEPS, random_cases=RANDOM_CASES):
    """Visit exponents 0..1023 at 2**e and the next 31 finite neighbours.

    Pair each float with its binary integer value. The additional random inputs
    are uniformly drawn 64-bit patterns, rejecting only NaN and infinity, which
    the record format itself refuses. Explicit edges cover signed zeros,
    subnormals, the smallest normal and the largest finite float.
    """
    for exponent in range(1024):
        value = math.ldexp(1.0, exponent)
        for step in range(boundary_steps):
            yield {"kind": "exponent_boundary", "exponent": exponent, "step": step,
                   "left": value, "right": int(value)}
            value = math.nextafter(value, math.inf)
    edges = (0.0, -0.0, math.nextafter(0.0, math.inf), -math.nextafter(0.0, math.inf),
             sys.float_info.min, -sys.float_info.min,
             math.nextafter(sys.float_info.min, 0.0), -math.nextafter(sys.float_info.min, 0.0),
             sys.float_info.max, -sys.float_info.max)
    for index, value in enumerate(edges):
        yield {"kind": "ieee_edge", "index": index, "left": value, "right": int(value)}
    rng = random.Random(seed)
    accepted = 0
    draws = 0
    while accepted < random_cases:
        bits = rng.getrandbits(64)
        draws += 1
        value = struct.unpack(">d", bits.to_bytes(8, "big"))[0]
        if not math.isfinite(value):
            continue
        yield {"kind": "random_binary64", "seed": seed, "index": accepted,
               "draw": draws, "bits": f"{bits:016x}", "left": value, "right": int(value)}
        accepted += 1


def decimal_equal(left, right):
    # Decimal comparison is exact and independent of the ambient precision.
    return Decimal(str(left)) == Decimal(str(right))


def generation_metadata(seed=SEED, boundary_steps=BOUNDARY_STEPS, random_cases=RANDOM_CASES):
    digest = hashlib.sha256()
    counts = {"cases": 0, "python_equal_decimal_distinct": 0, "decimal_equal": 0,
              "negative": 0, "subnormal": 0}
    first_collision = None
    for case in number_cases(seed, boundary_steps, random_cases):
        digest.update((json.dumps(case, sort_keys=True, separators=(",", ":"), allow_nan=False)
                       + "\n").encode("ascii"))
        left, right = case["left"], case["right"]
        same = decimal_equal(left, right)
        counts["cases"] += 1
        counts["decimal_equal"] += same
        counts["negative"] += left < 0
        counts["subnormal"] += 0 < abs(left) < sys.float_info.min
        collision = left == right and not same
        counts["python_equal_decimal_distinct"] += collision
        if collision and first_collision is None:
            first_collision = case
    return {"seed": seed, "boundary_exponents": [0, 1023], "boundary_steps": boundary_steps,
            "random_cases": random_cases, **counts, "input_sha256": digest.hexdigest(),
            "first_collision_in_generator_order": first_collision}


def budget(number, field, direction="lower"):
    rule = {"max_regression": 0.1, "limit": 100, "direction": direction,
            "derive": "rows / wall_s"}
    rule[field] = number
    return {"throughput": rule, "wall_s": {"max_regression": 0.1, "limit": 30}}


def accepts(prior_budget, candidate_budget):
    prior = {"id": "AC-001", "budget": prior_budget}
    candidate = {"id": "AC-001", "budget": candidate_budget}
    try:
        record.check_budget_first(candidate, prior, [])
    except vrecord.RecordError:
        return False
    return True


class BudgetIdentity(unittest.TestCase):
    def assert_decision(self, first, second, field, direction, context):
        # Reverse both object levels and pass through real JSON encoding/decoding.
        # Ordering and encoder spellings must not alter the decision.
        prior = budget(first, field, direction)
        candidate = budget(second, field, direction)
        candidate = {name: dict(reversed(list(rule.items())))
                     for name, rule in reversed(list(candidate.items()))}
        prior = json.loads(json.dumps(prior, allow_nan=False))
        candidate = json.loads(json.dumps(candidate, allow_nan=False))
        want = decimal_equal(first, second)
        got = accepts(prior, candidate)
        if got != want:
            details = {**context, "field": field, "direction": direction,
                       "left": first, "left_type": type(first).__name__,
                       "right": second, "right_type": type(second).__name__,
                       "oracle_equal": want, "accepted": got}
            self.fail(json.dumps(details, sort_keys=True, allow_nan=False))

    def test_every_exponent_boundary_and_seeded_binary64_pairs(self):
        # A failure stops the current field's campaign at its first counterexample;
        # the message retains the seed, exponent/step or bit pattern and both types.
        for field in ("limit", "max_regression"):
            with self.subTest(seed=SEED, field=field):
                for index, case in enumerate(number_cases()):
                    first, second = case["left"], case["right"]
                    if field == "max_regression":
                        first, second = abs(first), abs(second)
                    elif index % 2:
                        first, second = -first, -second
                    self.assert_decision(first, second, field,
                                         "higher" if index % 2 else "lower", case)

    def test_decimal_integer_aliases_preserve_the_budget(self):
        # These may differ under Python's binary numeric equality while denoting
        # exactly the same recorded decimal number. Keep their valid re-expression.
        for field in ("limit", "max_regression"):
            with self.subTest(seed=SEED, field=field):
                for index, case in enumerate(number_cases(boundary_steps=1)):
                    value = case["left"]
                    if not value.is_integer():
                        continue
                    if field == "max_regression":
                        value = abs(value)
                    alias = int(Decimal(str(value)))
                    self.assert_decision(value, alias, field,
                                         "higher" if index % 2 else "lower", case)

    def test_equal_spellings_zero_signs_and_both_limit_directions(self):
        pairs = [(0, 0.0), (0, -0.0), (-0.0, 0.0), (1, 1.0),
                 (10 ** 18, 1e18), (0.1, json.loads("1e-1"))]
        for field in ("limit", "max_regression"):
            for direction in ("lower", "higher"):
                for first, second in pairs:
                    for sign in ((1, -1) if field == "limit" else (1,)):
                        with self.subTest(field=field, direction=direction, pair=(first, second), sign=sign):
                            self.assert_decision(sign * first, sign * second, field, direction,
                                                 {"kind": "equal_spelling"})

    def test_same_typed_values_match_the_decimal_oracle(self):
        # Independently exercise the same-type fast path over every exponent,
        # IEEE edges and the same seeded random bit patterns. Both equal and
        # adjacent values are needed; a fast path that merely accepts fails.
        for field in ("limit", "max_regression"):
            with self.subTest(seed=SEED, field=field):
                for index, case in enumerate(number_cases(boundary_steps=1)):
                    value = abs(case["left"]) if field == "max_regression" else case["left"]
                    other = value if index % 3 == 0 else math.nextafter(value, 0.0 if value else 1.0)
                    self.assert_decision(value, other, field, "lower", case)
                    integer = int(value)
                    neighbour = integer if index % 3 == 0 else integer + (-1 if integer > 0 else 1)
                    self.assert_decision(integer, neighbour, field, "lower", case)

    def test_the_first_ordered_boundary_collision_cannot_change_a_budget(self):
        # First only within exponent=0..1023 / 32 nextafter steps in that order;
        # this is not a claim that the input is globally minimal.
        found = next(case for case in number_cases(random_cases=0)
                     if case["left"] == case["right"]
                     and not decimal_equal(case["left"], case["right"]))
        self.assertEqual((found["exponent"], found["step"]), (54, 2))
        self.assertEqual(found["right"], 18014398509481992)
        for field in ("limit", "max_regression"):
            with self.subTest(field=field, **found):
                self.assert_decision(found["left"], found["right"], field, "lower", found)

    def test_other_rules_and_metric_names_cannot_change(self):
        prior = budget(1, "max_regression")
        changes = []
        for key, value in (("limit", 101), ("direction", "higher"), ("derive", "rows / cpu_s")):
            candidate = copy.deepcopy(prior)
            candidate["throughput"][key] = value
            changes.append(candidate)
        candidate = copy.deepcopy(prior)
        candidate["speed"] = candidate.pop("throughput")
        changes.append(candidate)
        candidate = copy.deepcopy(prior)
        candidate["wall_s"]["limit"] = 31
        changes.append(candidate)
        for candidate in changes:
            with self.subTest(candidate=candidate):
                self.assertFalse(accepts(prior, candidate))


if __name__ == "__main__":
    unittest.main()
