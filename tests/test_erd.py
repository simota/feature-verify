"""ER diagrams from schema snapshots dumped at base and head, and data-flow diagrams from recorded steps."""
import copy
from html.parser import HTMLParser
import json
import re
import sys
import textwrap
import unittest
from xml.etree import ElementTree

import test_pipeline as fixtures
import test_probes

import contract_check
import erd
import flow
import render
import vrecord
from vrecord import RecordError


def schema(after):
    orders = [{"name": "id", "type": "bigint", "primary_key": True},
              {"name": "customer_id", "type": "bigint"},
              {"name": "amount", "type": "bigint" if after else "integer"}]
    tables = [{"name": "customers", "columns": [{"name": "id", "type": "bigint", "primary_key": True},
                                                {"name": "name", "type": "text", "nullable": True}]},
              {"name": "orders", "columns": orders,
               "foreign_keys": [{"columns": ["customer_id"], "references": {"table": "customers", "columns": ["id"]}}]}]
    if after:
        orders.append({"name": "status", "type": "text", "default": "'pending'"})
        tables[1]["indexes"] = [{"name": "orders_status", "columns": ["status"], "unique": False}]
        tables.append({"name": "order_items", "columns": [{"name": "id", "type": "bigint", "primary_key": True},
                                                          {"name": "order_id", "type": "bigint"}],
                       "foreign_keys": [{"columns": ["order_id"], "references": {"table": "orders", "columns": ["id"]}}]})
    else:
        tables.append({"name": "legacy_notes", "columns": [{"name": "id", "type": "integer", "primary_key": True}]})
    return {"format": erd.FORMAT, "system": "orders", "tables": tables}


PROBE = textwrap.dedent("""\
    import json, sys
    from pathlib import Path
    Path("out").mkdir(exist_ok=True)
    after = Path("status.txt").read_text().strip() == "pass"
    Path("out/schema.json").write_text(json.dumps(json.loads(sys.argv[1])["after" if after else "before"]))
""")


