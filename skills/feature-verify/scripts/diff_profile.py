"""The profile of a change: which surfaces its files touch, and which output-wide requirements follow.

`record.py init --profile auto` stores it; `contract_check.py` classifies the stored files again and
refuses a record whose requirements are lighter than the current rules give. A file no rule names is
`app`, and a `spec`, `docs` or `i18n` directory that may hold product code settles nothing, so a wrong
guess makes the profile heavier, never lighter (reference/diff-profile.md).
"""
import fnmatch
from pathlib import PurePosixPath

from vrecord import RecordError, git


RULES_VERSION = 2
SURFACES = ("app", "schema", "test", "doc", "style", "logic")
REQUIREMENTS = ("use_cases", "screenshot", "video", "schema")

# First match wins: (surface, directory names, lower-case file name patterns).
RULES = (
    ("app", {".github"}, (
        "package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
        "requirements*.txt", "constraints*.txt", "pyproject.toml", "setup.py", "setup.cfg", "pipfile",
        "pipfile.lock", "poetry.lock", "uv.lock", "go.mod", "go.sum", "gemfile", "gemfile.lock", "cargo.toml",
        "cargo.lock", "dockerfile", "dockerfile.*", "*.dockerfile", "docker-compose*", "compose.yml",
        "compose.yaml", "makefile", "*.gradle", "*.gradle.kts", "pom.xml", "composer.json", "composer.lock")),
    ("schema", {"migrations", "alembic"}, ("*.sql", "schema.rb", "*.prisma")),
    ("test", {"tests", "test", "spec", "e2e", "__tests__"},
     ("test_*.py", "*_test.*", "*.test.*", "*.spec.*")),
    ("doc", {"docs"}, ("*.md", "*.rst", "*.adoc", "license", "license.*", "changelog", "changelog.*")),
    ("style", {"locales", "i18n"}, (
        "*.css", "*.scss", "*.sass", "*.less", "*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "*.webp", "*.ico",
        "*.woff", "*.woff2", "*.ttf", "*.otf", "*.po")),
)
LOGIC_PATTERNS = ("*.py", "*.go", "*.rb", "*.java", "*.kt", "*.rs", "*.cs", "*.ex", "*.exs", "*.scala", "*.c",
                  "*.h", "*.cc", "*.cpp", "*.hpp")
# Server code in these directories renders a screen.
VIEW_DIRS = {"templates", "views", "components", "pages"}
SUPPORT_DIRS = set().union(*(dirs for surface, dirs, _ in RULES if surface in ("test", "doc")))
WORKSPACE_DIRS = {"packages", "apps", "libs", "services", "crates"}
PACKAGE_DIRS = {"frontend", "backend", "client", "server"}
JVM_TEST_ROOTS = {("src", "test", kind) for kind in ("java", "kotlin", "scala", "groovy", "resources")}
CATALOGUE_PATTERNS = ("*.json", "*.yml", "*.yaml", "*.toml", "*.properties", "*.strings", "*.xlf", "*.xliff",
                      "*.arb", "*.ftl", "*.resx", "*.pot", "*.mo", "*.txt")
NO_HEAVIER_THAN = {"test": {"doc", "logic"}, "style": {"doc", "logic"}}


def matches(name, patterns):
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def in_support_tree(directories):
    return (bool(SUPPORT_DIRS.intersection(directories[:1]))
            or directories[0] in PACKAGE_DIRS and bool(SUPPORT_DIRS.intersection(directories[1:2]))
            or directories[0] in WORKSPACE_DIRS and bool(SUPPORT_DIRS.intersection(directories[2:3]))
            or "__tests__" in directories
            or any(directories[at:at + 3] in JVM_TEST_ROOTS for at in range(len(directories))))


def directory_settles(surface, directories, name):
    if surface == "style":
        return matches(name, CATALOGUE_PATTERNS)
    return surface not in ("test", "doc") or in_support_tree(directories)


def classify(path):
    parts = PurePosixPath(path).parts
    directories, name = parts[:-1], parts[-1].lower()
    suggested = None
    for surface, dirs, patterns in RULES:
        named = bool(dirs.intersection(directories))
        if matches(name, patterns) or named and directory_settles(surface, directories, name):
            found = surface
            break
        if named and suggested is None:
            suggested = surface
    else:
        found = "logic" if matches(name, LOGIC_PATTERNS) and not VIEW_DIRS.intersection(directories) else "app"
    return suggested if found in NO_HEAVIER_THAN.get(suggested, ()) else found


def requirements(surfaces):
    surfaces = set(surfaces)
    needed = {
        "use_cases": "app" in surfaces,
        "screenshot": bool({"app", "style"} & surfaces),
        "video": "app" in surfaces,
        "schema": "schema" in surfaces,
    }
    return [name for name in REQUIREMENTS if needed[name]]


def changed_files(repo, base, head):
    """[path, surface] for each file base..head changes; a submodule moved, added or removed is `app`."""
    # :old-mode new-mode old-id new-id status NUL path NUL
    fields = git(repo, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--ignore-submodules=none",
                 base, head, "--").split("\0")
    files = []
    for info, name in zip(fields[0::2], fields[1::2]):
        modes = info[1:].split()[:2]
        files.append([name, "app" if "160000" in modes else classify(name)])
    return sorted(files)


def profile(repo, base, head):
    files = changed_files(repo, base, head)
    surfaces = {surface for _, surface in files}
    if surfaces <= {"doc"}:
        raise RecordError(f"{base[:12]}..{head[:12]} changes no executable file; there is no behaviour to verify")
    return {"rules": RULES_VERSION, "files": files, "requires": requirements(surfaces)}


def problems(stored, repo=None, base=None, head=None):
    """Why a stored profile is lighter than its files or the pinned commits give now."""
    if stored["rules"] != RULES_VERSION:
        yield (f"the profile was classified with rules v{stored['rules']}, these are v{RULES_VERSION}; "
               "start over in a new output directory with record.py init --profile auto")
        return
    files = stored["files"]
    if repo is not None:
        current = changed_files(repo, base, head)
        if current != files:
            yield ("the profile's files differ from git diff of the pinned base and head; start over in a new "
                   "output directory with record.py init --profile auto")
            files = current
    surfaces = set()
    for path, surface in files:
        if surface != "app" and classify(path) != surface:
            yield f"the profile classifies {path} as {surface}, the rules give {classify(path)}"
            surface = classify(path)
        surfaces.add(surface)
    missing = set(requirements(surfaces)) - set(stored["requires"])
    if missing:
        yield f"the profile omits {', '.join(sorted(missing))}, which its files require"
