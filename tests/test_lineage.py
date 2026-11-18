"""record.py init --previous: the output directory a new one replaces, pinned and shown, never evidence."""
import json
import unittest

import test_pipeline as fixtures

import record
import render
import vrecord


class Lineage(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)       # the earlier directory: AC-001 Verified
        self.first = self.fixture.out
        self.second = self.fixture.scratch / "out-2"

    def init(self, *extra):
        return fixtures.quiet(record.main, "init", str(self.second), "--feature", "cart total",
                              "--repo", str(self.fixture.repo), "--head", "HEAD", "--base", "HEAD~1",
                              "--lang", "en", *extra)

    def test_the_previous_record_is_pinned_with_its_verdicts(self):
        code, output = self.init("--previous", str(self.first))
        self.assertEqual(code, 0, output)
        previous = vrecord.load(self.second)["meta"]["previous"]
        self.assertEqual(previous["verdicts"], {"AC-001": "Verified"})
        self.assertEqual(previous["head"], vrecord.load(self.first)["meta"]["head"])
        # Pinned: a fragment cannot rewrite where this verification came from.
        fragment = self.fixture.scratch / "meta.json"
        fragment.write_text(json.dumps({"meta": {"previous": dict(previous, verdicts={})}}))
        code, output = fixtures.quiet(record.main, "merge", str(self.second), str(fragment))
        self.assertNotEqual(code, 0)
        self.assertIn("pinned by `record.py init`", output)

    def test_the_dashboard_shows_how_verdicts_moved_and_whether_the_previous_record_held(self):
        self.assertEqual(self.init("--previous", str(self.first))[0], 0)
        fragment = self.fixture.scratch / "criteria.json"
        fragment.write_text(json.dumps({"criteria": [
            {"id": "AC-001", "statement": "The cart shows the total", "levels": ["unit"], "verdict": "Unverified"},
            {"id": "AC-002", "statement": "The cart keeps its items", "levels": ["unit"], "verdict": "Unverified"}]}))
        self.assertEqual(fixtures.quiet(record.main, "merge", str(self.second), str(fragment))[0], 0)

        def page():
            self.assertEqual(fixtures.quiet(render.main, str(self.second))[0], 0)
            return (self.second / "dashboard.html").read_text()
        html_page = page()
        self.assertIn("<h2>Since the previous verification</h2>", html_page)
        self.assertIn('<a href="#AC-001">AC-001</a> <span class="chip Verified">Verified</span> → '
                      '<span class="chip Unverified">Unverified</span>', html_page)
        self.assertIn("New criteria: AC-002", html_page)
        self.assertIn("unchanged since pinned", html_page)
        (self.first / "verification.json").write_text((self.first / "verification.json").read_text() + " ")
        self.assertIn("changed since it was pinned", page())
        (self.first / "verification.json").unlink()
        self.assertIn("cannot be checked: the previous record is not there", page())

    def test_previous_must_be_another_feature_verify_output_of_this_repository(self):
        empty = self.fixture.scratch / "not-an-output"
        empty.mkdir()
        code, output = self.init("--previous", str(empty))
        self.assertNotEqual(code, 0)
        self.assertIn("has no verification.json", output)
        self.assertFalse(self.second.exists())
        code, output = self.init("--previous", str(self.second))
        self.assertNotEqual(code, 0)
        self.assertIn("must be another output directory", output)


if __name__ == "__main__":
    unittest.main()