class Schema(unittest.TestCase):
    def test_foreign_keys_and_indexes_must_be_lists(self):
        for field in ("foreign_keys", "indexes"):
            for invalid in (None, False, 1, "", {}):
                with self.subTest(field=field, invalid=invalid):
                    value = schema(True)
                    value["tables"][0][field] = invalid
                    with self.assertRaisesRegex(RecordError, field + ".*list"):
                        erd.validate(value)

    def test_valid_snapshots_and_typos_are_refused(self):
        erd.validate(schema(True))
        for change, message in ((lambda s: s.update(format="other"), "format"),
                                (lambda s: s["tables"][0]["columns"][0].update(nullabel=True), "a column needs"),
                                (lambda s: s["tables"][0]["columns"][0].update(primary_key="yes"), "true or false"),
                                (lambda s: s["tables"][1]["foreign_keys"][0]["references"].update(table="nobody"), "unknown table"),
                                (lambda s: s["tables"][1]["foreign_keys"][0].update(columns=["ghost"]), "unknown column"),
                                (lambda s: s["tables"].append(copy.deepcopy(s["tables"][0])), "duplicate table")):
            with self.subTest(message=message):
                value = schema(True)
                change(value)
                with self.assertRaisesRegex(RecordError, message):
                    erd.validate(value)

    def test_compare_lists_every_structural_change(self):
        diff = erd.compare(schema(False), schema(True))
        self.assertEqual(diff["tables"], {"legacy_notes": "removed", "order_items": "added"})
        self.assertEqual(diff["columns"][("orders", "amount")], ("changed", "type: integer → bigint"))
        self.assertEqual(diff["columns"][("orders", "status")][0], "added")
        self.assertEqual(set(diff["indexes"].values()), {"added"})
        texts = [text for _, text in diff["items"]]
        self.assertIn("orders: INDEX orders_status (status)", texts)
        self.assertEqual(erd.compare(schema(True), schema(True))["items"], [])

    def test_large_schemas_focus_on_changed_tables_and_their_neighbours(self):
        before, after = schema(False), schema(True)
        for value in (before, after):
            value["tables"].extend({"name": f"other_{i}", "columns": [{"name": "id", "type": "int"}]} for i in range(20))
        names = erd.focus(before, after, erd.compare(before, after))
        self.assertEqual(names, ["customers", "legacy_notes", "order_items", "orders"])

    def test_both_states_share_one_layout_parents_left_of_children(self):
        before, after = schema(False), schema(True)
        names = erd.focus(before, after, erd.compare(before, after))
        place, width, height = erd.layout(before, after, names)
        self.assertLess(place["customers"][0], place["orders"][0])
        self.assertLess(place["orders"][0], place["order_items"][0])
        diff = erd.compare(before, after)
        labels = {"title": "ER", "added": "Added", "removed": "Removed", "changed": "Changed"}
        page_after = erd.svg(after, "after", diff, place, (width, height), labels, "a")
        page_before = erd.svg(before, "before", diff, place, (width, height), labels, "b")
        self.assertIn('class="erd-table added"', page_after)
        self.assertNotIn('class="erd-table removed"', page_after)
        self.assertIn('class="erd-table removed"', page_before)
        self.assertIn('class="erd-col changed"', page_after)
        self.assertIn('class="erd-fk added"', page_after)
        self.assertEqual(page_after.count('<g class="erd-fk'), 2)

    def test_names_are_escaped(self):
        value = schema(True)
        value["tables"][0]["name"] = "<b>customers</b>"
        value["tables"][1]["foreign_keys"][0]["references"]["table"] = "<b>customers</b>"
        place, width, height = erd.layout(None, value, [t["name"] for t in value["tables"]])
        page = erd.svg(value, "after", erd.compare(None, None), place, (width, height),
                       {"title": "x", "added": "", "removed": "", "changed": ""}, "p")
        self.assertNotIn("<b>", page)

    def test_layout_handles_the_table_limit_and_cycles_without_recursion(self):
        value = chain_schema(erd.MAX_TABLES)
        for cycle in (False, True):
            with self.subTest(cycle=cycle):
                if cycle:
                    value["tables"][-1]["foreign_keys"] = [
                        {"columns": ["id"], "references": {"table": "t000", "columns": ["id"]}}]
                erd.validate(value)
                names = [table["name"] for table in value["tables"]]
                place, width, height = erd.layout(None, value, names)
                self.assertEqual(set(place), set(names))
                self.assertEqual(len(set(place.values())), len(names))
                self.assertGreater(width, 0)
                self.assertGreater(height, 0)
                if not cycle:
                    for index in range(len(names) - 1):
                        self.assertLess(place[names[index + 1]][0], place[names[index]][0])


def chain_schema(count):
    """A legal schema whose first table follows every other table through foreign keys."""
    tables = []
    for index in range(count):
        table = {"name": f"t{index:03d}", "columns": [{"name": "id", "type": "int"}]}
        if index + 1 < count:
            table["foreign_keys"] = [{"columns": ["id"],
                                       "references": {"table": f"t{index + 1:03d}", "columns": ["id"]}}]
        tables.append(table)
    return {"format": erd.FORMAT, "system": "db", "tables": tables}


class DataFlow(unittest.TestCase):
    def test_hand_overs_between_systems_only(self):
        steps = [{"system": "shop", "screen": "cart", "title": "Cart", "action": {"kind": "click", "label": "Pay"}},
                 {"system": "shop", "screen": "pay", "title": "Pay", "action": {"kind": "api", "label": "POST /orders"}},
                 {"system": "db", "screen": "orders", "title": "orders", "action": {"kind": "job", "label": "notify"}},
                 {"system": "admin", "screen": "order", "title": "Order", "action": {"kind": "navigate", "label": "back"}},
                 {"system": "shop", "screen": "cart", "title": "Cart"}]
        diagram = flow.dataflow(steps)
        self.assertEqual([n["key"] for n in diagram["nodes"]], ["shop", "db", "admin"])
        self.assertEqual([(e["from"], e["to"], e["steps"]) for e in diagram["edges"]],
                         [("shop", "db", [2]), ("db", "admin", [3]), ("admin", "shop", [4])])
        before = flow.dataflow(steps[:2] + [{"system": "db", "screen": "orders", "title": "orders"}])
        changes = flow.compare(before, diagram)
        self.assertEqual([n["key"] for n in changes["nodes"]["added"]], ["admin"])
        systems = [{"id": s, "name": s.title(), "kind": k} for s, k in (("shop", "ui"), ("db", "database"), ("admin", "admin"))]
        page = flow.dataflow_svg(diagram, systems, {"title": "t", "added": "Added", "removed": "Removed"}, "d")
        self.assertIn("#2 api: POST /orders", page)
        self.assertEqual(page.count('class="flow-edge'), 3)

    def test_a_flow_on_one_system_still_draws_its_data_flow(self):
        steps = [{"system": "shop", "screen": "cart", "title": "Cart", "action": {"kind": "click", "label": "Pay"}},
                 {"system": "shop", "screen": "done", "title": "Done"}]
        attempt = {"manifest": {"steps": steps}, "run": {"id": "RUN-001"}}
        plan = {"id": "UC-001", "systems": [{"id": "shop", "name": "Shop", "kind": "ui"}]}
        page = render.dataflow_block(plan, {"before": attempt, "after": attempt}, render.TEXT["en"])
        self.assertIn("hand nothing over between systems", page)
        self.assertEqual(page.count('<svg class="flow-svg dataflow"'), 2)


