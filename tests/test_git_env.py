"""git_env: git never sees GIT_* variables, and inherits the environment unchanged when none is set."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import test_pipeline  # noqa: F401  (puts the skill's scripts on sys.path)

import vrecord


def environment_without_git():
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


class GitEnvironment(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo, self.other = self.root / "repo", self.root / "other"
        for repo in (self.repo, self.other):
            repo.mkdir()
            subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        patcher = mock.patch.dict(os.environ, environment_without_git(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_without_git_variables_git_inherits_the_environment(self):
        self.assertIsNone(vrecord.git_env())
        with mock.patch.dict(os.environ, {"FEATURE_VERIFY_ENV_PROBE": "kept"}):
            self.assertIsNone(vrecord.git_env())
            # The inherited environment is os.environ's, assignments included.
            shown = subprocess.run(["sh", "-c", 'printf %s "$FEATURE_VERIFY_ENV_PROBE"'], capture_output=True,
                                   text=True, env=vrecord.git_env()).stdout
            self.assertEqual(shown, "kept")

    def test_git_variables_are_removed_and_the_rest_kept(self):
        with mock.patch.dict(os.environ, {"GIT_DIR": str(self.other / ".git"), "GIT_WORK_TREE": str(self.other),
                                          "FEATURE_VERIFY_ENV_PROBE": "kept"}):
            env = vrecord.git_env()
            self.assertIsNotNone(env)
            self.assertFalse([key for key in env if key.startswith("GIT_")])
            self.assertEqual(env["FEATURE_VERIFY_ENV_PROBE"], "kept")
            self.assertEqual(env, environment_without_git())
            # git, git_bytes and the batch reader still answer for the repository they are pointed at.
            self.assertEqual(Path(vrecord.git(self.repo, "rev-parse", "--show-toplevel")), self.repo)
            self.assertEqual(Path(os.fsdecode(vrecord.git_bytes(self.repo, "rev-parse", "--show-toplevel")).strip()),
                             self.repo)


if __name__ == "__main__":
    unittest.main()
