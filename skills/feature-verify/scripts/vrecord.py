"""Shared model for verification.json: storage, hashing, git pins and the
verdict computation that contract_check.py and render.py both use.

The computed verdict is the only verdict the report trusts. A criterion's
declared `verdict` may be more cautious than the computed one, never stronger.
"""
import contextlib
import datetime
import errno
import fnmatch
import fcntl
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shlex
import shutil
import signal
import stat
import statistics
import struct
import subprocess
import sys
import tempfile

RECORD = "verification.json"
LOCK = ".verification.lock"
AUTOMATED_LEVELS = ("unit", "e2e")    # cited as checks of a test case in a run
PERF_LEVEL = "perf"                   # cited as checks of a run's timed repetitions
CHECK_LEVELS = AUTOMATED_LEVELS + (PERF_LEVEL,)
MEDIA_LEVELS = ("visual", "video")    # every output shows the feature: one of each is required
OBSERVED_LEVELS = MEDIA_LEVELS + ("output",)  # cited as observations of a captured file
LEVELS = CHECK_LEVELS + OBSERVED_LEVELS
# Runs of these levels execute a probe (a request, a batch) rather than a test suite: no JUnit.
PROBE_LEVELS = ("output", PERF_LEVEL)
RUN_LEVELS = AUTOMATED_LEVELS + PROBE_LEVELS
# Every picture, video and result is shown twice: before the change (at meta.base) and after it (at meta.head).
STATES = ("before", "after")
VERDICTS = ("Verified", "Partial", "Unverified", "Failed", "NotApplicable")
RANK = {"Unverified": 0, "Partial": 1, "Verified": 2}
CRITERION_ID = re.compile(r"AC-[0-9]{3}")
RUN_LABELS = ("head", "base", "mutant")
COMPARISON_LABELS = ("head", "base")
COMMIT_KEYS = ("head", "base")
MEDIA_KINDS = ("screenshot", "video", "trace")
# A narration is a copy of a video with spoken captions (narrate.py): shown, never cited as evidence.
ARTIFACT_KINDS = MEDIA_KINDS + ("keyframe", "narration", "review_video", "before_after_video", "demo_video", "captions", "layout", "log", "junit", "output", "other")
IMAGE_KINDS = ("screenshot", "keyframe")
TEXT_KINDS = ("layout", "log", "junit", "output", "other")
LAYOUT_SUFFIX = ".layout.json"             # what layout_probe.js read, beside the picture it describes
EFFECTS = ("worsened", "mixed", "improved", "unchanged")  # a criterion's `change.effect`, gravest first
# Measured by run_capture.py itself for every timed repetition; lower is better for each.
PERF_METRICS = ("wall_s", "cpu_s", "peak_rss_bytes")
MIN_PERF_SAMPLES = 5
MEDIA_SUFFIXES = {".png": "screenshot", ".jpg": "screenshot", ".jpeg": "screenshot", ".webp": "screenshot",
                  ".webm": "video", ".mp4": "video", ".mov": "video", ".zip": "trace"}
MIN_E2E_REPEATS = 2
FAILING = ("failed", "error")
# A unit run of a proof checker also writes a report of its theorems (`run_capture.py --proof-report`):
# each one's statement as the checker prints it and the axioms or assumptions its proof depends on.
PROOF_FORMAT = "feature-verify-proofs/1"
# The axioms a proof may rest on, per checker. Lean's three are its standard foundations; `sorryAx`
# or any axiom the repository declares means the theorem is not proven. Any other checker lists
# what its proofs assume (`admit`, `assume`, `external_body`, …), so none is allowed.
PROOF_AXIOMS = {"lean4": ("propext", "Classical.choice", "Quot.sound")}
# A head case that failed before passing on a rerun (Surefire's flakyFailure) is a failure of the
# feature at head; it never counts as a counterexample, where the test must stay red.
HEAD_FAILING = FAILING + ("flaky",)


# Why an outcome is not ok. The code that judges the evidence names the cause; the reports word it in the
# reader's language with what to do next (render.py TEXT "causes"). A note is prose that quotes test
# names and observations: nothing reads a cause, or any other meaning, back out of it.
CAUSES = ("broken", "unusable_run", "unknown_citation", "mismatch", "budget", "proof_audit", "test_failed",
          "e2e_repeats", "no_counterexample", "skipped", "selector", "not_clean", "wrong_level", "no_budget",
          "perf_base", "perf_samples", "perf_value", "no_before", "no_after", "unchanged", "contact_sheet",
          "wrong_kind", "not_cited")


class Outcome(tuple):
    """What the evidence says of one cited item or required level: the pair (status, note), with the
    `cause` (one of CAUSES) of any status but ok.

    It stays a pair to whatever unpacks, compares or serializes it: `use_case_input_digest` hashes
    the pairs, so a third item would make every movie saved in an existing record stale."""
    def __new__(cls, status, note, cause=None):
        if (cause is not None) if status == "ok" else (cause not in CAUSES):
            raise ValueError(f"outcome {status!r} ({note}) cannot have the cause {cause!r}")
        self = super().__new__(cls, (status, note))
        self.cause = cause
        return self

    def __getnewargs__(self):       # copy and pickle rebuild it with its cause
        return self[0], self[1], self.cause

    status = property(lambda self: self[0])
    note = property(lambda self: self[1])


class Damage(str):
    """The problem of an artifact whose file changed since capture. `run_problem` returns it unchanged for
    the run that owns the file, so a damaged run stays distinct from one that never could count."""


class RecordError(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Bidirectional overrides and isolates: text that renders in an order other than it reads.
BIDI_CONTROLS = dict.fromkeys(list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)))
# C0 and C1 controls and DEL, read as a space: a terminal escape (ESC [ or the one-byte CSI) could
# move the cursor up and overwrite a line printed before it.
PRINTED_CONTROLS = {**BIDI_CONTROLS, **dict.fromkeys([*range(0x20), 0x7F, *range(0x80, 0xA0)], " ")}


def one_line(text):
    """Record text in a printed line (a summary, a violation): one line, displayed as stored, so a
    rationale, a test name or a name the code under test reported cannot add a line of its own,
    rewrite one printed before it, or reorder what follows it. A lone surrogate (a non-UTF-8 path,
    kept by the record as \\udcXX) is spelled as its escape: printed to a strict UTF-8 stream, it
    would crash the summary or the gate after the work was saved."""
    return " ".join(str(text).translate(PRINTED_CONTROLS).split()).encode("utf-8", "backslashreplace").decode("utf-8")


def wait_for_own_children():
    """Restore the default SIGCHLD and return the previous handler. An ignored SIGCHLD survives exec
    from a parent that set it: the kernel then reaps each child itself, and every git, ffmpeg or test
    command reports exit 0 whatever it returned (a perf run also loses its resource usage)."""
    return signal.signal(signal.SIGCHLD, signal.SIG_DFL)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def json_constant(value):
    raise ValueError(f"non-finite JSON number {value}")


def json_float(value):
    number = float(value)
    if not math.isfinite(number):  # 1e999 parses as inf without reaching parse_constant
        raise ValueError(f"non-finite JSON number {value}")
    return number


def json_int(value):
    number = int(value)
    if abs(number) > sys.float_info.max:  # a reader dividing it (sizes, counts) would raise OverflowError
        raise ValueError(f"integer past a float's range: {value[:20]}...")
    return number


def finite_number(value):
    """A JSON number every reader can compute with: not a bool, not NaN or infinite, and within a
    float's range (math.isfinite raises OverflowError on a larger integer)."""
    if type(value) is int:
        return abs(value) <= sys.float_info.max
    return type(value) is float and math.isfinite(value)


def parse_json(text):
    """Strict JSON: no duplicate keys, no NaN/Infinity, no overflowing floats or integers."""
    return json.loads(text, object_pairs_hook=json_object, parse_constant=json_constant, parse_float=json_float,
                      parse_int=json_int)


def load(out):
    # Import lazily: validation uses this module's vocabulary and RecordError.
    from validation import validate_record
    path = Path(out) / RECORD
    try:
        if path.is_symlink():
            raise RecordError(f"{path}: the record must not be a symlink")
        record = parse_json(path.read_text(encoding="utf-8"))
        validate_record(record)
    except (OSError, ValueError, RecordError, RecursionError) as exc:
        raise RecordError(f"{path}: unreadable ({exc}); create it with `record.py init`", code=2) from exc
    return record


def atomic_write(path, content):
    """Replace a regular output atomically, removing temporary files on failure."""
    path = Path(path)
    if path.is_symlink():
        raise RecordError(f"{path}: output must not be a symlink", code=2)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".verification.", suffix=".tmp")
    try:
        # A path or argument that is not UTF-8 holds lone surrogates (surrogateescape); written as
        # JSON's \uDCxx escapes they read back as the same string instead of failing the write.
        with os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace") as fh:
            fh.write(content)
            fh.flush()
            # mkstemp creates 0600; the report is read like any other file the user writes.
            os.fchmod(fh.fileno(), 0o666 & ~current_umask())
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def current_umask():
    mask = os.umask(0)
    os.umask(mask)
    return mask


def save(out, record):
    from validation import validate_record
    validate_record(record)
    atomic_write(Path(out) / RECORD, json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    from progress import refresh
    refresh(out, record)


@contextlib.contextmanager
def locked(out, write=True):
    """Serialize cooperating readers/writers; missing directories are input errors.

    A writer holds the lock exclusively and first removes temporary files a killed writer left
    behind. A reader of a read-only output directory (an archived report, or another user's)
    takes a shared lock when it can open the lock file, and none when it cannot."""
    path = Path(out) / LOCK
    try:
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o644)
    except OSError as exc:
        if write or exc.errno not in (errno.EROFS, errno.EACCES, errno.EPERM) or not Path(out).is_dir():
            raise RecordError(f"{out}: cannot access record ({exc})", code=2) from exc
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except (FileNotFoundError, PermissionError):
            yield
            return
        except OSError as inner:
            raise RecordError(f"{out}: cannot access record ({inner})", code=2) from inner
    # Only opening and locking are access errors; failures inside the block keep their own meaning.
    with os.fdopen(fd, "rb") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        except OSError as exc:
            raise RecordError(f"{out}: cannot lock record ({exc})", code=2) from exc
        if write:
            for leftover in Path(out).glob(".verification.*.tmp"):
                with contextlib.suppress(OSError):
                    leftover.unlink()
        yield


# Settings that would let local state answer for the checkout: replacement objects, a file
# system monitor that reports nothing changed, and attributes outside the repository.
# Older Git reads fsmonitor as a hook pathname: "false" runs a hook named false. An empty value
# disables both that legacy hook and the newer built-in monitor without rewriting index state.
GIT_ISOLATION = ("--no-replace-objects", "-c", "core.fsmonitor=", "-c", f"core.attributesFile={os.devnull}",
                 "-c", "diff.external=", "-c", "color.ui=false",
                 # Diff headers keep their a/ and b/ prefixes, so a mutation's files can be read back.
                 "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false",
                 # ...and stay relative to the top of the repository whatever directory git runs in.
                 "-c", "diff.relative=false",
                 # Stat data cannot vouch for a file that was rewritten in place (same size, mtime
                 # restored), and an untracked cache cannot answer for the directories it skips.
                 "-c", "core.trustctime=true", "-c", "core.checkStat=default", "-c", "core.untrackedCache=false")


def git_env():
    """The environment git runs in: this one without GIT_DIR, GIT_INDEX_FILE, GIT_CONFIG_* and the like,
    which would point git at another repository or index. None, inheriting it unchanged, when no such
    variable is set (assignments to os.environ reach the inherited environment): copying and re-encoding
    every variable for each of a capture's git calls costs more than the check."""
    if any(key.startswith("GIT_") for key in os.environ):
        return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return None


def git(repo, *args, stdin=None, ok_codes=(0,)):
    env = git_env()
    try:
        # surrogateescape: paths and diffs need not be UTF-8, and must not crash a capture.
        result = subprocess.run(["git", *GIT_ISOLATION, "-C", str(repo), *args], capture_output=True,
                                input=stdin, encoding="utf-8", errors="surrogateescape", env=env)
    except OSError as exc:
        raise RecordError(f"cannot run git: {exc}", code=2) from exc
    if result.returncode not in ok_codes:
        raise RecordError(f"git {' '.join(args)} failed in {repo}: {result.stderr.strip()}", code=2)
    return result.stdout if "-z" in args else result.stdout.rstrip("\n")


def git_bytes(repo, *args):
    """git's exact output, for content compared byte for byte (git() decodes and trims it)."""
    env = git_env()
    try:
        result = subprocess.run(["git", *GIT_ISOLATION, "-C", str(repo), *args], capture_output=True, env=env)
    except OSError as exc:
        raise RecordError(f"cannot run git: {exc}", code=2) from exc
    if result.returncode:
        raise RecordError(f"git {' '.join(args)} failed in {repo}: {result.stderr.decode(errors='replace').strip()}",
                          code=2)
    return result.stdout


def git_commit(repo, ref="HEAD"):
    return git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")


# Operating-system and editor files that a global ignore usually hides and no test reads.
WORKSTATION_FILES = (".DS_Store", "._*", "Thumbs.db", "desktop.ini", "*.swp", "*.swo", "*~")
WORKSTATION_DIRS = (".idea", ".vscode", ".fleet")


def workstation_file(name):
    parts = PurePosixPath(name).parts
    return (any(fnmatch.fnmatchcase(parts[-1], pattern) for pattern in WORKSTATION_FILES)
            or any(part in WORKSTATION_DIRS for part in parts[:-1]))


