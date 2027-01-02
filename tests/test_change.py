"""The comparison both reports open with: what corresponds to what, how each kind of change is shown, the
capture of layouts and the gate rules that keep the comparison from misleading."""
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

import test_pipeline as fixtures
from test_pipeline import quiet

import change
import contract_check
import imagediff
import pairing
import render
import run_capture
import validation
import video_scenes
import vrecord

CONDITIONS = {"viewport": "400x300", "pixel_ratio": 1, "language": "ja", "time_zone": "Asia/Tokyo", "theme": "light",
              "motion": "no-preference", "fonts": "loaded", "browser": "test"}
SIZE = (400, 300)


def layout(*elements, **conditions):
    """Elements as (tag, text, x, y) plus optional fields."""
    items = []
    for tag, text, x, y, *rest in elements:
        items.append({"tag": tag, "text": text, "box": [x, y, 80, 16], "heading": "Orders", "style": "s", **(rest[0] if rest else {})})
    return {"format": pairing.FORMAT, "conditions": {**CONDITIONS, **conditions}, "elements": items, "scroll": [0, 0], "page": list(SIZE)}


def png(rows=(), size=SIZE):
    """White, with each (top, bottom, value) of ROWS filled."""
    lines = [bytes([255]) * size[0] * 3 for _ in range(size[1])]
    for top, bottom, value in rows:
        for y in range(top, bottom):
            lines[y] = bytes([value]) * 90 + bytes([y % 251, 9, 77]) + lines[y][93:]
    return imagediff._png(*size, lines)


HEAD = [("h2", "Orders", 10, 10), ("p", "First row", 10, 40), ("p", "Last row", 10, 80)]


