"""Client reports explain the scope and next action without disclosing internal evidence notes."""
import contextlib
from html.parser import HTMLParser
import io
from pathlib import Path
import tempfile
import unittest

import test_pipeline as fixtures  # noqa: F401 -- makes the skill scripts importable

import summary


def result(verdict="Partial", levels=None, computed=None, **extra):
    value = {"effective": verdict, "computed": computed or verdict, "levels": levels or {},
             "observations": [], "perf": []}
    value.update(extra)
    return value


class ClientActions(unittest.TestCase):
    def test_actions_explain_each_missing_kind_without_copying_internal_notes(self):
        internal = "RUN-009 cart::test_total at /srv/private/app; <script>leak</script>"
        evaluation = result("Failed", {"unit": ("failed", internal), "e2e": ("weak", internal),
                                        "output": ("missing", internal), "visual": ("ok", internal)})
        record = {"criteria": [{"id": "AC-001", "statement": 'Total < 20 & "tax"',
                                 "rationale": internal}], "next_steps": [internal]}
        for lang in ("ja", "en"):
            t = summary.TEXT[lang]
            with self.subTest(lang=lang):
                page = summary.pending(record, {"AC-001": evaluation}, t)
                self.assertIn(summary.esc(record["criteria"][0]["statement"]), page)
                for level, status in (("unit", "failed"), ("e2e", "weak"), ("output", "missing")):
                    action = t["action_level"].format(level=t["level_names"][level], action=t["status_actions"][status])
                    self.assertIn(summary.esc(action), page)
                self.assertNotIn(internal, page)
                self.assertNotIn("RUN-009", page)
                self.assertNotIn("/srv/private", page)
                self.assertNotIn("<script>", page)

    def test_actions_distinguish_planning_caution_and_use_case_failures(self):
        cases = [
            (result("Unverified"), "action_unplanned", "action_declared"),
            (result("Partial", {"unit": ("ok", "")}, computed="Verified"), "action_declared", "action_unplanned"),
            (result("Failed", {"unit": ("ok", "")}, use_cases={
                "UC-private": {"status": "Failed", "failed_criteria": ["AC-001"], "problems": ["/srv/app"]}}),
             "action_use_case_failed", "action_use_case_open"),
            (result("Partial", {"unit": ("ok", "")}, use_cases={
                "UC-private": {"status": "Partial", "problems": ["/srv/app"]}}),
             "action_use_case_open", "action_use_case_failed"),
        ]
        for lang in ("ja", "en"):
            t = summary.TEXT[lang]
            for value, expected, excluded in cases:
                with self.subTest(lang=lang, expected=expected):
                    actions = summary.next_actions("AC-001", value, t)
                    self.assertIn(t[expected], actions)
                    self.assertNotIn(t[excluded], actions)
                    self.assertNotIn("UC-private", " ".join(actions))
                    self.assertNotIn("/srv/app", " ".join(actions))
            for verdict in ("Verified", "NotApplicable"):
                self.assertEqual(summary.next_actions("AC-001", result(verdict), t), [])


