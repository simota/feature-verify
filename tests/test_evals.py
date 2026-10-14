"""Keep the behaviour eval cases well-formed and tied to instructions that exist."""
import json
from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "skills" / "verify-scan"
CASES = json.loads((REPO / "evals" / "cases.json").read_text(encoding="utf-8"))


class EvalCases(unittest.TestCase):
    def test_cases_are_complete_and_unique(self):
        ids = [case["id"] for case in CASES["cases"]]
        self.assertEqual(len(ids), len(set(ids)))
        for case in CASES["cases"]:
            self.assertRegex(case["id"], r"^EV-\d{3}$")
            for key in ("title", "guards", "repo", "request"):
                self.assertTrue(case.get(key, "").strip(), f"{case['id']} has no {key}")
            self.assertTrue(case["expect"], f"{case['id']} expects nothing")

    def test_guarded_instruction_exists(self):
        for case in CASES["cases"]:
            path, _, anchor = case["guards"].partition(" ")
            doc = (SKILL / path).read_text(encoding="utf-8")
            for phrase in re.findall(r"\*([^*]+)\*", anchor) or [anchor.split()[-1]]:
                self.assertIn(phrase.strip(), doc, f"{case['id']} guards {phrase!r}, not found in {path}")


if __name__ == "__main__":
    unittest.main()