class Matching(unittest.TestCase):
    def found(self, before, after):
        return pairing.element_changes(before, after, SIZE, SIZE)

    def test_content_pushed_down_by_an_insertion_is_moved_not_changed(self):
        found = self.found(layout(*HEAD), layout(*HEAD[:2], ("p", "Delivery today", 10, 70), ("p", "Last row", 10, 120)))
        self.assertEqual([(c["kind"], c["texts"]) for c in found["changes"]], [("added", ["Delivery today"])])
        self.assertEqual((found["kept"], found["shift"], found["texts"]), (3, (0, 40), 3))
        self.assertEqual(found["changes"][0]["anchor"], (10, 40, 80, 16))

    def test_changed_removed_and_restyled_elements_are_told_apart(self):
        before = layout(*HEAD, ("p", "Shipping fee ¥500", 10, 110, {"id": "fee"}), ("p", "Old notice", 10, 140))
        after = layout(*HEAD[:2], ("p", "Last row", 10, 80, {"style": "bold"}), ("p", "Shipping fee ¥800", 10, 110, {"id": "fee"}))
        kinds = {c["kind"]: c for c in self.found(before, after)["changes"]}
        self.assertEqual(set(kinds), {"style", "text", "removed"})
        self.assertEqual((kinds["text"]["from"], kinds["text"]["to"]), ("Shipping fee ¥500", "Shipping fee ¥800"))

    def test_the_same_capture_twice_has_no_change(self):
        self.assertEqual(self.found(layout(*HEAD), layout(*HEAD))["changes"], [])

    def test_one_value_lost_in_several_rows_is_one_change_with_its_rows_and_places(self):
        def row(n, name, *stock):
            return [("td", name, 10, n), *(("span", s, 200, n, {"row": name, "column": "Stock"}) for s in stock)]
        before = layout(*row(40, "Cable", "Sold out"), *row(80, "Mouse", "7"), *row(120, "Camera", "Sold out"))
        after = layout(*row(40, "Cable"), *row(80, "Mouse", "7"), *row(120, "Camera"))
        gone, = self.found(before, after)["changes"]
        self.assertEqual((gone["kind"], gone["count"], gone["rows"]), ("removed", 2, ["Cable", "Camera"]))
        self.assertEqual(gone["ghosts"], [(200, 40, 80, 16), (200, 120, 80, 16)])

    def test_a_menu_laid_out_again_is_not_a_removal_but_a_lost_text_is(self):
        before = layout(("nav", "Classes Bookings Profile", 10, 10), ("p", "Seats 2", 10, 80), ("button", "Call", 10, 100), ("p", "Call us", 10, 130))
        after = layout(("a", "Profile", 10, 40), ("a", "Classes", 100, 40), ("a", "Bookings", 200, 40), ("p", "Call us", 10, 130))
        texts = [t for c in self.found(before, after)["changes"] if c["kind"] == "removed" for t in c["texts"]]
        self.assertIn("Call", texts)
        self.assertIn("Seats 2", texts)
        added = [t for c in self.found(before, after)["changes"] if c["kind"] == "added" for t in c["texts"]]
        self.assertEqual(added, [])

    def test_what_stayed_is_named_by_section_column_and_control(self):
        def page(stock, *rest):
            whole = layout(("button", "Save", 10, 90), *rest)
            whole["elements"][:0] = [{"tag": "td", "text": text, "box": [x, 40, 80, 20], "id": "", "heading": "Goods", "column": column, "row": "", "label": "", "style": ""}
                                     for x, column, text in ((10, "Item", "Cable"), (100, "Stock", stock))]
            return whole
        found = self.found(page("3"), page("4"))
        self.assertEqual((found["kept_columns"], found["kept_controls"]), (["Item"], ["Save"]))
        found = self.found(page("3"), layout(("p", "Cable", 10, 40)))      # the text outlives its table; the column does not
        self.assertEqual((found["kept_columns"], found["kept_controls"]), ([], []))

    def test_a_column_changed_in_one_row_says_how_many_rows_stayed(self):
        def page(title, *states):
            whole = layout(("h2", title, 10, 10, {"heading": title}))
            whole["elements"] += [{"tag": "td", "text": text, "box": [x, 40 + 30 * n, 80, 20], "id": "", "heading": title, "column": column, "row": f"R{n}", "label": "", "style": ""}
                                  for n, state in enumerate(states) for x, column, text in ((10, "Site", f"Site {n}"), (100, "State", state))]
            return whole
        found = self.found(page("Limit 0.2", "Fine 1", "Fine 2", "Fine 3"), page("Limit 0.3", "Fine 1", "Low", "Fine 3"))
        self.assertEqual((found["kept_columns"], found["kept_cells"]), (["Site"], [("State", 2, 3)]))

    def test_items_numbered_on_after_an_insertion_are_one_change(self):
        before = layout(("h2", "1. Arrive", 10, 10), ("h2", "2. Bins", 10, 60), ("h2", "3. Pets", 10, 110))
        after = layout(("h2", "1. Arrive", 10, 10), ("h2", "2. Bears", 10, 60), ("h2", "3. Bins", 10, 110), ("h2", "4. Pets", 10, 160))
        kinds = [(c["kind"], c["texts"][-1], c["count"]) for c in self.found(before, after)["changes"]]
        self.assertEqual(kinds, [("added", "2. Bears", 1), ("text", "3. Bins", 2)])

    def test_a_control_that_was_switched_off_is_not_named_as_still_there(self):
        on, off = (layout(("button", "Cash", 10, 10, {"disabled": x}), ("button", "Card", 10, 50)) for x in (False, True))
        self.assertEqual(self.found(on, off)["kept_controls"], ["Card"])

    def test_the_same_button_taken_from_every_row_is_one_change(self):
        def rows(*names):
            return layout(*(x for y in (40, 90) for x in [("p", f"Visit {y}", 10, y), *(("button", n, 100 * k, y + 20) for k, n in enumerate(names, 1))]))
        gone, = self.found(rows("Map", "Call", "More"), rows("Map", "More"))["changes"]
        self.assertEqual((gone["name"], gone["count"], len(gone["ghosts"])), ("Call", 2, 2))

    def test_a_button_taken_from_a_row_leaves_its_place_beside_its_neighbour(self):
        gone, = self.found(layout(("button", "Copy link", 200, 40), ("button", "Invite", 300, 40)), layout(("button", "Invite", 300, 40)))["changes"]
        self.assertEqual(gone["ghosts"], [(200, 40, 80, 16)])

    def test_a_rewritten_button_is_told_once_and_a_bare_figure_by_the_text_beside_it(self):
        def screen(note, count):
            return layout(("button", "Pay cash " + note, 10, 40, {"id": "cash", "box": [10, 40, 200, 40], "heading": ""}),
                          ("small", note, 20, 60, {"heading": ""}), ("span", "To reorder", 10, 120, {"heading": ""}), ("b", count, 100, 120, {"heading": "", "id": "n"}))
        changes = self.found(screen("at the desk", "3"), screen("has ended", "4"))["changes"]
        self.assertEqual([(c["kind"], c["name"]) for c in changes], [("text", ""), ("text", "To reorder")])

    def test_a_title_told_in_other_pieces_is_still_there(self):
        before = layout(("h2", "No. 2081 Mocha", 10, 10), ("p", "Allergy: penicillin", 10, 40), ("p", "Weight", 10, 80))
        after = layout(("h2", "Mocha", 10, 10), ("p", "Weight", 10, 40), ("span", "2081", 10, 80), ("span", "No", 60, 80))
        gone = [c["texts"] for c in self.found(before, after)["changes"] if c["kind"] == "removed"]
        self.assertEqual(gone, [["Allergy: penicillin"]])
        numbers = [("p", "16", 10, 80), ("p", "30", 10, 120), ("p", "15", 10, 160)]
        before, after = (layout(("p", f"Orders close {time}", 10, 10), *numbers) for time in ("16:30", "15:30"))
        change, = self.found(before, after)["changes"]
        self.assertIn("16:30", "".join(change["texts"]))

    def test_a_row_that_opens_with_a_number_goes_by_its_name_too(self):
        def screen(fade):
            return layout(*[("td", text, x, 40, {"row": "14", "column": column}) for text, x, column in (("Father enters", 60, "Cue"), (fade, 200, "Fade"))])
        change, = self.found(screen("3.0 s"), screen("5.0 s"))["changes"]
        self.assertEqual(change["row"], "14 Father enters")

    def test_without_layouts_rows_of_pixels_are_aligned(self):
        with tempfile.TemporaryDirectory() as name:
            old, new = Path(name, "a.png"), Path(name, "b.png")
            old.write_bytes(png([(20, 40, 10), (60, 80, 90)]))
            new.write_bytes(png([(20, 40, 10), (110, 130, 200)]))
            self.assertTrue(pairing.picture_changes(old, new)["changes"])
            self.assertEqual(pairing.picture_changes(old, old)["changes"], [])
            new.write_bytes(png(size=(200, 300)))
            self.assertIsNone(pairing.picture_changes(old, new))

    def test_conditions_that_differ_are_named(self):
        self.assertEqual(pairing.condition_gaps(layout(), layout()), [])
        self.assertEqual(pairing.condition_gaps(layout(), layout(theme="dark")), [("theme", "light", "dark")])


