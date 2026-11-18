"""Presentation differences retain every typed JSON value and structural gap."""
import copy
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "feature-verify" / "scripts"))
import review_text
from vrecord import RecordError


def by_path(expected, actual=review_text.MISSING, **kwargs):
    return {row["path"]: row for row in review_text.comparison_rows(expected, actual, **kwargs)}


class JsonComparison(unittest.TestCase):
    def test_falsy_json_values_and_absent_nodes_are_distinct(self):
        expected = {"boolean": False, "number": 0, "null": None, "string": "", "absent": "expected"}
        actual = {"boolean": 0, "number": False, "null": None, "string": ""}
        rows = by_path(expected, actual)
        for name, left, right, status in (
                ("boolean", "false", "0", "different"),
                ("number", "0", "false", "different"),
                ("null", "null", "null", "equal"),
                ("string", '""', '""', "equal"),
                ("absent", '"expected"', "[MISSING]", "missing")):
            row = rows['$["' + name + '"]']
            self.assertEqual((row["expected"], row["actual"], row["status"]), (left, right, status))
        self.assertEqual(rows['$["boolean"]']["expected_type"], "boolean")
        self.assertEqual(rows['$["boolean"]']["actual_type"], "number")
        self.assertEqual(rows['$["null"]']["actual_type"], "null")
        self.assertEqual(rows['$["absent"]']["actual_type"], "missing")

    def test_uncollected_actual_is_not_fabricated_as_null_or_empty_object(self):
        rows = by_path({"rows": [None, False, 0, "", {}, []]}, missing_label="未収集")
        self.assertTrue(rows)
        for row in rows.values():
            self.assertEqual(row["actual"], "[未収集]")
            self.assertEqual(row["actual_type"], "missing")
            self.assertEqual(row["status"], "missing")
        null = by_path(None, None)["$"]
        self.assertEqual((null["actual"], null["status"]), ("null", "equal"))
        marker_string = by_path("[MISSING]", "[MISSING]")["$"]
        self.assertEqual(marker_string["actual"], '"[MISSING]"')

    def test_nested_arrays_align_by_index_without_reordering(self):
        expected = {"rows": [{"id": 1, "active": True}, {"id": 2}], "zero": []}
        actual = {"rows": [{"active": True, "id": 2}, {"id": 1}, {"id": 3}], "zero": []}
        rows = by_path(expected, actual)
        self.assertEqual(rows['$["rows"][0]["active"]']["status"], "equal")
        self.assertEqual(rows['$["rows"][0]["id"]']["status"], "different")
        self.assertEqual(rows['$["rows"][1]["id"]']["status"], "different")
        self.assertEqual(rows['$["rows"][2]']["expected_type"], "missing")
        self.assertEqual(rows['$["rows"][2]["id"]']["actual"], "3")
        self.assertEqual(rows['$["zero"]']["expected"], "array (0)")

    def test_extra_expected_and_actual_keys_are_both_shown(self):
        rows = by_path({"left": None, "same": 42}, {"right": "", "same": 42})
        self.assertEqual(rows['$["left"]']["actual"], "[MISSING]")
        self.assertEqual(rows['$["right"]']["expected"], "[MISSING]")
        self.assertEqual(rows['$["same"]']["status"], "equal")
        self.assertEqual(rows["$"]["status"], "different")

    def test_container_type_changes_keep_every_scalar_and_empty_container(self):
        cases = [({"0": "value"}, ["value"]), ({}, []),
                 ({"nested": {"value": 7}}, False), (None, [None, [], {}])]
        for expected, actual in cases:
            with self.subTest(expected=expected, actual=actual):
                rows = by_path(expected, actual)
                self.assertEqual(rows["$"]["status"], "different")
        changed = by_path({"0": "left"}, ["right"])
        self.assertEqual(changed['$["0"]']["expected"], '"left"')
        self.assertEqual(changed['$[0]']["actual"], '"right"')
        scalar = by_path({"nested": {"value": 7}}, False)
        self.assertEqual(scalar["$"]["actual"], "false")
        self.assertEqual(scalar['$["nested"]["value"]']["expected"], "7")

    def test_keys_have_unambiguous_quoted_paths_and_literal_content(self):
        keys = ["", "0", "a.b", "a/b", "a~b", 'a"][0]["b', "[0]", '"', "\\", "\n", "日本語"]
        value = {key: index for index, key in enumerate(keys)}
        rows = by_path(value, value)
        self.assertEqual(len(rows), len(keys) + 1)
        for key, index in value.items():
            path = "$[" + json.dumps(key, ensure_ascii=False) + "]"
            self.assertEqual(rows[path]["expected"], str(index))
            self.assertEqual(rows[path]["status"], "equal")

    def test_long_japanese_english_keys_and_values_remain_complete(self):
        key = "日本語の長いキー / long key " * 30
        value = "日本語の文章。 English sentence with  double spaces.\\N{\\pos(0,0)}\t\n" * 100
        rows = by_path({key: value}, {key: value + "最後-END"})
        row = rows["$[" + json.dumps(key, ensure_ascii=False) + "]"]
        self.assertEqual(json.loads(row["expected"]), value)
        self.assertEqual(json.loads(row["actual"]), value + "最後-END")
        self.assertEqual(row["status"], "different")

    def test_large_array_is_complete_and_numeric_order_is_preserved(self):
        values = ["行 / row {:04d}".format(index) for index in range(1000)]
        rows = review_text.comparison_rows(values, values)
        self.assertEqual(len(rows), 1001)
        self.assertEqual([row["path"] for row in rows[1:]], ["$[{}]".format(i) for i in range(1000)])
        self.assertEqual([json.loads(row["actual"]) for row in rows[1:]], values)

    def test_differences_use_the_existing_exact_json_comparison(self):
        with mock.patch.object(review_text, "exact_equal", wraps=review_text.exact_equal) as compare:
            row = by_path(0, False)["$"]
        self.assertEqual(row["status"], "different")
        compare.assert_called_once_with(0, False)
        self.assertEqual(by_path(0, 0.0)["$"]["status"], "different")

    def test_values_are_never_mutated(self):
        expected, actual = {"rows": [False, None, {"key": "value"}]}, {"rows": []}
        snapshot = copy.deepcopy((expected, actual))
        review_text.comparison_rows(expected, actual)
        self.assertEqual((expected, actual), snapshot)

    def test_limits_refuse_whole_comparison_instead_of_truncating(self):
        with self.assertRaisesRegex(RecordError, "complete review"):
            review_text.comparison_rows("long" * 100, "", max_text=100)
        # Repeated paths can exceed the limit even if the source JSON fits it.
        nested = {"outer" * 10: {"inner" * 10: [1] * 20}}
        with self.assertRaisesRegex(RecordError, "complete review"):
            review_text.comparison_rows(nested, nested, max_text=1000)
        for budget in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                review_text.comparison_rows(None, None, max_text=budget)

    def test_non_json_and_excessive_nesting_are_refused(self):
        for value in (float("nan"), float("inf"), {1: "not a string key"}, {"value": object()}):
            with self.subTest(value=repr(value)), self.assertRaises(RecordError):
                review_text.comparison_rows(value, None)
        deep = None
        for _ in range(101):
            deep = [deep]
        with self.assertRaisesRegex(RecordError, "nested too deeply"):
            review_text.comparison_rows(deep, None)


if __name__ == "__main__":
    unittest.main()
