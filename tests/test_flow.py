"""Screen-transition diagrams: recorded steps become before/after graphs with their screenshots."""
import copy
import json
import re
import textwrap
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures

import contract_check
import flow
import render
import scenarios
import vrecord
from vrecord import RecordError

# Before the change the cart cannot go on; after it, checkout reaches confirmation, the database
# and the admin screen, and the customer can return to the cart.
STEPS = '''
    def shot(name):
        (result / (name + ".png")).write_bytes(bytes.fromhex(os.environ["FLOW_PNG"]))
        return "out/" + name + ".png"
    if before:
        steps = [{"system": "shop", "screen": "cart", "title": "Cart", "screenshot": shot("cart"),
                  "action": {"kind": "click", "label": "Checkout"}, "checkpoint": "CP-001"},
                 {"system": "shop", "screen": "error", "title": "Checkout unavailable", "screenshot": shot("error")}]
    else:
        steps = [{"system": "shop", "screen": "cart", "title": "Cart", "screenshot": shot("cart"),
                  "action": {"kind": "click", "label": "Checkout"}, "checkpoint": "CP-001"},
                 {"system": "shop", "screen": "confirm", "title": "Order <confirmed>", "screenshot": shot("confirm"),
                  "action": {"kind": "db", "label": "insert order"}},
                 {"system": "db", "screen": "orders", "title": "orders row", "checkpoint": "CP-002",
                  "action": {"kind": "navigate", "label": "open admin"}},
                 {"system": "admin", "screen": "order", "title": "Admin order", "screenshot": shot("admin"),
                  "action": {"kind": "navigate", "label": "back to shop"}, "checkpoint": "CP-003"},
                 {"system": "shop", "screen": "cart", "title": "Cart", "screenshot": shot("cart2")}]
    manifest["steps"] = steps
    if mode != "stale-manifest":'''


def steps_after():
    return [{"system": "shop", "screen": "cart", "title": "Cart", "screenshot": "ART-001",
             "action": {"kind": "click", "label": "Checkout"}},
            {"system": "shop", "screen": "confirm", "title": "Confirm", "screenshot": "ART-002",
             "action": {"kind": "db", "label": "insert"}},
            {"system": "db", "screen": "orders", "title": "orders row", "action": {"kind": "navigate", "label": "back"}},
            {"system": "shop", "screen": "cart", "title": "Cart", "screenshot": "ART-003"}]


class Graph(unittest.TestCase):
    def test_repeated_screens_collapse_and_every_transition_keeps_its_steps(self):
        diagram = flow.graph(steps_after())
        self.assertEqual([n["screen"] for n in diagram["nodes"]], ["cart", "confirm", "orders"])
        self.assertEqual(diagram["nodes"][0]["visits"], [1, 4])
        edges = {(e["from"][1], e["to"][1]): e for e in diagram["edges"]}
        self.assertEqual(set(edges), {("cart", "confirm"), ("confirm", "orders"), ("orders", "cart")})
        self.assertTrue(edges[("confirm", "orders")]["connection"])
        self.assertFalse(edges[("cart", "confirm")]["connection"])
        self.assertEqual(edges[("orders", "cart")]["steps"], [3])

    def test_compare_marks_added_and_removed_screens_and_transitions(self):
        before = flow.graph([{"system": "shop", "screen": "cart", "title": "Cart",
                              "action": {"kind": "click", "label": "Checkout"}},
                             {"system": "shop", "screen": "error", "title": "Error"}])
        after = flow.graph(steps_after())
        changes = flow.compare(before, after)
        self.assertEqual([n["screen"] for n in changes["nodes"]["added"]], ["confirm", "orders"])
        self.assertEqual([n["screen"] for n in changes["nodes"]["removed"]], ["error"])
        self.assertEqual(before["nodes"][0]["change"], "same")
        self.assertEqual(len(changes["edges"]["removed"]), 1)
        self.assertEqual(flow.compare(None, after), {})

    def test_svg_escapes_text_draws_screenshots_and_marks_missing_ones(self):
        diagram = flow.graph([{**steps_after()[0], "title": "<script>x</script>"}, *steps_after()[1:]])
        systems = [{"id": "shop", "name": "Shop & co", "kind": "ui"}, {"id": "db", "name": "DB", "kind": "database"},
                   {"id": "admin", "name": "Admin", "kind": "admin"}]
        labels = {"title": "Flow", "connection": "connection", "missing": "Not captured", "added": "Added", "removed": "Removed"}
        page = flow.svg(diagram, systems, lambda aid: None if aid == "ART-002" else f"evidence/{aid}.png", labels, "p")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn('<image href="evidence/ART-001.png"', page)
        self.assertIn("Not captured", page)
        self.assertIn("Shop &amp; co", page)
        self.assertNotIn("Admin</tspan>", page)  # a lane appears only when a step visits its system
        self.assertEqual(page.count('class="flow-node'), 3)
        self.assertIn("#1 click: Checkout", page)

    def test_long_labels_are_cut_on_the_diagram_with_the_full_text_kept_in_title(self):
        self.assertEqual(len(flow.lines("x" * 100, 26, 2)), 2)
        self.assertTrue(flow.lines("x" * 100, 26, 2)[-1].endswith("…"))
        self.assertEqual(flow.lines("画面" * 20, 10, 9)[0], "画面画面画")