class Fixture(unittest.TestCase):
    def setUp(self):
        self.out = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.out, True)
        self.record = {"meta": {"feature": "Orders", "repo": "/srv/app"}, "criteria": [], "artifacts": [], "runs": [], "limitations": []}
        self.evaluation = {}

    def artifact(self, kind, data, name, **extra):
        aid = f"ART-{len(self.record['artifacts']) + 1:03d}"
        path = f"evidence/{kind}/{aid}-{name}"
        (self.out / path).parent.mkdir(parents=True, exist_ok=True)
        (self.out / path).write_bytes(data)
        self.record["artifacts"].append({"id": aid, "kind": kind, "path": path, "sha256": vrecord.sha256_file(self.out / path),
                                         **({"width": SIZE[0], "height": SIZE[1]} if kind == "screenshot" else {}), **extra})
        return aid

    def pictures(self, before, after, layouts=None):
        found = []
        for n, data in enumerate((before, after)):
            aid = self.artifact("screenshot", data, "shot.png")
            if layouts:
                self.artifact("layout", json.dumps(layouts[n]).encode(), "shot.png.layout.json", describes=aid)
            found.append(aid)
        return found

    def criterion(self, before, after, level="visual", verdict="Verified", **extra):
        cid = f"AC-{len(self.record['criteria']) + 1:03d}"
        self.record["criteria"].append({
            "id": cid, "statement": extra.pop("statement", "Delivery is shown"), "levels": [level], "verdict": verdict,
            "observations": [{"artifact": aid, "level": level, "state": state, "expected": "x", "observed": "x", "matches": True}
                             for state, aid in (("before", before), ("after", after)) if aid], **extra})
        self.evaluation[cid] = {"effective": verdict, "computed": verdict, "checks": [], "levels": {}, "counter": []}
        return cid

    def told(self, effect="improved", **extra):
        return {"before": "No delivery", "after": "Delivery is shown", "impact": "Buyers see when it arrives", "effect": effect, **extra}

    def panel(self, client=False, lang="en"):
        return change.panel(self.out, self.record, self.evaluation, {}, lang, client=client)


OLD = png([(40, 56, 30), (80, 96, 60)])
NEW = png([(40, 56, 30), (66, 90, 120), (120, 136, 60)])
OLD_LAYOUT = layout(*HEAD)
NEW_LAYOUT = layout(*HEAD[:2], ("p", "Delivery today", 10, 70), ("p", "Last row", 10, 120))


