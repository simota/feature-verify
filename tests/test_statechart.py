"""Statecharts: recorded steps become states in parent states, marked where a never-reach rule breaks."""
import re
import unittest

import test_flow
import test_scenario_capture as capture_fixtures

import render
import statechart

SYSTEMS = [{"id": "shop", "name": "Shop", "kind": "ui"}, {"id": "db", "name": "DB", "kind": "database"},
           {"id": "admin", "name": "Admin", "kind": "admin"}]
NO_ADMIN_THEN_CART = {"id": "RL-002", "description": "After the admin page, never back to the cart",
                      "after": test_flow.screen("admin", "order"), "screen": test_flow.screen("shop", "cart")}
NO_ERROR = {"id": "RL-001", "description": "Checkout never ends on the error page", "screen": test_flow.screen("shop", "error")}


def after_steps():
    steps = test_flow.steps_after()
    return [*steps[:3], {"system": "admin", "screen": "order", "title": "Admin", "screenshot": "ART-009",
                         "action": {"kind": "navigate", "label": "back"}}, steps[3]]


def before_steps():
    return [{"system": "shop", "screen": "cart", "title": "Cart", "action": {"kind": "click", "label": "Checkout"}},
            {"system": "shop", "screen": "error", "title": "Error"}]


class Chart(unittest.TestCase):
    def test_a_state_broken_on_some_visits_may_break_and_the_shortest_path_leads_to_it(self):
        diagram = statechart.chart(after_steps(), [NO_ADMIN_THEN_CART])
        nodes = {n["screen"]: n for n in diagram["nodes"]}
        self.assertEqual((nodes["cart"]["mark"], nodes["cart"]["breaks"]), ("mayBreak", ["RL-002"]))
        self.assertTrue(nodes["order"]["lead"])
        self.assertFalse(nodes["confirm"]["lead"])
        self.assertEqual([(p["rule"]["id"], p["path"]) for p in diagram["paths"]], [("RL-002", [4, 5])])
        self.assertEqual((diagram["start"], diagram["end"]), (("shop", "cart"), ("shop", "cart")))
        self.assertEqual(statechart.legend(diagram), {"mayBreak": ["RL-002"]})

    def test_a_state_broken_on_every_visit_breaks(self):
        diagram = statechart.chart(before_steps(), [NO_ERROR, NO_ADMIN_THEN_CART])
        nodes = {n["screen"]: n for n in diagram["nodes"]}
        self.assertEqual(nodes["error"]["mark"], "breaks")
        self.assertTrue(nodes["cart"]["lead"])
        self.assertEqual(statechart.legend(diagram), {"breaks": ["RL-001"]})

    def test_the_listed_path_is_the_shortest_break_not_the_first(self):
        def at(name):
            return {"system": "shop", "screen": name, "title": name.upper(), "action": {"kind": "click", "label": "go"}}
        steps = [at("a"), at("x"), at("y"), at("t"), at("a"), at("t")]
        rule = {"id": "RL-009", "description": "never T after A", "after": test_flow.screen("shop", "a"),
                "screen": test_flow.screen("shop", "t")}
        diagram = statechart.chart(steps, [rule])
        self.assertEqual([p["path"] for p in diagram["paths"]], [[5, 6]])
        nodes = {n["screen"]: n for n in diagram["nodes"]}
        self.assertTrue(nodes["a"]["lead"])
        self.assertFalse(nodes["x"]["lead"] or nodes["y"]["lead"])

    def test_violating_visits_follow_the_rule_window(self):
        steps = [*after_steps(), {**after_steps()[3]}, {**after_steps()[4]}]
        self.assertEqual(statechart.violations(steps, NO_ADMIN_THEN_CART), [[4, 5], [6, 7]])
        unless = {**NO_ADMIN_THEN_CART, "unless": test_flow.screen("shop", "cart")}
        self.assertEqual(statechart.violations(steps, {**unless, "screen": test_flow.screen("db", "orders")}), [])


