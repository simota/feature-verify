"""The client-facing summary.html: rendered beside the dashboard, stamped, and free of internals."""
import hashlib
from html.parser import HTMLParser
import shutil
import unittest
import unittest.mock

import test_pipeline as fixtures

import contract_check
import render
import summary
import vrecord


class Summary(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out

    def init_en(self):
        """A fresh output directory in English with an assessor, so the page's wording can be asserted."""
        shutil.rmtree(self.out)
        code, output = fixtures.quiet(fixtures.record.main, "init", str(self.out), "--feature", "cart total",
                                      "--repo", str(self.fixture.repo), "--head", "HEAD", "--base", "HEAD~1",
                                      "--lang", "en", "--assessor", "Host (model-x)")
        self.assertEqual(code, 0, output)

    def page(self):
        code, output = fixtures.quiet(render.main, str(self.out))
        self.assertEqual(code, 0, output)
        self.assertIn(f"rendered {self.out / 'summary.html'}", output)
        return (self.out / "summary.html").read_text()

    def test_verified_summary_is_stamped_and_leaves_out_internals(self):
        self.init_en()
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)
        page = self.page()
        digest = hashlib.sha256((self.out / "verification.json").read_bytes()).hexdigest()
        self.assertIn(f'<meta name="feature-verify-source" content="sha256:{digest}">', page)
        self.assertIn("script-src 'none'", page)
        self.assertNotIn("<script", page)
        self.assertIn('<section class="concl good">', page)
        self.assertIn("The cart shows the total", page)
        self.assertIn('<span class="lvn">Unit tests</span><span class="st s-ok">confirmed</span>', page)
        self.assertNotIn('class="pending"', page)
        # On a phone the results table becomes one card per criterion inside the page width.
        self.assertIn("@media screen and (max-width:720px)", page)
        self.assertIn("table,tbody,tr,td{display:block}", page)
        self.assertIn("thead{position:absolute;width:1px;height:1px", page)
        self.assertNotIn("thead{display:none}", page)
        for internal in (str(self.fixture.repo), str(self.out), "RUN-00", "ART-00", "cart::test_total",
                         "cart.test_total", "suite.py", "model-x", "evidence/"):
            self.assertNotIn(internal, page)
        code, output = fixtures.quiet(contract_check.main, str(self.out))
        self.assertEqual(code, 0, output)

    def test_before_and_after_pictures_are_embedded_with_what_was_expected(self):
        self.init_en()
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)
        page = self.page()
        self.assertIn("img-src data:;", page)
        self.assertIn('<h2 id="comparison">Before and after</h2>', page)
        self.assertIn('<img src="data:image/png;base64,', page)
        record = vrecord.load(self.out)
        observed = [o for c in record["criteria"] for o in c.get("observations", []) if o["level"] == "visual"]
        self.assertTrue(observed)
        for obs in observed:
            self.assertIn(summary.esc(obs["expected"]), page)
        for internal in ("ART-00", "evidence/", str(self.out)):
            self.assertNotIn(internal, page)
        # A changed picture is never embedded, and a picture past the limit is pointed to, not inlined.
        art = next(a for a in record["artifacts"] if a["id"] == observed[0]["artifact"])
        with unittest.mock.patch.object(summary, "EMBED_LIMIT", 0):
            self.assertIn("The picture is too large to embed; see the dashboard", self.page())
        (self.out / art["path"]).write_bytes(b"changed")
        self.assertIn("Not shown: the evidence changed since it was captured", self.page())

    def test_the_gate_stops_internal_text_before_it_reaches_the_client(self):
        self.init_en()
        plan = {"id": "AC-001", "levels": ["unit", "e2e", "visual", "video"], "expected": fixtures.EXPECTED}
        # A path the record already knows is refused while the statement can still be reworded.
        known = f"The total in {vrecord.load(self.out)['meta']['repo']}/src/cart.py is shown"
        refused = self.fixture.merge({"criteria": [{**plan, "statement": known}]})
        self.assertEqual(refused[0], 1, refused[1])
        self.assertIn("AC-001: statement would show a client a local path in summary.html", refused[1])
        # One that becomes known only later (the base worktree a later run works in) reaches the gate.
        statement = f"The total in {self.fixture.tmp / 'base'}/src/cart.py is shown"
        first = self.fixture.merge({"criteria": [{**plan, "statement": statement}]})
        self.assertEqual(first[0], 0, first[1])
        self.fixture.full_run()
        second = self.fixture.merge({"criteria": [self.fixture.criterion(statement=statement)]})
        self.assertEqual(second[0], 0, second[1])
        self.page()
        code, output = fixtures.quiet(contract_check.main, str(self.out))
        self.assertEqual(code, 1, output)
        self.assertIn("summary.html would expose a local path in AC-001 statement", output)
        record = vrecord.load(self.out)
        record["criteria"][0]["statement"] = "See RUN-001 and cart::test_total; reviewed by Host (model-x)"
        found = list(contract_check.summary_leaks(record))
        for what in ("a test name", "a run or artifact ID", "the assessor"):
            self.assertTrue(any(f"expose {what} in AC-001 statement" in v for v in found), (what, found))
        record["criteria"][0]["statement"] = "The cart shows the total in src.cart order"     # plain words pass
        self.assertEqual(list(contract_check.summary_leaks(record)), [])

    def test_a_large_record_reports_the_same_leaks_as_a_field_by_field_search(self):
        # From LEAK_KNOWN known strings and LEAK_FIELDS fields, each field is searched only for the known
        # strings without the marks it lacks: whatever the thresholds, the same leaks in the same order.
        count = max(contract_check.LEAK_KNOWN, contract_check.LEAK_FIELDS // 3) + 6
        statements = ["The cart total includes tax.", "Shown under C:\\work\\shop in the header",
                      "Checks tests/test_cart.py::test_total_7 too", "Sorted by name/price", "Uses pkg.Cart.total_3",
                      "Copied from /home/dev/shop/out", "Reviewed by Sam Reviewer", "Seen in RUN-004", "a::b/c\\d.e"]
        record = {"meta": {"repo": "/home/dev/shop", "feature": "Cart totals", "assessor": "Sam Reviewer"},
                  "runs": [{"cwd": "/home/dev/shop"}, {"cwd": "C:\\work\\shop"}],
                  "artifacts": [{"source": "/home/dev/shop/out"}],
                  "criteria": [{"id": f"AC-{i + 1:03d}", "statement": statements[i % len(statements)],
                                "checks": [{"test": f"tests/test_cart.py::test_total_{i}"}, {"test": f"pkg.Cart.total_{i}"}],
                                "observations": [{"level": "visual", "expected": "The total reads 12.00",
                                                  "observed": statements[(i + 3) % len(statements)]}]}
                               for i in range(count)]}
        found = list(contract_check.summary_leaks(record))
        patch = unittest.mock.patch.object
        with patch(contract_check, "LEAK_KNOWN", 10 ** 9):
            self.assertEqual(found, list(contract_check.summary_leaks(record)))
        with patch(contract_check, "LEAK_KNOWN", 0), patch(contract_check, "LEAK_FIELDS", 0), \
                patch(contract_check, "LEAK_FUTILE", 10 ** 9):
            self.assertEqual(found, list(contract_check.summary_leaks(record)))
        for owner, field, what in (("AC-002", "statement", "a local path"), ("AC-003", "statement", "a test name"),
                                   ("AC-005", "statement", "a test name"), ("AC-006", "statement", "a local path"),
                                   ("AC-007", "statement", "the assessor"), ("AC-008", "statement", "a run or artifact ID"),
                                   ("AC-009", "observed", "a test name"), ("AC-004", "observed", "the assessor")):
            self.assertTrue(any(f"expose {what} in {owner} {field};" in v for v in found), (owner, field, what))
        self.assertFalse([v for v in found if " AC-001 statement;" in v or " AC-004 statement;" in v], found)

    def test_open_gate_violations_are_counted_not_quoted(self):
        self.init_en()
        self.fixture.full_run()
        # Declared Verified without the e2e evidence: computed Partial, and the gate objects.
        self.fixture.merge_criterion(checks=[self.fixture.criterion()["checks"][0]])
        record = vrecord.load(self.out)
        evaluation, broken, _ = vrecord.evaluate_all(self.out, record)
        gate = list(contract_check.record_violations(record, evaluation, broken))
        self.assertTrue(gate)
        page = self.page()
        self.assertIn('<section class="concl warn">', page)
        self.assertIn("Verification not complete", page)
        self.assertIn(f"The automated checks report {len(gate)} open issue", page)
        for violation in gate:
            self.assertNotIn(render.esc(violation), page)
        # Why it falls short, in fixed words: never the evaluator's note, which names tests and runs.
        self.assertIn('<li class="pend Partial">', page)
        self.assertIn('<p class="why">E2E tests not done</p>', page)
        note = evaluation["AC-001"]["levels"]["e2e"][1]
        self.assertNotIn(render.esc(note), page)

    def test_a_more_cautious_declared_verdict_is_explained_without_its_rationale(self):
        self.init_en()
        self.fixture.full_run()
        self.fixture.merge_criterion(verdict="Partial", rationale="waiting on RUN-009 at /srv/app")
        page = self.page()
        self.assertIn('<li class="pend Partial">', page)
        self.assertIn("the assessor recorded a more cautious verdict than the evidence", page)
        self.assertNotIn("RUN-009", page)
        self.assertNotIn("/srv/app", page)

    def test_stale_or_missing_summary_fails_the_gate(self):
        self.fixture.full_run()
        self.fixture.merge_criterion()
        self.page()
        self.fixture.merge({"next_steps": ["ship"]})
        output = fixtures.quiet(contract_check.main, str(self.out))[1]
        self.assertIn("summary.html was not rendered from the current verification.json", output)
        (self.out / "summary.html").unlink()
        output = fixtures.quiet(contract_check.main, str(self.out))[1]
        self.assertIn("missing output summary.html", output)
        code, output = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 0, output)

    def test_unplanned_levels_are_not_reported_as_agreed_out_of_scope(self):
        criteria = [
            {"id": "AC-001", "statement": "Still planning the verification", "verdict": "Unverified"},
            {"id": "AC-002", "statement": "No levels chosen yet", "levels": [], "verdict": "Unverified"},
            {"id": "AC-003", "statement": "No verdict chosen yet"},
        ]
        code, output = self.fixture.merge({"criteria": criteria})
        self.assertEqual(code, 0, output)
        evaluation, _ = vrecord.evaluate(self.out, vrecord.load(self.out))
        self.assertTrue(all(item["effective"] == "Unverified" for item in evaluation.values()))
        for lang, explanation in (("ja", "必要な検証の種類が未指定"), ("en", "Required evidence kinds have not been specified")):
            with self.subTest(lang=lang):
                code, output = fixtures.quiet(render.main, str(self.out), "--lang", lang)
                self.assertEqual(code, 0, output)
                page = (self.out / "summary.html").read_text()
                self.assertNotIn(summary.TEXT[lang]["not_required"], page)
                self.assertEqual(page.count(explanation), len(criteria))
                self.assertIn('<section class="concl warn">', page)

    def test_not_applicable_without_levels_keeps_its_scope_explanation(self):
        code, output = self.fixture.merge({"criteria": [{
            "id": "AC-001", "statement": "Removed from this release", "verdict": "NotApplicable",
            "rationale": "The release scope excludes this feature",
        }], "decisions": ["AC-001: excluded from this release"]})
        self.assertEqual(code, 0, output)
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                code, output = fixtures.quiet(render.main, str(self.out), "--lang", lang)
                self.assertEqual(code, 0, output)
                page = (self.out / "summary.html").read_text()
                self.assertIn(summary.TEXT[lang]["not_required"], page)
                self.assertIn('<span class="v NotApplicable">', page)

    def test_japanese_is_the_default_and_both_languages_share_keys(self):
        self.fixture.full_run()
        self.fixture.merge_criterion()
        page = self.page()
        self.assertIn('<html lang="ja">', page)
        self.assertIn("検証サマリー", page)
        self.assertEqual(set(summary.TEXT["ja"]), set(summary.TEXT["en"]))
        for key in ("verdict_names", "level_names", "status_names"):
            self.assertEqual(set(summary.TEXT["ja"][key]), set(summary.TEXT["en"][key]))
        self.assertEqual(set(summary.TEXT["ja"]["verdict_names"]), set(vrecord.VERDICTS))
        self.assertEqual(set(summary.TEXT["ja"]["level_names"]), set(vrecord.LEVELS))
        self.assertEqual(set(summary.TEXT["ja"]["status_names"]), set(summary.STATUSES))
        self.assertEqual(set(summary.TEXT["ja"]["status_notes"]), set(summary.STATUSES))
        self.assertIn('<th scope="col">検証の内訳</th>', page)