class Views(Fixture):
    def test_an_insertion_is_cut_from_both_sides_and_its_place_is_marked_before(self):
        self.criterion(*self.pictures(OLD, NEW, (OLD_LAYOUT, NEW_LAYOUT)), change=self.told())
        top, rest = self.panel()
        self.assertEqual(rest, "")             # one change needs no list
        self.assertIn('data-view="spot"', top)
        self.assertIn("Added here", top)
        self.assertIn("“Delivery today” was added", top)
        self.assertIn("What follows the change only moved down by 40 px", top)
        self.assertIn("Captured under the same conditions", top)
        self.assertEqual(top.count("data:image/png;base64,"), 3)   # two cuts and the locator
        self.assertNotRegex(top, r'<img(?![^>]*alt=)')

    def test_a_change_no_criterion_mentions_is_named(self):
        after = layout(*HEAD[:2], ("p", "Delivery today", 10, 70), ("p", "Last row", 10, 120), ("p", "Shipping fee ¥800", 10, 160, {"id": "fee"}))
        before = layout(*HEAD, ("p", "Shipping fee ¥500", 10, 110, {"id": "fee"}))
        self.criterion(*self.pictures(OLD, NEW, (before, after)), change=self.told(before="No delivery", after="Delivery today is shown"), statement="Delivery today is shown")
        top = self.panel()[0]
        self.assertIn("No criterion mentions: Orders: “Shipping fee ¥500” → “Shipping fee ¥800”", top)
        self.record["criteria"][0]["statement"] = "Shipping fee ¥800 and Delivery today are shown"
        self.assertNotIn("No criterion mentions", self.panel()[0])

    def test_the_opening_quotes_the_assessor_on_a_change_nobody_asked_for(self):
        self.criterion(*self.pictures(OLD, NEW, (OLD_LAYOUT, NEW_LAYOUT)), statement="The list is shown", change=self.told())
        for observation in self.record["criteria"][0]["observations"]:
            observation["observed"] = observation["expected"] = "The list"
        self.record["criteria"][0].pop("expected", None)
        self.record["limitations"] = ["“Delivery today” was added below the first row. Nobody asked for it"]
        told, = re.findall('<dd class="extra">([^<]*)', self.panel()[0])
        self.assertIn("“Delivery today” was added below the first row", told)
        self.assertNotIn("Nobody asked", told)

    def test_pictures_without_a_difference_say_so_and_show_what_the_test_saw(self):
        cid = self.criterion(*self.pictures(OLD, OLD), change=self.told(), checks=[{"test": "form::sent once", "run": "RUN-001", "level": "e2e"}])
        self.evaluation[cid].update(checks=[("ok", "")], counter=[[{"label": "base", "run": "RUN-002", "status": "failed", "message": "sent 2 times"}]])
        top = self.panel()[0]
        self.assertIn('data-view="same"', top)
        self.assertIn("The screens look the same", top)
        self.assertIn("sent 2 times", top)

    def test_what_did_not_exist_is_not_a_missing_capture(self):
        before, after = self.pictures(OLD, NEW)
        self.criterion(None, after, change=self.told(absent="before"))
        self.assertIn("Did not exist before the change", self.panel()[0])
        self.record["criteria"][0]["change"].pop("absent")
        top = self.panel()[0]
        self.assertIn("Not captured", top)
        self.assertNotIn("Did not exist", top)

    def test_a_part_that_is_new_on_a_shared_screen_is_shown_in_its_place(self):
        self.criterion(*self.pictures(OLD, NEW, (OLD_LAYOUT, NEW_LAYOUT)), change=self.told(absent="before"))
        top = self.panel()[0]
        self.assertIn('data-view="spot"', top)
        self.assertNotIn("Did not exist before the change", top)

    def test_a_test_that_passes_only_on_the_old_code_tells_the_versions_apart(self):
        cid = self.criterion(*self.pictures(OLD, NEW), change=self.told("worsened"), verdict="Failed", checks=[{"test": "app::csv stays", "run": "RUN-001", "level": "e2e"}])
        self.evaluation[cid]["checks"] = [("failed", "")]
        self.assertIn("No recorded test tells", self.panel()[0])
        for label, status in (("head", "failed"), ("base", "passed")):
            self.record["runs"].append({"id": label, "label": label, "junit": {"cases": [{"classname": "app", "name": "csv stays", "status": status}]}})
        self.assertIn("it passes on the old code and fails on the new", self.panel()[0])

    def test_each_criterion_lists_its_own_changes_and_counts_the_rest(self):
        after = layout(*HEAD[:2], ("p", "Delivery today", 10, 70), ("p", "Last row", 10, 120), ("p", "Shipping fee ¥800", 10, 160, {"id": "fee"}))
        shots = self.pictures(OLD, NEW, (layout(*HEAD, ("p", "Shipping fee ¥500", 10, 110, {"id": "fee"})), after))
        self.criterion(*shots, change=self.told("worsened"), statement="Shipping fee ¥800 is charged")
        self.criterion(*shots, change=self.told(after="Delivery today is shown"), statement="Delivery today is shown")
        top = self.panel()[0]
        self.assertIn("Shipping fee ¥500", top)
        self.assertNotIn("Delivery today” was added", top)
        self.assertIn("1 more belong to other criteria", top)
        self.assertIn("Other criteria (1)", top)

    def test_output_is_compared_by_key_and_list_items_by_identity(self):
        def document(orders, **extra):
            return self.artifact("output", json.dumps({"orders": orders, **extra}).encode(), "orders.json")
        a, b, c = ({"id": x, "amount": n} for x, n in (("A", 10), ("B", 20), ("C", 30)))
        self.criterion(document([a, b, c]), document([{**c, "amount": "30"}, {**a, "amount": "10"}], currency="JPY"), level="output", change=self.told("mixed"))
        found, same = change.Panel(self.out, self.record, self.evaluation, {}, "en").items(
            dict(zip(vrecord.STATES, self.record["artifacts"])))
        self.assertIn(("orders[].amount", "10 / 30", '"10" / "30"', 2), [(r["path"], r["old"], r["new"], r["count"]) for r in found])
        self.assertIn(("orders[id=B]", None), [(r["path"], r["new"]) for r in found])
        self.assertIn(("currency", None, '"JPY"'), [(r["path"], r["old"], r["new"]) for r in found])
        self.assertIn('orders[id=A].id = "A"', same)

    def test_a_key_renamed_in_every_element_is_two_rows(self):
        def feed(key, *levels):
            return self.artifact("output", json.dumps({"stations": [{"id": f"K{n}", key: x} for n, x in enumerate(levels)]}).encode(), "s.json")
        self.criterion(feed("cm", 182, 264), feed("m", 1.82, 2.64), level="output", change=self.told("mixed"))
        rows = change.Panel(self.out, self.record, self.evaluation, {}, "en").items(
            dict(zip(vrecord.STATES, self.record["artifacts"])))[0]
        self.assertEqual([(r["path"], r["old"], r["new"], r["count"]) for r in rows],
                         [("stations[].cm", "182 / 264", None, 2), ("stations[].m", None, "1.82 / 2.64", 2)])

    def test_an_output_too_long_to_match_is_not_called_the_same(self):
        lines = [f"line {n}" for n in range(3000)]
        old, new = (self.artifact("output", "\n".join([first, *lines]).encode(), "o.txt") for first in ("a", "b"))
        self.criterion(old, new, level="output", change=self.told("mixed"))
        top = self.panel()[0]
        self.assertIn("it was not compared", top)
        self.assertNotIn("The output is the same as before", top)
        self.record["criteria"][0]["observations"][1]["artifact"] = old
        self.assertIn("The output is the same as before", self.panel()[0])

    def test_an_item_a_criterion_is_about_is_no_unasked_change(self):
        pair = [self.artifact("output", json.dumps({"tools": [{"id": i, "ok": True} for i in ids]}).encode(), "t.json") for ids in (["G-1", "G-2"], ["G-1"])]
        self.criterion(*pair, level="output", change=self.told())
        self.assertIn('class="extra"', self.panel()[0])
        self.criterion(*pair, cid="AC-002", level="output", change=self.told(before="G-2 was handed over", absent="after"))
        self.assertNotIn('class="extra"', self.panel()[0])

    def test_steps_with_other_titles_are_no_round_and_no_screens_are_counted_where_none_changed(self):
        def path(*titles):
            return [{"system": "web", "screen": "extend", "title": x, "action": {"kind": "click", "label": "Next"}} for x in titles]
        self.assertIsNone(change.Panel.rounds(path("Period", "Reason", "Address")))
        self.assertEqual(change.Panel.rounds(path("Book 1", "Book 2", "Book 3")), (0, 1, 3))
        self.criterion(*self.pictures(OLD, NEW))
        view = change.Panel(self.out, self.record, self.evaluation, {}, "en")
        self.assertEqual(view.flow_count([path("Period", "Reason"), path("Period")]), "Actions 2 → 1")

    def test_a_new_unit_or_spelling_is_told_as_the_same_value(self):
        def feed(**fields):
            return self.artifact("output", json.dumps({"s": [{"id": n, **{k: v[n] for k, v in fields.items()}} for n in range(3)]}).encode(), "s.json")
        def kept(before, after):
            self.record["criteria"].clear()
            self.criterion(feed(**before), feed(**after), level="output", change=self.told("mixed"))
            return self.panel()[0]
        told = kept({"cm": [182, 264, 97], "on": ["no", "yes", "no"]}, {"m": [1.82, 2.64, 0.97], "on": [False, True, False]})
        self.assertIn("m is 0.01 times s[].cm in every element", told)
        self.assertIn("s[].on only changed its notation", told)
        told = kept({"cm": [182, 264, 97], "on": ["no", "yes", "no"]}, {"m": [1.82, 2.64, 0.5], "on": [False, True, True]})
        self.assertNotIn("times s[].cm", told)
        self.assertNotIn("only changed its notation", told)

    def test_a_record_that_vanished_from_a_list_is_named_by_what_tells_it_apart(self):
        def feed(*routes):
            return self.artifact("output", json.dumps({"buses": [{"next": "09:20", "route": r, "to": t} for r, t in routes]}).encode(), "feed.json")
        self.criterion(feed(("11", "A"), ("27", "B"), ("31", "C")), feed(("11", "A"), ("31", "C")), level="output", change=self.told("mixed"))
        top = self.panel()[0]
        self.assertIn("No criterion mentions: buses[route=27] removed", top)
        self.assertNotIn("route=31</code>", top)
        self.assertIn("buses[route=11, route=31]: next, route, to", top)
        self.assertIn("a change that no criterion mentions was found", change.caveat(top, "en"))
        self.assertEqual(change.caveat(self.panel()[0].replace('class="extra"', ""), "en"), "")

    def test_the_gravest_change_leads_and_the_others_are_listed(self):
        shots = self.pictures(OLD, NEW)
        self.criterion(*shots, change=self.told("improved"))
        self.criterion(*shots, change=self.told("mixed"))
        self.criterion(*shots, change=self.told("worsened", after="Total is gone"), verdict="Failed")
        top, rest = self.panel()
        self.assertIn("Total is gone", top)
        self.assertIn("Requirement not met", top)
        self.assertLess(rest.index('id="change-AC-002"'), rest.index('id="change-AC-001"'))

    def test_a_record_without_change_or_layouts_still_compares_from_pixels(self):
        self.criterion(*self.pictures(OLD, NEW))
        top = self.panel()[0]
        self.assertIn('data-view="spot"', top)
        self.assertIn("Capture conditions were not recorded", top)
        self.assertNotIn("chg-eff", top)

    def test_the_client_page_leaves_out_what_only_the_dashboard_may_show(self):
        self.criterion(*self.pictures(OLD, NEW), change=self.told())
        self.record["limitations"] = ["RUN-004 was slow", "The refund path was not checked"]
        dashboard, client = self.panel()[0], self.panel(client=True)[0]
        self.assertIn("RUN-004", dashboard)
        self.assertNotIn("RUN-004", client)
        self.assertNotIn("ART-", client)
        self.assertIn("The refund path was not checked", client)
        self.assertIn("1 more in the verification report", client)

    def test_undecodable_pictures_are_shown_whole_and_unsized_ones_do_not_fail(self):
        self.criterion(*self.pictures(b"\xff\xd8jpeg-a", b"\xff\xd8jpeg-b"), change=self.told())
        self.assertIn("this format cannot be cut", self.panel()[0])

    def test_both_languages_hold_the_same_texts(self):
        ja, en = change.TEXT["ja"], change.TEXT["en"]
        self.assertEqual(set(ja), set(en))
        for key in ja:
            if isinstance(ja[key], str):
                self.assertEqual(set(re.findall(r"{(\w+)", ja[key])), set(re.findall(r"{(\w+)", en[key])), key)


