"""review_packet.py: an independent reviewer gets the expectations and pictures, never the assessor's view."""
import json
import shutil
import unittest

import test_pipeline as fixtures

import record
import render
import review_packet
import vrecord


class Recorded(unittest.TestCase):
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


class ReviewPacket(Recorded):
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


class CriteriaReviewPacket(Recorded):
    SOURCE = "The cart shows the total under the item list.\nAn empty cart shows a total of 0.\n"

    def pack_criteria(self):
        source = self.fixture.scratch / "issue-42.md"
        source.write_text(self.SOURCE, encoding="utf-8")
        code, output = fixtures.quiet(review_packet.main, str(self.out), "pack-criteria", "--source", str(source),
                                      "--to", str(self.packet))
        self.assertEqual(code, 0, output)
        return json.loads((self.packet / "packet.json").read_text())

    def answer_criteria(self, findings, reviewer="Reviewer B", complete=True):
        (self.packet / "answers.json").write_text(json.dumps(
            {"reviewer": reviewer, "complete": complete, "findings": findings}))
        return fixtures.quiet(review_packet.main, str(self.out), "fold", str(self.packet))

    def test_the_packet_holds_the_sources_and_statements_only(self):
        packet = self.pack_criteria()
        statement = vrecord.load(self.out)["criteria"][0]["statement"]
        self.assertEqual(packet["criteria"], [{"id": "AC-001", "statement": statement,
                                               "source": vrecord.load(self.out)["criteria"][0].get("source", "")}])
        self.assertEqual((self.packet / packet["sources"][0]["file"]).read_text(), self.SOURCE)
        text = (self.packet / "packet.json").read_text()
        for internal in ("levels", "checks", "observations", "verdict", "Host (model-x)", "evidence/"):
            self.assertNotIn(internal, text)
        self.assertEqual(json.loads((self.packet / "answers.json").read_text()),
                         {"reviewer": "", "complete": None, "findings": []})

    def test_findings_fold_into_decisions_that_do_not_name_a_criterion_first(self):
        self.pack_criteria()
        code, output = self.answer_criteria([
            {"kind": "weaker", "criterion": "AC-001", "quote": "total under the\n item list", "note": "position dropped"},
            {"kind": "missing", "criterion": None, "quote": "An empty cart shows a total of 0.", "note": "no criterion"},
        ])
        self.assertEqual(code, 0, output)
        decisions = json.loads((self.packet / "fragment.json").read_text())["decisions"]
        self.assertEqual(decisions, [
            'Criteria review by Reviewer B: AC-001 asks less than the source "total under the item list": '
            "position dropped",
            'Criteria review by Reviewer B: no criterion covers the source "An empty cart shows a total of 0.": '
            "no criterion",
        ])
        code, output = fixtures.quiet(record.main, "merge", str(self.out), str(self.packet / "fragment.json"))
        self.assertEqual(code, 0, output)
        self.assertEqual(vrecord.load(self.out)["decisions"][-2:], decisions)

    def test_a_review_with_no_findings_still_leaves_a_decision(self):
        self.pack_criteria()
        self.assertEqual(self.answer_criteria([])[0], 0)
        self.assertEqual(json.loads((self.packet / "fragment.json").read_text())["decisions"], [
            "Criteria review by Reviewer B: every requirement of 1 source(s) is covered by a criterion at least as strong"])

    def test_an_unsupported_or_incomplete_review_is_refused(self):
        self.pack_criteria()
        weaker = {"kind": "weaker", "criterion": "AC-001", "quote": "An empty cart", "note": "n"}
        for findings, complete, reviewer, reason in (
                ([weaker], None, "Reviewer B", "set complete to true"),
                ([weaker], True, "Host (model-x)", "is the assessor"),
                ([dict(weaker, quote="a total of 1,200")], True, "Reviewer B", "quotes text that is in no source"),
                ([dict(weaker, criterion="AC-009")], True, "Reviewer B", "names no packed criterion"),
                ([dict(weaker, kind="missing")], True, "Reviewer B", "a weaker criterion is kind weaker"),
                ([dict(weaker, note=" ")], True, "Reviewer B", "has no note")):
            code, output = self.answer_criteria(findings, reviewer, complete)
            self.assertEqual(code, 1, reason)
            self.assertIn(reason, output)
        (self.fixture.scratch / "late.json").write_text(json.dumps(
            {"criteria": [{"id": "AC-002", "statement": "An empty cart shows a total of 0", "levels": ["unit"]}]}))
        self.assertEqual(fixtures.quiet(record.main, "merge", str(self.out), str(self.fixture.scratch / "late.json"))[0], 0)
        code, output = self.answer_criteria([])
        self.assertEqual(code, 1)
        self.assertIn("AC-002 was merged after the packet; pack the criteria again", output)
        (self.packet / "source-01.md").write_text("An empty cart shows nothing.", encoding="utf-8")
        code, output = self.answer_criteria([])
        self.assertEqual(code, 1)
        self.assertIn("is not the source text that was packed", output)
        self.assertFalse((self.packet / "fragment.json").exists())


if __name__ == "__main__":
    unittest.main()
