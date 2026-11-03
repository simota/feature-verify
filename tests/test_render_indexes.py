"""Report citation indexes preserve visible evidence and avoid cross-product scans."""
from html.parser import HTMLParser
import unittest
from unittest import mock

import test_pipeline as fixtures  # adds the production scripts to sys.path

import render


class Rows(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.rows = []
        self.current = None
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "tr":
            self.current = {"attrs": attrs, "links": [], "text": ""}
        elif tag == "a" and self.current is not None:
            self.current["links"].append(attrs.get("href"))

    def handle_data(self, data):
        if self.current is not None:
            self.current["text"] += data

    def handle_endtag(self, tag):
        if tag == "tr" and self.current is not None:
            self.rows.append(self.current)
            self.current = None


class RunCitations(unittest.TestCase):
    @staticmethod
    def draw(cases, cited):
        run = {"id": "RUN-001", "label": "head", "junit": {"cases": cases}}
        return render.run_details(run, {}, {}, cited, render.TEXT["en"])

    def test_aliases_projects_duplicates_and_citation_order_are_preserved(self):
        plain = {"name": "total", "classname": "cart", "file": "tests/cart.py",
                 "suite": "chromium", "status": "passed"}
        cases = [plain, {**plain, "status": "failed", "message": "counterexample <reason>"},
                 {**plain, "project": "chromium"}, {**plain, "project": "firefox"},
                 {"name": "plain", "status": "skipped"},
                 {"name": "total", "classname": "cart", "file": "cart", "status": "passed"},
                 {"name": "test#fragment", "classname": "suite", "status": "passed"},
                 {"name": "empty", "status": "passed"},
                 {"name": "unmatched", "status": "passed"}]
        cited = {
            ("RUN-999", "cart::total"): ["AC-OTHER"],
            ("RUN-001", "cart.total"): ["AC-009", "AC-002"],
            ("RUN-001", "chromium::cart::total"): ["AC-003", "AC-002"],
            ("RUN-001", "total"): ["AC-001", "AC-009"],
            ("RUN-001", "tests/cart.py::total"): ["AC-004"],
            ("RUN-001", "chromium::total"): ["UC-001"],
            ("RUN-001", "chromium::cart.total"): ["AC-006"],
            ("RUN-001", "chromium::tests/cart.py::total"): ["AC-007"],
            ("RUN-001", "firefox::cart::total"): ["UC-002"],
            ("RUN-001", "cart#total"): ["AC-INVALID"],
            ("RUN-001", "cart::total"): ["AC-008"],
            ("RUN-001", "::plain"): ["AC-EMPTY"],
            ("RUN-001", ".plain"): ["AC-EMPTY2"],
            ("RUN-001", "plain"): ["AC-PLAIN"],
            ("RUN-001", "suite::test#fragment"): ["AC-HASH"],
            ("RUN-001", "suite#test#fragment"): ["AC-INVALID"],
            ("RUN-001", "empty"): [],
        }
        common = ["AC-009", "AC-002", "AC-003", "AC-001", "AC-004", "UC-001", "AC-006", "AC-007", "AC-008"]
        expected = [common, common, ["AC-003", "AC-002", "UC-001", "AC-006", "AC-007"],
                    ["UC-002"], ["AC-EMPTY", "AC-EMPTY2", "AC-PLAIN"],
                    ["AC-009", "AC-002", "AC-001", "AC-008"], ["AC-HASH"], [], []]
        page = self.draw(cases, cited)
        rows = Rows(page).rows
        self.assertEqual([r["links"] for r in rows], [["#" + cid for cid in owners] for owners in expected])
        self.assertEqual([r["attrs"]["class"] for r in rows], ["cited"] * 7 + ["", ""])
        self.assertIn("counterexample &lt;reason&gt;", page)

    def test_large_suites_generate_selectors_at_most_once_per_case(self):
        cases = [{"name": f"test_{i}", "classname": "suite", "status": "passed"} for i in range(200)]
        cited = {("RUN-001", f"suite::test_{i}"): [f"AC-{i + 1:03d}"] for i in range(120)}
        with mock.patch.object(render, "_case_selectors", wraps=render._case_selectors) as selectors:
            rows = Rows(self.draw(cases, cited)).rows
        self.assertLessEqual(selectors.call_count, len(cases))
        self.assertEqual(len(rows), len(cases))
        self.assertEqual([r["links"] for r in rows[:120]], [[f"#AC-{i + 1:03d}"] for i in range(120)])
        self.assertTrue(all(not r["links"] for r in rows[120:]))

    def test_a_later_render_uses_updated_citations_and_case_projects(self):
        case = {"name": "total", "status": "passed"}
        cited = {("RUN-001", "total"): ["AC-001"]}
        self.assertEqual(Rows(self.draw([case], cited)).rows[0]["links"], ["#AC-001"])
        case["project"] = "chromium"
        self.assertEqual(Rows(self.draw([case], cited)).rows[0]["links"], [])
        cited[("RUN-001", "chromium::total")] = ["AC-002"]
        self.assertEqual(Rows(self.draw([case], cited)).rows[0]["links"], ["#AC-002"])


class CountedArtifacts(list):
    def __init__(self, artifacts):
        super().__init__(artifacts)
        self.visits = 0

    def __iter__(self):
        for artifact in super().__iter__():
            self.visits += 1
            yield artifact


class DerivedCitations(unittest.TestCase):
    @staticmethod
    def artifact(ident, kind="video", parent=None):
        artifact = {"id": ident, "kind": kind, "path": f"evidence/{kind}/{ident}.dat", "sha256": "a" * 64,
                    "bytes": 10, "captured": "2026-01-01T00:00:00Z"}
        if parent:
            artifact["derived_from"] = parent
        return artifact

    @staticmethod
    def draw(artifacts, cited, broken=None):
        return render.evidence_index({"artifacts": artifacts}, {}, broken or {}, cited, render.TEXT["en"])

    def test_direct_and_derived_citations_keep_order_duplicates_and_broken_evidence(self):
        artifacts = [self.artifact("ART-001"), self.artifact("ART-004", "keyframe", "ART-001"),
                     self.artifact("ART-003", "keyframe", "ART-001"),
                     self.artifact("ART-002"), self.artifact("ART-005", "keyframe", "ART-002"),
                     self.artifact("ART-006", "keyframe", "ART-004")]
        cited = {"ART-001": ["AC-003", "AC-001", "AC-003"], "ART-004": ["AC-002", "AC-001", "AC-002"],
                 "ART-003": ["AC-001"], "ART-006": ["AC-004"]}
        rows = {r["attrs"].get("id"): r for r in Rows(self.draw(artifacts, cited, {"ART-004": "changed"})).rows}
        self.assertEqual(rows["ART-001"]["links"],
                         ["evidence/video/ART-001.dat", "#AC-003", "#AC-001", "#AC-002", "#AC-001", "#AC-001"])
        self.assertIn("ART-004", rows["ART-001"]["text"])
        self.assertIn("ART-003", rows["ART-001"]["text"])
        self.assertNotIn("#AC-004", rows["ART-001"]["links"])
        self.assertEqual(rows["ART-002"]["attrs"]["data-uncited"], "1")
        self.assertEqual(rows["ART-004"]["attrs"]["data-broken"], "1")
        self.assertIn("#AC-004", rows["ART-004"]["links"])

    def test_artifact_visits_grow_linearly_with_evidence_count(self):
        artifacts = CountedArtifacts([self.artifact(f"ART-{i + 1:03d}", "keyframe" if i else "video",
                                                   "ART-001" if i else None) for i in range(150)])
        cited = {f"ART-{i + 1:03d}": ["AC-001"] for i in range(1, len(artifacts))}
        page = self.draw(artifacts, cited)
        self.assertLessEqual(artifacts.visits, 3 * len(artifacts))
        rows = [r for r in Rows(page).rows if r["attrs"].get("id")]
        self.assertEqual(len(rows), len(artifacts))
        self.assertEqual(rows[0]["links"].count("#AC-001"), len(artifacts) - 1)

    def test_a_later_render_uses_updated_derived_citations(self):
        artifacts = [self.artifact("ART-001"), self.artifact("ART-002"),
                     self.artifact("ART-003", "keyframe", "ART-001")]
        cited = {"ART-003": ["AC-001"]}
        first = {r["attrs"].get("id"): r for r in Rows(self.draw(artifacts, cited)).rows}
        self.assertIn("#AC-001", first["ART-001"]["links"])
        artifacts[-1]["derived_from"] = "ART-002"
        cited["ART-003"] = ["AC-002"]
        second = {r["attrs"].get("id"): r for r in Rows(self.draw(artifacts, cited)).rows}
        self.assertNotIn("#AC-001", second["ART-001"]["links"])
        self.assertNotIn("#AC-002", second["ART-001"]["links"])
        self.assertIn("#AC-002", second["ART-002"]["links"])


if __name__ == "__main__":
    unittest.main()
