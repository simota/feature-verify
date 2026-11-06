"""Which test attached each collected file: JUnit `[[ATTACHMENT|path]]` lines, bound to the run's own
artifacts, shown at capture and on the dashboard, never counted as evidence."""
import json
from pathlib import Path
import sys
import tempfile
import textwrap
import unittest

import test_pipeline as fixtures

sys.path.insert(0, str(fixtures.SCRIPTS))
import contract_check  # noqa: E402
import junit  # noqa: E402
import render  # noqa: E402
import vrecord  # noqa: E402

# The fixture suite, with test_total attaching its screenshot as Playwright's JUnit reporter does:
# relative to the JUnit file's directory.
SUITE = fixtures.SUITE.replace(
    "\"<testcase classname='cart' name='test_total'>\" + body + \"</testcase>\"",
    "\"<testcase classname='cart' name='test_total'>\" + body"
    " + \"<system-out>\\n[[ATTACHMENT|media/cart.png]]\\n</system-out></testcase>\"")


class ParseAttachments(unittest.TestCase):
    def parse(self, xml):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "junit.xml"
            path.write_text(xml)
            return junit.parse_junit(path)["cases"]

    def test_each_case_keeps_its_own_distinct_attachments_in_order(self):
        cases = self.parse(textwrap.dedent("""\
            <testsuite name="s">
              <testcase classname="c" name="a"><system-out>log
            [[ATTACHMENT|shots/a-1.png]]
            [[ATTACHMENT|shots/a-1.png]]
            </system-out><system-err>[[ATTACHMENT|/abs/video.webm]]</system-err></testcase>
              <testcase classname="c" name="b"><system-out>no attachment here</system-out></testcase>
              <testcase classname="c" name="d"/>
            </testsuite>"""))
        self.assertEqual(cases[0]["attachments"], ["shots/a-1.png", "/abs/video.webm"])
        self.assertNotIn("attachments", cases[1])
        self.assertNotIn("attachments", cases[2])

    def test_a_suite_level_output_attaches_nothing_to_a_case(self):
        cases = self.parse('<testsuite name="s"><testcase name="a"/>'
                           '<system-out>[[ATTACHMENT|x.png]]</system-out></testsuite>')
        self.assertNotIn("attachments", cases[0])