class SnapshotCapture(unittest.TestCase):
    setUp_probes = test_probes.Probes.setUp
    setUp_pipeline = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge
    base_worktree = fixtures.Pipeline.base_worktree

    def setUp(self):
        self.setUp_probes()
        self.probe.write_text(PROBE)
        self.states = json.dumps({"before": schema(False), "after": schema(True)})

    def dump(self, label):
        cwd = ["--cwd", str(self.base_worktree())] if label == "base" else []
        return fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "output", "--label", label, *cwd,
                              "--output", "out/schema.json", "--", sys.executable, str(self.probe), self.states)

    def gate(self):
        record = vrecord.load(self.out)
        evaluation, broken = contract_check.evaluate(self.out, record)
        return list(contract_check.record_violations(record, evaluation, broken, out=self.out))

    def test_a_head_snapshot_needs_its_base_pair(self):
        self.assertEqual(self.dump("head")[0], 0)
        record = vrecord.load(self.out)
        found, problems = erd.snapshots(self.out, record, {})
        self.assertEqual(set(found["orders"]), {"after"})
        self.assertTrue(any("no before pair" in v for v in self.gate()))
        self.assertEqual(self.dump("base")[0], 0)
        self.assertFalse(any("schema snapshot" in v for v in self.gate()))
        record = vrecord.load(self.out)
        evaluation, broken = contract_check.evaluate(self.out, record)
        # Only the planned systems matter to this rule, so a bare plan stands in for a full one.
        record["use_cases"] = [{"id": "UC-001", "criteria": [], "systems": [
            {"id": "orders", "kind": "database"}, {"id": "billing", "kind": "database"}, {"id": "shop", "kind": "ui"}]}]
        missing = [v for v in contract_check.record_violations(record, evaluation, broken, use_case_evaluation={}, out=self.out)
                   if v.startswith("no schema snapshot of database")]
        self.assertEqual([v.split(";")[0] for v in missing], ["no schema snapshot of database billing"])

    def test_snapshots_require_their_own_run_commit_collection_and_log(self):
        self.assertEqual(self.dump("head")[0], 0)
        self.assertEqual(self.dump("base")[0], 0)
        original = vrecord.load(self.out)
        for change in ("artifact-commit", "uncollected", "missing-log", "foreign-log", "foreign-run"):
            with self.subTest(change=change):
                record = copy.deepcopy(original)
                head = next(run for run in record["runs"] if run["label"] == "head")
                base = next(run for run in record["runs"] if run["label"] == "base")
                artifact = next(a for a in record["artifacts"] if a["kind"] == "output" and a["run"] == head["id"])
                if change == "artifact-commit":
                    artifact["commit"] = base["commit"]
                elif change == "uncollected":
                    head["artifacts"].remove(artifact["id"])
                elif change == "missing-log":
                    head["log"] = "ART-999"
                elif change == "foreign-log":
                    head["log"] = base["log"]
                else:
                    artifact["run"] = base["id"]
                    artifact["commit"] = base["commit"]
                found, problems = erd.snapshots(self.out, record, {})
                self.assertNotIn("after", found.get("orders", {}))
                self.assertTrue(any(artifact["id"] in problem for problem in problems), problems)
                evaluation, broken = contract_check.evaluate(self.out, record)
                violations = list(contract_check.record_violations(record, evaluation, broken, out=self.out))
                self.assertTrue(any(artifact["id"] in v and "schema snapshot" in v for v in violations))

    def test_an_invalid_snapshot_is_named(self):
        self.states = json.dumps({"before": schema(False), "after": {**schema(True), "tables": "nope"}})
        self.assertEqual(self.dump("head")[0], 0)
        self.assertTrue(any("invalid schema snapshot" in v for v in self.gate()))

    def test_malformed_schema_collections_are_reported_without_crashing(self):
        for field in ("foreign_keys", "indexes"):
            with self.subTest(field=field):
                value = schema(True)
                value["tables"][0][field] = None
                self.states = json.dumps({"before": schema(False), "after": value})
                self.assertEqual(self.dump("head")[0], 0)
                violations = self.gate()
                self.assertTrue(any("invalid schema snapshot" in v and field in v for v in violations))
                code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
                self.assertEqual(code, 0, message)
                self.assertIn("invalid schema snapshot", (self.out / "dashboard.html").read_text())

    def test_schema_names_cannot_inject_svg_attributes_and_references_stay_valid(self):
        # The schema's display name may contain quotes, spaces, Unicode and URL fragment punctuation.
        system = 'Orders (EU) #2 東京" data-schema-injection="present'
        self.states = json.dumps({"before": {**schema(False), "system": system},
                                  "after": {**schema(True), "system": system}})
        self.assertEqual(self.dump("head")[0], 0)
        self.assertEqual(self.dump("base")[0], 0)
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        page = (self.out / "dashboard.html").read_text()

        class Attributes(HTMLParser):
            def __init__(self):
                super().__init__()
                self.found = []

            def handle_starttag(self, tag, attrs):
                self.found.extend(name for name, _ in attrs)

        parsed = Attributes()
        parsed.feed(page)
        self.assertNotIn("data-schema-injection", parsed.found)
        diagrams = re.findall(r'<svg class="erd-svg".*?</svg>', page, re.DOTALL)
        self.assertEqual(len(diagrams), 2)
        all_ids = set()
        for diagram in diagrams:
            tree = ElementTree.fromstring(diagram)
            ids = {element.attrib["id"] for element in tree.iter() if "id" in element.attrib}
            self.assertFalse(all_ids & ids)
            all_ids.update(ids)
            for ident in ids:
                self.assertRegex(ident, r"^[a-zA-Z][a-zA-Z0-9_-]*$")
            self.assertIn(tree.attrib["aria-labelledby"], ids)
            for element in tree.iter():
                for attribute in ("marker-start", "marker-end"):
                    if attribute in element.attrib:
                        target = re.fullmatch(r"url\(#([a-zA-Z0-9_-]+)\)", element.attrib[attribute])
                        self.assertIsNotNone(target)
                        self.assertIn(target.group(1), ids)

    def test_dashboard_draws_a_valid_schema_at_the_table_limit(self):
        value = chain_schema(erd.MAX_TABLES)
        self.states = json.dumps({"before": {**value, "tables": []}, "after": value})
        self.assertEqual(self.dump("head")[0], 0)
        self.assertEqual(self.dump("base")[0], 0)
        self.assertFalse(any("schema snapshot" in v for v in self.gate()))
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        page = (self.out / "dashboard.html").read_text()
        self.assertEqual(page.count('<g class="erd-table added"'), erd.MAX_TABLES)
        self.assertEqual(page.count('<g class="erd-fk added"'), erd.MAX_TABLES - 1)

    def test_dashboard_draws_both_er_diagrams_with_the_differences(self):
        self.assertEqual(self.dump("head")[0], 0)
        self.assertEqual(self.dump("base")[0], 0)
        for lang, heading, added in (("en", "Data model (ER diagram)", "Added"), ("ja", "データ構造（ER図）", "追加")):
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
            self.assertEqual(code, 0, message)
            page = (self.out / "dashboard.html").read_text()
            self.assertIn(heading, page)
            self.assertIn('id="schema-orders"', page)
            self.assertIn('href="#schema"', page)
            self.assertEqual(page.count('<svg class="erd-svg"'), 2)
            self.assertIn(f"<b>{added}</b> order_items", page)
            self.assertIn("orders.amount: type: integer → bigint", page)
            self.assertEqual(page.count("<script"), 1)


if __name__ == "__main__":
    unittest.main()