class Representative(Fixture):
    def test_every_page_and_the_gate_take_the_same_picture(self):
        # A log cited as a picture came first: the opening panel took it and showed no after picture,
        # while the comparison below it and the client summary showed the screenshot.
        shots = self.pictures(OLD, NEW, (OLD_LAYOUT, {**NEW_LAYOUT, "conditions": {**CONDITIONS, "language": "en"}}))
        cid = self.criterion(*shots, change=self.told())
        c = next(c for c in self.record["criteria"] if c["id"] == cid)
        after = next(o for o in c["observations"] if o["artifact"] == shots[1])
        log = {**self.record["artifacts"][1], "id": "ART-900", "kind": "log"}
        self.record["artifacts"].append(log)
        c["observations"].insert(0, {**after, "artifact": "ART-900"})
        self.evaluation[cid].update(perf=[], observations=[vrecord.Outcome("ok", "reviewed")] * len(c["observations"]))
        arts = {a["id"]: {"bytes": 1, **a} for a in self.record["artifacts"]}
        panel = change.Panel(self.out, self.record, self.evaluation, {}, "en")
        self.assertEqual({state: art["id"] for state, art in panel.shown(c, "visual").items()},
                         dict(zip(vrecord.STATES, shots)))
        page = render.comparison(self.record, self.evaluation, arts, {}, render.TEXT["en"], out=self.out)
        self.assertIn(f'href="#lb-{shots[1]}"', page)
        problems = list(contract_check.comparison_problems(self.record, self.evaluation, {}, self.out, lambda cid: False))
        self.assertIn("language ja before, en after", " ".join(problems))

    def test_a_mismatch_stands_for_its_side_before_any_match(self):
        arts = {"ART-001": {"kind": "screenshot"}, "ART-002": {"kind": "log"}, "ART-003": {"kind": "screenshot"}}
        def cited(*items):
            return [{"artifact": aid, "matches": matches} for aid, matches in items]
        for level, items, broken, wanted in (
                ("visual", (("ART-001", True), ("ART-003", False)), {}, "ART-003"),
                ("visual", (("ART-001", True), ("ART-003", True)), {"ART-001": "damaged"}, "ART-003"),
                ("visual", (("ART-999", True), ("ART-003", True)), {}, "ART-003"),
                ("visual", (("ART-002", True), ("ART-003", True)), {}, "ART-003"),
                ("output", (("ART-002", True), ("ART-003", True)), {}, "ART-002")):
            with self.subTest(level=level, items=items, broken=broken):
                self.assertEqual(pairing.representative(cited(*items), level, arts, broken)["artifact"], wanted)
        self.assertIsNone(pairing.representative([], "visual", arts, {}))


