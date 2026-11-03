"""Record text must remain literal when the PR report is pasted into Markdown."""
import unittest

import test_pipeline as fixtures  # noqa: F401 -- makes the skill scripts importable

import render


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
                self.assertEqual(rows, [r"| AC-001 | NotApplicable | Skip &lt;br&gt; until A &amp;amp; B are ready \| \`quoted\` |"])
                self.assertEqual(report.count("<details>"), 1)
                self.assertEqual(report.count("</details>"), 1)
                self.assertNotIn("<br>", report)
                self.assertNotIn("<summary>Injected</summary>", report)
                self.assertIn(r"&lt;/details&gt;&lt;details&gt;&lt;summary&gt;Injected&lt;/summary&gt; \*\*oops\*\* &amp;amp;", report)


if __name__ == "__main__":
    unittest.main()
