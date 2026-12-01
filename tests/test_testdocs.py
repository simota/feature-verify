"""The test specification, procedure, report and LLM instructions: rendered beside the dashboard, stamped, consistent."""
import hashlib
from html.parser import HTMLParser
import unittest

import test_pipeline as fixtures

import contract_check
import render
import testdocs


class TestDocuments(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)

    def render(self, *args):
        code, output = fixtures.quiet(render.main, str(self.out), *args)
        self.assertEqual(code, 0, output)
        return output, {name: (self.out / name).read_text(encoding="utf-8") for name in testdocs.DOCUMENTS}

    def test_three_stamped_documents_in_a_conventional_shape(self):
        output, pages = self.render()
        digest = hashlib.sha256((self.out / "verification.json").read_bytes()).hexdigest()
        for name in testdocs.PAGES:
            page = pages[name]
            with self.subTest(name=name):
                self.assertIn(f"rendered {self.out / name}", output)
                self.assertIn(f'<meta name="feature-verify-source" content="sha256:{digest}">', page)
                self.assertIn("script-src 'none'", page)
                self.assertNotIn("<script", page)
                for heading in ("改訂履歴", "承認欄", "文書番号", "目次"):
                    self.assertIn(heading, page)
        spec, procedure, report = (pages[n] for n in testdocs.PAGES)
        self.assertIn('<h1 class="title">テスト仕様書</h1>', spec)
        self.assertIn("合否判定基準", spec)
        # The same item IDs in the specification and the report, each with its result.
        self.assertIn("<code>TC-001</code>", spec)
        self.assertIn("<code>TC-001</code>", report)
        self.assertIn('<span class="r-ok">○ 合格</span>', report)
        self.assertIn("cart::test_total", spec)
        # The procedure lists every recorded run as a step with its exact command.
        self.assertIn("P-001", procedure)
        self.assertIn("suite.py", procedure)
        self.assertIn('<h1 class="title">テスト報告書</h1>', report)
        self.assertIn("不具合・指摘事項はありません。", report)
        code, gate = fixtures.quiet(contract_check.main, str(self.out))
        self.assertEqual(code, 0, gate)

    def test_llm_instructions_are_stamped_markdown_without_recorded_results(self):
        output, pages = self.render()
        text = pages[testdocs.INSTRUCTIONS]
        digest = hashlib.sha256((self.out / "verification.json").read_bytes()).hexdigest()
        self.assertIn(f"rendered {self.out / testdocs.INSTRUCTIONS}", output)
        self.assertTrue(text.startswith(f'<!-- <meta name="feature-verify-source" content="sha256:{digest}"> -->\n# LLM 実行指示書'))
        self.assertIn("### P-001", text)
        self.assertIn("```sh\n", text)
        self.assertIn("| TC-001 | AC-001 | 単体テスト |", text)
        self.assertIn('"result": "pass | fail | blocked | not_run"', text)
        # The agent judges independently: no recorded result or verdict is handed to it.
        for recorded in ("○", "×", "検証済み", "Verified"):
            self.assertNotIn(recorded, text)

    def test_record_text_cannot_break_out_of_a_table_or_code_block(self):
        self.assertEqual(testdocs.md_cell("a | b\n## heading"), "a \\| b ## heading")
        block = testdocs.fenced("echo ```` done", "sh")
        self.assertTrue(block.startswith("`````sh\n") and block.endswith("\n`````"))

    def test_english_documents(self):
        _, pages = self.render("--lang", "en")
        self.assertIn('<h1 class="title">Test Specification</h1>', pages[testdocs.SPECIFICATION])
        self.assertIn('<h1 class="title">Test Procedure</h1>', pages[testdocs.PROCEDURE])
        self.assertIn('<span class="r-ok">○ Pass</span>', pages[testdocs.REPORT])
        self.assertIn("# LLM Execution Instructions", pages[testdocs.INSTRUCTIONS])

    def test_dashboard_to_document_to_contents_links_resolve_in_both_languages(self):
        class Destinations(HTMLParser):
            def __init__(self, page):
                super().__init__()
                self.hrefs = []
                self.ids = []
                self.feed(page)

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "a":
                    self.hrefs.append(attrs.get("href"))
                if "id" in attrs:
                    self.ids.append(attrs["id"])

        for lang in ("ja", "en"):
            _, pages = self.render("--lang", lang)
            dashboard = Destinations((self.out / "dashboard.html").read_text(encoding="utf-8"))
            for name in testdocs.PAGES:
                with self.subTest(lang=lang, name=name):
                    self.assertIn(name, dashboard.hrefs)
                    doc = Destinations(pages[name])
                    self.assertEqual(doc.hrefs[0], "#contents")
                    self.assertEqual(doc.ids.count("contents"), 1)
                    for link in doc.hrefs:
                        if link.startswith("#"):
                            self.assertIn(link[1:], doc.ids)

    def test_stale_document_fails_the_gate(self):
        self.render()
        path = self.out / testdocs.REPORT
        path.write_text(path.read_text(encoding="utf-8").replace("sha256:", "sha256:0", 1), encoding="utf-8")
        code, output = fixtures.quiet(contract_check.main, str(self.out))
        self.assertEqual(code, 1, output)
        self.assertIn("test-report.html was not rendered from the current verification.json", output)

    def test_output_without_documents_is_still_accepted(self):
        self.render()
        for name in testdocs.DOCUMENTS:
            (self.out / name).unlink()
        code, output = fixtures.quiet(contract_check.main, str(self.out))
        self.assertEqual(code, 0, output)


class Items(unittest.TestCase):
    def test_a_required_level_with_nothing_cited_is_one_item_not_run(self):
        record = {"criteria": [{"id": "AC-001", "statement": "s", "levels": ["unit", "visual"],
                                "checks": [{"run": "RUN-001", "test": "a::b", "level": "unit", "proof": True}]}]}
        evaluation = {"AC-001": {"levels": {"unit": ("ok", ""), "visual": ("missing", "no evidence cited")},
                                 "checks": [("ok", "")], "perf": [[]], "observations": [],
                                 "computed": "Partial", "effective": "Partial"}}
        items = testdocs.test_items(record, evaluation)
        self.assertEqual([(i["id"], i["level"], i["status"]) for i in items],
                         [("TC-001", "unit", "ok"), ("TC-002", "visual", "missing")])
        t = testdocs.TEXT["ja"]
        self.assertIn("変更前では失敗すること", testdocs.expected(items[0], t))
        self.assertIn("未計画", testdocs.method(items[1], t))


if __name__ == "__main__":
    unittest.main()
