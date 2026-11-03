"""Foreign-key comparisons preserve parallel constraints and their multiplicity."""
import copy
import re
import unittest
from xml.etree import ElementTree

from test_erd import schema
import erd


class ForeignKeyComparison(unittest.TestCase):
    def snapshots(self, named=True):
        before = schema(False)
        key = before["tables"][1]["foreign_keys"][0]
        key["on_delete"] = "CASCADE"
        other = copy.deepcopy(key)
        other["on_delete"] = "RESTRICT"
        if named:
            key["name"], other["name"] = "fk_cascade", "fk_restrict"
        before["tables"][1]["foreign_keys"].append(other)
        return before, copy.deepcopy(before)

    def relationships(self, before, after, state):
        diff = erd.compare(before, after)
        place, width, height = erd.layout(before, after, erd.focus(before, after, diff))
        labels = {"title": "ER", "added": "Added", "removed": "Removed", "changed": "Changed"}
        page = erd.svg(before if state == "before" else after, state, diff, place, (width, height), labels, "fk")
        root = ElementTree.fromstring(page)
        return [(node.attrib["class"], node.find("{http://www.w3.org/2000/svg}title").text)
                for node in root.iter("{http://www.w3.org/2000/svg}g")
                if node.attrib.get("class", "").startswith("erd-fk ")]

    def test_removing_one_named_constraint_marks_only_that_relationship(self):
        before, after = self.snapshots()
        after["tables"][1]["foreign_keys"].pop(0)
        erd.validate(before)
        erd.validate(after)
        changes = erd.compare(before, after)["items"]
        self.assertEqual(len(changes), 1, changes)
        self.assertEqual(changes[0][0], "removed")
        self.assertIn("fk_cascade", changes[0][1])
        self.assertIn("CASCADE", changes[0][1])
        old = self.relationships(before, after, "before")
        new = self.relationships(before, after, "after")
        self.assertEqual([status for status, _ in old], ["erd-fk removed", "erd-fk same"])
        self.assertEqual([status for status, _ in new], ["erd-fk same"])
        self.assertIn("fk_cascade", old[0][1])

    def test_adding_a_constraint_does_not_overwrite_an_existing_reference(self):
        after, before = self.snapshots()
        before["tables"][1]["foreign_keys"].pop(0)
        changes = erd.compare(before, after)["items"]
        self.assertEqual(len(changes), 1, changes)
        self.assertEqual(changes[0][0], "added")
        self.assertIn("fk_cascade", changes[0][1])
        self.assertEqual([s for s, _ in self.relationships(before, after, "after")],
                         ["erd-fk added", "erd-fk same"])

    def test_reordering_constraints_has_no_structural_difference(self):
        for named in (False, True):
            with self.subTest(named=named):
                before, after = self.snapshots(named)
                after["tables"][1]["foreign_keys"].reverse()
                self.assertEqual(erd.compare(before, after)["items"], [])
                self.assertTrue(all(s == "erd-fk same" for s, _ in self.relationships(before, after, "after")))

    def test_changed_actions_keep_unchanged_parallel_constraints(self):
        for named in (False, True):
            with self.subTest(named=named):
                before, after = self.snapshots(named)
                after["tables"][1]["foreign_keys"][0]["on_delete"] = "SET NULL"
                changes = erd.compare(before, after)["items"]
                self.assertEqual(len(changes), 1, changes)
                self.assertEqual(changes[0][0], "changed")
                self.assertIn("CASCADE", changes[0][1])
                self.assertIn("SET NULL", changes[0][1])
                for state in ("before", "after"):
                    self.assertEqual([s for s, _ in self.relationships(before, after, state)],
                                     ["erd-fk changed", "erd-fk same"])

    def test_identical_unnamed_constraints_keep_their_multiplicity(self):
        before, after = self.snapshots(False)
        key = before["tables"][1]["foreign_keys"][0]
        before["tables"][1]["foreign_keys"] = [copy.deepcopy(key), copy.deepcopy(key)]
        after["tables"][1]["foreign_keys"] = [copy.deepcopy(key)]
        erd.validate(before)
        erd.validate(after)
        self.assertEqual([change for change, _ in erd.compare(before, after)["items"]], ["removed"])
        self.assertEqual([s for s, _ in self.relationships(before, after, "before")],
                         ["erd-fk same", "erd-fk removed"])
        self.assertEqual([change for change, _ in erd.compare(after, before)["items"]], ["added"])

    def test_named_reference_change_is_reported_as_changed(self):
        before, after = self.snapshots()
        for value in (before, after):
            target = copy.deepcopy(value["tables"][0])
            target["name"] = "archived_customers"
            value["tables"].append(target)
        after["tables"][1]["foreign_keys"][0]["references"]["table"] = "archived_customers"
        changes = erd.compare(before, after)["items"]
        self.assertEqual(len(changes), 1, changes)
        self.assertEqual(changes[0][0], "changed")
        self.assertIn("customers", changes[0][1])
        self.assertIn("archived_customers", changes[0][1])

    def test_parallel_relationship_paths_do_not_hide_changes_or_tooltips(self):
        for named in (False, True):
            before, after = self.snapshots(named)
            after["tables"][1]["foreign_keys"][0]["on_delete"] = "SET NULL"
            diff = erd.compare(before, after)
            place, width, height = erd.layout(before, after, erd.focus(before, after, diff))
            labels = {"title": "ER", "added": "Added", "removed": "Removed", "changed": "Changed"}
            for state, value in (("before", before), ("after", after)):
                with self.subTest(named=named, state=state):
                    page = erd.svg(value, state, diff, place, (width, height), labels, "parallel")
                    root = ElementTree.fromstring(page)
                    paths = [group.find("{http://www.w3.org/2000/svg}path").attrib["d"]
                             for group in root.iter("{http://www.w3.org/2000/svg}g")
                             if group.attrib.get("class", "").startswith("erd-fk ")]
                    self.assertEqual(len(paths), 2)
                    self.assertEqual(len(set(paths)), 2, "a surviving relationship must not cover a changed one")

    def test_parallel_relationship_endpoints_stay_inside_their_column_rows(self):
        for count in (1, 2, 6, 20):
            with self.subTest(count=count):
                value = schema(False)
                key = value["tables"][1]["foreign_keys"][0]
                value["tables"][1]["foreign_keys"] = [dict(key, name=f"fk_{i}") for i in range(count)]
                diff = erd.compare(value, value)
                place, width, height = erd.layout(value, value, erd.focus(value, value, diff))
                labels = {"title": "ER", "added": "Added", "removed": "Removed", "changed": "Changed"}
                root = ElementTree.fromstring(erd.svg(value, "after", diff, place, (width, height), labels, "rows"))
                paths = [group.find("{http://www.w3.org/2000/svg}path").attrib["d"]
                         for group in root.iter("{http://www.w3.org/2000/svg}g")
                         if group.attrib.get("class", "").startswith("erd-fk ")]
                self.assertEqual(len(set(paths)), count)
                source_top = place["orders"][1] + erd.HEAD_H + erd.ROW_H + 4
                target_top = place["customers"][1] + erd.HEAD_H + 4
                for path in paths:
                    coordinates = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", path)]
                    for y, top in ((coordinates[1], source_top), (coordinates[-1], target_top)):
                        self.assertGreaterEqual(y, top + 1)
                        self.assertLessEqual(y, top + erd.ROW_H - 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
