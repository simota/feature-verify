"""Comparison traversal keeps every typed row, including empty and missing nodes."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "feature-verify" / "scripts"))
import review_text
from vrecord import RecordError


class ReviewTraversal(unittest.TestCase):
    def test_scalar_and_empty_container_roots_keep_type_and_spelling(self):
        for left, right, expected, actual, status in (
                (None, None, "null", "null", "equal"),
                (False, 0, "false", "0", "different"),
                (0, 0.0, "0", "0.0", "different"),
                (-0.0, 0.0, "-0.0", "0.0", "different"),
                (2 ** 53, 2 ** 53 + 1, "9007199254740992", "9007199254740993", "different"),
                ({}, [], "object (0)", "array (0)", "different"),
                ([], [], "array (0)", "array (0)", "equal"),
                ({}, {}, "object (0)", "object (0)", "equal")):
            with self.subTest(left=left, right=right):
                rows = review_text.comparison_rows(left, right)
                self.assertEqual(len(rows), 1)
                self.assertEqual((rows[0]["path"], rows[0]["expected"], rows[0]["actual"], rows[0]["status"]),
                                 ("$", expected, actual, status))

    def test_left_children_then_actual_only_children_keep_their_original_order(self):
        left = {"z": [], "b": [0, 1], "a": None}
        right = {"z": {}, "c": False, "b": [0, 1, 2], "A": ""}
        rows = review_text.comparison_rows(left, right)
        self.assertEqual([row["path"] for row in rows],
                         ["$", '$["a"]', '$["b"]', '$["b"][0]', '$["b"][1]',
                          '$["b"][2]', '$["z"]', '$["A"]', '$["c"]'])
        actual_only = {row["path"]: row for row in rows if row["expected_type"] == "missing"}
        self.assertEqual(set(actual_only), {'$["b"][2]', '$["A"]', '$["c"]'})
        self.assertTrue(all(row["status"] == "missing" for row in actual_only.values()))

    def test_shared_children_are_repeated_without_mutation_or_deduplication(self):
        shared = {"empty": [], "値": [None, False, ""]}
        expected = {"first": shared, "second": shared}
        actual = {"first": shared, "third": shared}
        snapshot = copy.deepcopy((expected, actual))
        rows = review_text.comparison_rows(expected, actual)
        for prefix, status in (("first", "equal"), ("second", "missing"), ("third", "missing")):
            selected = [row for row in rows if row["path"].startswith('$["' + prefix + '"]')]
            self.assertEqual(len(selected), 6)
            self.assertTrue(all(row["status"] == status for row in selected))
        self.assertEqual((expected, actual), snapshot)
        self.assertIs(expected["first"], expected["second"])

    def test_missing_parent_does_not_hide_empty_or_scalar_children(self):
        value = {"empty_array": [], "empty_object": {}, "null": None, "text": "[未収集]"}
        rows = review_text.comparison_rows(value, missing_label="未収集")
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(row["actual"] == "[未収集]" and row["status"] == "missing" for row in rows))
        self.assertEqual(rows[-1]["expected"], '"[未収集]"')

    def test_exact_output_limit_still_refuses_the_complete_overlong_comparison(self):
        value = {"outer" * 8: {"inner" * 8: [1] * 20}}
        rows = review_text.comparison_rows(value, value)
        bound = sum(len(row[key]) for row in rows for key in ("path", "expected", "actual"))
        self.assertLess(2 * len(json.dumps(value, ensure_ascii=False)), bound)
        self.assertEqual(review_text.comparison_rows(value, value, max_text=bound), rows)
        with self.assertRaisesRegex(RecordError, "^comparison text is too large for a complete review video$"):
            review_text.comparison_rows(value, value, max_text=bound - 1)


if __name__ == "__main__":
    unittest.main()
