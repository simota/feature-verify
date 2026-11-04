"""Data-flow grouping preserves edge order, channels and direct-call boundaries."""
import copy
import re
import unittest

import test_pipeline as fixtures
import flow


class DataflowGrouping(unittest.TestCase):
    def fixture(self):
        nodes = [{"key": key, "column": i, "change": None} for i, key in enumerate("abc")]
        edges = []
        for source, target, name, number in (("c", "a", "back0", 1),
                                             ("a", "b", "forward0", 2),
                                             ("b", "a", "back1", 3),
                                             ("b", "c", "forward1", 4),
                                             ("a", "a", "self", 5)):
            edges.append({"from": source, "to": target, "action": {"kind": "api", "label": name},
                          "steps": [number], "change": None})
        edges.append(copy.deepcopy(edges[1]))
        return {"nodes": nodes, "edges": edges}

    def render(self, diagram):
        systems = [{"id": key, "name": key.upper(), "kind": "api"} for key in "abc"]
        return flow.dataflow_svg(diagram, systems,
                                 {"title": "Data", "added": "Added", "removed": "Removed"}, "data")

    def titles(self, page):
        return re.findall(r'<g class="flow-edge [^"]+"><title>(.*?)</title>', page)

    def test_mixed_directions_and_equal_edges_keep_their_order_and_channels(self):
        diagram = self.fixture()
        unchanged = copy.deepcopy(diagram)
        page = self.render(diagram)
        self.assertEqual(self.titles(page), ["#2 api: forward0", "#4 api: forward1", "#2 api: forward0",
                                            "#1 api: back0", "#3 api: back1", "#5 api: self"])
        paths = re.findall(r'<path d="(M[^\"]+V[^\"]+)" marker-end=', page)
        self.assertEqual(paths, ["M137 132V118H413V132", "M467 132V84H743V132", "M137 132V50H413V132",
                                 "M743 196V210H137V196", "M413 196V244H137V196", "M83 196V278H137V196"])
        self.assertIn('viewBox="0 0 880 328"', page)
        self.assertEqual(diagram, unchanged)

    def test_tuple_and_repeated_same_object_preserve_the_complete_svg(self):
        diagram = self.fixture()
        expected = self.render(diagram)
        diagram["edges"][-1] = diagram["edges"][1]
        self.assertEqual(self.render(diagram), expected)
        diagram["edges"] = tuple(diagram["edges"])
        self.assertEqual(self.render(diagram), expected)

    def test_one_shot_edge_iterator_retains_legacy_consumption(self):
        diagram = self.fixture()
        diagram["edges"] = iter(diagram["edges"])
        page = self.render(diagram)
        self.assertEqual(self.titles(page), ["#2 api: forward0", "#4 api: forward1", "#2 api: forward0"])
        self.assertEqual(list(diagram["edges"]), [])
        self.assertIn('viewBox="0 0 880 226"', page)

    def test_empty_and_single_edges_need_no_equality_comparison(self):
        class EqualityMustNotRun(dict):
            def __eq__(self, other):
                raise AssertionError("A single edge has no distinct edge to compare")

        empty = {"nodes": [{"key": "a", "column": 0, "change": None}], "edges": []}
        self.assertEqual(self.titles(self.render(empty)), [])
        self.assertIn('viewBox="0 0 220 124"', self.render(empty))
        for source, target in (("a", "b"), ("b", "a")):
            edge = {"from": source, "to": target, "action": None, "steps": [1], "change": None}
            diagram = {"nodes": [{"key": "a", "column": 0, "change": None},
                                  {"key": "b", "column": 1, "change": None}], "edges": [edge]}
            expected = self.render(diagram)
            diagram["edges"] = [EqualityMustNotRun(edge)]
            with self.subTest(source=source, target=target):
                self.assertEqual(self.render(diagram), expected)

    def test_duplicate_nodes_keep_first_column_for_grouping_and_last_for_drawing(self):
        diagram = {"nodes": [{"key": "a", "column": 0, "change": None},
                              {"key": "b", "column": 1, "change": None},
                              {"key": "b", "column": -1, "change": None}],
                   "edges": [{"from": "a", "to": "b", "action": None, "steps": [1], "change": None}]}
        page = self.render(diagram)
        self.assertIn('<path d="M137 64V50H-247V64"', page)

    def test_dict_subclass_keeps_custom_membership_equality(self):
        class EqualEdge(dict):
            def __eq__(self, other):
                return True

        for custom_side in (0, 1):
            diagram = {"nodes": [{"key": "a", "column": 0, "change": None},
                                  {"key": "b", "column": 1, "change": None}],
                       "edges": [{"from": "a", "to": "b", "action": None, "steps": [1], "change": None},
                                 {"from": "b", "to": "a", "action": None, "steps": [2], "change": None}]}
            diagram["edges"][custom_side] = EqualEdge(diagram["edges"][custom_side])
            with self.subTest(custom_side=custom_side):
                page = self.render(diagram)
                self.assertEqual(self.titles(page), ["#1"])
                self.assertIn('viewBox="0 0 550 158"', page)

    def test_missing_endpoint_keeps_stop_iteration(self):
        diagram = self.fixture()
        diagram["edges"][0]["to"] = "missing"
        with self.assertRaises(StopIteration) as caught:
            self.render(diagram)
        self.assertEqual(str(caught.exception), "")


if __name__ == "__main__":
    unittest.main()
