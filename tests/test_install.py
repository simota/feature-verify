"""The installer treats filesystem paths as data and preserves existing installs."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


MAKE = shutil.which("make")
REPO = Path(__file__).resolve().parents[1]


@unittest.skipUnless(MAKE, "make is not installed")
class InstallPaths(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="feature-verify-install-")).resolve()  # macOS: /var is a symlink
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "John's skill checkout"
        self.repo.mkdir()
        shutil.copyfile(REPO / "Makefile", self.repo / "Makefile")
        self.skill = self.repo / "skills" / "feature-verify"
        self.skill.mkdir(parents=True)

    def make(self, target, *settings):
        return subprocess.run([MAKE, "--no-print-directory", target, *settings], cwd=self.repo,
                              capture_output=True, text=True, timeout=10)

    def assert_ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_project_paths_with_quotes_and_delimiters_link_and_unlink(self):
        project = self.tmp / "someone's app | preview"
        project.mkdir()
        setting = "PROJECT=" + str(project)
        destination = project / ".claude" / "skills" / "feature-verify"
        self.assert_ok(self.make("status", setting))
        self.assert_ok(self.make("link", setting))
        self.assertTrue(destination.is_symlink())
        self.assertEqual(destination.resolve(), self.skill)
        self.assert_ok(self.make("link", setting))
        self.assert_ok(self.make("status", setting))
        self.assert_ok(self.make("unlink", setting))
        self.assertFalse(destination.is_symlink())

    def test_explicit_skills_directory_ignores_the_host_selector(self):
        directory = self.tmp / "my skills | custom host's"
        directory.mkdir()
        settings = ("SKILLS_DIR=" + str(directory), "AGENT=custom")
        self.assert_ok(self.make("link", *settings))
        self.assertEqual((directory / "feature-verify").resolve(), self.skill)
        self.assert_ok(self.make("status", *settings))
        self.assert_ok(self.make("unlink", *settings))

    def test_another_install_is_preserved(self):
        directory = self.tmp / "my skills | someone else's"
        directory.mkdir()
        other = self.tmp / "other-skill"
        other.mkdir()
        destination = directory / "feature-verify"
        destination.symlink_to(other, target_is_directory=True)
        setting = "SKILLS_DIR=" + str(directory)
        result = self.make("link", setting)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing", result.stderr)
        self.assertEqual(destination.resolve(), other)
        self.assert_ok(self.make("unlink", setting))
        self.assertEqual(destination.resolve(), other)

    def test_an_unknown_host_is_still_rejected_when_selecting_hosts(self):
        result = self.make("status", "AGENT=custom")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown AGENT", result.stderr)


if __name__ == "__main__":
    unittest.main()