class SummaryTables(unittest.TestCase):
    class Cells(HTMLParser):
        def __init__(self, page):
            super().__init__()
            self.headers = []
            self.cells = []
            self.current = None
            self.feed(page)

        def handle_starttag(self, tag, attrs):
            if tag in ("th", "td"):
                self.current = (tag, dict(attrs), [])

        def handle_data(self, data):
            if self.current is not None:
                self.current[2].append(data)

        def handle_endtag(self, tag):
            if self.current is not None and tag == self.current[0]:
                _, attrs, parts = self.current
                if tag == "th":
                    self.headers.append("".join(parts))
                else:
                    self.cells.append((attrs, "".join(parts)))
                self.current = None

    def test_mobile_cards_keep_the_meaning_of_each_result_and_performance_value(self):
        statement = 'A long requirement ' + 'x' * 400 + ' <literal> & "quoted"'
        record = {"criteria": [
            {"id": "AC-001", "statement": statement, "checks": [{"level": "perf"}]},
            {"id": "AC-002", "statement": "A second requirement"},
        ]}
        evaluation = {
            "AC-001": {"effective": "Partial", "computed": "Partial", "observations": [],
                       "levels": {"perf": ("weak", "")}, "perf": [[{
                "metric": "wall_s", "direction": "lower", "max_regression": 0.25,
                "base_median": 1, "head_median": 1.2, "change": 0.2, "limit": 2, "status": "ok",
            }]]},
            "AC-002": {"effective": "Verified", "computed": "Verified", "observations": [],
                       "levels": {"unit": ("ok", "")}, "perf": []},
        }
        for lang in ("ja", "en"):
            t = summary.TEXT[lang]
            for renderer, row_count in ((summary.criteria_table, 2), (summary.perf_section, 1)):
                with self.subTest(lang=lang, renderer=renderer.__name__):
                    table = self.Cells(renderer(record, evaluation, t))
                    # The mobile layout visually hides the header; every visible value must retain
                    # its own column's label, especially the otherwise indistinguishable medians.
                    self.assertEqual([attrs.get("data-label") for attrs, _ in table.cells],
                                     table.headers * row_count)
                    if renderer is summary.criteria_table:
                        self.assertEqual(table.cells[1][1], statement)
                    else:
                        values = {attrs["data-label"]: value for attrs, value in table.cells}
                        self.assertEqual(values[f'{t["before"]} {t["median"]}'], "1 s")
                        self.assertEqual(values[f'{t["after"]} {t["median"]}'], "1.2 s")
                        self.assertEqual(values[t["change"]], "+20.0%")
                        self.assertEqual(values[t["state"]], t["status_names"]["ok"])


class PathSpellings(unittest.TestCase):
    """macOS reaches /var and /tmp through /private: the record keeps one spelling, the text may use the other."""

    def leaks(self, repo, statement):
        record = {"meta": {"repo": repo}, "runs": [], "artifacts": [],
                  "criteria": [{"id": "AC-001", "statement": statement}]}
        return list(contract_check.summary_leaks(record))

    def test_a_path_is_found_in_either_spelling(self):
        for repo, written in (("/private/var/folders/x/app", "/var/folders/x/app"),
                              ("/var/folders/x/app", "/private/var/folders/x/app"),
                              ("/private/tmp/app", "/tmp/app")):
            with self.subTest(repo=repo, written=written):
                found = self.leaks(repo, f"The total in {written}/src/cart.py is shown")
                self.assertTrue(any("expose a local path in AC-001 statement" in v for v in found), found)

    def test_other_paths_get_no_alias(self):
        self.assertEqual(contract_check.path_spellings("/home/me/app"), ("/home/me/app",))
        self.assertEqual(contract_check.path_spellings("/variable/app"), ("/variable/app",))


if __name__ == "__main__":
    unittest.main()