def screen(system, name):
    return {"system": system, "screen": name}


class Rules(unittest.TestCase):
    """A plan's `never reach` rules are checked against one recorded path; the first counterexample is drawn."""
    def test_a_rule_returns_the_steps_from_its_opening_screen_to_the_forbidden_one(self):
        steps = steps_after()
        self.assertEqual(flow.check_rule(steps, {"screen": screen("db", "orders")}),
                         {"violated": True, "exercised": True, "path": [1, 2, 3]})
        self.assertEqual(flow.check_rule(steps, {"screen": screen("shop", "cart"), "after": screen("shop", "confirm")})["path"],
                         [2, 3, 4])
        self.assertEqual(flow.check_rule(steps, {"screen": screen("shop", "cart"), "after": screen("shop", "confirm"),
                                                 "unless": screen("db", "orders")}),
                         {"violated": False, "exercised": True, "path": []})
        self.assertEqual(flow.check_rule(steps, {"screen": screen("shop", "cart"), "after": screen("shop", "error")}),
                         {"violated": False, "exercised": False, "path": []})

    def test_status_compares_base_with_head(self):
        bad, good = {"violated": True, "exercised": True}, {"violated": False, "exercised": True}
        idle = {"violated": False, "exercised": False}
        for before, after, status in ((bad, good, "fixed"), (good, good, "held"), (None, good, "held"),
                                      (good, bad, "violated"), (None, bad, "violated"), (bad, bad, "still_violated"),
                                      (bad, idle, "untested"), (bad, None, "untested")):
            with self.subTest(before=before, after=after):
                self.assertEqual(flow.rule_status(before, after), status)

    def test_svg_draws_the_counterexample_in_red_and_names_the_rule_on_the_forbidden_screen(self):
        diagram = flow.graph(steps_after())
        systems = [{"id": "shop", "name": "Shop", "kind": "ui"}, {"id": "db", "name": "DB", "kind": "database"}]
        labels = {"title": "Flow", "connection": "c", "missing": "m", "added": "A", "removed": "R", "violation": "Violated"}
        page = flow.svg(diagram, systems, lambda aid: None, labels, "p", violations=[("RL-001", [2, 3])])
        self.assertEqual(page.count('class="flow-node same violation"'), 2)  # confirm and orders, not cart
        self.assertEqual(page.count("violation\""), 3)  # the two screens and the one transition between them
        self.assertIn("orders · #3 · Violated: RL-001</title>", page)
        self.assertEqual(page.count('class="flow-badge flow-rule"'), 1)
        self.assertNotIn("violation", flow.svg(diagram, systems, lambda aid: None, labels, "p"))

    def test_plan_rules_are_validated(self):
        plan = capture_fixtures.plan()
        good = {"id": "RL-001", "description": "Never on the error page", "screen": screen("shop", "error"),
                "after": screen("shop", "cart"), "unless": screen("admin", "order")}
        scenarios.validate_use_case({**plan, "rules": [good]})
        scenarios.validate_use_case(plan)
        for rules, message in (([], "nonempty"), ([{**good, "id": "R-1"}], "RL ID"), ([good, good], "duplicate rule"),
                               ([{**good, "screen": screen("mail", "x")}], "unknown system"),
                               ([{**good, "after": good["screen"]}], "must differ"),
                               ([{**good, "extra": 1}], "optionally after"),
                               ([{**good, "screen": {"system": "shop"}}], "system and screen")):
            with self.subTest(message=message), self.assertRaisesRegex(RecordError, message):
                scenarios.validate_use_case({**plan, "rules": rules})

    def test_dashboard_lists_each_rule_before_and_after(self):
        plan = {**capture_fixtures.plan(), "rules": [
            {"id": "RL-001", "description": "Checkout never ends on the error page", "screen": screen("shop", "error")},
            {"id": "RL-002", "description": "After the admin page, never <back> to the cart",
             "after": screen("admin", "order"), "screen": screen("shop", "cart")}]}
        before = [{"system": "shop", "screen": "cart", "title": "Cart", "action": {"kind": "click", "label": "Checkout"}},
                  {"system": "shop", "screen": "error", "title": "Error"}]
        after = [*steps_after()[:3], {"system": "admin", "screen": "order", "title": "Admin",
                                      "action": {"kind": "navigate", "label": "back"}}, steps_after()[3]]
        chosen = {state: {"run": {"id": f"RUN-00{n}"}, "status": "ok", "manifest": {"steps": steps}}
                  for n, (state, steps) in enumerate((("before", before), ("after", after)), 1)}
        for lang, fixed, violated in (("en", "Fixed", "Violated #4–#5"), ("ja", "修正済み", "違反 #4–#5")):
            page = render.flow_pattern(plan, chosen, {}, {}, render.TEXT[lang])
            self.assertIn(f'<tr class="flow-rule-fixed"><td>RL-001</td>', page)
            self.assertIn(f"<b>{fixed}</b>", page)
            self.assertIn('<tr class="flow-rule-violated"><td>RL-002</td>', page)
            self.assertIn(violated, page)
            self.assertIn("&lt;back&gt;", page)
            self.assertNotIn("<back>", page)
            self.assertEqual(page.count('class="flow-badge flow-rule"'), 2)  # error before, cart after