class SummaryDocument(unittest.TestCase):
    class Semantics(HTMLParser):
        def __init__(self, page):
            super().__init__()
            self.ids = []
            self.links = []
            self.headers = []
            self.regions = []
            self.captions = 0
            self.feed(page)

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if "id" in attrs:
                self.ids.append(attrs["id"])
            if tag == "a":
                self.links.append(attrs.get("href", ""))
            if tag == "th":
                self.headers.append(attrs)
            if attrs.get("role") == "region":
                self.regions.append(attrs)
            if tag == "caption":
                self.captions += 1

    def page(self, criteria, evaluation, lang, broken=None, gate=None):
        record = {"meta": {"feature": "Shopping cart", "head": "a" * 40, "base": "b" * 40},
                  "criteria": criteria, "artifacts": []}
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(io.StringIO()):
            out = Path(directory)
            summary.render_summary(out, record, evaluation, broken or {}, gate or [], "c" * 64, lang)
            return (out / "summary.html").read_text()

    def test_scope_and_navigation_work_without_script_or_external_files(self):
        criteria = [{"id": "AC-001", "statement": "The total is shown", "levels": ["visual"]}]
        evaluation = {"AC-001": result("Partial", {"visual": ("missing", "private note")})}
        for lang in ("ja", "en"):
            t = summary.TEXT[lang]
            with self.subTest(lang=lang):
                page = self.page(criteria, evaluation, lang)
                dom = self.Semantics(page)
                self.assertIn(summary.esc(t["scope"]), page)
                self.assertIn(f'aria-label="{summary.esc(t["navigation"])}"', page)
                self.assertIn("#summary-AC-001", dom.links)
                self.assertIn("#pending", dom.links)
                self.assertIn("#comparison", dom.links)
                self.assertNotIn("#performance", dom.links)
                self.assertEqual(len(dom.ids), len(set(dom.ids)))
                self.assertTrue(all(link.startswith("#") and link[1:] in dom.ids for link in dom.links))
                self.assertTrue(dom.headers)
                self.assertTrue(all(header.get("scope") == "col" for header in dom.headers))
                self.assertEqual(dom.captions, 1)
                self.assertNotIn("<script", page)
                self.assertIn("script-src 'none'", page)

    def test_wide_result_tables_are_named_and_reachable_without_a_pointer(self):
        criteria = [{"id": "AC-001", "statement": "The total responds within the budget",
                     "checks": [{"level": "perf"}]}]
        evaluation = {"AC-001": result("Verified", {"perf": ("ok", "")}, perf=[[{
            "metric": "wall_s", "direction": "lower", "max_regression": 0.25,
            "base_median": 1, "head_median": 1.2, "change": 0.2, "limit": 2, "status": "ok",
        }]])}
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                dom = self.Semantics(self.page(criteria, evaluation, lang))
                self.assertEqual(dom.captions, 2)
                self.assertEqual([region.get("aria-labelledby") for region in dom.regions],
                                 ["criteria", "performance"])
                for region in dom.regions:
                    self.assertEqual(region.get("tabindex"), "0",
                                     "keyboard readers must be able to scroll a wide table")
                    self.assertIn(region["aria-labelledby"], dom.ids)

    def test_all_out_of_scope_is_not_presented_as_verified(self):
        criteria = [{"id": "AC-001", "statement": "Outside this release"}]
        evaluation = {"AC-001": result("NotApplicable")}
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                page = self.page(criteria, evaluation, lang)
                self.assertIn('<section class="concl neutral">', page)
                self.assertIn(summary.esc(summary.TEXT[lang]["neutral"]), page)
                self.assertIn(summary.esc(summary.counted(summary.TEXT[lang], "na_body", 1)), page)
                self.assertNotIn('<section class="concl good">', page)
                self.assertNotIn('class="pending"', page)

    def test_criteria_link_to_their_comparisons_and_performance_then_back(self):
        criteria = [
            {"id": "AC-001", "statement": "Both captured views", "levels": ["visual", "video"]},
            {"id": "AC-002", "statement": "Two performance metrics", "checks": [{"level": "perf"}, {"level": "perf"}]},
            {"id": "AC-003", "statement": "Performance still missing", "checks": [{"level": "perf"}]},
            {"id": "AC-004", "statement": "No applicable screen check", "levels": ["visual"]},
        ]
        detail = {"metric": "wall_s", "direction": "lower", "max_regression": 0.25,
                  "base_median": 1, "head_median": 1.2, "change": 0.2, "limit": 2, "status": "ok"}
        evaluation = {
            "AC-001": result("Partial", {"visual": ("missing", "private"), "video": ("missing", "private")}),
            "AC-002": result("Verified", {"perf": ("ok", "private")}, perf=[[detail], [dict(detail, metric="rss_mb")]]),
            "AC-003": result("Unverified", {"perf": ("missing", "private")}, perf=[[]]),
            "AC-004": result("NotApplicable"),
        }
        targets = {"summary-comparison-AC-001-visual", "summary-comparison-AC-001-video", "summary-performance-AC-002"}
        for lang in ("ja", "en"):
            for ordered in (criteria, list(reversed(criteria))):
                with self.subTest(lang=lang, reversed=ordered is not criteria):
                    page = self.page(ordered, evaluation, lang)
                    dom = self.Semantics(page)
                    self.assertEqual(len(dom.ids), len(set(dom.ids)))
                    self.assertTrue(targets.issubset(dom.ids))
                    self.assertTrue({"#" + target for target in targets}.issubset(dom.links))
                    self.assertNotIn("#summary-performance-AC-003", dom.links)
                    self.assertNotIn("#summary-comparison-AC-004-visual", dom.links)
                    for cid in ("AC-001", "AC-002"):
                        self.assertIn("#summary-" + cid, dom.links)
                        self.assertIn(summary.esc(summary.TEXT[lang]["back_result"].format(id=cid)), page)
                    self.assertTrue(all(link.startswith("#") and link[1:] in dom.ids for link in dom.links))
                    self.assertNotIn("private", page)
                    self.assertNotIn("<script", page)

    def test_gate_or_broken_evidence_has_a_next_step_even_with_all_criteria_verified(self):
        criteria = [{"id": "AC-001", "statement": "The total is shown"}]
        evaluation = {"AC-001": result("Verified", {"unit": ("ok", "")})}
        for lang in ("ja", "en"):
            for broken, gate, action, tone in (
                    ({}, ["internal violation at /srv/app"], "action_gate", "warn"),
                    ({"ART-private": "changed at /srv/app"}, [], "action_broken", "bad")):
                with self.subTest(lang=lang, action=action):
                    page = self.page(criteria, evaluation, lang, broken, gate)
                    self.assertIn(f'<section class="concl {tone}">', page)
                    self.assertIn(summary.esc(summary.TEXT[lang][action]), page)
                    self.assertNotIn("internal violation", page)
                    self.assertNotIn("/srv/app", page)
                    self.assertNotIn("ART-private", page)
            page = self.page([], {}, lang)
            self.assertIn(summary.esc(summary.TEXT[lang]["action_empty"]), page)

    def test_declared_failure_does_not_claim_observed_misbehaviour(self):
        criteria = [{"id": "AC-001", "statement": "The total is shown", "verdict": "Failed"}]
        evaluation = {"AC-001": result("Failed", {"unit": ("ok", "")}, computed="Verified")}
        for lang, actual, misleading in (
                ("ja", "受け入れ基準 1 件の判定が Failed です。", "要求どおりに動作しないことが確認されました"),
                ("en", "1 acceptance criterion has a Failed verdict.", "was shown not to behave as required")):
            with self.subTest(lang=lang):
                page = self.page(criteria, evaluation, lang)
                self.assertIn(actual, page)
                self.assertIn(summary.esc(summary.TEXT[lang]["declared"]), page)
                self.assertIn(summary.esc(summary.TEXT[lang]["action_declared"]), page)
                self.assertNotIn(misleading, page)


if __name__ == "__main__":
    unittest.main()