class Mermaid(unittest.TestCase):
    def test_parent_states_pseudo_states_labels_and_marks(self):
        text = statechart.mermaid(statechart.chart(after_steps(), [NO_ADMIN_THEN_CART]), SYSTEMS, 'UC-001 ·\n"After"')
        self.assertTrue(text.startswith('---\ntitle: "UC-001 · \\"After\\""\n---\nstateDiagram-v2\n'))
        self.assertIn('  state "Shop" as g0 {\n    s0: Cart\n    s1: Confirm\n  }', text)
        self.assertIn('  state "Admin" as g2 {\n    s3: Admin\n  }', text)
        self.assertIn("  [*] --> s0\n", text)
        self.assertIn("  s0 --> s1: Checkout\n", text)
        self.assertIn("  s3 --> s0: back\n", text)
        self.assertIn("  s0 --> [*]\n", text)
        self.assertIn("  class s0 mayBreak\n", text)
        self.assertIn("  class s3 bugPath\n", text)
        self.assertIn("  classDef breaks fill:#ffecee", text)

    def test_record_text_cannot_end_a_statement(self):
        self.assertEqual(statechart.mm('a: b\n"c" %%{x}; _y'), "a#58; b #34;c#34; #37;#37;#123;x#125;#59; #95;y")
        self.assertEqual(statechart.mm("注文確定"), "注文確定")
        self.assertEqual(statechart.mm(" \t"), "#32;")
        # Mermaid reads `direction LR` anywhere in a state body as a direction statement.
        self.assertEqual(statechart.mm("Set direction  lr"), "Set direction#32;lr")
        self.assertEqual(statechart.mm("Direction TB"), "Direction#32;TB")
        self.assertEqual(statechart.mm("direction left"), "direction left")
        # Mermaid picks the C4 diagram type for these words anywhere in the text.
        self.assertEqual(statechart.mm("C4Container x"), "C#52;Container x")
        self.assertEqual(statechart.mm("C4 model"), "C4 model")
        steps = [{"system": "shop", "screen": "x", "title": "}\nstate evil {", "action": {"kind": "click", "label": "--> [*]"}},
                 {"system": "shop", "screen": "y", "title": "Y"}]
        text = statechart.mermaid(statechart.chart(steps), SYSTEMS)
        body = [line.strip() for line in text.splitlines()]
        self.assertIn("s0: #125; state evil #123;", body)
        self.assertIn("s0 --> s1: --#62; #91;#42;#93;", body)


class Drawing(unittest.TestCase):
    def test_svg_nests_states_in_parents_and_carries_the_marks(self):
        page = statechart.svg(statechart.chart(after_steps(), [NO_ADMIN_THEN_CART]), SYSTEMS,
                              {"title": "<UC>", "breaks": "Breaks"}, "p")
        self.assertEqual(page.count('class="sc-parent'), 3)
        self.assertEqual(page.count('<g class="sc-state'), 4)
        self.assertIn('class="sc-state g0 mayBreak"', page)
        self.assertIn('class="sc-state g2 bugPath"', page)
        self.assertEqual(page.count('class="sc-start"'), 2)  # the start dot and the end's inner dot
        self.assertEqual(page.count('class="sc-end"'), 1)
        self.assertIn("cart · Breaks: RL-002</title>", page)
        self.assertIn("&lt;UC&gt;", page)
        self.assertNotIn("<UC>", page)

    def test_dashboard_block_draws_before_and_after_with_paths_and_source(self):
        plan = {**capture_fixtures.plan(), "rules": [NO_ERROR, NO_ADMIN_THEN_CART]}
        chosen = {state: {"run": {"id": f"RUN-00{n}"}, "status": "ok", "manifest": {"steps": steps}}
                  for n, (state, steps) in enumerate((("before", before_steps()), ("after", after_steps())), 1)}
        for lang, heading, may, path in (("en", "Statechart", "Breaks on some visits", "#4 [Admin] Admin —back→ #5 [Shop] Cart"),
                                         ("ja", "ステートチャート", "一部の訪問で違反", "#4 [Admin] Admin —back→ #5 [Shop] Cart")):
            with self.subTest(lang=lang):
                page = render.flow_pattern(plan, chosen, {}, {}, render.TEXT[lang])
                self.assertIn(f"<h4>{heading}</h4>", page)
                self.assertEqual(page.count('<svg class="flow-svg statechart"'), 2)
                self.assertIn(f'<li class="mayBreak"><b>{may}</b>: RL-002</li>', page)
                self.assertIn('<li class="breaks">', page)
                self.assertIn(path.replace(">", "&gt;"), page)
                self.assertEqual(len(re.findall(r'<pre class="sc-source" tabindex="0">---\ntitle: ', page)), 2)
                self.assertIn("class s1 breaks", page)


if __name__ == "__main__":
    unittest.main()