def git_paths(repo, *questions):
    """git rev-parse's answer to each question (a tuple of its arguments), from one process for them all."""
    answers = git(repo, "rev-parse", *(part for question in questions for part in question)).split("\n")
    if len(answers) != len(questions):                       # a directory name holding a newline
        answers = [git(repo, "rev-parse", *question) for question in questions]
    return answers


def top_and_attributes(repo):
    """The work tree's top and its .git/info/attributes."""
    top, attributes = map(Path, git_paths(repo, ("--show-toplevel",), ("--git-path", "info/attributes")))
    return top, attributes if attributes.is_absolute() else Path(repo) / attributes


def dirty_reason(repo, allow=(), tracked=True):
    """Why the checkout differs from its commit, or None when it is clean.

    Dirty: a tracked file differs from the commit, or a file that is neither tracked nor
    ignored by the repository's own .gitignore files exists (a new test or source file that is
    not committed yet). ALLOW lists untracked files a run uses on purpose (an e2e overlay
    config); ignored test output never counts, and neither do operating-system and editor
    files (WORKSTATION_FILES, WORKSTATION_DIRS) that a global ignore would hide.

    Local settings cannot hide a change: .git/info/exclude and core.excludesFile are not
    consulted, a non-empty .git/info/attributes counts (it can install a clean filter), and
    an index entry marked assume-unchanged or skip-worktree is compared by content, since
    git status and git diff would not look at it; such an entry missing from the work tree
    counts too, unless it is skip-worktree in a sparse checkout. A checked-out submodule is
    held to the same rules, whatever `submodule.*.ignore` says."""
    # A submodule's commit and its modified files count here, whatever `submodule.*.ignore` says; files
    # untracked inside it are left to the recursive check below, which honours ALLOW.
    changed = git(repo, "status", "--porcelain", "--untracked-files=no", "--ignore-submodules=untracked")
    # TRACKED=False excuses the tracked changes alone (a mutant run's mutation): everything else counts.
    if changed and tracked:
        lines = [line.strip() for line in changed.splitlines()]
        return f"tracked change: {lines[0]}" + (f" (+{len(lines) - 1} more)" if len(lines) > 1 else "")
    top, attributes = top_and_attributes(repo)
    hidden = []
    # One listing of the index: with -v, each entry's flags as a letter before its mode.
    for entry in git(repo, "ls-files", "-z", "-s", "-v", "--full-name", "--", ":/").split("\0"):
        if not entry:
            continue
        info, _, name = entry.partition("\t")
        tag, mode = info.split(" ")[:2]
        if tag.islower() or tag == "S":
            hidden.append((tag, name))
        # Untracked files inside a submodule are invisible to the parent's status; an uninitialized
        # one (no .git) is an empty directory, and git commands there would run in the parent.
        if mode == "160000" and os.path.lexists(top / name / ".git"):
            reason = dirty_reason(top / name, allow, tracked)
            if reason:
                return f"submodule {name}: {reason}"
    if attributes.is_file() and any(line.strip() and not line.lstrip().startswith("#")
                                    for line in attributes.read_text(errors="replace").splitlines()):
        return f"{attributes} sets attributes outside the repository"
    sparse = bool(hidden) and git(repo, "config", "--bool", "--default", "false", "core.sparseCheckout") == "true"
    for tag, name in hidden:
        # A deleted file is a change git status no longer reports; only a sparse checkout leaves
        # skip-worktree files out of the work tree on purpose.
        if not os.path.lexists(top / name) and (tag != "S" or not sparse):
            return f"{name} is marked assume-unchanged or skip-worktree and is missing"
    present = [name for _, name in hidden if os.path.lexists(top / name)]
    if present:
        reason = hidden_entry_change(repo, top, present)
        if reason:
            return f"{reason}; it is marked assume-unchanged or skip-worktree"
    # Compared as spelled, the last component unresolved: a symlink to an allowed file is another
    # file, which could stand in for a test or source module.
    def spelled(path):
        path = Path(path)
        return path.parent.resolve() / path.name

    allowed = {spelled(p) for p in allow}
    untracked = git(repo, "ls-files", "-z", "--others", "--exclude-per-directory=.gitignore",
                    "--full-name", "--", ":/")
    for name in untracked.split("\0"):
        if name and spelled(top / name) not in allowed and not workstation_file(name):
            return f"untracked file {name}"
    # An uncommitted .gitignore (e.g. `*`) hides itself and the uncommitted tests beside it, and an
    # uncommitted .gitattributes can install a clean filter; both count, ignored or not, except in
    # tool-owned directories that ship their own (.pytest_cache, a virtualenv, node_modules).
    rules = git(repo, "ls-files", "-z", "--others", "--ignored", "--exclude-per-directory=.gitignore",
                "--full-name", "--", ":(top,glob)**/.gitignore", ":(top,glob)**/.gitattributes")
    names = [name for name in rules.split("\0") if name and not workstation_file(name)]
    # A directory the repository's own rules already ignore (htmlcov/, dist/) hides nothing new.
    # (No trailing slash: with one, check-ignore would also apply the directory's own .gitignore.)
    # check-ignore also reads .git/info/exclude and core.excludesFile, so only a matching rule
    # from a .gitignore in the work tree counts; those take precedence over the other two.
    directories = sorted({PurePosixPath(name).parent.as_posix() for name in names
                          if PurePosixPath(name).parent.as_posix() != "."})
    matches = git(top, "check-ignore", "-z", "-v", "--stdin", stdin="".join(f"{d}\0" for d in directories),
                  ok_codes=(0, 1)).split("\0") if directories else []
    work_tree = top.resolve()
    ignored = {path for source, _, pattern, path in zip(*[iter(matches)] * 4)
               if PurePosixPath(source).name == ".gitignore" and not pattern.startswith("!")
               and (top / source).resolve().is_relative_to(work_tree)
               and ".git" not in (top / source).resolve().relative_to(work_tree).parts}
    for name in names:
        directory = PurePosixPath(name).parent.as_posix()
        if directory in ignored or tool_owned(repo, top, name):
            continue
        return f"untracked {name} changes which files git reports"
    return None


CACHEDIR_SIGNATURE = b"Signature: 8a477f597d28d172789f06886806bc55"


def tool_marker(directory):
    """A cache directory tag as the specification writes it, or a virtualenv's pyvenv.cfg naming
    its interpreter: an empty or made-up marker file exempts nothing."""
    with contextlib.suppress(OSError):
        if (directory / "CACHEDIR.TAG").read_bytes()[:len(CACHEDIR_SIGNATURE)] == CACHEDIR_SIGNATURE:
            return True
    with contextlib.suppress(OSError):
        config = (directory / "pyvenv.cfg").read_text(errors="replace")
        return any(key.strip() == "home" and sep and value.strip()
                   for key, sep, value in (line.partition("=") for line in config.splitlines()))
    return False


def tool_owned(repo, top, name):
    """True for a file inside a cache or environment a tool created and ignores itself: a
    `node_modules` tree, or a directory marked by CACHEDIR.TAG or pyvenv.cfg. The directory must
    hold no tracked file, so a marker dropped beside committed tests exempts nothing."""
    parts = PurePosixPath(name).parts[:-1]
    for depth in range(len(parts), 0, -1):
        directory = top.joinpath(*parts[:depth])
        if parts[depth - 1] == "node_modules" or tool_marker(directory):
            relative = "/".join(parts[:depth])
            return not git(repo, "ls-files", "-z", "--full-name", "--", f":(top){relative}/")
    return False


def hidden_entry_change(repo, top, names):
    """Compare index entries git status skips with the work tree as git would: type, executable
    bit (when core.fileMode is on), and content. Submodules are left to their own checkout."""
    # One listing of the index, filtered here: a pathspec per name would grow the command line
    # past ARG_MAX and make git match every entry against every pathspec.
    wanted, staged = set(names), {}
    for entry in git(repo, "ls-files", "-z", "-s", "--full-name", "--", ":/").split("\0"):
        info, _, name = entry.partition("\t")
        if name in wanted:
            mode, blob = info.split()[:2]
            staged[name] = (mode, blob)
    file_mode = git(repo, "config", "--bool", "--default", "true", "core.fileMode") == "true"
    files = []
    for name in names:
        mode, blob = staged.get(name, ("", ""))
        path = top / name
        if mode == "160000":
            continue
        if (mode == "120000") != path.is_symlink():
            return f"{name} changed type"
        if mode == "120000":
            target = git(top, "hash-object", "--stdin", stdin=os.readlink(path))
            if target != blob:
                return f"{name} points elsewhere"
            continue
        if file_mode and (mode == "100755") != bool(path.stat().st_mode & 0o100):
            return f"{name} changed its executable bit"
        files.append((name, blob))
    for (name, blob), digest in zip(files, hashed_through_filters(top, [name for name, _ in files])):
        if digest != blob:
            return f"{name} differs from the index"
    return None


def hashed_through_filters(top, names):
    """Blob IDs of work-tree files as git would store them (clean filters, line endings).

    `--stdin-paths` reads one name per line and decodes a leading quote as Git's C-style quoting.
    Quote those names and names containing newlines as octal bytes, preserving non-UTF-8 names
    too. The batch still uses each file's own path for its filters and yields one digest per name."""
    if not names:
        return []
    paths = ['"' + "".join(f"\\{byte:03o}" for byte in name.encode("utf-8", "surrogateescape")) + '"'
             if name.startswith('"') or "\n" in name else name for name in names]
    digests = git(top, "hash-object", "--stdin-paths", stdin="".join(f"{path}\n" for path in paths)).splitlines()
    if len(digests) != len(names):
        raise RecordError(f"git hash-object returned {len(digests)} digests for {len(names)} files", code=2)
    return digests


def git_dirty(repo, allow=()):
    return dirty_reason(repo, allow) is not None


def demo_spec_reason(paths):
    """The dirty reason of a demo run whose only uncommitted file is its own untracked demo spec."""
    return (f"untracked demo spec {', '.join(Path(p).name for p in paths)}: the demo run presents the feature "
            "and never counts as head evidence")


def demo_spec_only(run):
    """True when a run is dirty only because of the untracked demo spec named with --demo-spec."""
    return bool(run.get("dirty") and run.get("demo_spec") and "demo" in run
                and run.get("dirty_reason") == demo_spec_reason(run["demo_spec"]))


def video_spec_conflict(runs, use_case, hashes):
    """Why HASHES ({path in the repository: SHA-256}) are not the video spec files of USE_CASE's first run."""
    for run in runs:
        if (run.get("scenario") or {}).get("use_case") == use_case:
            first = run.get("video_spec_sha256", {})
            changed = sorted(name for name in first.keys() | hashes.keys() if first.get(name) != hashes.get(name))
            return (f"{use_case}: video spec files differ from {run['id']}'s ({', '.join(changed)})"
                    if changed else None)
    return None


def video_spec_problem(run, runs, arts, broken):
    """Why a use-case run's untracked video spec is not the one captured for every run of that use case."""
    for name, aid in zip(run.get("video_spec", []), run.get("video_spec_artifacts", [])):
        art = arts.get(aid)
        if (not art or aid in broken or art["kind"] != "other" or art.get("run") != run["id"]
                or art.get("commit") != run["commit"] or art["sha256"] != run["video_spec_sha256"].get(name)):
            return f"video_spec_artifacts: {aid} is not this run's intact copy of {name}"
    if "scenario" in run:
        return video_spec_conflict(runs, run["scenario"]["use_case"], run.get("video_spec_sha256", {}))
    return None


def tracked_diff(repo, prefix=""):
    """Every tracked change relative to HEAD as a binary diff, including the files changed inside
    checked-out submodules (their paths prefixed with the submodule's). Each submodule is diffed on
    its own, with the same isolation: `git diff --submodule=diff` would run a submodule's own diff
    configuration and ignore --no-ext-diff there."""
    diff = git(repo, "diff", "--binary", "--no-ext-diff", "--no-textconv", "--no-color",
               "--ignore-submodules=none", "--submodule=short",
               f"--src-prefix=a/{prefix}", f"--dst-prefix=b/{prefix}", "HEAD")
    parts = [diff] if diff else []
    submodules = [name for info, _, name in (entry.partition("\t") for entry in git(
        repo, "ls-files", "-z", "-s", "--full-name", "--", ":/").split("\0")) if info.startswith("160000 ")]
    top = Path(git(repo, "rev-parse", "--show-toplevel")) if submodules else None
    for name in submodules:
        if os.path.lexists(top / name / ".git"):
            inner = tracked_diff(top / name, f"{prefix}{name}/")
            if inner:
                parts.append(inner)
    return "\n".join(parts)


def git_tree_digest(repo):
    """Digest of every tracked change relative to HEAD, compared before and after a command."""
    return hashlib.sha256(tracked_diff(repo).encode("utf-8", "surrogateescape")).hexdigest()


def next_id(prefix, items):
    taken = [int(i["id"].split("-")[1]) for i in items if i.get("id", "").startswith(prefix + "-")]
    return f"{prefix}-{max(taken, default=0) + 1:03d}"


class _ArtifactAllocator:
    """Remember the record's highest ID for one record-locked registration batch.

    Advance only after a successful registration; refresh after failed, nested or
    direct writes change the record. register_artifact still checks the filesystem
    for each candidate, including orphan files that never reached the record.
    """
    def __init__(self, out, record):
        self.out = Path(out).resolve()
        self.record = record
        self.active = True
        self.invalidate()

    def invalidate(self):
        self.artifacts = None
        self.count = -1

    def next(self, out, record):
        if not self.active or record is not self.record or Path(out).resolve() != self.out:
            raise RecordError("artifact allocator belongs to a different or finished registration batch")
        artifacts = record["artifacts"]
        if self.artifacts is not artifacts or self.count != len(artifacts):
            candidate = next_id("ART", artifacts)
            self.artifacts, self.count = artifacts, len(artifacts)
            self.candidate = candidate
        return self.candidate

    def accepted(self, ident):
        self.candidate = f"ART-{int(ident.split('-')[1]) + 1:03d}"
        self.count = len(self.record["artifacts"])