class Gate(Fixture):
    def problems(self, named=()):
        return list(contract_check.comparison_problems(self.record, self.evaluation, {}, self.out, lambda cid: cid in named))

    def test_a_complete_comparison_passes(self):
        self.criterion(*self.pictures(OLD, NEW, (OLD_LAYOUT, NEW_LAYOUT)), change=self.told())
        self.assertEqual(self.problems(), [])

    def test_old_records_are_not_affected(self):
        self.criterion(*self.pictures(OLD, NEW))
        self.criterion(None, self.record["artifacts"][1]["id"])
        self.assertEqual(self.problems(), [])

    def test_different_conditions_fail_unless_the_criterion_is_named(self):
        self.criterion(*self.pictures(OLD, NEW, (OLD_LAYOUT, {**NEW_LAYOUT, "conditions": {**CONDITIONS, "language": "en"}})))
        problem, = self.problems()
        self.assertIn("language ja before, en after", problem)
        self.assertEqual(self.problems(named=["AC-001"]), [])

    def test_a_change_told_for_some_criteria_only_fails(self):
        shots = self.pictures(OLD, NEW)
        self.criterion(*shots, change=self.told())
        self.criterion(*shots)
        self.assertIn("AC-002 has no change while AC-001 has one", self.problems()[0])

    def test_an_effect_its_evidence_contradicts_fails(self):
        self.criterion(*self.pictures(OLD, NEW), change=self.told("improved"))
        self.record["criteria"][0]["observations"][1]["matches"] = False
        self.assertIn("effect is improved but its evidence", self.problems()[0])
        self.record["criteria"][0]["change"]["effect"] = "worsened"
        self.assertEqual(self.problems(), [])

    def test_one_side_without_evidence_fails_unless_it_did_not_exist(self):
        self.criterion(None, self.pictures(OLD, NEW)[1], change=self.told())
        self.assertIn("one side only", self.problems()[0])
        self.record["criteria"][0]["change"]["absent"] = "before"
        self.assertEqual(self.problems(), [])

    def test_a_text_said_to_have_stayed_must_be_on_both_screens(self):
        self.criterion(*self.pictures(OLD, NEW, (OLD_LAYOUT, NEW_LAYOUT)), change=self.told(kept="“First row” and “Last row” are the same"))
        self.assertEqual(self.problems(), [])
        self.assertIn("“First row” and “Last row” are the same", self.panel()[0])
        self.record["criteria"][0]["change"]["kept"] = "“Delivery today” is the same; “Elsewhere” too"
        problem, = self.problems()
        self.assertIn("“Delivery today” stayed, but only the after screenshot", problem)

    def test_a_text_that_pushes_the_pictures_away_fails(self):
        self.criterion(*self.pictures(OLD, NEW), change=self.told(impact="x" * 100))
        self.assertEqual(self.problems(), [])
        self.record["criteria"][0]["change"]["impact"] = "変" * 51
        self.assertIn("takes 102 columns to say change.impact", self.problems()[0])

    def test_change_text_is_searched_for_what_the_summary_leaves_out(self):
        self.criterion(*self.pictures(OLD, NEW), change=self.told(impact="See RUN-001"))
        self.assertTrue(any("AC-001 change impact" in line for line in contract_check.summary_leaks(self.record)))

    def test_change_fields_are_validated(self):
        validation.validate_change(self.told(absent="after"), "AC-001")
        for wrong in ({"effect": "better"}, {"absent": "never"}, {"impact": ""}, {"kept": ""}, {"note": "x"}):
            with self.assertRaises(vrecord.RecordError):
                validation.validate_change({**self.told(), **wrong}, "AC-001")


