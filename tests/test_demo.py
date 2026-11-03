"""make demo: a complete output built from the fixture app passes the gate, so the README's claim can be checked."""
from pathlib import Path
import re
import shutil
import sys
import unittest

import test_pipeline as fixtures

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import demo  # noqa: E402


class Demo(unittest.TestCase):
    def test_the_demo_output_passes_the_gate_and_says_how_to_check_it(self):
        code, output = fixtures.quiet(demo.main, "--lang", "en")
        place = re.search(r"the throwaway app and its worktrees: (\S+)", output)
        self.assertIsNotNone(place, output)
        self.addCleanup(shutil.rmtree, place.group(1), True)
        self.assertEqual(code, 0, output)
        self.assertIn("Gate: contract ok", output)
        self.assertRegex(output, r"verification\.json SHA-256: [0-9a-f]{64}")
        out = Path(place.group(1)) / "report"
        self.assertIn('<html lang="en"', (out / "dashboard.html").read_text())
        self.assertTrue((out / "summary.html").is_file())


if __name__ == "__main__":
    unittest.main()