class Shape(unittest.TestCase):
    def manifest(self, **step):
        plan = capture_fixtures.plan()
        base = {"system": "shop", "screen": "cart", "title": "Cart", "screenshot": "out/cart.png"}
        return plan, {"use_case": "UC-001", "run_token": "t", "correlation_id": "c", "systems": {},
                      "checkpoints": [], "steps": [{**base, **step}]}

    def test_ui_steps_need_a_screenshot_and_other_systems_have_none(self):
        plan, manifest = self.manifest()
        scenarios.validate_manifest(manifest, plan)
        for change, message in (({"screenshot": None}, "needs a screenshot"),
                                ({"system": "db"}, "needs a screenshot"),
                                ({"system": "mail"}, "unknown system"),
                                ({"checkpoint": "CP-009"}, "unknown checkpoint"),
                                ({"action": {"kind": "teleport", "label": "x"}}, "action"),
                                ({"extra": 1}, "expected system")):
            with self.subTest(change=change):
                plan, manifest = self.manifest(**change)
                if change.get("screenshot", "") is None:
                    del manifest["steps"][0]["screenshot"]
                with self.assertRaisesRegex(RecordError, message):
                    scenarios.validate_manifest(manifest, plan)

    def test_steps_stay_optional_and_bounded(self):
        plan, manifest = self.manifest()
        del manifest["steps"]
        scenarios.validate_manifest(manifest, plan)
        manifest["steps"] = []
        with self.assertRaisesRegex(RecordError, "steps"):
            scenarios.validate_manifest(manifest, plan)


