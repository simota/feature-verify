"""A report must identify the recorded attempt and link to its precise times."""
import re
import unittest

import test_pipeline as fixtures
import test_scenario_capture as scenario_fixtures
import test_scenarios as scenario_helpers

import render
import vrecord


class MediaTimes(unittest.TestCase):
    def test_keyframe_links_keep_precision_and_use_decimal_seconds(self):
        video = {"id": "ART-001", "path": "evidence/video/ART-001-clip.mp4"}
        frame = {"id": "ART-002", "path": "evidence/keyframe/ART-002-frame.png",
                 "kind": "keyframe", "sha256": "a" * 64}
        for value, expected in ((10000.125, "10000.125"), (0.000001, "0.000001"),
                                (0.0, "0"), (1000000, "1000000")):
            with self.subTest(value=value):
                frame["at_s"] = value
                page = render.media(frame, render.TEXT["en"], video)
                self.assertIn('#t=' + expected + '"', page)
                self.assertIn('t=' + expected + 's', page)


class ScenarioReport(unittest.TestCase):
    setUp = scenario_fixtures.ScenarioCapture.setUp
    capture = scenario_fixtures.ScenarioCapture.capture
    rewrite_json = scenario_helpers.Scenarios.rewrite_json
    change_manifest = scenario_helpers.Scenarios.change_manifest

    def test_mutant_attempt_is_named_as_a_counterexample_in_both_languages(self):
        mutant = self.tmp / "mutant"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(mutant), "HEAD")
        (mutant / "status.txt").write_text("fail\n")
        code, message = self.capture(label="mutant", cwd=mutant)
        self.assertEqual(code, 0, message)
        for lang, expected in (("en", "Mutant (counterexample)"), ("ja", "変異版（反証）")):
            with self.subTest(lang=lang):
                code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
                self.assertEqual(code, 0, message)
                page = (self.out / "dashboard.html").read_text()
                found = re.search(r'<details class="uc-attempt" open><summary>(.*?)</summary>', page)
                self.assertIsNotNone(found, "the recorded mutant attempt must remain visible")
                summary = found.group(1)
                self.assertIn(expected, summary)
                self.assertNotIn(render.TEXT[lang]["after"], summary)

    def test_raw_checkpoint_link_retains_both_interval_boundaries(self):
        code, message = self.capture()
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        self.change_manifest(record, record["runs"][0], lambda manifest:
                             manifest["checkpoints"][0]["video"].update(start_s=10000.125, end_s=10001.375))
        vrecord.save(self.out, record)
        code, message = fixtures.quiet(render.main, str(self.out))
        self.assertEqual(code, 0, message)
        page = (self.out / "dashboard.html").read_text()
        fragments = re.findall(r'href="[^"]+(#t=[^"]+)"', page)
        self.assertIn('#t=10000.125,10001.375', fragments)
        self.assertTrue('10000.125–10001.375s' in page)


if __name__ == "__main__":
    unittest.main()