class AttachedByTest(unittest.TestCase):
    setUp_pipeline = fixtures.Pipeline.setUp
    run_suite = fixtures.Pipeline.run_suite
    base_worktree = fixtures.Pipeline.base_worktree
    capture_video = fixtures.Pipeline.capture_video
    merge = fixtures.Pipeline.merge

    def setUp(self):
        original, fixtures.SUITE = fixtures.SUITE, SUITE
        try:
            self.setUp_pipeline()
        finally:
            fixtures.SUITE = original

    def test_capture_names_the_test_and_the_dashboard_shows_it(self):
        code, output = self.run_suite("e2e", "head")             # RUN-001: ART-001 log, 002 junit, 003 png
        self.assertEqual(code, 0, output)
        self.assertIn("ART-003 screenshot", output)
        self.assertIn("<- test cart::test_total (passed)", output)
        record = vrecord.load(self.out)
        self.assertEqual(record["runs"][0]["junit"]["cases"][0]["attachments"], ["media/cart.png"])
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)    # RUN-002: ART-004..006
        self.capture_video()                                     # ART-007 video (manual), ART-008 keyframe
        record = vrecord.load(self.out)
        _, broken, invalid = vrecord.evaluate_all(self.out, record)
        linked = vrecord.produced_by(record, invalid, broken)
        self.assertEqual([(e["run"], e["test"], e["status"]) for e in linked["ART-003"]],
                         [("RUN-001", "cart::test_total", "passed")])
        self.assertEqual(linked["ART-006"][0]["run"], "RUN-002")   # each run links only its own file
        self.assertNotIn("ART-007", linked)                        # a manual capture has no test
        self.assertNotIn("ART-002", linked)                        # nor the JUnit itself

        frag = {"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                              "levels": ["e2e", "visual"], "expected": {"visual": "total 1,200"}}]}
        self.assertEqual(self.merge(frag)[0], 0)
        cite = {"criteria": [{"id": "AC-001", "checks": [
            {"run": "RUN-001", "test": "cart::test_other", "level": "e2e"}],
            "observations": [{"artifact": "ART-003", "level": "visual", "expected": "total 1,200",
                              "observed": "total 1,200", "matches": True, "reviewer": "agent"}],
            "verdict": "Partial"}]}
        self.assertEqual(self.merge(cite)[0], 0)
        fixtures.quiet(render.main, str(self.out), "--lang", "en")
        page = (self.out / "dashboard.html").read_text()
        self.assertIn('Attached by test: <code>cart::test_total</code>', page)
        # The criterion cites test_other, so its picture from test_total is flagged for the reader.
        self.assertIn("Attached by a test this criterion does not cite", page)
        # The client page never names a test.
        self.assertNotIn("cart::test_total", (self.out / "summary.html").read_text())

    def test_a_cited_producing_test_is_not_flagged(self):
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)
        frag = {"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                              "levels": ["e2e", "visual"], "expected": {"visual": "total 1,200"}}]}
        self.assertEqual(self.merge(frag)[0], 0)
        cite = {"criteria": [{"id": "AC-001", "checks": [
            {"run": "RUN-001", "test": "cart.test_total", "level": "e2e"}],
            "observations": [{"artifact": "ART-003", "level": "visual", "expected": "total 1,200",
                              "observed": "total 1,200", "matches": True, "reviewer": "agent"}],
            "verdict": "Partial"}]}
        self.assertEqual(self.merge(cite)[0], 0)
        fixtures.quiet(render.main, str(self.out), "--lang", "en")
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("Attached by test", page)
        self.assertNotIn("Attached by a test this criterion does not cite", page)

    def test_a_before_after_pair_from_different_tests_is_flagged(self):
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)                               # RUN-001, ART-003
        self.assertEqual(self.run_suite("e2e", "base", cwd=self.base_worktree())[0], 0)     # RUN-002, ART-006
        frag = {"criteria": [{"id": "AC-001", "statement": "The cart shows the total", "levels": ["e2e", "visual"],
                              "expected": {"visual": "total 1,200", "before:visual": "no total"}}]}
        self.assertEqual(self.merge(frag)[0], 0)
        cite = {"criteria": [{"id": "AC-001", "checks": [
            {"run": "RUN-001", "test": "cart::test_total", "level": "e2e"}],
            "observations": [{"artifact": "ART-003", "level": "visual", "expected": "total 1,200",
                              "observed": "total 1,200", "matches": True, "reviewer": "agent"},
                             {"artifact": "ART-006", "level": "visual", "state": "before", "expected": "no total",
                              "observed": "no total", "matches": True, "reviewer": "agent"}],
            "verdict": "Partial"}]}
        self.assertEqual(self.merge(cite)[0], 0)
        record = vrecord.load(self.out)
        evaluation, broken, invalid = vrecord.evaluate_all(self.out, record)
        arts = {a["id"]: a for a in record["artifacts"]}
        produced = vrecord.produced_by(record, invalid, broken)
        self.assertEqual(produced["ART-006"][0]["test"], "cart::test_total")
        t = render.TEXT["en"]
        flag = t["pair_tests_differ"]
        same = render.comparison(record, evaluation, arts, broken, t, out=self.out, produced=produced)
        self.assertIn('<div class="pair ', same)
        self.assertNotIn(flag, same)
        other = {**produced, "ART-006": [{**produced["ART-006"][0], "test": "cart::test_other"}]}
        self.assertIn(flag, render.comparison(record, evaluation, arts, broken, t, out=self.out, produced=other))
        # Without a link on one side, nothing is claimed either way.
        self.assertNotIn(flag, render.comparison(record, evaluation, arts, broken, t, out=self.out,
                                                 produced={"ART-003": produced["ART-003"]}))

    def test_a_keyframe_inherits_its_videos_test(self):
        record = {"runs": [{"id": "RUN-001", "cwd": "/repo", "junit_artifact": "ART-002", "artifacts": ["ART-003"],
                            "junit": {"cases": [{"name": "t", "classname": "c", "status": "failed",
                                                 "attachments": ["/repo/out/v.webm"]}]}}],
                  "artifacts": [{"id": "ART-002", "kind": "junit", "origin": "/repo/out/junit.xml", "run": "RUN-001"},
                                {"id": "ART-003", "kind": "video", "origin": "/repo/out/v.webm", "run": "RUN-001"},
                                {"id": "ART-004", "kind": "keyframe", "derived_from": "ART-003"}]}
        linked = vrecord.produced_by(record)
        self.assertEqual(linked["ART-004"], linked["ART-003"])
        self.assertEqual(linked["ART-003"][0]["status"], "failed")
        # A run that does not count, or a tampered file, links nothing.
        self.assertEqual(vrecord.produced_by(record, invalid={"RUN-001": "dirty"}), {})
        self.assertNotIn("ART-003", vrecord.produced_by(record, broken={"ART-003": "changed"}))

    def test_a_record_written_before_attachments_were_parsed_still_counts(self):
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)
        with vrecord.locked(self.out):
            record = vrecord.load(self.out)
            for case in record["runs"][0]["junit"]["cases"]:
                case.pop("attachments", None)
            vrecord.save(self.out, record)
        record = vrecord.load(self.out)
        _, broken, invalid = vrecord.evaluate_all(self.out, record)
        self.assertEqual(invalid, {})
        # Read again from the hashed XML, so the link still appears.
        self.assertIn("ART-003", vrecord.produced_by(record, invalid, broken))

    def test_an_attachment_line_cannot_be_typed_into_a_record(self):
        self.assertEqual(self.run_suite("e2e", "head")[0], 0)
        with vrecord.locked(self.out):
            record = vrecord.load(self.out)
            record["runs"][0]["junit"]["cases"][1]["attachments"] = ["media/cart.png"]
            vrecord.save(self.out, record)
        record = vrecord.load(self.out)
        _, _, invalid = vrecord.evaluate_all(self.out, record)
        self.assertIn("disagree with the captured JUnit XML", invalid["RUN-001"])
        code, output = fixtures.quiet(contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, output)


if __name__ == "__main__":
    unittest.main()
