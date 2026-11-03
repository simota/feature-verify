"""The client-facing summary.html: rendered beside the dashboard, stamped, and free of internals."""
import hashlib
import shutil
import unittest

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
        self.assertIn(f'<meta name="verify-scan-source" content="sha256:{digest}">', page)
        self.assertIn("script-src 'none'", page)
        self.assertNotIn("<script", page)
        self.assertIn('<section class="concl good">', page)
        self.assertIn("The cart shows the total", page)
        self.assertIn('<span class="lvn">Unit tests</span><span class="st s-ok">confirmed</span>', page)
        self.assertNotIn('class="pending"', page)
        # On a phone the results table becomes one card per criterion inside the page width.
        self.assertIn("@media screen and (max-width:600px)", page)
        self.assertIn("table,tbody,tr,td{display:block}thead{display:none}", page)
        for internal in (str(self.fixture.repo), str(self.out), "RUN-00", "ART-00", "cart::test_total",
                         "cart.test_total", "suite.py", "model-x", "evidence/"):
            self.assertNotIn(internal, page)
        code, output = fixtures.quiet(contract_check.main, str(self.out))
        self.assertEqual(code, 0, output)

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
        self.assertIn("<th>検証の内訳</th>", page)


if __name__ == "__main__":
    unittest.main()