class Capture(fixtures.Pipeline):
    def capture(self, code):
        (self.repo / "out").mkdir(exist_ok=True)
        return quiet(run_capture.main, str(self.out), "--level", "e2e", "--label", "head", "--junit", "out/junit.xml",
                     "--collect", "out/media", "--", sys.executable, "-c",
                     "import runpy,sys,pathlib,json;" + code + f";sys.argv=['suite.py',{fixtures.PNG.hex()!r}];runpy.run_path('suite.py',run_name='__main__')")

    def test_a_layout_beside_a_picture_is_registered_as_describing_it(self):
        text = json.dumps(layout(*HEAD))
        code, output = self.capture(f"p=pathlib.Path('out/media');p.mkdir(parents=True,exist_ok=True);(p/'cart.png.layout.json').write_text({text!r})")
        self.assertEqual(code, 0, output)
        artifacts = vrecord.load(self.out)["artifacts"]
        described, = [a for a in artifacts if a["kind"] == "layout"]
        self.assertEqual({a["id"]: a["kind"] for a in artifacts}[described["describes"]], "screenshot")

    def test_a_file_that_is_no_layout_is_reported_and_never_registered(self):
        code, output = self.capture("p=pathlib.Path('out/media');p.mkdir(parents=True,exist_ok=True);(p/'cart.png.layout.json').write_text('{}')")
        self.assertIn("not a layout", output)
        self.assertFalse([a for a in vrecord.load(self.out)["artifacts"] if a["kind"] == "layout"])


