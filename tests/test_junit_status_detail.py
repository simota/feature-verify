import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/feature-verify/scripts"))

from junit import parse_junit


class JUnitStatusDetail(unittest.TestCase):
    def test_detail_describes_the_selected_status(self):
        examples = (
            ('<flakyFailure message="retry was flaky"/><failure message="final assertion"/>',
             "failed", "final assertion"),
            ('<flakyFailure message="retry was flaky"/><rerunError message="final crash"/>',
             "error", "final crash"),
            ('<flakyError message="retry crash"/>', "flaky", "retry crash"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "junit.xml"
            for details, status, message in examples:
                with self.subTest(status=status):
                    path.write_text(
                        f'<testsuite><testcase name="example">{details}</testcase></testsuite>',
                        encoding="utf-8",
                    )
                    case, = parse_junit(path)["cases"]
                    self.assertEqual((case["status"], case["message"]), (status, message))


class LegacyJUnitDetails(unittest.TestCase):
    def test_legacy_report_uses_current_detail_but_arbitrary_text_is_rejected(self):
        import copy
        import test_pipeline as fixtures
        import vrecord
        from unittest.mock import patch

        suite = fixtures.SUITE.replace(
            "<failure message='boom'/>",
            "<flakyFailure message='first attempt'/><failure message='boom'/>",
        )
        self.assertNotEqual(suite, fixtures.SUITE)
        pipeline = fixtures.Pipeline()
        self.addCleanup(pipeline.doCleanups)
        with patch.object(fixtures, "SUITE", suite):
            pipeline.setUp()
        code, output = pipeline.run_suite("unit", "head", status="fail")
        self.assertEqual(code, 0, output)
        current = vrecord.load(pipeline.out)
        case = current["runs"][0]["junit"]["cases"][0]
        self.assertEqual(case["message"], "boom")

        legacy = copy.deepcopy(current)
        legacy["runs"][0]["junit"]["cases"][0]["message"] = "first attempt"
        self.assertEqual(vrecord.run_evidence_problems(pipeline.out, legacy, {}), {})
        self.assertEqual(legacy["runs"][0]["junit"]["cases"][0]["message"], "boom")

        tampered = copy.deepcopy(current)
        tampered["runs"][0]["junit"]["cases"][0]["message"] = "invented"
        self.assertIn("parsed results disagree",
                      vrecord.run_evidence_problems(pipeline.out, tampered, {})["RUN-001"])
