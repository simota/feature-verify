"""review_packet.py: an independent reviewer gets the expectations and pictures, never the assessor's view."""
import json
import shutil
import unittest

import test_pipeline as fixtures

import record
import render
import review_packet
import vrecord


class ReviewPacket(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.out = self.fixture.out
        shutil.rmtree(self.out)
        code, output = fixtures.quiet(record.main, "init", str(self.out), "--feature", "cart total",
                                      "--repo", str(self.fixture.repo), "--head", "HEAD", "--base", "HEAD~1",
                                      "--lang", "en", "--assessor", "Host (model-x)")
        self.assertEqual(code, 0, output)
        self.fixture.full_run()
        self.assertEqual(self.fixture.merge_criterion()[0], 0)
        self.packet = self.fixture.scratch / "packet"

    def pack(self):
        code, output = fixtures.quiet(review_packet.main, str(self.out), "pack", "AC-001", "--to", str(self.packet))
        self.assertEqual(code, 0, output)
        return json.loads((self.packet / "packet.json").read_text())

    def answer(self, reviewer, matches):
        form = json.loads((self.packet / "answers.json").read_text())
        form["reviewer"] = reviewer
        for answer in form["answers"]:
            answer["observed"] = f"what item {answer['item']} shows"
            answer["matches"] = matches.get(answer["item"], True)
        (self.packet / "answers.json").write_text(json.dumps(form))

    def test_the_packet_holds_expectations_and_pictures_only(self):
        packet = self.pack()
        self.assertEqual(len(packet["items"]), 4)
        for item in packet["items"]:
            self.assertEqual(set(item), {"item", "file", "artifact", "level", "state", "expected", "sha256"})
            self.assertTrue((self.packet / item["file"]).is_file())
        text = (self.packet / "packet.json").read_text()
        for internal in ("observed", "matches", "reviewer", "Host (model-x)", "verdict", "evidence/"):
            self.assertNotIn(internal, text)
        self.assertEqual({i["state"] for i in packet["items"]}, {"before", "after"})
        code, output = fixtures.quiet(review_packet.main, str(self.out), "pack", "AC-001", "--to", str(self.packet))
        self.assertEqual(code, 1)
        self.assertIn("must be a new, empty directory", output)

    def test_answers_fold_back_as_another_reviewers_observations_and_a_disagreement_shows(self):
        packet = self.pack()
        self.answer("Reviewer B", {1: False})
        code, output = fixtures.quiet(review_packet.main, str(self.out), "fold", str(self.packet))
        self.assertEqual(code, 0, output)
        fragment = json.loads((self.packet / "fragment.json").read_text())
        added = fragment["criteria"][0]["observations"][4:]
        self.assertEqual([o["reviewer"] for o in added], ["Reviewer B"] * 4)
        self.assertEqual(added[0]["expected"], packet["items"][0]["expected"])
        self.assertFalse(added[0]["matches"])
        self.assertEqual(vrecord.load(self.out)["criteria"][0]["observations"],
                         fragment["criteria"][0]["observations"][:4])        # the record is untouched
        code, output = fixtures.quiet(record.main, "merge", str(self.out), str(self.packet / "fragment.json"))
        self.assertEqual(code, 0, output)
        self.assertEqual(vrecord.evaluate(self.out, vrecord.load(self.out))[0]["AC-001"]["computed"], "Failed")
        self.assertEqual(fixtures.quiet(render.main, str(self.out))[0], 0)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn(f"Reviewers disagree (a human decides): {packet['items'][0]['artifact']}", page)
        self.assertIn("agent: matches · Reviewer B: does not match", page)   # the fixture names its reviewer

    def test_a_self_review_or_a_changed_copy_is_refused(self):
        self.pack()
        self.answer("Host (model-x)", {})
        code, output = fixtures.quiet(review_packet.main, str(self.out), "fold", str(self.packet))
        self.assertEqual(code, 1)
        self.assertIn("is the assessor", output)
        self.answer("Reviewer B", {})
        (self.packet / "item-01.png").write_bytes(b"not the evidence")
        code, output = fixtures.quiet(review_packet.main, str(self.out), "fold", str(self.packet))
        self.assertEqual(code, 1)
        self.assertIn("is not the evidence", output)
        self.assertFalse((self.packet / "fragment.json").exists())


if __name__ == "__main__":
    unittest.main()
