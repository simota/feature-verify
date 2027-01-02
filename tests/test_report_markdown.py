"""Record text must remain literal when the PR report is pasted into Markdown."""
import unittest

import test_pipeline as fixtures  # noqa: F401 -- makes the skill scripts importable

import render
from vrecord import Outcome


class MarkdownText(unittest.TestCase):
    def test_inline_markdown_and_heading_delimiters_are_literal(self):
        cases = (
            ("plain text 日本語 123", "plain text 日本語 123"),
            (r"\ | `value`", r"\\ \| \`value\`"),
            ("**bold** _under_ ~~gone~~ [link](target) ![image](source)",
             r"\*\*bold\*\* \_under\_ \~\~gone\~\~ \[link\]\(target\) \!\[image\]\(source\)"),
            ("## heading ### + list - list 1. item {brace}",
             r"\#\# heading \#\#\# \+ list \- list 1\. item \{brace\}"),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(render.md_cell(value), expected)

    def test_html_tags_and_existing_entities_remain_literal(self):
        self.assertEqual(render.md_cell('<br> A &amp; B &#124; &#x3c; "quoted"'),
                         r'&lt;br&gt; A &amp;amp; B &amp;\#124; &amp;\#x3c; "quoted"')
        self.assertEqual(render.md_cell('</details><script>alert("x")</script>'),
                         r'&lt;/details&gt;&lt;script&gt;alert\("x"\)&lt;/script&gt;')

    def test_line_breaks_cannot_create_new_rows_or_blocks(self):
        self.assertEqual(render.md_cell("first\r\n| second\r```\n\tthird"),
                         r"first \| second \`\`\` third")

    def test_heading_reason_and_violations_do_not_gain_record_supplied_markup(self):
        record = {"meta": {"feature": "**Account** <br> status ###", "head": "a" * 40},
                  "criteria": [{"id": "AC-001", "rationale":
                                "Skip <br> until A &amp; B are ready\r\n| `quoted`"}]}
        evaluation = {"AC-001": {"effective": "NotApplicable", "computed": "NotApplicable", "levels": {}}}
        gate = ['</details><details><summary>Injected</summary> **oops** &amp;']
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                report = render.pr_markdown(record, evaluation, gate, "b" * 64, render.TEXT[lang])
                self.assertIn(r"\*\*Account\*\* &lt;br&gt; status \#\#\#", report.splitlines()[0])
                rows = [line for line in report.splitlines() if line.startswith("| AC-")]
                self.assertEqual(rows, [r"| AC-001 |  | NotApplicable | Skip &lt;br&gt; until A &amp;amp; B are ready \| \`quoted\` | — |"])
                self.assertEqual(report.count("<details>"), 1)
                self.assertEqual(report.count("</details>"), 1)
                self.assertNotIn("<br>", report)
                self.assertNotIn("<summary>Injected</summary>", report)
                self.assertIn(r"&lt;/details&gt;&lt;details&gt;&lt;summary&gt;Injected&lt;/summary&gt; \*\*oops\*\* &amp;amp;", report)

    def test_level_and_use_case_gaps_both_keep_their_reason_and_action(self):
        record = {"meta": {"feature": "Orders", "head": "a" * 40},
                  "criteria": [{"id": "AC-001", "statement": "Persist the order"}]}
        result = {"effective": "Failed", "computed": "Failed",
                  "levels": {"e2e": Outcome("failed", "journey::order is flaky: failed in RUN-002", "test_failed")},
                  "use_cases": {"UC-001": {"status": "Failed", "problems": ["CP-002: actual mismatch"]}}}
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                t = render.TEXT[lang]
                report = render.pr_markdown(record, {"AC-001": result}, [], "b" * 64, t)
                self.assertIn(render.md_cell("UC-001: CP-002: actual mismatch"), report)
                self.assertIn(render.md_cell(t["causes"]["test_failed"][0]), report)
                self.assertIn(render.md_cell(t["causes"]["test_failed"][1]), report)
                self.assertIn(render.md_cell(t["review_use_cases"]), report)
                attention = render.next_moves(record["criteria"][0], result, t)
                self.assertIn(render.esc(t["review_use_cases"]), attention)

    def test_cautious_failed_verdict_is_not_presented_as_an_observed_failure(self):
        record = {"meta": {"feature": "Orders", "head": "a" * 40},
                  "criteria": [{"id": "AC-001", "statement": "Persist the order", "rationale": "Await sign-off"}]}
        result = {"effective": "Failed", "computed": "Verified", "levels": {"unit": Outcome("ok", "passed")}}
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                t = render.TEXT[lang]
                report = render.pr_markdown(record, {"AC-001": result}, [], "b" * 64, t)
                self.assertIn(render.counted(t, "bad_failed", 1), report)
                self.assertIn(render.md_cell(t["declared_reason"].format(effective="Failed", computed="Verified")), report)
                self.assertIn(render.md_cell(t["review_declaration"]), report)
                self.assertNotIn("shows a failure", report)
                self.assertNotIn("失敗が見つかりました", report)

    def test_broken_evidence_changes_the_shared_conclusion_even_when_criteria_pass(self):
        record = {"meta": {"feature": "Orders", "head": "a" * 40},
                  "criteria": [{"id": "AC-001", "statement": "Persist the order"}],
                  "decisions": ["Approve **scope** | <script>no</script>"],
                  "limitations": ["No production traffic"], "next_steps": ["Review before release"]}
        evaluation = {"AC-001": {"effective": "Verified", "computed": "Verified", "levels": {}}}
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                t = render.TEXT[lang]
                report = render.pr_markdown(record, evaluation, [], "b" * 64, t, {"ART-001": "missing"})
                self.assertIn(render.counted(t, "bad_broken", 1), report)
                self.assertNotIn(render.counted(t, "good_body", 1), report)
                for section in ("decisions", "limitations", "next_steps"):
                    self.assertIn(t[section], report)
                    self.assertIn(render.md_cell(record[section][0]), report)
                self.assertNotIn("<script>", report)


if __name__ == "__main__":
    unittest.main()