def safe_artifact_path(out, relative):
    """Resolve an evidence path without traversing symlinks below the output root."""
    from validation import artifact_path
    relative = artifact_path(relative)
    root = Path(out).resolve()
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise RecordError(f"{relative}: evidence paths must not contain symlinks")
    if root not in path.resolve().parents:
        raise RecordError(f"{relative}: path leaves the output directory")
    return path


def image_size(path):
    """(width, height) from a PNG, JPEG, GIF or WebP header, or None; no decoding, no dependencies."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
            if head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
                return struct.unpack(">II", head[16:24])
            if head[:6] in (b"GIF87a", b"GIF89a"):
                return struct.unpack("<HH", head[6:10])
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                chunk = head[12:16]
                if chunk == b"VP8 " and len(head) >= 30:
                    w, h = struct.unpack("<HH", head[26:30])
                    return w & 0x3FFF, h & 0x3FFF
                if chunk == b"VP8L" and len(head) >= 25:
                    bits = int.from_bytes(head[21:25], "little")
                    return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
                if chunk == b"VP8X" and len(head) >= 30:
                    return int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1
                return None
            if head[:2] == b"\xff\xd8":
                fh.seek(2)
                while True:
                    marker = fh.read(2)
                    if len(marker) < 2 or marker[0] != 0xFF:
                        return None
                    if marker[1] in (0xD8, 0x01) or 0xD0 <= marker[1] <= 0xD7:
                        continue
                    length = struct.unpack(">H", fh.read(2))[0]
                    # SOF0-SOF15 carry the frame size, except DHT (C4), JPG (C8) and DAC (CC).
                    if 0xC0 <= marker[1] <= 0xCF and marker[1] not in (0xC4, 0xC8, 0xCC):
                        h, w = struct.unpack(">xHH", fh.read(5))
                        return w, h
                    fh.seek(length - 2, os.SEEK_CUR)
    except (OSError, struct.error):
        return None
    return None


def evidence_name(name):
    """A portable, bounded file name; the original location stays in the artifact's `source`/`origin`."""
    stem, suffix = os.path.splitext(name)
    suffix = re.sub(r"[^A-Za-z0-9.]", "_", suffix)[:16]
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", stem).lstrip(".")[:96]
    return (stem or "file") + suffix


def register_artifact(out, record, src, kind, *, allocator=None, **fields):
    """Copy a regular source exclusively; never follow or overwrite an evidence destination."""
    if kind not in ARTIFACT_KINDS:
        raise RecordError(f"artifact kind {kind!r} is not one of {ARTIFACT_KINDS}")
    if set(fields) & {"id", "kind", "path", "sha256", "bytes", "source", "captured", "width", "height"}:
        raise RecordError("capture metadata cannot replace artifact identity or integrity fields")
    src = Path(src)
    if not src.is_file() or src.is_symlink():
        raise RecordError(f"{src}: not a regular file")
    if allocator is None:
        art_id = next_id("ART", record["artifacts"])
    else:
        art_id = allocator.next(out, record)
    # A writer killed after copying evidence but before saving the record leaves unreferenced
    # ART-NNN files. Check every candidate even within a batch: directory timestamps may not
    # advance between writes, and nested or external writes can leave files without a record entry.
    evidence = Path(out) / "evidence"
    while any(evidence.glob(f"*/{art_id}-*")):
        art_id = f"ART-{int(art_id.split('-')[1]) + 1:03d}"
    registered = False
    try:
        name = evidence_name(src.name)
        if kind in TEXT_KINDS:
            # Logs, JUnit and configs are written by the code under test; a .txt suffix keeps a browser
            # that opens them from the dashboard from rendering them as HTML or SVG outside its CSP.
            name += ".txt"
        rel = Path("evidence") / kind / f"{art_id}-{name}"
        dest = safe_artifact_path(out, rel.as_posix())
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            target = dest.open("xb")
        except OSError as exc:
            raise RecordError(f"{dest}: cannot register artifact ({exc})") from exc
        try:
            with src.open("rb") as source, target:
                shutil.copyfileobj(source, target)
            entry = {"id": art_id, "kind": kind, "path": rel.as_posix(), "sha256": sha256_file(dest),
                     "bytes": dest.stat().st_size, "source": str(src), "captured": utc_now()}
            size = image_size(dest) if kind in IMAGE_KINDS else None
            if size and all(size):
                entry["width"], entry["height"] = size
        except OSError as exc:
            # The destination is ours (created exclusively); never leave a partial copy behind.
            with contextlib.suppress(OSError):
                dest.unlink()
            raise RecordError(f"{dest}: cannot register artifact ({exc})") from exc
        entry.update({k: v for k, v in fields.items() if v is not None})
        record["artifacts"].append(entry)
        registered = True
        return entry
    finally:
        if allocator is not None:
            if registered:
                allocator.accepted(art_id)
            else:
                allocator.invalidate()



def case_selectors(case):
    """The selector spellings accepted for one JUnit case, before any path normalization."""
    name, cls = case.get("name", ""), case.get("classname", "")
    selectors = (name, f"{cls}::{name}", f"{cls}.{name}", f"{case.get('file', '')}::{name}")
    if case.get("project"):
        # Playwright projects: `chromium::cart.spec.ts::total` (or any selector above, prefixed).
        return tuple(f"{case['project']}::{selector}" for selector in selectors)
    # A case that is unique in its run may still carry its project as `suite`, and be cited either way.
    prefixed = tuple(f"{case['suite']}::{selector}" for selector in selectors) if case.get("suite") else ()
    return selectors + prefixed


def case_label(case):
    """One readable spelling of a case: `project::classname::name`, without empty parts."""
    return "::".join(part for part in (case.get("project", ""), case.get("classname", ""), case["name"]) if part)


def produced_by(record, invalid=None, broken=None):
    """Which test case attached each collected file, derived from the hashed JUnit of the run that
    collected it: {artifact ID: [{"run", "test", "status", "selectors"}]}. A keyframe or contact
    sheet inherits its video's tests. Display and guidance only; no check or level reads it.

    A case names its attachments relative to its JUnit file's directory (Playwright) or to the
    run's working directory (Jenkins), or absolutely. A name matches only a file the same run
    collected under that exact lexical path, so no attachment links a file of another run."""
    invalid, broken = invalid or {}, broken or {}
    arts = {art["id"]: art for art in record.get("artifacts", [])}
    linked = {}
    for run in record.get("runs", []):
        if run["id"] in invalid or not run.get("junit") or not run.get("artifacts"):
            continue
        junit_art = arts.get(run.get("junit_artifact", ""))
        if not junit_art or junit_art["id"] in broken:
            continue
        bases = [os.path.dirname(junit_art["origin"])] if junit_art.get("origin") else []
        bases += [run["cwd"]] if run.get("cwd") else []
        if not bases:
            continue
        origins = {}
        for art_id in run["artifacts"]:
            art = arts.get(art_id)
            if art and art.get("origin") and art.get("run") == run["id"] and art_id not in broken:
                origins.setdefault(os.path.normpath(art["origin"]), art_id)
        for case in run["junit"]["cases"]:
            for name in case.get("attachments", ()):
                candidates = [name] if os.path.isabs(name) else [os.path.join(base, name) for base in bases]
                for candidate in candidates:
                    art_id = origins.get(os.path.normpath(candidate))
                    if art_id:
                        entry = {"run": run["id"], "test": case_label(case), "status": case["status"],
                                 "selectors": case_selectors(case)}
                        if entry not in linked.setdefault(art_id, []):
                            linked[art_id].append(entry)
                        break
    for art in record.get("artifacts", []):
        parent = art.get("derived_from")
        if parent in linked and art["id"] not in linked and art["id"] not in broken:
            linked[art["id"]] = linked[parent]
    return linked


def case_matches(test, case):
    return test in case_selectors(case)


def find_case(run, test):
    matches = [case for case in (run.get("junit") or {}).get("cases", []) if case_matches(test, case)]
    # A short name or duplicated retry/project result must never select an arbitrary pass.
    return matches[0] if len(matches) == 1 else None


@contextlib.contextmanager
def registering(out, record):
    """Remove evidence files copied by a write that does not reach the record.

    Without this, a failed save leaves ART-NNN files behind, and the next capture,
    which allocates the same ID, refuses to overwrite them. Yields a batch-local
    allocator that callers can pass to register_artifact when copying many files."""
    before = len(record["artifacts"])
    allocator = _ArtifactAllocator(out, record)
    try:
        yield allocator
    except BaseException:
        # A signal may land after the record was replaced: evidence it already cites stays.
        saved = set()
        with contextlib.suppress(OSError, ValueError, TypeError, KeyError):
            saved = {(art["id"], art["path"]) for art in
                     json.loads((Path(out) / RECORD).read_text(encoding="utf-8"))["artifacts"]}
        for art in record["artifacts"][before:]:
            if (art["id"], art["path"]) in saved:
                continue
            with contextlib.suppress(OSError, RecordError):
                safe_artifact_path(out, art["path"]).unlink()
        del record["artifacts"][before:]
        raise
    finally:
        allocator.active = False


def artifact_problems(out, record):
    """Every artifact keeps its captured bytes; recognized corrupt PNGs are not visual evidence."""
    import imagediff
    problems = {}
    for art in record.get("artifacts", []):
        try:
            path = safe_artifact_path(out, art["path"])
            if not path.is_file():
                raise RecordError(f"{art['path']} is missing")
            if sha256_file(path) != art["sha256"] or path.stat().st_size != art["bytes"]:
                raise RecordError(f"{art['path']} no longer matches its captured SHA-256 or byte count")
            if art["kind"] in IMAGE_KINDS:
                with path.open("rb") as image:
                    png = image.read(len(imagediff.SIGNATURE)) == imagediff.SIGNATURE
                if png:
                    try:
                        # Every image needs an integrity check, including uncited ones;
                        # decoding and caching all their pixels would exhaust memory.
                        imagediff.validate(path)
                    except imagediff.Corrupt as exc:
                        # Failure to compare damaged pixels must not make a before/after
                        # pair look different and strengthen the criterion to Verified.
                        raise RecordError(f"{art['path']}: corrupt PNG ({exc})") from exc
                    except imagediff.Unsupported:
                        # Valid formats outside this validator's scope keep
                        # their existing human visual-review path, as do non-PNG images.
                        pass
        except (RecordError, OSError, RuntimeError) as exc:
            problems[art["id"]] = Damage(f"{art['id']}: {exc}")
    return problems


def run_problem(run, broken):
    """Why any run (including a repeat or counterexample) cannot count."""
    if run.get("checkout_problem"):
        return f"{run['id']}: {run['checkout_problem']}"
    if run.get("timed_out"):
        return f"{run['id']} timed out; its results are incomplete"
    if run.get("level") in PROBE_LEVELS:
        return probe_run_problem(run, broken)
    if "junit" not in run or run.get("junit_problem"):
        state = "ended unsuccessfully" if run.get("exit_code") != 0 else "ended"
        return f"{run['id']} {state} without readable JUnit; {run.get('junit_problem', 'no --junit given')}"
    if run.get("exit_code") is None or run["exit_code"] < 0:
        return f"{run['id']} did not finish with a normal exit code"
    keys = (("log", "junit_artifact") + (("junit_paths_artifact",) if "junit_paths_artifact" in run else ())
            + (("proofs_artifact",) if "proofs_artifact" in run else ()))
    for key in keys:
        if not run.get(key):
            return f"{run['id']} has no captured {key}"
        if run[key] in broken:
            return broken[run[key]]
    junit = run["junit"]
    if junit["tests"] == 0:
        return f"{run['id']} has no test cases"
    # Flaky cases pass in the end, so the build may exit 0 with them, or fail on them alone
    # (Surefire's failOnFlakeCount); failures and errors always fail it.
    failing = junit["failures"] + junit["errors"]
    if (run["exit_code"] == 0 and failing) or (run["exit_code"] != 0 and not failing and not junit.get("flaky")):
        return f"{run['id']} exit code {run['exit_code']} disagrees with its JUnit"
    return None


def probe_run_problem(run, broken):
    """Why an output or perf run cannot count. An output run's exit code is part of what it shows (the
    old code may answer an error); every timed repetition of a perf run must succeed."""
    if run.get("exit_code") is None or run["exit_code"] < 0:
        return f"{run['id']} did not finish with a normal exit code"
    keys = ("log", "samples_artifact") if run["level"] == PERF_LEVEL else ("log",)
    for key in keys:
        if not run.get(key):
            return f"{run['id']} has no captured {key}"
        if run[key] in broken:
            return broken[run[key]]
    if run["level"] == PERF_LEVEL:
        failed = [i for i, sample in enumerate(run.get("samples", []), 1) if sample["exit_code"] != 0]
        if failed:
            return f"{run['id']} repetition {failed[0]} exited {run['samples'][failed[0] - 1]['exit_code']}"
        if run["exit_code"] != 0:
            return f"{run['id']} exited {run['exit_code']} in a warm-up, before its timed repetitions"
        if not run.get("samples"):
            return f"{run['id']} has no timed repetitions"
    return None