class FlowCapture(unittest.TestCase):
    capture = capture_fixtures.ScenarioCapture.capture

    def setUp(self):
        suite = capture_fixtures.SCENARIO_SUITE.replace('\nif mode != "stale-manifest":', textwrap.dedent(STEPS).rstrip(), 1)
        self.assertIn("manifest[\"steps\"]", suite)
        patcher = mock.patch.dict("os.environ", {"FLOW_PNG": fixtures.PNG.hex()})
        patcher.start()
        self.addCleanup(patcher.stop)
        with mock.patch.object(capture_fixtures, "SCENARIO_SUITE", suite):
            capture_fixtures.ScenarioCapture.setUp(self)

    def before(self):
        base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        return self.capture(label="base", cwd=base)

    def test_capture_binds_each_step_screenshot_to_this_run(self):
        self.assertEqual(self.capture()[0], 0)
        record = vrecord.load(self.out)
        run = record["runs"][-1]
        arts = {a["id"]: a for a in record["artifacts"]}
        steps = run["scenario"]["manifest"]["steps"]
        self.assertEqual(len(steps), 5)
        for step in steps:
            if "screenshot" in step:
                self.assertEqual((arts[step["screenshot"]]["kind"], arts[step["screenshot"]]["run"]), ("screenshot", run["id"]))
        attempt = scenarios.review_context(self.out, record, "UC-001", run["id"])
        self.assertEqual((attempt["status"], attempt["flow_problems"]), ("ok", []))

    def test_rewritten_step_binding_is_refused(self):
        self.assertEqual(self.capture()[0], 0)
        record = vrecord.load(self.out)
        run = record["runs"][-1]
        manifest = copy.deepcopy(run["scenario"]["manifest"])
        first, second = [s for s in manifest["steps"] if "screenshot" in s][:2]
        first["screenshot"], second["screenshot"] = second["screenshot"], first["screenshot"]
        arts = {a["id"]: a for a in record["artifacts"]}
        captured = vrecord.safe_artifact_path(self.out, arts[run["scenario"]["manifest_artifact"]]["path"])
        captured.chmod(0o644)
        captured.write_text(json.dumps(manifest, sort_keys=True))
        run["scenario"]["manifest"] = manifest
        with self.assertRaisesRegex(RecordError, "not the captured file"):
            scenarios._manifest(self.out, record["use_cases"][0], run, arts, {})

    def test_dashboard_draws_before_and_after_with_the_differences(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.before()[0], 0)
        for lang, heading, added in (("en", "Screen transitions", "Added"), ("ja", "画面遷移図", "追加")):
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
            self.assertEqual(code, 0, message)
            page = (self.out / "dashboard.html").read_text()
            self.assertIn(heading, page)
            self.assertEqual(page.count('<svg class="flow-svg"'), 2)
            self.assertIn(f"{added}: [Shop] Order &lt;confirmed&gt;", page)
            self.assertIn("[Shop] Checkout unavailable", page)
            self.assertIn("click: Checkout", page)
            self.assertIn('class="flow-edge added connection"', page)
            self.assertIn('class="flow-node removed"', page)
            self.assertNotIn("<confirmed>", page)
            self.assertEqual(len(re.findall(r'<image href="evidence/screenshot/', page)), 5)  # after: cart, confirm, admin; before: cart, error
            self.assertEqual(page.count("<script"), 1)

    def test_gate_requires_steps_in_both_states_and_a_snapshot_of_each_planned_database(self):
        def gate():
            record = vrecord.load(self.out)
            evaluation, broken, _ = vrecord.evaluate_all(self.out, record)
            return list(contract_check.record_violations(record, evaluation, broken, out=self.out))
        self.assertEqual(self.capture()[0], 0)
        violations = gate()
        self.assertIn("UC-001: no screen-transition steps in any base attempt; the e2e harness writes steps into "
                      "its scenario manifest", violations)
        self.assertFalse(any("steps in any head" in v for v in violations))
        self.assertIn("no schema snapshot of database db; dump its schema at head and base with an output probe "
                      "(feature-verify-schema/1) for the ER diagrams", violations)
        self.assertEqual(self.before()[0], 0)
        self.assertFalse(any("screen-transition steps" in v for v in gate()))

    def test_a_record_without_steps_says_how_to_get_the_diagram(self):
        record = vrecord.load(self.out)
        plan = record["use_cases"][0]
        page = render.flow_section(plan, {"attempts": []}, {}, {}, render.TEXT["en"])
        self.assertIn("No screen-transition steps were recorded", page)


if __name__ == "__main__":
    unittest.main()


class FlowInstructions(FlowCapture):
    def test_llm_instructions_give_each_use_case_its_screen_operations(self):
        import testdocs
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.before()[0], 0)
        for lang, heading, click, row in (
                ("ja", "画面操作手順", "クリック: Checkout", "| 1 | Shop | Cart (cart) | クリック: Checkout | Order <confirmed> (confirm) | CP-001"),
                ("en", "Screen operation steps", "Click: Checkout", "| 1 | Shop | Cart (cart) | Click: Checkout | Order <confirmed> (confirm) | CP-001")):
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
            self.assertEqual(code, 0, message)
            text = (self.out / testdocs.INSTRUCTIONS).read_text(encoding="utf-8")
            with self.subTest(lang=lang):
                self.assertIn(f"## 6. {heading}", text)
                self.assertIn("### UC-001", text)
                self.assertIn(row, text)
                self.assertIn(click, text)
                # The walk is the head attempt's: the after screens, never the base error screen.
                self.assertIn("Admin order (order)", text)
                self.assertNotIn("Checkout unavailable", text)
                self.assertRegex(text, r"\| 5 \| Shop \| Cart \(cart\) \| — \| \S+ \| — \| evidence/screenshot/")
                self.assertIn('"screens": [', text)