for name in [n for n in dir(fixtures.Pipeline) if n.startswith("test_")]:
    setattr(Capture, name, None)       # the inherited cases already run in test_pipeline


class Pace(unittest.TestCase):
    def test_compared_recordings_share_one_speed_and_keep_every_wait(self):
        self.assertEqual(video_scenes.shared_pace([(0, 2), (5, 14)]), [[(0, 2, 1.0)], [(5, 14, 1.0)]])
        (first,), (second,) = video_scenes.shared_pace([(0, 1), (0, 2)])
        self.assertEqual(first[2], second[2])

    def test_any_colour_channel_counts_as_movement(self):
        def screen(*rgb):
            return 30, 30, [bytes([*rgb, 255]) * 30] * 30
        for other in ((0, 200, 0), (0, 0, 90), (200, 0, 200)):
            self.assertIsNotNone(change.Panel.moved(screen(0, 0, 200), screen(*other)), other)
        self.assertIsNone(change.Panel.moved(screen(0, 0, 200), screen(0, 0, 200)))

    def test_transparent_pixels_are_cut_out_as_seen_on_white(self):
        self.assertEqual(change.on_white(bytes([255, 0, 0, 0, 255, 0, 0, 255, 0, 0, 0, 128])),
                         bytes([255, 255, 255, 255, 255, 0, 0, 255, 127, 127, 127, 255]))
        self.assertEqual(change.on_white(bytes([255, 0, 0, 0])), b"\xff" * 4)

    def test_the_side_that_ends_first_says_when(self):
        labels = {"elapsed": "{seconds} s", "finished": "Recording ends at {seconds} s", "slow": "{rate}x speed"}
        items = video_scenes.elapsed_items({"note_at": (0, 0)}, [(0, 2, 1.0)], 1.0, 5.0, labels)
        self.assertEqual([i["text"] for i in items], ["0 s", "1 s", "Recording ends at 2.0 s"])
        self.assertEqual(items[-1]["span"], ("play", 0.6, 1))


if __name__ == "__main__":
    unittest.main()