def parse_proofs(path):
    """The theorems a proof report names, as {"checker", "theorems": [{"name", "statement", "axioms"}]}."""
    try:
        report = parse_json(Path(path).read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise RecordError(f"{path}: not readable JSON ({exc})") from exc
    if not isinstance(report, dict) or report.get("format") != PROOF_FORMAT:
        raise RecordError(f"{path}: expected an object with format {PROOF_FORMAT}")
    checker, theorems = report.get("checker"), report.get("theorems")
    if not isinstance(checker, str) or not checker.strip():
        raise RecordError(f"{path}: name the checker")
    if not isinstance(theorems, list) or not theorems:
        raise RecordError(f"{path}: list at least one theorem")
    parsed = []
    for theorem in theorems:
        if (not isinstance(theorem, dict) or not all(isinstance(theorem.get(k), str) and theorem[k].strip()
                                                     for k in ("name", "statement"))
                or not isinstance(theorem.get("axioms"), list)
                or not all(isinstance(a, str) and a.strip() for a in theorem["axioms"])):
            raise RecordError(f"{path}: each theorem needs a name, a statement and a list of axioms")
        parsed.append({"name": theorem["name"], "statement": theorem["statement"],
                       "axioms": sorted(set(theorem["axioms"]))})
    if len({t["name"] for t in parsed}) != len(parsed):
        raise RecordError(f"{path}: a theorem is named twice")
    return {"checker": checker, "theorems": parsed}


PROOF_TEXT_SENSITIVE = re.compile(
    r'''["'`\\«»{}λ%]|--|/-|-/|:=|=>|\b(?:by|do|match|let|where|if|then|else|with|for|while|calc|have|show|from|fun|suffices|letI|haveI)\b''')


def same_proof_statement(declared, reported, checker):
    """Compare report text, never infer general semantic equivalence from whitespace.

    Preserve ordinary Lean printer wrapping only in plain text. Literals, escaped
    or quoted syntax, comments and layout constructs require exact text, as do
    other checkers. This is a conservative text guard, not a Lean parser: custom
    syntax/notation and the wrapper's faithful printing remain trusted.
    """
    if declared == reported:
        return True
    if checker != "lean4":
        return False
    for text in (declared, reported):
        if PROOF_TEXT_SENSITIVE.search(text):
            return False
        # Lean accepts spaces, LF and CRLF, not tabs, lone CR or Unicode spaces.
        plain = text.replace("\r\n", "\n")
        if any(char.isspace() and char not in " \n" for char in plain):
            return False
    return " ".join(declared.split()) == " ".join(reported.split())


def without_fields(junit, fields):
    return {**junit, "cases": [{key: value for key, value in case.items() if key not in fields}
                               for case in junit["cases"]]}


# Fields a later parser reads from the same XML. Each tuple is one older recorder's omission.
LATER_CASE_FIELDS = (("suite",), ("message", "suite"), ("attachments",), ("suite", "attachments"),
                     ("message", "suite", "attachments"))


def run_evidence_problems(out, record, broken, junit_paths=None, junit_path_problems=None):
    """Bind parsed results to the exact hashed XML and artifacts owned by this run.

    Optional output dictionaries receive only validated path mappings, and the identity gaps
    that require merge to retain existing citations even when their failure cannot be evaluated.
    """
    from junit import parse_junit
    arts = {art["id"]: art for art in record["artifacts"]}
    problems = {}
    for run in record["runs"]:
        problem = run_problem(run, broken)
        if problem:
            problems[run["id"]] = problem
            continue
        owned = ((("log", "log"), ("samples_artifact", "other")) if run["level"] == PERF_LEVEL
                 else (("log", "log"),) if run["level"] in PROBE_LEVELS
                 else (("log", "log"), ("junit_artifact", "junit")))
        for key, kind in owned:
            art = arts.get(run[key])
            if not art or art["kind"] != kind or art.get("run") != run["id"] or art.get("commit") != run["commit"]:
                problems[run["id"]] = f"{run['id']}: {key} does not identify its own captured {kind}"
                break
        if run["id"] in problems:
            continue
        spec_problem = video_spec_problem(run, record["runs"], arts, broken)
        if spec_problem:
            problems[run["id"]] = f"{run['id']}: {spec_problem}"
            continue
        if run["level"] == PERF_LEVEL:
            # The samples the record holds are the ones the capture hashed, not numbers typed later.
            try:
                captured = json.loads(safe_artifact_path(out, arts[run["samples_artifact"]]["path"]).read_text())
            except (RecordError, OSError, ValueError) as exc:
                problems[run["id"]] = f"{run['id']}: {exc}"
                continue
            if captured != {"samples": run["samples"], "host": run.get("host")}:
                problems[run["id"]] = f"{run['id']}: recorded samples disagree with the captured samples"
            continue
        if run["level"] in PROBE_LEVELS:
            continue
        try:
            junit_path = safe_artifact_path(out, arts[run["junit_artifact"]]["path"])
            captured = parse_junit(junit_path)
            if captured != run["junit"]:
                # A record written before failure messages and suites were parsed still matches its
                # captured XML; it is then read with them, from the hashed XML rather than the record.
                if not any(without_fields(captured, fields) == run["junit"] for fields in LATER_CASE_FIELDS):
                    legacy = parse_junit(junit_path, legacy_failure_detail=True)
                    if legacy != run["junit"] and not any(
                            without_fields(legacy, fields) == run["junit"] for fields in LATER_CASE_FIELDS):
                        problems[run["id"]] = f"{run['id']}: parsed results disagree with the captured JUnit XML"
                        continue
                run["junit"] = captured
            try:
                paths = read_junit_paths(out, run, arts, broken)
            except RecordError as exc:
                problems[run["id"]] = f"{run['id']}: {exc}"
                if junit_path_problems is not None:
                    junit_path_problems[run["id"]] = problems[run["id"]]
                continue
            if junit_paths is not None:
                junit_paths[run["id"]] = paths
            if "proofs_artifact" in run:
                art = arts.get(run["proofs_artifact"])
                if not art or art["kind"] != "other" or art.get("run") != run["id"]:
                    problems[run["id"]] = f"{run['id']}: proofs_artifact does not identify its own captured report"
                    continue
                # The theorems the record holds are the ones the capture hashed, not ones typed later.
                if parse_proofs(safe_artifact_path(out, art["path"])) != run.get("proofs"):
                    problems[run["id"]] = f"{run['id']}: recorded theorems disagree with the captured proof report"
                    continue
            if run.get("label") == "mutant":
                art = arts.get(run.get("mutation", ""))
                # The run's own captured diff: not another of its files (the overlay copy).
                if (not art or art["kind"] != "other" or art.get("run") != run["id"] or art["id"] in broken
                        or art["id"] in (run.get("overlay_artifact"), *run.get("video_spec_artifacts", []))
                        or not art["path"].endswith(("-mutation.diff", "-mutation.diff.txt"))):
                    problems[run["id"]] = f"{run['id']}: a mutant run without its captured mutation diff breaks nothing provable"
        except (RecordError, OSError) as exc:
            problems[run["id"]] = f"{run['id']}: {exc}"
    # Incomplete cross-version identities limit positive comparisons; they do not
    # corrupt the captured JUnit. Keep intact failures (including uncited repeats
    # and observed mismatches) available to their usual evaluators, while merge
    # keeps the citations whose historical file binding cannot be reconstructed.
    if junit_path_problems is not None:
        for rid, gap in mixed_junit_paths(record["runs"]).items():
            junit_path_problems.setdefault(rid, gap)
    return problems


def mixed_junit_paths(runs):
    """Legacy runs lacking complete identity bindings beside version-2 captures.

    These are comparison gaps, not evidence-integrity failures. Old relative
    names may have meant the checkout root or its command cwd, or crossed an
    internal symlink. Never infer their former filesystem state from today's.
    """
    files = [run for run in runs if any(case.get("file") for case in run.get("junit", {}).get("cases", []))]
    bound_levels = {run["level"] for run in files if run.get("junit_paths_version") == 2}
    return {run["id"]: (f"{run['id']}: legacy JUnit file identities are incomplete beside version-2 "
                        f"{run['level']} captures; capture again in a new output directory")
            for run in files if run["level"] in bound_levels and "junit_paths_version" not in run}


def external_case_files(cases, root):
    """Absolute JUnit spellings whose relation to the checkout is not lexical."""
    result = set()
    for case in cases:
        file = case.get("file", "")
        # PurePosixPath(file).is_absolute() exactly when it starts with "/": most files are
        # relative, so no path object is built for them.
        if not file.startswith("/"):
            continue
        try:
            PurePosixPath(file).relative_to(root)
        except ValueError:
            result.add(file)
    return result


def _captured_junit_file(file, root, cwd):
    """Bind one reporter spelling without guessing between two existing test files.

    Reporters use both checkout-relative and command-relative names. An existing
    source chooses between them only when all existing candidates identify the
    same file. Missing ordinary names remain virtual reporter identities, as in
    older records, but neither a parent traversal nor an escaping symlink can
    acquire that exemption. All filesystem inspection belongs to capture.
    """
    absolute = PurePosixPath(file).is_absolute()
    candidates = [Path(file)] if absolute else list(dict.fromkeys((root / file, cwd / file)))
    observed = []
    try:
        for candidate in candidates:
            resolved = candidate.resolve()
            # stat(), unlike Path.exists(), does not hide permission failures.
            try:
                mode = candidate.stat().st_mode
            except FileNotFoundError:
                mode = None
            # A directory or a special file is not a missing virtual test source.
            if mode is not None and not stat.S_ISREG(mode):
                return None
            try:
                relative = resolved.relative_to(root)
                inside = relative.as_posix() if relative.parts else None
            except ValueError:
                inside = None
            observed.append((mode is not None, inside))
    except (OSError, ValueError, RuntimeError):
        return None
    existing = {inside for exists, inside in observed if exists}
    if existing:
        return next(iter(existing)) if len(existing) == 1 else None
    # Missing paths are useful for generated/virtual tests. Keep their old
    # spelling-based identity only when every possible base stays in the checkout.
    if ".." in PurePosixPath(file).parts or any(inside is None for _, inside in observed):
        return None
    if absolute or len(observed) == 1:
        return observed[0][1]
    return PurePosixPath(file).as_posix()


def capture_junit_paths(junit, root, cwd=None):
    """Freeze every nonempty JUnit file spelling while the checkout is available.

    Values are normalized checkout-relative identities, or None when containment
    or the reporter's relative base cannot be established. Evaluation never
    reconstructs a missing mapping from a later filesystem state.
    """
    root = Path(root).resolve()
    cwd = Path(cwd).resolve() if cwd is not None else root
    return {file: _captured_junit_file(file, root, cwd)
            for file in sorted({case["file"] for case in junit["cases"] if case.get("file")})}


def read_junit_paths(out, run, arts, broken):
    """Read only the run's intact snapshot, bound to its raw XML and recorded checkout root."""
    root = run_root(run)
    files = {case["file"] for case in run["junit"]["cases"] if case.get("file")}
    complete = run.get("junit_paths_version") == 2
    if "junit_paths_version" in run and not (type(run["junit_paths_version"]) is int and complete):
        raise RecordError("unsupported captured JUnit file identities version")
    external = external_case_files(run["junit"]["cases"], root)
    required = files if complete else external
    aid = run.get("junit_paths_artifact")
    if aid is None:
        if required or any(".." in PurePosixPath(file).parts for file in files):
            raise RecordError("JUnit file identities outside the checkout were not captured; "
                              "capture again in a new output directory")
        return {}
    art = arts.get(aid)
    if (not art or art["kind"] != "other" or art.get("run") != run["id"]
            or art.get("commit") != run["commit"]):
        raise RecordError("junit_paths_artifact does not identify this run's own captured JUnit file identities")
    if aid in broken:
        raise RecordError(broken[aid])
    try:
        snapshot = parse_json(safe_artifact_path(out, art["path"]).read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise RecordError(f"captured JUnit file identities are unreadable ({exc})") from exc
    fields = {"root", "junit_sha256", "paths"} | ({"version", "cwd"} if complete else set())
    if not isinstance(snapshot, dict) or set(snapshot) != fields:
        raise RecordError("captured JUnit file identities have invalid fields")
    if complete and (type(snapshot["version"]) is not int or snapshot["version"] != 2
                     or snapshot["cwd"] != run.get("cwd")):
        raise RecordError("captured JUnit file identities do not match this run's version and cwd")
    if snapshot["root"] != root or snapshot["junit_sha256"] != arts[run["junit_artifact"]]["sha256"]:
        raise RecordError("captured JUnit file identities do not match this run's root and JUnit XML")
    paths = snapshot["paths"]
    if not isinstance(paths, dict) or set(paths) != required:
        raise RecordError("captured JUnit file identities do not cover exactly its "
                          + ("reported file paths" if complete else "external absolute paths"))
    if not complete and any(".." in PurePosixPath(file).parts for file in files - external):
        raise RecordError("JUnit parent-traversing file identities were not captured; "
                          "capture again in a new output directory")
    for value in paths.values():
        if value is None:
            raise RecordError("a JUnit file identity could not be bound to the checkout; "
                              "capture again with paths inside the checkout in a new output directory")
        if (not isinstance(value, str) or not value or "\x00" in value or not PurePosixPath(value).parts
                or PurePosixPath(value).is_absolute()
                or ".." in PurePosixPath(value).parts or PurePosixPath(value).as_posix() != value):
            raise RecordError("captured JUnit file identities must be normalized paths inside the checkout")
    return paths


def case_identity(case, root=None, projects=frozenset(), paths=None):
    """A reporter may write absolute `file` paths; inside the run's checkout they compare relative,
    so the same test in a head checkout and a base worktree is still the same case. Aliases outside
    that lexical root use only the validated capture-time PATHS, never current symlink targets.
    New captures bind every file spelling; legacy captures bind external absolute aliases only."""
    file = case.get("file", "")
    if paths and file in paths:
        file = paths[file]
    if file and not PurePosixPath(file).is_absolute():
        # Reporters may spell the same relative file with ./ or redundant separators. Preserve
        # missing paths and .. (which may cross a symlink), without consulting a live checkout.
        file = PurePosixPath(file).as_posix()
    if root and PurePosixPath(file).is_absolute():
        with contextlib.suppress(ValueError):
            file = PurePosixPath(file).relative_to(root).as_posix()
    # A suite's hostname is a Playwright project only when it is one of PROJECTS, the names some run
    # reports as projects; pytest and vitest write the machine's name there, which a container or a
    # remote worker may change from run to run.
    suite = case.get("suite", "")
    project = case.get("project") or (suite if suite in projects else "")
    return project, case.get("classname", ""), case["name"], file


def run_root(run):
    """The directory a run's absolute test paths are made relative to: the top of its repository
    when the run recorded where in it it ran (cwd_in_repo), so head runs from different
    directories still name the same test alike; else its cwd (records from before that field)."""
    cwd, inside = run.get("cwd"), run.get("cwd_in_repo")
    if not cwd or not inside or inside == "." or inside.startswith("/") or ".." in PurePosixPath(inside).parts:
        return cwd
    depth = len(PurePosixPath(inside).parts)
    path = PurePosixPath(cwd)
    if PurePosixPath(*path.parts[-depth:]) != PurePosixPath(inside):
        return cwd
    return str(path.parents[depth - 1])


def same_case(left, right, left_root=None, right_root=None, projects=frozenset(), left_paths=None, right_paths=None):
    return case_identity(left, left_root, projects, left_paths) == case_identity(right, right_root, projects, right_paths)


class _CaseIndex:
    """One evaluation's parsed cases, indexed without deciding which runs or projects count.

    Build this only after captured JUnit and path mappings have been checked. Keep every raw
    case in order, including duplicate identities: duplicates can make a citation ambiguous.
    Only requested selectors are retained. Normalize identities only for names and classes
    they select, including uncited repeats with different path/project spellings. No state
    survives an evaluation.
    """
    def __init__(self, runs, paths, selectors):
        self.selectors = frozenset(selectors)
        self.legacy_gaps = mixed_junit_paths(runs.values())
        self._selected = {}
        self._related = {}
        self._identities = {}
        wanted = set()
        for rid, run in runs.items():
            selected = {}
            for case in (run.get("junit") or {}).get("cases", []):
                # A case may spell the same selector in several ways; count it once, while
                # retaining distinct cases with the same spelling as separate candidates.
                matches = self.selectors.intersection(case_selectors(case))
                if matches:
                    wanted.add((case.get("classname", ""), case["name"]))
                for selector in matches:
                    selected.setdefault(selector, []).append(case)
            self._selected[rid] = selected
        for rid, run in runs.items():
            related, identities = {}, {}
            root = run_root(run)
            for case in (run.get("junit") or {}).get("cases", []):
                # Class and name are exact parts of every identity. Paths and projects must
                # still be resolved for all their candidates: a different raw selector can
                # identify the same repeat, base failure, or ambiguous duplicate.
                if (case.get("classname", ""), case["name"]) not in wanted:
                    continue
                identity = case_identity(case, root, paths=paths.get(rid))
                identities[id(case)] = identity
                related.setdefault(identity[1:], []).append(case)
            self._related[rid] = related
            self._identities[rid] = identities

    def matches(self, run, test):
        if test not in self.selectors:
            return [case for case in (run.get("junit") or {}).get("cases", []) if case_matches(test, case)]
        return self._selected[run["id"]].get(test, ())

    def find(self, run, test):
        matches = self.matches(run, test)
        return matches[0] if len(matches) == 1 else None

    def related(self, run, identity):
        return self._related[run["id"]].get(identity[1:], ())

    def identity(self, run, case, projects=frozenset()):
        identity = self._identities[run["id"]][id(case)]
        suite = case.get("suite", "")
        # Only the normalized non-project part is fixed. A suite is a project only when
        # this check's counting runs or its selector establish that meaning.
        return (suite, *identity[1:]) if not identity[0] and suite in projects else identity


def known_projects(runs, level, meta, invalid=(), test=None, candidates=None):
    """Playwright projects a run of LEVEL that counts reports for TEST (a function telling whether a
    case of a run is that test, whatever its project): the test repeated once per project in one
    run. Only a clean head run at the pinned head or a base run at the pinned base names them; a
    run that does not count (dirty, timed out, tampered, ...) or a mutant's changed tree does not,
    and neither does another test whose machines happen to carry those names."""
    def counts(run):
        return run["id"] not in invalid and (
            (run.get("label") == "head" and run.get("commit") == meta["head"] and not run.get("dirty"))
            or (run.get("label") == "base" and run.get("commit") == meta.get("base")))
    return frozenset(case["project"] for run in runs.values() if run.get("level") == level and counts(run)
                     for case in (candidates(run) if candidates is not None else (run.get("junit") or {}).get("cases", []))
                     if case.get("project") and (test is None or test(run, case)))


def mutated_files(out, record, invalid):
    """The paths each usable mutant run's diff changes, relative to the repository root."""
    arts = {a["id"]: a for a in record["artifacts"]}
    result = {}
    for run in record["runs"]:
        if run.get("label") != "mutant" or run["id"] in invalid:
            continue
        try:
            diff = safe_artifact_path(out, arts[run["mutation"]]["path"]).read_text(encoding="utf-8", errors="replace")
        except (RecordError, OSError):
            continue
        result[run["id"]] = diff_paths(diff)
    return result


GIT_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')


def unquote_git_path(text):
    """A path as git prints it in a diff: C-quoted ("caf\\303\\251.py") when it holds non-ASCII
    or control characters, else verbatim."""
    if not (len(text) >= 2 and text[0] == text[-1] == '"'):
        return text
    out, body, index = bytearray(), text[1:-1], 0
    while index < len(body):
        char = body[index]
        if char == "\\" and index + 1 < len(body):
            escape = body[index + 1]
            digits = re.match(r"[0-7]{1,3}", body[index + 1:])
            if digits:
                out.append(int(digits.group(), 8) & 0xFF)
                index += 1 + len(digits.group())
                continue
            out.append(GIT_ESCAPES.get(escape, ord(escape)))
            index += 2
            continue
        out.extend(char.encode("utf-8", "surrogateescape"))
        index += 1
    return out.decode("utf-8", "surrogateescape")


def diff_side(text):
    """`a/path` or `b/path` (quoted or not) without its prefix; None for /dev/null."""
    path = unquote_git_path(text.rstrip("\t") if not text.startswith('"') else text.strip())
    return path[2:] if path[:2] in ("a/", "b/") else None


def diff_paths(diff):
    """Every path a tracked_diff changes: both sides of a modification, rename or copy."""
    paths = set()
    for block in re.split(r"(?m)^(?=diff --git )", diff):
        lines, header = block.splitlines(), []
        for line in lines:
            if line.startswith(("@@", "GIT binary patch", "Binary files ")):
                break
            header.append(line)
        # Ordinary source can contain `Subproject commit` examples: its file mode must not be
        # mistaken for a gitlink, even when moving that text alongside an edit to a test/runner.
        modes = {line.split()[-1] for line in header
                 if re.fullmatch(r"index [0-9a-f]+\.\.[0-9a-f]+ [0-7]{6}", line)
                 or re.fullmatch(r"(?:old|new|new file|deleted file) mode [0-7]{6}", line)}
        # Git omits the index/mode when only a submodule's work tree is dirty. Accept precisely
        # that one-line hunk, never a regular-file mode or other source content around it.
        dirty_link = (not modes and re.fullmatch(
            r"@@ -1 \+1 @@\n-Subproject commit ([0-9a-f]{40}|[0-9a-f]{64})\n"
            r"\+Subproject commit \1-dirty", "\n".join(lines[len(header):])) is not None)
        gitlink = "160000" in modes or dirty_link
        # A submodule moved to another commit shows only its two commit IDs: what changed inside
        # is unknown, so it is never a mutation of the feature alone. (`-dirty` marks content
        # changes, which tracked_diff spells out file by file.) Each submodule has its own block.
        commits = ({sign: line.split()[-1].removesuffix("-dirty") for line in lines
                    for sign in "-+" if line.startswith(f"{sign}Subproject commit ")} if gitlink else {})
        if commits.get("-") != commits.get("+"):
            paths.add(OPAQUE_SUBMODULE_CHANGE)
        if commits:
            # A submodule's commit line names no file of its own; its files are diffed on their own.
            continue
        for line in header:
            # Past the header, lines are content: a removed `-- b/x` line is not a file.
            if line.startswith(("--- ", "+++ ")):
                side = diff_side(line[4:])
                if side:
                    paths.add(side)
            elif line.startswith("diff --git "):
                header = line[len("diff --git "):]
                if header.startswith('"'):
                    sides = QUOTED.findall(header)
                else:
                    # Unquoted names may hold " b/" themselves (`a/dir b/f b/dir b/f`): read the usual
                    # same-path header from its middle, and leave any other one to the ---/+++ and
                    # rename lines, which name each side alone.
                    middle = (len(header) - 1) // 2
                    same = header[middle:middle + 3] == " b/" and header[2:middle] == header[middle + 3:]
                    sides = (header[:middle], header[middle + 1:]) if same else ()
                paths.update(side for side in map(diff_side, sides) if side)
            elif line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
                # A pure rename or copy has no ---/+++ lines; these name both sides exactly.
                paths.add(unquote_git_path(line.split(" ", 2)[2]))
    return paths


OPAQUE_SUBMODULE_CHANGE = "\0submodule commit"
# Test code by the conventions of common runners: a test directory, a test or spec file, a test
# helper, a runner's configuration, or a manifest that defines the test command (`npm test`).
# A mutation is meant to break the feature, never these. This is a guard, not a proof: the
# mutation diff stays linked from the report for a reader to judge.
TEST_DIRS = {"test", "tests", "spec", "specs", "__tests__", "__mocks__", "__snapshots__", "__fixtures__",
             "e2e", "testing", "fixtures", "testdata", "cypress", "playwright", "step_definitions",
             # Gradle source sets for tests and their helpers (compared lower-cased).
             "androidtest", "testfixtures", "integrationtest"}
TEST_NAME = re.compile(r"^(?:test_.*|tests\.py|.*_(?:test|tests|spec)\.[^.]+|.*\.(?:test|spec|e2e|cy)\.[^.]+"
                       # Snapshots a test compares with, and Cucumber scenarios.
                       r"|.*\.snap|.*\.feature"
                       # CartTest.py, CartSpec.scala; CartIT.java and APIIT.java are JVM integration
                       # tests (AUDIT.py is not).
                       r"|.*(?:Test|Tests|Spec)\.[^.]+|.*IT\.(?:java|kt|kts|scala|groovy)"
                       r"|conftest\.py|pytest\.ini|tox\.ini|setup\.cfg"
                       r"|(?:playwright|jest|vitest|cypress|karma|wdio)\.(?:config|conf|setup)\..*|\.mocharc.*"
                       r"|cypress\.json|\.rspec|setup[Tt]ests\.[^.]+"
                       # Which files git sees: changing them can hide an untracked file that breaks a test.
                       r"|\.git(?:ignore|attributes|modules)"
                       r"|package\.json|deno\.jsonc?|bunfig\.toml|pyproject\.toml|setup\.py|noxfile\.py"
                       r"|(?:GNU)?[Mm]akefile|[Jj]ustfile|Rakefile|Taskfile\.ya?ml|Cargo\.toml|pom\.xml"
                       r"|build\.gradle(?:\.kts)?|settings\.gradle(?:\.kts)?|build\.sbt|.*\.csproj|mix\.exs"
                       r"|composer\.json|phpunit\.xml(?:\.dist)?)$")


# What a test runs under rather than test code: manifests, runner configuration and the files that
# decide what git sees. A mutant may not change them (TEST_NAME); a base run keeps base's own.
SETUP_NAME = re.compile(r"^(?:pytest\.ini|tox\.ini|setup\.cfg|setup\.py|noxfile\.py|pyproject\.toml"
                        r"|(?:playwright|jest|vitest|cypress|karma|wdio)\.(?:config|conf)\..*|\.mocharc.*"
                        r"|cypress\.json|\.rspec|package\.json|deno\.jsonc?|bunfig\.toml"
                        r"|(?:GNU)?[Mm]akefile|[Jj]ustfile|Rakefile|Taskfile\.ya?ml|Cargo\.toml|pom\.xml"
                        r"|build\.gradle(?:\.kts)?|settings\.gradle(?:\.kts)?|build\.sbt|.*\.csproj|mix\.exs"
                        r"|composer\.json|phpunit\.xml(?:\.dist)?|\.git(?:ignore|attributes|modules))$")


def is_test_path(path):
    if path == OPAQUE_SUBMODULE_CHANGE:
        return True
    parts = PurePosixPath(path).parts
    return bool(parts) and (any(part.lower() in TEST_DIRS for part in parts[:-1]) or bool(TEST_NAME.match(parts[-1])))


def command_words(command):
    """Each argument of COMMAND as given (`tools/my runner.py`), and also split as a shell would split
    it, its operators apart (sh -c 'python suite.py; echo done'; an unbalanced quote: on whitespace)."""
    for arg in command:
        yield arg
        try:
            lexer = shlex.shlex(arg, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            yield from list(lexer)
        except ValueError:
            yield from (word.strip("'\"") for word in arg.split())


# Options that run a command from another directory (make -C, yarn --cwd, npm --prefix, env -C).
DIRECTORY_FLAGS = {"-C", "--cwd", "--prefix", "--dir", "--directory", "--chdir", "--cd", "--working-directory"}


def runner_paths(paths, command, cwd_in_repo=None):
    """The PATHS a run's COMMAND names itself (`python suite.py`, --config=suite.py,
    RUNNER=tools/suite.py, sh -c 'python suite.py'). Which other files it reads (an inherited
    $RUNNER, a script calling another) cannot be told from it; run_capture.py also confines a
    mutation to the files the pinned change modified. CWD_IN_REPO, the run's directory relative
    to the top of its repository, resolves a path that climbs out of it (../suite.py)."""
    words = list(command_words(command))
    values = [part for word in words for part in (word, word.partition("=")[2])]
    # A shell that changes directory first (sh -c 'cd pkg/sub && python ../suite.py') climbs from
    # somewhere the record does not know.
    # (-C may carry its value attached: make -Cpkg, env -Cpkg.)
    moves = any(word in ("cd", "pushd") or word.split("=")[0] in DIRECTORY_FLAGS or word.startswith("-C")
                for word in words)
    named, exact = set(), set()
    for value in values:
        if not value or value.startswith("-"):
            continue
        norm = posixpath.normpath(value)
        if norm == ".." or norm.startswith("../"):
            if cwd_in_repo is None or moves:
                # Where the climb starts is not known (a record from before the run's directory
                # was kept, or a shell cd): compare what follows it by its tail, which is looser
                # and so can only refuse more.
                named.add(re.sub(r"^(?:\.\./)+", "", norm))
            else:
                exact.add(posixpath.normpath(posixpath.join(cwd_in_repo, norm)))
        elif norm != ".":
            named.add(norm)
    named -= {".", ".."}
    # Paths are relative to the repository; a command may name its script relative to its cwd, to
    # a directory a shell `cd`s into, or absolutely (python /repo/suite.py), so a shared tail of
    # whole components is a match.
    return sorted(path for path in paths if path in exact
                  or any(path == arg or path.endswith("/" + arg) or arg.endswith("/" + path) for arg in named))


def mutates_test(file, classname, paths, command=(), cwd_in_repo=None):
    """True when a mutation diff changes test code, the file the case is defined in, or a file the
    run's COMMAND names: a test broken by editing a test or its runner shows nothing about the
    feature."""
    if any(is_test_path(path) for path in paths) or runner_paths(paths, command, cwd_in_repo):
        return True
    stems = {str(PurePosixPath(p).with_suffix("")) for p in paths}
    # Playwright uses the test's file as classname (cart.spec.ts); a dotted classname names its class
    # (com.acme.cart.CartTest -> com/acme/cart/CartTest); a bare one (`cart`) names no file reliably.
    as_file = classname if "/" in classname or re.search(r"\.(?:[cm]?[jt]sx?|py|rb)$", classname) else ""
    # A dotted classname names a class's file (com/acme/cart/CartTest), a module (pytest's
    # shop.test_cart), or a module and its pytest class (shop.checks.TestCart, in shop/checks.py).
    parts = classname.replace("::", ".").split(".") if "." in classname and not as_file else []
    dotted = ["/".join(parts)] if parts else []
    if len(parts) > 1 and parts[-1].startswith("Test"):
        dotted.append("/".join(parts[:-1]))
    names = [str(PurePosixPath(name).with_suffix("")) for name in (file, as_file) if name] + dotted
    return any(stem == name or stem.endswith("/" + name.removeprefix("./")) for stem in stems for name in names if name)


def failure_named_by_selector(test, clean, paths=None, index=None):
    """The clean head runs in which TEST, read as a selector, names one failing case: only when it
    names one case in each run that holds it, the same test in all of them (sharded runs may each
    hold another case of that name)."""
    matched = {r["id"]: (index.matches(r, test) if index is not None else
                          [c for c in (r.get("junit") or {}).get("cases", []) if case_matches(test, c)])
               for r in clean}
    named = {rid: cases[0] if len(cases) == 1 else None for rid, cases in matched.items()}
    # A suite the selector names (chromium::...) is that case's project, as for a cited case: a
    # single-project run writes it only as the suite.
    projects = frozenset(c["suite"] for c in named.values() if c and c.get("suite") and test.startswith(c["suite"] + "::"))
    paths = paths or {}
    identities = {(index.identity(r, c, projects) if index is not None else
                   case_identity(c, run_root(r), projects, paths.get(r["id"])))
                  for r in clean for c in [named[r["id"]]] if c}
    if len(identities) != 1 or any(len(cases) > 1 for cases in matched.values()):
        return []
    return [rid for rid, c in named.items() if c and c["status"] in HEAD_FAILING]


def clean_head_runs(runs, level, meta):
    """Every run of LEVEL at the pinned head with an unchanged checkout: each one counts."""
    return [r for r in runs.values() if r.get("label") == "head" and r.get("level") == level
            and r.get("commit") == meta["head"] and not r.get("dirty")]


def not_counted(problem):
    """The outcome of citing something that cannot count, from its `broken` or `invalid` PROBLEM."""
    return Outcome("weak", problem, "broken" if isinstance(problem, Damage) else "unusable_run")


def runs_not_counted(problems):
    """The outcome of runs that should have counted beside the cited one, from their `invalid` PROBLEMS."""
    damaged = all(isinstance(problem, Damage) for problem in problems)
    return Outcome("weak", "; ".join(problems), "broken" if damaged else "unusable_run")


def _check_status(check, record, runs, invalid, mutated=None, shown=None, paths=None, index=None):
    """The Outcome of one unit/e2e check. SHOWN, a dict, gets "falsified": whether a
    usable base or mutant run shows a proof check failing, whatever the head runs say."""
    meta = record["meta"]
    paths = paths or {}
    index = index if index is not None else _CaseIndex(runs, paths, (check["test"],))
    clean = [r for r in clean_head_runs(runs, check["level"], meta) if r["id"] not in invalid]
    run = runs.get(check["run"])
    if run is None:
        counted = failure_named_by_selector(check["test"], clean, paths, index)
        if counted:
            return Outcome("failed", (f"{check['test']} failed in {', '.join(counted)}; "
                                      f"cites unknown run {check['run']}"), "test_failed")
        # A selector that names several cases does not count their failure, but names it, as below.
        failing = [r["id"] for r in clean if any(c["status"] in HEAD_FAILING
                                                 for c in index.matches(r, check["test"]))]
        seen = f"; a case it matches failed in {', '.join(failing)}; cite the test as classname::name" if failing else ""
        return Outcome("missing", f"cites unknown run {check['run']}{seen}", "unknown_citation")
    # Why the cited run cannot count is returned only after the counterexample is known (SHOWN), so
    # a bad head run never reads as a missing falsification.
    if run.get("label") != "head" or run.get("commit") != meta["head"] or run.get("dirty"):
        problem = Outcome("weak", f"{run['id']} is not a clean run at the pinned head", "not_clean")
    elif run.get("level") != check["level"]:
        problem = Outcome("weak", f"{run['id']} is a {run.get('level')} run, cited as {check['level']}", "wrong_level")
    elif run["id"] in invalid:
        problem = not_counted(invalid[run["id"]])
    else:
        problem = None
    case = index.find(run, check["test"])
    # Without the cited case, or with a cited run that cannot count (which then says nothing about
    # the selector either), the clean head runs alone name the test: a selector that picks one case
    # out across them names it, and that case's failure counts. (With a case, after the
    # counterexample below is known.)
    if case is None:
        counted = failure_named_by_selector(check["test"], clean, paths, index)
        ambiguous_here = not problem and len(index.matches(run, check["test"])) > 1
        if counted and not ambiguous_here:
            return Outcome("failed", f"{check['test']} failed in {', '.join(counted)}", "test_failed")
    if case is None:
        # One that matches several cases in the cited run may mean another test of that name: such
        # a failure is named, never counted, and a precise citation decides.
        failing = [r["id"] for r in clean if any(c["status"] in HEAD_FAILING
                                                 for c in index.matches(r, check["test"]))]
        if failing:
            found = problem or Outcome("missing", f"{check['test']} does not name one case in {run['id']}", "selector")
            return Outcome(found.status, f"{found.note}; a case it matches failed in {', '.join(failing)}; "
                           "cite the test as classname::name", found.cause)
    if case is None and problem:
        return problem
    if case is None:
        found = index.matches(run, check["test"])
        if found:
            projects = sorted({c["project"] for c in found if c.get("project")})
            hint = f"; prefix the project ({', '.join(projects)})" if projects else "; use classname::name or file::name"
            return Outcome("missing", f"{check['test']} matches {len(found)} cases in {run['id']}{hint}", "selector")
        return Outcome("missing", f"{check['test']} is not in {run['id']}'s results; cite it as classname::name", "selector")
    def place(c, r):
        # A relative `file` is relative to where its runner ran, which reporters do not agree on;
        # only runs from the same place in the repository spell the same test file alike. An absolute
        # one is already relative to the repository's top (case_identity), so it has no such place.
        return r.get("cwd_in_repo") if c.get("file") and not PurePosixPath(c["file"]).is_absolute() else None

    def same_place(c, other):
        here, there = place(case, run), place(c, other)
        return here is None or there is None or here == there

    def same_test(other, anywhere=False):
        # Other runs are searched by the cited case's identity, not the selector: an absolute
        # `file::name` selector names one checkout, the identity is relative to each run's cwd.
        # Evidence that supports the check (a pass, a before result, a counterexample) must come from
        # the same place; what weakens it is looked for ANYWHERE, and a head failure by may_be_this_test.
        return [c for c in index.related(other, cited)
                if identity == index.identity(other, c, projects)
                and (anywhere or same_place(c, other))]

    def before_results():
        # The same test's result without the change: each usable base run that holds it once.
        if run["id"] in index.legacy_gaps:
            return []
        return [(r["id"], cases[0]["status"]) for r in runs.values()
                if r.get("label") == "base" and r.get("level") == check["level"]
                and r.get("commit") == meta.get("base") and r["id"] not in invalid
                and r["id"] not in index.legacy_gaps
                for cases in [same_test(r)] if len(cases) == 1]

    cited = index.identity(run, case)

    def any_project(other, c):
        # The cited test in any project but one a run names explicitly as different.
        return index.identity(other, c)[1:] == cited[1:]

    def may_be_this_test(other):
        # A failure is never hidden by a guess about projects: only a known project (a run's
        # repeated case, a suite a citation or a counting run names) tells a case apart from the
        # cited one, read the same way for both.
        own = identity[0]
        return [c for c in index.related(other, cited)
                if not own or index.identity(other, c, projects)[0] in ("", own)]

    projects = (known_projects(runs, check["level"], meta, invalid, any_project,
                               candidates=lambda other: index.related(other, cited)) if check["level"] == "e2e"
                else frozenset())
    # A citation that names the cited case's suite as its project (chromium::...) makes it one, even
    # when every run held a single project.
    if check["level"] == "e2e" and case.get("suite") and check["test"].startswith(case["suite"] + "::"):
        projects |= {case["suite"]}
    identity = index.identity(run, case, projects)

    if shown is not None:
        shown["before"] = before_results()

    if check.get("proof"):
        # A mutant run on an unchanged checkout broke nothing: its failure is a head failure.
        counter = [r for r in runs.values()
                   if r.get("level") == check["level"] and r["id"] not in invalid
                   and run["id"] not in index.legacy_gaps and r["id"] not in index.legacy_gaps
                   and ((r.get("label") == "base" and r.get("commit") == meta.get("base"))
                   or (r.get("label") == "mutant" and r.get("commit") == meta["head"] and r.get("dirty")
                       and "base" in meta))]
        failing = [(r, cases[0]) for r in counter for cases in [same_test(r)]
                   if len(cases) == 1 and cases[0]["status"] in FAILING]
        tampered = [r["id"] for r, _ in failing
                    if r.get("label") == "mutant" and mutates_test(cited[3],
                                                                  case.get("classname", ""),
                                                                  (mutated or {}).get(r["id"], ()),
                                                                  r.get("command", ()), r.get("cwd_in_repo"))]
        red = [r["id"] + (f" ({failed['message']})" if failed.get("message") else "")
               for r, failed in failing if r["id"] not in tampered]
        if shown is not None:
            shown["falsified"] = bool(red)
            # Why each counterexample went red, as its JUnit recorded it: a reader judges the cause.
            shown["counter"] = [{"run": r["id"], "label": r["label"], "status": failed["status"],
                                 "message": failed.get("message", ""), "mutation": r.get("mutation", ""),
                                 "tampered": r["id"] in tampered} for r, failed in failing]

    if problem:
        counted = failure_named_by_selector(check["test"], clean, paths, index)
        if counted:
            return Outcome("failed", f"{check['test']} failed in {', '.join(counted)}", "test_failed")
    if not problem and case["status"] in HEAD_FAILING:
        return Outcome("failed", f"{check['test']} {case['status']} in {run['id']}", "test_failed")
    head_runs = clean_head_runs(runs, check["level"], meta)
    # A failure in any clean head run counts first: neither a cited run that cannot count nor a
    # skipped citation hides it.
    flaky = [r["id"] for r in head_runs if r["id"] not in invalid
             and any(c["status"] in HEAD_FAILING for c in may_be_this_test(r))]
    if flaky:
        return Outcome("failed", f"{check['test']} is flaky: failed in {', '.join(flaky)}", "test_failed")
    if problem:
        return problem
    if case["status"] != "passed":
        return Outcome("weak", f"{check['test']} was {case['status']} in {run['id']}; skipped is not a pass", "skipped")

    found = {r["id"]: same_test(r, anywhere=True) for r in head_runs if r["id"] not in invalid}
    ambiguous = [rid for rid, cases in found.items() if len(cases) > 1]
    if ambiguous:
        return Outcome("weak", f"{check['test']} is ambiguous in {', '.join(ambiguous)}; use a unique test identity", "selector")
    skipped = [rid for rid, cases in found.items() if cases and cases[0]["status"] != "passed"]
    if skipped:
        return Outcome("weak", f"{check['test']} did not pass in {', '.join(skipped)}; skipped is not a pass", "skipped")
    statuses = [(r["id"], "passed") for r in head_runs if r["id"] not in invalid
                and r["id"] not in index.legacy_gaps
                for cases in [same_test(r)] if len(cases) == 1 and cases[0]["status"] == "passed"]
    unusable = [invalid[r["id"]] for r in head_runs if r["id"] in invalid]
    unusable.extend(index.legacy_gaps[r["id"]] for r in head_runs
                    if r["id"] in index.legacy_gaps and r["id"] not in invalid)
    if unusable:
        return runs_not_counted(unusable)
    if check["level"] == "e2e" and len(statuses) < MIN_E2E_REPEATS:
        return Outcome("weak", f"{check['test']} passed in {len(statuses)} e2e run(s); {MIN_E2E_REPEATS} are required", "e2e_repeats")
    if check.get("proof"):
        if not red:
            why = (f"; mutant {', '.join(tampered)} changed test code, the cited test's file, the runner its command names, a runner's configuration or a submodule commit"
                   if tampered else " (no failing base/mutant run)")
            return Outcome("weak", f"{check['test']} was never shown to fail without the feature{why}", "no_counterexample")
        return Outcome("ok", f"passed in {', '.join(rid for rid, _ in statuses)}; failed in {', '.join(red)}")
    return Outcome("ok", f"passed in {', '.join(rid for rid, _ in statuses)}")


def _proof_status(check, criterion, record, runs, invalid, index, status):
    """A unit check of a theorem holds only if every clean head run that proved it proved the statement
    the criterion declared, on allowed axioms: a checker passes a `sorry` or an admitted step, and a
    proof of another statement proves nothing about this one."""
    if check["level"] != "unit" or status[0] in ("failed", "missing"):
        return status
    run = runs.get(check["run"])
    case = index.find(run, check["test"]) if run else None
    if case is None:
        return status
    name = case["name"]
    declared = criterion.get("theorems", {})
    heads = [r for r in clean_head_runs(runs, "unit", record["meta"]) if r["id"] not in invalid
             and any(c["name"] == name for c in r["junit"]["cases"])]
    if name not in declared and not any(r.get("proofs") for r in heads):
        return status
    if name not in declared:
        return Outcome("weak", (f"theorem {name} has no declared statement; merge theorems in PLAN, "
                                "before the first proof run"), "proof_audit")
    for r in heads:
        theorem = next((t for t in (r.get("proofs") or {}).get("theorems", []) if t["name"] == name), None)
        if not r.get("proofs"):
            return Outcome("weak", f"{r['id']} recorded no proof report for theorem {name}; capture it with --proof-report", "proof_audit")
        if theorem is None:
            return Outcome("weak", f"{r['id']}'s proof report has no theorem {name}", "proof_audit")
        if not same_proof_statement(declared[name], theorem["statement"], r["proofs"]["checker"]):
            return Outcome("weak", f"theorem {name} in {r['id']} states {theorem['statement']!r}, not the declared statement", "proof_audit")
        allowed = PROOF_AXIOMS.get(r["proofs"]["checker"], ())
        extra = [a for a in theorem["axioms"] if a not in allowed]
        if extra:
            return Outcome("weak", (f"theorem {name} in {r['id']} depends on {', '.join(extra)}: not a proof "
                                    f"(allowed for {r['proofs']['checker']}: {', '.join(allowed) or 'none'})"), "proof_audit")
    return status


def percent(fraction):
    """A budget or spread as written, never rounded to a whole percent: 0.004 is 0.4%, not 0%."""
    value = fraction * 100
    # Multiplying an allowed finite budget can overflow a float (or its fixed-point formatter for
    # integers). Keep the scale explicit instead of crashing or printing an infinite budget.
    if not finite_number(value):
        return f"{fraction:g} × 100%"
    return f"{value:.2f}".rstrip("0").rstrip(".") + "%"


def same_probe(run, other):
    """Two perf runs time the same thing when they run the same argv from the same place in their
    repository: a head checkout and a base worktree differ only in the code under test."""
    return run.get("command") == other.get("command") and run.get("cwd_in_repo") == other.get("cwd_in_repo")


def recorder_bound(sample):
    """Whether a sample's peak_rss_bytes is no larger than the recorder's own memory as it started
    the command: a forked command starts with those pages, so that peak measured the recorder."""
    peak, floor = sample.get("peak_rss_bytes"), sample.get("recorder_rss_bytes")
    return type(peak) in (int, float) and type(floor) in (int, float) and peak <= floor


def metric_keys(name, rule):
    return [part.strip() for part in rule["derive"].split("/")] if rule.get("derive") else [name]


def metric_values(samples, name, rule):
    """One value per sample: a measured metric, a number the command wrote, or one derived as A / B.
    A peak_rss_bytes that only measured the recorder has no value."""
    def value(sample, key):
        found = sample.get(key) if key in PERF_METRICS else sample.get("metrics", {}).get(key)
        if key == "peak_rss_bytes" and recorder_bound(sample):
            return None
        return found if type(found) in (int, float) else None
    if rule.get("derive"):
        top, bottom = metric_keys(name, rule)
        pairs = [(value(s, top), value(s, bottom)) for s in samples]
        # Keep division exact until the budget comparison too: float(a / b) can
        # erase a one-unit regression before perf_statistics ever sees it.
        quotients = []
        for a, b in pairs:
            quotient = Fraction(str(a)) / Fraction(str(b)) if a is not None and b else None
            # Compare before converting: max_float + 2 would round back to a
            # finite float while leaking an out-of-range integer into the report.
            if quotient is not None and abs(quotient) > sys.float_info.max:
                quotient = None
            quotients.append(quotient)
        return quotients
    return [value(s, name) for s in samples]


def perf_statistics(head, base):
    """Compare the recorded decimal numbers exactly, including at a budget boundary.

    Float division followed by subtraction can put 10 -> 11 above a 10% budget,
    or erase a large integer's one-unit regression. Use the same round-trip decimal
    spellings as the JSON record, not a tolerance that could excuse a real excess.
    Fractions also keep medians, IQRs and ratios finite when float intermediates overflow.
    Only the numeric presentation is converted back to floats by the caller.
    """
    heads = [Fraction(str(value)) for value in head]
    bases = [Fraction(str(value)) for value in base]
    mid_head, mid_base = statistics.median(heads), statistics.median(bases)
    values = {"head_median": mid_head, "base_median": mid_base}
    if mid_base > 0:
        q1, _, q3 = statistics.quantiles(bases, n=4, method="inclusive")
        values.update(change=mid_head / mid_base - 1, spread=(q3 - q1) / mid_base)
    return values


def perf_metric(name, rule, head, base, comparison_problem=None, no_value=None):
    """(status, note, detail) for one budgeted metric, with `detail["cause"]` when it is not ok: the head median against the base median within
    max_regression, and the worst head sample against an absolute limit. A base too noisy to tell
    the budget apart is weak, never ok. COMPARISON_PROBLEM prevents relative comparison (missing
    base, different machines or too few samples; an Outcome), never a known absolute limit failure."""
    higher = rule.get("direction") == "higher"
    def presented(values):
        # Fractions are internal derived values, not part of the JSON/report API.
        return [(value.numerator if value.denominator == 1 else float(value))
                if isinstance(value, Fraction) else value for value in values]
    detail = {"metric": name, "direction": "higher" if higher else "lower",
              "head": presented(head), "base": presented(base),
              "max_regression": rule["max_regression"], "limit": rule.get("limit")}
    # Any known head violation is conclusive even when another sample has no metric.
    known_head = [Fraction(str(value)) for value in head if value is not None]
    worst = (min(known_head) if higher else max(known_head)) if known_head else None
    limit = Fraction(str(rule["limit"])) if rule.get("limit") is not None else None
    past_limit = worst is not None and limit is not None and (worst < limit if higher else worst > limit)
    limit_note = (f"{name}: the worst head sample {float(worst):.4g} is past the limit {rule['limit']:g}"
                  if past_limit else "")
    def short(status, note, cause):
        detail["cause"] = cause
        return status, note, detail
    if comparison_problem:
        return (short("failed", limit_note, "budget") if past_limit
                else short(*comparison_problem, comparison_problem.cause))
    if None in head or None in base:
        if past_limit:
            return short("failed", limit_note, "budget")
        return short("weak", no_value or f"{name}: a sample has no value (the command must write it every repetition, "
                     "and a derived one must divide to a finite number)", "perf_value")
    values = perf_statistics(head, base)
    for key, value in values.items():
        # The report can show only finite floats; an out-of-range ratio is still compared exactly
        # below, but omitted from the numeric detail instead of publishing inf or NaN.
        try:
            detail[key] = float(value) if isinstance(value, Fraction) else value
        except OverflowError:
            pass
    mid_head, mid_base = detail["head_median"], detail["base_median"]
    # An absolute limit needs no base: a head past it fails whatever the base measured, zero included.
    if past_limit:
        return short("failed", limit_note, "budget")
    if values["base_median"] <= 0:
        return short("weak", f"{name}: the base median is {mid_base:g}; a change cannot be measured against it", "perf_base")
    change, spread = values["change"], values["spread"]
    budget = Fraction(str(rule["max_regression"]))
    change_note = (f"{detail['change']:+.1%}" if "change" in detail and finite_number(detail["change"] * 100)
                   else "relative change exceeds the numeric range")
    summary = f"{name} {mid_base:.4g} → {mid_head:.4g} ({change_note}, budget {'-' if higher else '+'}{percent(rule['max_regression'])})"
    worse = -change if higher else change
    # A regression larger than the budget and the base's own spread together is one noise cannot explain.
    if worse > budget + spread:
        return short("failed", f"{summary}: worse than the budget", "budget")
    if spread > budget:
        spread_note = (percent(detail["spread"]) if "spread" in detail and finite_number(detail["spread"] * 100)
                       else "more than the numeric range")
        return short("weak", f"{summary}; the base varies by {spread_note} (IQR / median), more than the budget can "
                     "tell apart: raise --repeat or measure on a quieter machine", "perf_samples")
    if worse > budget:
        return short("failed", f"{summary}: worse than the budget", "budget")
    return "ok", summary, detail


def proven_regression(name, rule, head, base):
    """(note, detail, head runs, base runs) of a relative regression that a comparable part of the
    usable runs already proves: the head and base runs of one machine that measured the metric,
    enough of them on each side. A run of another machine, or one with no value of the metric at all,
    keeps the level from ok, but it cannot erase that failure; None when no such part fails. A
    machine whose runs miss the metric in only some samples proves nothing: leaving out those runs
    would leave out values that may contradict the regression."""
    def measured(r, host):
        return (json.dumps(r.get("host"), sort_keys=True) == host
                and any(v is not None for v in metric_values(r["samples"], name, rule)))
    for host in sorted({json.dumps(r.get("host"), sort_keys=True) for r in head}):
        heads, bases = ([r for r in runs if measured(r, host)] for runs in (head, base))
        head_samples = [s for r in heads for s in r["samples"]]
        base_samples = [s for r in bases for s in r["samples"]]
        if min(len(head_samples), len(base_samples)) < MIN_PERF_SAMPLES:
            continue
        status, note, detail = perf_metric(name, rule, metric_values(head_samples, name, rule),
                                           metric_values(base_samples, name, rule))
        if status == "failed":
            return note, detail, heads, bases
    return None


def _perf_status(check, criterion, record, runs, invalid, details):
    """The Outcome of one perf check; DETAILS, a list, gets one entry per budgeted metric."""
    meta = record["meta"]
    run = runs.get(check["run"])
    if run is None:
        return Outcome("missing", f"cites unknown run {check['run']}", "unknown_citation")
    if run.get("level") != PERF_LEVEL:
        return Outcome("weak", f"{run['id']} is a {run.get('level')} run, cited as perf", "wrong_level")
    # Like a unit/e2e check, a cited run that cannot count is reported only after the clean head
    # runs of its probe are compared: citing a dirty or base run must not hide a known failure.
    cited_problem = None
    if run.get("label") != "head" or run.get("commit") != meta["head"] or run.get("dirty"):
        cited_problem = Outcome("weak", f"{run['id']} is not a clean run at the pinned head", "not_clean")
    budget = criterion.get("budget")
    if not budget:
        return Outcome("missing", "no budget declared; merge one in PLAN, before the first perf run", "no_budget")
    head = [r for r in clean_head_runs(runs, PERF_LEVEL, meta) if same_probe(run, r)]
    unusable = [invalid[r["id"]] for r in head if r["id"] in invalid]
    # An unusable repetition prevents a pass, but cannot erase a failure the
    # intact runs already prove. Its samples and host do not enter the comparison.
    head = [r for r in head if r["id"] not in invalid]
    if not head:
        return cited_problem or runs_not_counted(unusable)
    base = [r for r in runs.values() if r.get("label") == "base" and r.get("level") == PERF_LEVEL
            and r.get("commit") == meta.get("base") and same_probe(run, r) and r["id"] not in invalid]
    hosts = {json.dumps(r.get("host"), sort_keys=True) for r in head + base}
    head_samples = [s for r in head for s in r["samples"]]
    base_samples = [s for r in base for s in r["samples"]]
    few = [(label, len(samples)) for label, samples in (("head", head_samples), ("base", base_samples))
           if len(samples) < MIN_PERF_SAMPLES]
    comparison_problem = None
    if not base:
        comparison_problem = Outcome("missing", f"no usable base perf run of {run['id']}'s command at the pinned base "
                                     "to compare with", "perf_base")
    elif len(hosts) > 1:
        comparison_problem = Outcome("weak", "head and base were timed on different machines; time both on one", "perf_samples")
    elif few:
        comparison_problem = Outcome("weak", f"{few[0][1]} {few[0][0]} sample(s); {MIN_PERF_SAMPLES} are required on each side",
                                     "perf_samples")
    results = []
    for name, rule in budget.items():
        no_value = None
        if "peak_rss_bytes" in metric_keys(name, rule) and any(map(recorder_bound, head_samples + base_samples)):
            no_value = (f"{name}: a peak_rss_bytes sample is no larger than the recorder's own memory as it started "
                        "the command, so it measured the recorder, not the command; budget the memory of a probe "
                        "that needs more")
        head_values = metric_values(head_samples, name, rule)
        base_values = metric_values(base_samples, name, rule)
        status, note, detail = perf_metric(name, rule, head_values, base_values, comparison_problem, no_value)
        heads, bases = head, base
        # With one comparable machine and every metric present, the subset is
        # the same comparison we just made, including its noise/zero-base result.
        # Mixed hosts or missing values still need the subset search: they must
        # never hide a regression that the remaining usable runs already prove.
        proven = None
        if status != "failed" and (comparison_problem is not None
                                   or None in head_values or None in base_values):
            proven = proven_regression(name, rule, head, base)
        if proven:
            note, detail, heads, bases = proven
            status, note = "failed", f"{note} (in {', '.join(r['id'] for r in heads + bases)}, timed on one machine)"
        detail.update(status=status, note=note, head_runs=[r["id"] for r in heads], base_runs=[r["id"] for r in bases])
        details.append(detail)
        results.append(Outcome(status, note, detail.get("cause")))
    for wanted in ("failed", "weak"):
        if wanted == "weak" and cited_problem:
            return cited_problem
        if wanted == "weak" and unusable:
            return runs_not_counted(unusable)
        if wanted == "weak" and comparison_problem:
            return comparison_problem
        found = [result for result in results if result.status == wanted]
        if found:
            return Outcome(wanted, "; ".join(result.note for result in found), found[0].cause)
    return Outcome("ok", "; ".join(result.note for result in results))


def expectation_key(level, state="after"):
    """The `expected` key an observation repeats: `visual` after the change, `before:visual` before it."""
    return level if state == "after" else f"{state}:{level}"


def observation_key(obs):
    return expectation_key(obs["level"], obs.get("state", "after"))


def _observation_status(obs, record, arts, broken, runs, invalid):
    art = arts.get(obs["artifact"])
    if art is None:
        return Outcome("missing", f"cites unknown artifact {obs['artifact']}", "unknown_citation")
    if art["id"] in broken:
        return not_counted(broken[art["id"]])
    before = obs.get("state") == "before"
    if before and "base" not in record["meta"]:
        return Outcome("weak", f"{art['id']} is cited as before, but no base is pinned", "no_before")
    # A before picture shows the old code (meta.base), an after picture the change (meta.head).
    commit, label, place = ((record["meta"].get("base"), "base", "pinned base") if before
                            else (record["meta"]["head"], "head", "pinned head"))
    elsewhere = "no_before" if before else "no_after"
    if art.get("commit") != commit:
        return Outcome("weak", f"{art['id']} was not captured at the {place}", elsewhere)
    if obs["level"] == "visual" and art["kind"] != "screenshot":
        return Outcome("weak", f"{art['id']} is a {art['kind']}; visual evidence is a screenshot", "wrong_kind")
    if obs["level"] == "output":
        # A file the probe wrote, or its console output; never a file typed or copied by hand.
        run = runs.get(art.get("run", ""))
        if art["kind"] not in ("output", "log") or not run or run.get("level") != "output":
            return Outcome("weak", f"{art['id']} is not a file or the console output of an output run", "wrong_kind")
    if obs["level"] == "video":
        source = arts.get(art.get("derived_from", ""))
        if art["kind"] != "keyframe" or not source or source["kind"] != "video":
            return Outcome("weak", f"{art['id']} is not a keyframe extracted from a captured video", "wrong_kind")
        if source["id"] in broken:
            return not_counted(broken[source["id"]])
    origin = source if obs["level"] == "video" else art
    if origin.get("commit") != commit:
        return Outcome("weak", f"{origin['id']} was not captured at the {place}", elsewhere)
    if origin.get("run"):
        run = runs.get(origin["run"])
        # A base run carries the new tests copied from head, so it is dirty by design; its checkout
        # is checked by run_capture.py and run_evidence_problems instead.
        if (not run or run.get("label") != label or run.get("commit") != commit
                or (run.get("dirty") and not before)):
            return Outcome("weak", f"{origin['id']} is not from a clean {label} run", "not_clean")
        if run["id"] in invalid:
            return not_counted(invalid[run["id"]])
    elif not origin.get("manual"):
        return Outcome("weak", f"{origin['id']} has no captured run or manual provenance", "not_clean")
    if not obs["matches"]:
        return Outcome("failed", f"{art['id']}: observed {obs['observed']!r}, expected {obs['expected']!r}", "mismatch")
    if art.get("sheet"):
        # A downscaled overview may show a mismatch, never a match: the review cites the single
        # frames before, during and after.
        return Outcome("weak", f"{art['id']} is a contact sheet; cite the single keyframes it shows", "contact_sheet")
    return Outcome("ok", (f"{art['id']}{' (before)' if before else ''} reviewed"
                          f"{' by ' + obs['reviewer'] if obs.get('reviewer') else ''}"))


def same_pixels(out, first, second):
    """Whether two image artifacts show the same picture: the same bytes, or PNGs with the same size and
    pixels (imagediff.py). Anything it cannot decode counts as different."""
    if first["sha256"] == second["sha256"]:
        return True
    import imagediff
    return imagediff.same_pixels(safe_artifact_path(out, first["path"]),
                                 safe_artifact_path(out, second["path"]))


def unchanged_pictures(out, level, criterion, arts):
    """Why a level's before and after pictures show no change, or None: each after picture cited at the
    level has the same pixels as a before one. A pair that differs nowhere cannot show the behaviour
    the criterion adds, whatever the two observations say about it."""
    cited = {state: [arts[o["artifact"]] for o in criterion.get("observations", [])
                     if o["level"] == level and o.get("state", "after") == state and o["artifact"] in arts]
             for state in ("before", "after")}
    pairs = []
    for after in cited["after"]:
        twin = next((b for b in cited["before"] if same_pixels(out, b, after)), None)
        if twin is None:
            return None
        pairs.append(f"{twin['id']} = {after['id']}")
    return (f"the before and after {level} pictures are the same ({', '.join(pairs)}); "
            "they do not show a change" if pairs else None)


def failed_evidence(out, record, evaluation=None):
    """Each criterion's cited checks and observations whose evidence shows a failure."""
    if evaluation is None:
        evaluation = evaluate(out, record)[0]
    return {c["id"]: [item for section in ("checks", "observations")
                      for item, (status, _) in zip(c.get(section, []), evaluation[c["id"]][section])
                      if status == "failed"]
            for c in record["criteria"]}


def effective_verdict(criterion, computed):
    """The verdict the report counts: the computed one, or the declared one when it is more cautious
    (an agent may hold back a verdict the evidence would allow, e.g. for a wrong-reason failure)."""
    declared = criterion.get("verdict")
    if computed in ("Failed", "NotApplicable") or declared is None:
        return computed
    if declared == "Failed" or (declared in RANK and RANK[declared] < RANK.get(computed, 0)):
        return declared
    return computed


def use_case_gap(cid, result):
    """What the planned use cases hold back from criterion CID, or None: "uncovered" when none names it,
    "failed" when one shows it failing, "open" when one is not Verified yet. None without use cases."""
    use_cases = result.get("use_cases")
    if use_cases is None:
        return None
    if not use_cases:
        return "uncovered"
    if any(cid in use_case.get("failed_criteria", ()) for use_case in use_cases.values()):
        return "failed"
    return "open" if any(use_case["status"] != "Verified" for use_case in use_cases.values()) else None


def use_case_shortfalls(cid, result):
    """`use_case_gap` as the gate and a merge print it. Every level can be ok while a use case still holds
    the verdict back; their own problems are listed once, per use case, not per criterion."""
    gap = use_case_gap(cid, result)
    if gap == "uncovered":
        return ["no planned use case covers it"]
    return [f"{uid} is {use_case['status']}" for uid, use_case in result["use_cases"].items()
            if use_case["status"] != "Verified"] if gap else []


def evaluate(out, record):
    """(evaluation, broken): `evaluate_all` without the per-run problems."""
    return evaluate_all(out, record)[:2]


def evidence_pass(out, record, junit_path_problems=None):
    """What the captured evidence itself says, apart from any criterion: the damaged artifacts, the runs
    that cannot count, each run's validated JUnit paths and each mutant's changed files. It depends only
    on `runs` and `artifacts`, which no fragment can change, so a merge evaluates the record before and
    after its fragments from one pass (`evaluate_all(..., evidence=)`)."""
    broken = artifact_problems(out, record)
    paths = {}
    invalid = run_evidence_problems(out, record, broken, paths, junit_path_problems)
    return {"broken": broken, "invalid": invalid, "paths": paths, "mutated": mutated_files(out, record, invalid)}


def evaluate_all(out, record, junit_path_problems=None, include_use_cases=True, evidence=None):
    """Compute each criterion's level statuses and verdict from the evidence alone, hashing and
    parsing the evidence once. Returns (evaluation, broken artifacts, invalid runs).

    Per criterion: `levels` maps a level to its Outcome; `checks` and `observations`
    hold one Outcome per cited item, in the criterion's order, for the report. EVIDENCE is an
    `evidence_pass` of this record's runs and artifacts, reused instead of hashing them again."""
    from validation import validate_record
    validate_record(record)
    runs = {r["id"]: r for r in record.get("runs", [])}
    arts = {a["id"]: a for a in record.get("artifacts", [])}
    if evidence is None:
        evidence = evidence_pass(out, record, junit_path_problems)
    broken, invalid, paths, mutated = (evidence[k] for k in ("broken", "invalid", "paths", "mutated"))
    selectors = {check["test"] for criterion in record.get("criteria", [])
                 for check in criterion.get("checks", []) if check["level"] in AUTOMATED_LEVELS}
    cases = _CaseIndex(runs, paths, selectors) if selectors else None
    result = {}
    for c in record.get("criteria", []):
        shown = [{} for _ in c.get("checks", [])]
        perf = [[] for _ in c.get("checks", [])]
        checks = [_perf_status(ch, c, record, runs, invalid, details) if ch["level"] == PERF_LEVEL
                  else _proof_status(ch, c, record, runs, invalid, cases,
                                     _check_status(ch, record, runs, invalid, mutated, info, paths, cases))
                  for ch, info, details in zip(c.get("checks", []), shown, perf)]
        observations = [_observation_status(o, record, arts, broken, runs, invalid)
                        for o in c.get("observations", [])]
        levels = {}
        for level in c.get("levels", []):
            if level in CHECK_LEVELS:
                items = [st for ch, st in zip(c.get("checks", []), checks) if ch["level"] == level]
            else:
                items = [st for o, st in zip(c.get("observations", []), observations) if o["level"] == level]
            states = ([o.get("state", "after") for o in c.get("observations", []) if o["level"] == level]
                      if level in OBSERVED_LEVELS else [])
            if any(s == "failed" for s, _ in items):
                levels[level] = next(i for i in items if i[0] == "failed")
            elif not items:
                levels[level] = Outcome("missing", "no evidence cited", "not_cited")
            elif states and "after" not in states:
                levels[level] = Outcome("missing", f"no after {level} at the pinned head cited", "no_after")
            elif any(s != "ok" for s, _ in items):
                levels[level] = next(i for i in items if i[0] != "ok")
            elif states and "before" not in states:
                # A picture of the change alone does not show what changed.
                levels[level] = Outcome("weak", f"no before {level} at the pinned base to compare with", "no_before")
            elif level in MEDIA_LEVELS and (same := unchanged_pictures(out, level, c, arts)):
                levels[level] = Outcome("weak", same, "unchanged")
            else:
                levels[level] = next(i for i, state in zip(items, states or ["after"]) if state == "after")
        # A declared NotApplicable stands for missing evidence, never for evidence of a failure.
        if any(s == "failed" for s, _ in levels.values()):
            computed = "Failed"
        elif c.get("verdict") == "NotApplicable":
            computed = "NotApplicable"
        elif levels and all(s == "ok" for s, _ in levels.values()):
            computed = "Verified"
        elif any(s == "ok" for s, _ in levels.values()):
            computed = "Partial"
        else:
            computed = "Unverified"
        result[c["id"]] = {"levels": levels, "computed": computed, "effective": effective_verdict(c, computed),
                           "checks": checks, "falsified": [info.get("falsified", False) for info in shown],
                           "before": [info.get("before", []) for info in shown],
                           "counter": [info.get("counter", []) for info in shown], "perf": perf,
                           "observations": observations}
    if include_use_cases and (record.get("use_cases") or record["meta"].get("require_use_cases")):
        from scenarios import apply_use_case_ceilings, evaluate_use_cases
        use_cases = evaluate_use_cases(out, record, result, broken, invalid)
        apply_use_case_ceilings(record, result, use_cases)
    return result, broken, invalid
