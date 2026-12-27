"""A change's files decide its profile; anything unnamed falls to the heavy side."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "feature-verify" / "scripts"))
import diff_profile
import record
import test_pipeline as fixtures
import vrecord
from vrecord import RecordError


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


class Classify(unittest.TestCase):
    def test_each_surface(self):
        for path, surface in (
                ("package.json", "app"), ("web/yarn.lock", "app"), (".github/workflows/ci.yml", "app"),
                ("Dockerfile", "app"), ("requirements-dev.txt", "app"),
                ("db/migrations/0002_add.py", "schema"), ("schema.sql", "schema"), ("prisma/schema.prisma", "schema"),
                ("tests/test_api.py", "test"), ("src/api_test.go", "test"), ("web/Button.test.tsx", "test"),
                ("README.md", "doc"), ("docs/guide.txt", "doc"), ("LICENSE", "doc"),
                ("web/site.css", "style"), ("static/logo.svg", "style"), ("locales/ja.json", "style"),
                ("app/service.py", "logic"), ("cmd/main.go", "logic"), ("lib/price.rb", "logic"),
                ("app/templates/helpers.py", "app"), ("web/components/Cart.vue", "app"), ("src/main.ts", "app"),
                ("app/views/index.html.erb", "app"), ("config/settings.yml", "app"), ("index.php", "app"),
                ("bin/tool", "app")):
            with self.subTest(path=path):
                self.assertEqual(diff_profile.classify(path), surface)

    def test_a_directory_name_never_makes_a_product_file_lighter(self):
        for path, surface in (
                ("app/spec/page.tsx", "app"), ("resources/views/test/index.blade.php", "app"),
                ("src/i18n/index.ts", "app"), ("app/docs/page.tsx", "app"),
                ("src/pages/tests/index.vue", "app"), ("app/e2e/page.tsx", "app"), ("web/spec/page.tsx", "app"),
                ("app/views/test/show.py", "app"), ("apps/docs/app/page.tsx", "app"),
                ("packages/web/src/docs/index.tsx", "app"), ("app/i18n/page.tsx", "app"),
                ("i18n/index.ts", "app"), ("locales/[lang]/page.tsx", "app"),
                ("app/docs/service.py", "logic"), ("app/docs/logo.png", "style"), ("app/spec/logo.png", "style")):
            with self.subTest(path=path):
                self.assertEqual(diff_profile.classify(path), surface)

    def test_tests_documents_and_translations_keep_their_surface(self):
        for path, surface in (
                ("tests/helpers.py", "test"), ("tests/pages/login.ts", "test"), ("spec/models/user_spec.rb", "test"),
                ("spec/support/page.html", "test"), ("e2e/fixtures/x.json", "test"), ("test/docs/x.html", "test"),
                ("app/spec/page.test.tsx", "test"), ("src/cart/__tests__/render.tsx", "test"),
                ("packages/cart/tests/helpers.ts", "test"), ("apps/web/e2e/pages/login.ts", "test"),
                ("frontend/tests/render.tsx", "test"), ("shop/tests/factories.py", "test"),
                ("shop/tests/README.md", "test"), ("src/test/java/com/acme/Carts.java", "test"),
                ("api/src/test/resources/cart.json", "test"),
                ("docs/guide.md", "doc"), ("docs/img/a.png", "doc"), ("docs/conf.py", "doc"),
                ("docs/index.html", "doc"), ("packages/cart/docs/img/a.png", "doc"), ("app/docs/guide.md", "doc"),
                ("docs/spec/api.yaml", "test"),
                ("locales/ja.json", "style"), ("i18n/en.json", "style"), ("src/locales/ja.json", "style"),
                ("config/locales/ja.yml", "style"), ("app/i18n/messages.properties", "style"),
                ("locales/ja/formats.py", "style")):
            with self.subTest(path=path):
                self.assertEqual(diff_profile.classify(path), surface)

    def test_requirements_are_the_union_of_surfaces(self):
        self.assertEqual(diff_profile.requirements({"logic", "test"}), [])
        self.assertEqual(diff_profile.requirements({"logic", "style"}), ["screenshot"])
        self.assertEqual(diff_profile.requirements({"logic", "schema"}), ["schema"])
        self.assertEqual(diff_profile.requirements({"app"}), ["use_cases", "screenshot", "video"])


class Profile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        git(self.repo, "init", "-q")
        (self.repo / "app").mkdir()
        (self.repo / "app" / "service.py").write_text("RATE = 1\n")
        (self.repo / "README.md").write_text("x\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, files):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "change")
        return git(self.repo, "rev-parse", "HEAD")

    def test_logic_change_needs_no_media(self):
        head = self.commit({"app/service.py": "RATE = 2\n", "tests/test_service.py": "pass\n"})
        found = diff_profile.profile(self.repo, self.base, head)
        self.assertEqual(found["files"], [["app/service.py", "logic"], ["tests/test_service.py", "test"]])
        self.assertEqual(found["requires"], [])
        self.assertEqual(list(diff_profile.problems(found, self.repo, self.base, head)), [])

    def test_one_script_file_brings_back_every_requirement(self):
        head = self.commit({"app/service.py": "RATE = 2\n", "web/cart.js": "x\n"})
        self.assertEqual(diff_profile.profile(self.repo, self.base, head)["requires"],
                         ["use_cases", "screenshot", "video"])

    def test_documentation_only_has_nothing_to_verify(self):
        head = self.commit({"README.md": "y\n"})
        with self.assertRaisesRegex(RecordError, "no executable file"):
            diff_profile.profile(self.repo, self.base, head)

    def test_a_screen_below_docs_is_not_a_documentation_only_change(self):
        head = self.commit({"app/docs/page.tsx": "x\n"})
        self.assertEqual(diff_profile.profile(self.repo, self.base, head)["requires"],
                         ["use_cases", "screenshot", "video"])

    def test_a_profile_of_the_earlier_rules_starts_over(self):
        head = self.commit({"app/spec/page.tsx": "x\n"})
        stored = {"rules": 1, "files": [["app/spec/page.tsx", "test"]], "requires": []}
        self.assertEqual(list(diff_profile.problems(stored, self.repo, self.base, head)),
                         ["the profile was classified with rules v1, these are v2; "
                          "start over in a new output directory with record.py init --profile auto"])

    def test_a_trimmed_or_relabelled_profile_is_named(self):
        head = self.commit({"app/service.py": "RATE = 2\n", "web/cart.js": "x\n"})
        found = diff_profile.profile(self.repo, self.base, head)
        trimmed = dict(found, files=[["app/service.py", "logic"]], requires=[])
        self.assertIn("differ from git diff", " ".join(diff_profile.problems(trimmed, self.repo, self.base, head)))
        relabelled = dict(found, files=[["app/service.py", "logic"], ["web/cart.js", "style"]], requires=["screenshot"])
        found_problems = " ".join(diff_profile.problems(relabelled))
        self.assertIn("classifies web/cart.js as style", found_problems)
        self.assertIn("omits use_cases, video", found_problems)
        self.assertIn("rules v0", " ".join(diff_profile.problems(dict(found, rules=0))))


class Gate(unittest.TestCase):
    """The fixture's change, kept in a logic file: its gate needs no screenshot, video or use case."""

    run_suite = fixtures.Pipeline.run_suite
    base_worktree = fixtures.Pipeline.base_worktree
    merge = fixtures.Pipeline.merge
    gate = fixtures.Pipeline.gate

    def setUp(self, extra=None):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(fixtures.shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "app"
        (self.repo / "cart").mkdir(parents=True)
        fixtures.git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("out/\n")
        (self.repo / "suite.py").write_text(fixtures.SUITE.replace('Path("status.txt")', 'Path("cart/status.py")'))
        (self.repo / "cart" / "status.py").write_text("fail\n")
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "base")
        (self.repo / "cart" / "status.py").write_text("pass\n")
        for name, text in (extra or {}).items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text)
        fixtures.git(self.repo, "add", ".")
        fixtures.git(self.repo, "commit", "-q", "-m", "feature")
        self.out = self.tmp / "report"
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        code, text = fixtures.quiet(record.main, "init", str(self.out), "--feature", "cart total", "--repo",
                                    str(self.repo), "--head", "HEAD", "--base", "HEAD~1", "--profile", "auto")
        self.assertEqual(code, 0, text)

    def verify_without_media(self, levels=("unit", "e2e")):
        self.assertEqual(self.run_suite("unit", "head")[0], 0)
        checks = [{"run": "RUN-001", "test": "cart::test_total", "level": "unit", "proof": True}]
        if "e2e" in levels:
            self.assertEqual(self.run_suite("e2e", "head")[0], 0)
            self.assertEqual(self.run_suite("e2e", "head")[0], 0)
            checks.append({"run": "RUN-002", "test": "cart.test_total", "level": "e2e"})
        self.assertEqual(self.run_suite("unit", "base", cwd=self.base_worktree())[0], 0)
        code, text = self.merge({"criteria": [{
            "id": "AC-001", "statement": "The cart shows the total", "levels": list(levels),
            "checks": checks, "verdict": "Verified"}]})
        self.assertEqual(code, 0, text)
        return self.gate()

    def test_logic_change_passes_without_media(self):
        meta = vrecord.load(self.out)["meta"]
        self.assertEqual(meta["profile"]["requires"], [])
        self.assertNotIn("require_use_cases", meta)
        code, output = self.verify_without_media()
        self.assertEqual(code, 0, output)
        dashboard = (self.out / "dashboard.html").read_text()
        self.assertIn('id="profile"', dashboard)
        self.assertIn("<code>cart/status.py</code>", dashboard)
        summary = (self.out / "summary.html").read_text()
        self.assertIn("変更されたファイルの種類から不要なものとして、次を省略しました: 画面を通した利用シナリオとデモ動画、変更前後の画面写真、変更前後の画面動画。",
                      summary)
        self.assertNotIn("cart/status.py", summary)

    def test_a_script_file_restores_the_media_and_use_cases(self):
        self.setUp(extra={"web/cart.js": "x\n"})
        meta = vrecord.load(self.out)["meta"]
        self.assertTrue(meta["require_use_cases"])
        code, output = self.run_suite("e2e", "head")
        self.assertIn("requires --use-case", output)
        code, output = self.verify_without_media(levels=("unit",))
        self.assertEqual(code, 1, output)
        self.assertIn("no reviewed visual evidence", output)
        self.assertIn("no use-case plans recorded", output)

    def test_a_screen_in_a_spec_directory_needs_the_media_and_use_cases(self):
        self.setUp(extra={"app/spec/page.tsx": "x\n"})
        self.assertTrue(vrecord.load(self.out)["meta"].get("require_use_cases"))
        code, output = self.gate()
        self.assertEqual(code, 1, output)
        self.assertIn("no reviewed visual evidence", output)
        self.assertIn("no use-case plans recorded", output)

    def test_a_test_helper_beside_a_logic_change_passes_without_media(self):
        self.setUp(extra={"packages/cart/tests/helpers.ts": "x\n"})
        tree = self.base_worktree()
        fixtures.git(tree, "checkout", "-q", vrecord.load(self.out)["meta"]["head"], "--", "packages")
        code, output = self.verify_without_media()
        self.assertEqual(code, 0, output)

    def test_a_fragment_cannot_lighten_the_profile(self):
        code, text = self.merge({"meta": {"profile": {"rules": 1, "files": [], "requires": []}}})
        self.assertEqual(code, 1, text)
        self.assertIn("pinned by `record.py init`", text)

    def test_a_hand_trimmed_profile_fails_the_gate(self):
        path = self.out / vrecord.RECORD
        data = fixtures.json.loads(path.read_text())
        data["meta"]["profile"]["files"] = []
        path.write_text(fixtures.json.dumps(data))
        code, output = self.verify_without_media()
        self.assertEqual(code, 1, output)
        self.assertIn("differ from git diff", output)


if __name__ == "__main__":
    unittest.main()
