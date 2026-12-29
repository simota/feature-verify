#!/usr/bin/env python3
"""Run one test command and record what actually happened.

    python3 run_capture.py OUT --level unit|e2e --label head|base|mutant \
        [--cwd DIR] [--junit PATH] [--collect DIR ...] [--overlay PATH ...] [--video-spec PATH ...] [--timeout SECONDS] \
        [--port NAME ...] [--proof-report PATH (unit only)] \
        -- COMMAND [ARG ...]
    python3 run_capture.py OUT --level output --label head|base [--output PATH ...] -- COMMAND [ARG ...]
    python3 run_capture.py OUT --level perf --label head|base [--repeat N] [--warmup K] \
        [--metrics PATH] -- COMMAND [ARG ...]
    python3 run_capture.py OUT --level e2e --label head --junit PATH --collect DIR \
        --use-case UC-NNN --scenario-results PATH -- COMMAND [ARG ...]
    python3 run_capture.py OUT --level e2e --label head --junit PATH --collect DIR \
        --demo-results PATH [--demo-spec PATH] -- COMMAND [ARG ...]
    python3 run_capture.py OUT --rehearse ... (a use-case or demo command as above: judged, not recorded)

The command runs in DIR (default: the record's `meta.repo`). The script, not
the agent, writes the run record: commit and dirty state of DIR, the exact
argv, exit code, duration, the combined stdout/stderr log, and the parsed
JUnit XML at PATH. Results the agent types by hand are never evidence.
Every nonempty JUnit file path is bound once here, including relative paths,
parent traversals and symlinks inside the checkout. Its mapping to a path inside
the checkout is stored in a hashed version-2 `junit_paths_artifact`, bound to
the raw XML, checkout root and command cwd; later evaluation does not read
checkout symlinks. Unresolvable or ambiguous paths keep the run but make it
unusable. Runs without file attributes need no mapping artifact.

Dirty: a changed tracked file, or an untracked file the repository does not
ignore (a test or source file not committed yet), makes the run dirty, and a
dirty head run never counts. `--overlay PATH` names an untracked file the run
uses on purpose, such as the e2e overlay config (reference/e2e.md): one file,
named like a runner config (`*.config.ts`, `*.config.json`, ...), not a test
file, and named by the command itself (`--config PATH`). It is recorded with its
hash in the run's `overlay` and copied into the evidence (`overlay_artifact`).
Why a run is dirty is recorded in `dirty_reason`. A `mutant` run needs a pinned
base and a change to tracked files only, all of them non-test files the pinned
change modified (`git diff --name-only BASE HEAD`); the diff is kept as the run's
`mutation` artifact, so a reader sees what was broken.

Freshness: the JUnit file and every collected file must have been written
after the command started and differ from their pre-run filesystem snapshot.
Unchanged recent files are not reused. A per-checkout lock serializes captures;
JUnit and media are copied before the record lock so their parsed and hashed
bytes agree. The record and requested evidence destinations are checked for
writability before starting the command; storage failures that arise during
execution can still prevent recording. The checkout and explicit overlays are
checked again after the command, and after every run, finished or timed out, its non-detached process group
is killed, so no background child outlives the capture. `--collect` registers
new screenshots (.png .jpg .jpeg .webp), videos (.webm .mp4 .mov) and traces
(.zip) under DIR as artifacts of this run, e.g. Playwright's `test-results/`.

For a planned use case, --scenario-results names the JSON written by the test.
The command receives a fresh FEATURE_VERIFY_RUN_TOKEN and FEATURE_VERIFY_USE_CASE;
the manifest must repeat both. Its video clips and raw checkpoint attachments
must be fresh files inside --collect directories. The original manifest and a
normalized manifest with run-owned artifact IDs are both preserved. Invalid or
missing scenario evidence leaves the executed run recorded with a gap, never a
fabricated pass. See reference/cross-application.md for the manifest contract.
The recording harness is not committed: the first `--video-spec PATH` names the
untracked spec the command runs, each further one an untracked helper beside or
below it. They are checked like an overlay, hashed in `video_spec_sha256` and
copied into the evidence as `video_spec_artifacts`; they do not make the run dirty.
Every run of one use case, at head, base or mutant, must use the same files.
A recorded head or base attempt is judged at once by the evaluator the gate uses
(scenarios.review_context): each problem and each checkpoint whose actual value
differs from the plan is printed, so a harness mistake shows before the next run.

--rehearse runs a use-case or demo command through the same checks against a temporary
copy of the plan and prints the same diagnosis, then discards the run: OUT is unchanged and
nothing from it can be cited. It is for getting the untracked harness right, because
every recorded head attempt counts for good.

--demo-results names the JSON a demo run writes: one continuous screen recording
of every planned use case's happy path, in plan order, with where each use case
and checkpoint happens on that recording (reference/cross-application.md). The
command receives FEATURE_VERIFY_RUN_TOKEN and FEATURE_VERIFY_DEMO=1. A demo run is a
head e2e run kept for demo_video.py; it is never a use-case attempt. Its spec need not
be committed: the first `--demo-spec PATH` names the untracked spec file the command
runs, and each further one an untracked helper only the demo uses (checked like an
overlay, hashed in `demo_spec_sha256` and copied into the evidence as
`demo_spec_artifacts`). Such a run is dirty with exactly that reason, so its JUnit
never counts for a check, while demo_video.py still presents it.

The command runs in its own process group with `CI=1` and an isolated environment:
a fresh FEATURE_VERIFY_NAMESPACE / COMPOSE_PROJECT_NAME, private TMPDIR/TMP/TEMP
and FEATURE_VERIFY_BROWSER_PROFILE_DIR. `--port NAME` leases a loopback port shared
by no other cooperating capture, supplied as FEATURE_VERIFY_PORT_NAME and
FEATURE_VERIFY_URL_NAME. Request each service separately and wire these variables
into both server and test configuration; arbitrary PORT or database URLs are
not rewritten. The environment lasts through all perf repetitions and capture,
then its temporary files and port leases are released after the process group
stops. Only this run's non-secret environment metadata is recorded. See
reference/parallel-execution.md for service setup and cleanup.

Labels: `head` runs prove the feature at `meta.head`; `base` runs execute the
new tests against `meta.base` (a worktree with the tests overlaid) and are
expected to fail; `mutant` runs execute them against a deliberately broken
feature. See reference/falsification.md.

`--junit` is required for unit and e2e, and a relative PATH is resolved against
DIR: a run whose results cannot be read counts for nothing.

`--proof-report PATH` (unit runs of a proof checker, reference/proofs.md) names
the `feature-verify-proofs/1` JSON the command wrote beside its JUnit: per
theorem its statement as the checker prints it and the axioms or assumptions its
proof depends on. It is checked for freshness like the JUnit file, parsed into
the run's `proofs` and copied into the evidence (`proofs_artifact`); a missing,
stale or malformed report is recorded as a capture problem and the run has no
`proofs`.

Output and perf runs execute a probe (a request, a batch, a CLI call) instead of
a test suite, at `head` or, in a worktree at `meta.base`, at `base`; neither
takes `--junit` nor is expected to fail at base. `--level output` registers
each `--output PATH` the command wrote during the run (as JUnit is checked) as
an `output` artifact; its console output is the run's log. `--level perf` runs
the command K untimed warm-up times (default 1), then N timed times (default 5),
and records per repetition the wall time, the CPU time and the peak resident
memory of the command and the descendants it waited for (os.wait4), plus the
numbers in the JSON object the command wrote to `--metrics PATH` that time.
The samples, with the machine they ran on, are also kept as a hashed artifact.
A failing or timed-out repetition ends the run, which then does not count
(reference/perf.md). A `base` or `mutant` run is refused
in the requester's checkout (`meta.repo`) or a worktree inside it; use a
worktree outside it.

The test command's own exit code is recorded, not returned. Exit codes: 0
recorded and usable, 1 refused before running (reason on stderr), 2 unreadable
record or input, 3 recorded but it cannot count (why is printed: a dirty or
unreadable head run, a base or mutant run in which no case failed, a head or
base use-case attempt with a scenario gap, or a demo run with a demo gap, printed after the run's own reason).
A rehearsal returns the code its run would have had. A head attempt that shows the feature
missing a planned value is usable evidence of a failure: exit 0, with the mismatch printed.
A mutant run is never a use-case attempt: a scenario gap there is only a note.
"""
import argparse
import copy
import errno
import json
import contextlib
import fcntl
import math
import os
import platform
import re
import secrets
import select
from pathlib import Path, PurePosixPath
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    GIT_ISOLATION, MEDIA_SUFFIXES, PERF_LEVEL, PROBE_LEVELS, RUN_LABELS, RUN_LEVELS, RecordError, run_problem, dirty_reason, git, git_bytes, git_commit, git_env,
    capture_junit_paths, finite_number, git_tree_digest, load, locked,
    OPAQUE_SUBMODULE_CHANGE, SETUP_NAME, diff_paths, is_test_path, mutates_test, next_id, runner_paths, register_artifact, registering, save, sha256_file,
    tracked_diff, utc_now, workstation_file, one_line, wait_for_own_children, safe_artifact_path,
    parse_json, parse_proofs, produced_by, demo_spec_only, demo_spec_reason, video_spec_conflict,
)
from junit import parse_junit  # noqa: E402
from progress import live  # noqa: E402
from git_attributes import pinned_attributes  # noqa: E402
from run_environment import child_environment, isolated_environment, normalize_port_names  # noqa: E402
from validation import METRIC_NAME  # noqa: E402
from scenarios import VALUE_MISMATCH  # noqa: E402

OVERLAY_NAME = re.compile(r"[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*\.config\.(c|m)?(js|ts)|.+\.config\.(json|ya?ml|toml)")
OVERLAY_TEST_NAME = re.compile(r"(^|[._-])(test|tests|spec|conftest)([._-]|$)")
# Seconds to wait for a test group this user may not kill (run through sudo) to end by itself.
STOP_GRACE = 10
SCENARIO_BYTES = 4 * 1024 * 1024


def file_target(path):
    """Resolve the parent using filesystem semantics, without following a leaf symlink.

    A not-yet-created directory before `..` must not hide an already existing
    destination from the pre-run snapshot. Keeping the leaf unresolved preserves
    the regular-file check, and resolving parents retains symlink/.. semantics.
    """
    try:
        return path.parent.resolve() / path.name
    except RuntimeError as exc:
        # Python 3.9-3.12 raise RuntimeError for symlink loops; callers handle an
        # unreadable result path as OSError and retain runs that already executed.
        raise OSError(errno.ELOOP, "cannot resolve result parent", str(path)) from exc


def file_state(path):
    try:
        info = file_target(path).lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def collection_directory(directory):
    """A lexical collection path must resolve to itself, including every parent directory."""
    lexical = Path(os.path.abspath(directory))
    try:
        resolved = directory.resolve()
    except (OSError, RuntimeError) as exc:
        raise RecordError(f"{directory}: cannot inspect collection directory without symlinks ({exc})") from exc
    if resolved != lexical:
        raise RecordError(f"{directory}: collection directory must be named without symlinks")
    return lexical


def media_files(directory):
    # Repeat this after execution: a command may replace a parent with a symlink to
    # recent files that the pre-run snapshot never saw, even when DIRECTORY is not a link.
    directory = collection_directory(directory)
    def report_error(error):
        if not isinstance(error, FileNotFoundError):
            raise error

    for parent, directories, files in os.walk(directory, followlinks=False, onerror=report_error):
        directories[:] = sorted(d for d in directories if not (Path(parent) / d).is_symlink())
        for name in sorted(files):
            path = Path(parent) / name
            if path.suffix.lower() in MEDIA_SUFFIXES and file_state(path) is not None:
                yield path


def fresh_files(directory, since, before=None, until=None):
    before = {} if before is None else before
    until = time.time() + 1 if until is None else until
    for path in media_files(Path(directory)):
        state = file_state(path)
        if state is not None and state != before.get(path) and since <= state[3] / 1e9 <= until:
            yield path


@contextlib.contextmanager
def capture_lock(cwd, timeout):
    """Two captures in one checkout must not race over the same JUnit/media files.

    Yields the lock file's descriptor: `execute` writes the test's process group into it while
    the command runs, so a capture that was killed outright (SIGKILL) leaves a trace, and the
    next capture refuses while that group is still alive and could write into its evidence."""
    lock = Path(git(cwd, "rev-parse", "--absolute-git-dir")) / "feature-verify-capture.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RecordError(f"{cwd}: another capture still owns the checkout")
                time.sleep(0.05)
        left, _, started = os.pread(fd, 128, 0).decode("ascii", "replace").strip().partition(" ")
        if left.isdigit() and group_alive(int(left), started):
            raise RecordError(f"{cwd}: a capture that was killed left its test processes running (process "
                              f"group {left}); stop them (kill -- -{left}) and capture again, or, if that "
                              f"group is not a test run, delete {lock}")
        os.ftruncate(fd, 0)
        yield fd
    finally:
        os.close(fd)


def group_alive(pgid, started=""):
    """Whether the test group a killed capture recorded still runs. Its ID may since have been
    reused by a new process, whose start time differs. While any member of the group lives, its ID
    is not reused, so a missing leader with a live group is still the test run. A group this user
    may not signal exists all the same (tests run through sudo), so only the start time decides."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    now = process_start(pgid)
    return not (started and now and now != started)


def process_start(pid):
    """An opaque start time of PID ("" when unknown): /proc on Linux, ps elsewhere."""
    with contextlib.suppress(OSError, IndexError):
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat.rpartition(")")[2].split()[19]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
        return "_".join(result.stdout.split())
    return ""


def filesystem_now(fd):
    """The file system's own clock: freshness compares file times with file times, so a skewed
    network or VM mount does not make a run's own output look stale or future-dated."""
    os.utime(fd)
    return os.fstat(fd).st_mtime


def recorder_rss():
    """This process's resident memory in bytes where the system reports it (Linux), else None.
    A command forked from it starts with these pages, so its ru_maxrss is never smaller."""
    try:
        with open("/proc/self/statm", encoding="ascii") as statm:
            return int(statm.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None


def execute(command, cwd, log, timeout, lock_fd=None, usage=None, extra_env=None, pass_fds=()):
    """Bound the whole non-detached process group, including shell grandchildren. With LOCK_FD,
    the group's ID is kept in the capture lock while it runs. USAGE, a dict, gets the command's
    wall time, CPU time and peak memory, and the recorder's own memory as it starts the command."""
    floor = recorder_rss() if usage is not None else None
    if floor is not None:
        usage["recorder_rss_bytes"] = floor
    # SIGTERM/SIGHUP raise SystemExit; held back until the group is started and recorded, they
    # cannot leave it running and unrecorded.
    deferred = (signal.SIGTERM, signal.SIGHUP)
    signal.pthread_sigmask(signal.SIG_BLOCK, deferred)
    began = time.monotonic()
    try:
        # The tests themselves get the usual mask: browsers and servers are stopped with SIGTERM.
        process = subprocess.Popen(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                   env=child_environment(extra_env), start_new_session=True, pass_fds=pass_fds,
                                   preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_UNBLOCK, deferred))
    except (OSError, subprocess.SubprocessError) as exc:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, deferred)
        raise RecordError(f"cannot start {command[0]!r}: {exc}") from exc
    # Reaped from the moment it starts, so recording the group below (a `ps` on macOS) adds nothing
    # to the time a repetition is measured to take.
    reaper = reap_with_usage(process) if usage is not None else None
    try:
        if lock_fd is not None:
            os.pwrite(lock_fd, f"{process.pid} {process_start(process.pid)}".encode(), 0)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, deferred)
        if reaper is not None:
            return wait_with_usage(process, reaper, began, timeout, usage)
        return wait_bounded(process, timeout)
    finally:
        try:
            stop_group(process)
            if lock_fd is not None:
                os.ftruncate(lock_fd, 0)
        finally:
            # Recording the group may have failed before the mask was restored; it is stopped now.
            signal.pthread_sigmask(signal.SIG_UNBLOCK, deferred)


def stop_group(process):
    """Kill PROCESS's group and reap its leader, waiting at most STOP_GRACE seconds for a leader
    this user may not signal: a test run through sudo that hangs never ends on its own."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        # Only zombies left in the group (macOS), which the wait reaps at once, or a group running as
        # another user. Its ID stays in the capture lock, so the next capture refuses while it runs.
        # The leader ending is not enough: it may leave a server behind that still writes.
        deadline = time.monotonic() + STOP_GRACE
        try:
            process.wait(timeout=STOP_GRACE)
            while True:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    break
                except PermissionError:
                    pass
                if time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(process.args, STOP_GRACE)
                time.sleep(0.05)
        except subprocess.TimeoutExpired:
            raise RecordError(f"the test process group {process.pid} runs as another user and could not be "
                              f"stopped; stop it (sudo kill -- -{process.pid}) and capture again") from None
    process.wait()


def reap_with_usage(process):
    """Wait for PROCESS in a thread with os.wait4, the only wait that reports the resource usage of
    a child and every descendant it waited for; the thread also notes when it ended."""
    reaped = {}

    def reap():
        # Once the group is killed after a timeout, Popen.wait may reap the child first.
        with contextlib.suppress(ChildProcessError):
            _, reaped["status"], reaped["usage"] = os.wait4(process.pid, 0)
            reaped["at"] = time.monotonic()

    waiter = threading.Thread(target=reap, daemon=True)
    waiter.start()
    return waiter, reaped


# poll(2) takes its timeout in milliseconds as a C int.
POLL_LIMIT_S = (2 ** 31 - 1) / 1000


def wait_bounded(process, timeout):
    """(exit code, False) once PROCESS ends, or (None, True) after TIMEOUT seconds.

    Popen.wait(timeout) polls with sleeps that grow to 50 ms, so a capture noticed a command's end
    up to 50 ms late (about 30 ms for a command of a few tens of milliseconds). On Linux a pidfd
    becomes readable the moment the child exits, and the child, not yet reaped, keeps its ID meanwhile.
    Elsewhere, or for a timeout poll(2) cannot take, Popen.wait as before."""
    pidfd = None
    if hasattr(os, "pidfd_open") and isinstance(timeout, (int, float)) and 0 <= timeout <= POLL_LIMIT_S:
        with contextlib.suppress(OSError):
            pidfd = os.pidfd_open(process.pid)
    if pidfd is None:
        try:
            return process.wait(timeout=timeout), False
        except subprocess.TimeoutExpired:
            return None, True
    deadline = time.monotonic() + timeout
    try:
        poller = select.poll()
        poller.register(pidfd, select.POLLIN)
        ended = poller.poll(math.ceil(timeout * 1000))
    finally:
        os.close(pidfd)
    if not ended:
        return None, True
    try:
        # Reaps the exited child at once; the bound holds all the same.
        return process.wait(timeout=max(0, deadline - time.monotonic())), False
    except subprocess.TimeoutExpired:
        return None, True


def wait_with_usage(process, reaper, began, timeout, usage):
    """Popen.wait bounded by TIMEOUT, with the wall time from BEGAN to the child's end, its CPU time
    and its peak memory in USAGE."""
    waiter, reaped = reaper
    waiter.join(timeout)
    if waiter.is_alive():
        return None, True
    process.returncode = os.waitstatus_to_exitcode(reaped["status"])
    found = reaped["usage"]
    # ru_maxrss: kilobytes on Linux, bytes on macOS.
    usage.update(wall_s=round(reaped["at"] - began, 6), cpu_s=round(found.ru_utime + found.ru_stime, 6),
                 peak_rss_bytes=found.ru_maxrss * (1 if sys.platform == "darwin" else 1024))
    return process.returncode, False


def host():
    """The machine a perf run timed on: samples from two machines are not compared."""
    return {"node": platform.node(), "system": platform.system(), "release": platform.release(),
            "machine": platform.machine(), "cpus": os.cpu_count() or 0}


def read_metrics(path, state_before, since, problems, label, until=None, target_before=None):
    """The numbers the command wrote to PATH in this repetition, or {} with a problem noted."""
    try:
        if target_before is not None and file_target(path) != target_before:
            problems.append(f"{label}: {path}: result parent changed during this repetition")
            return {}
        state = file_state(path)
        until = time.time() if until is None else until
        if state is None or state == state_before or not since - 1 <= state[3] / 1e9 <= until + 1:
            problems.append(f"{label}: {path} was not written by this repetition")
            return {}
        found = parse_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        problems.append(f"{label}: {path} is not readable JSON ({exc})")
        return {}
    if not isinstance(found, dict):
        problems.append(f"{label}: {path} holds no JSON object")
        return {}
    metrics = {name: value for name, value in found.items() if METRIC_NAME.fullmatch(name)
               and finite_number(value)}
    if len(metrics) != len(found):
        problems.append(f"{label}: {path}: only finite numbers under lowercase names are kept")
    return metrics


def timed_repetitions(args, cwd, log, lock_fd, metrics, samples, problems, extra_env=None, pass_fds=()):
    """Run the command --warmup times untimed, then --repeat times timed; stop at the first
    repetition that fails or times out. Returns (exit code, timed out) of the last one."""
    exit_code, timed_out = 0, False
    for index in range(args.warmup + args.repeat):
        timed = index >= args.warmup
        label = f"repetition {index - args.warmup + 1}" if timed else f"warm-up {index + 1}"
        log.write(f"\n--- feature-verify {label} ---\n".encode())
        log.flush()
        state_known = True
        try:
            target_before = file_target(metrics) if metrics else None
            state_before = file_state(target_before) if metrics else None
        except OSError as exc:
            # A previous repetition may have made the metrics path unreadable. Keep its
            # completed samples, but do not accept metrics without a before snapshot,
            # even if the next execution repairs the path.
            problems.append(f"{label}: cannot inspect {metrics} before execution ({exc})")
            state_before, target_before, state_known = None, None, False
        # The file system's clock, as for JUnit and --output: a mount whose clock lags the host's
        # must not make the command's own numbers look written before this repetition.
        since, usage = time.time(), {}
        if lock_fd is not None:
            since = min(since, filesystem_now(lock_fd))
        exit_code, timed_out = execute(args.command, cwd, log, args.timeout, lock_fd, usage,
                                       extra_env=extra_env, pass_fds=pass_fds)
        if timed_out:
            break
        if timed:
            sample = {"exit_code": exit_code, **usage}
            if metrics and exit_code == 0:
                until = time.time()
                if lock_fd is not None:
                    until = max(until, filesystem_now(lock_fd))
                sample["metrics"] = (read_metrics(metrics, state_before, since, problems, label, until, target_before)
                                     if state_known else {})
            samples.append(sample)
        if exit_code != 0:
            break
    return exit_code, timed_out


def mutation_outside_feature(cwd, meta, mutation):
    """Why a mutation does not break the feature alone, or None. It may change only the files the
    pinned change itself modified (`git diff <base> <head>`), test code excepted: which files a
    test command reads cannot be told from the command (an inherited $RUNNER, a script calling
    another), but the feature's own files are known. Without a pinned base, or for a change that
    only adds tests, no file is known to be the feature, so a mutant run proves nothing."""
    if "base" not in meta:
        return "no feature files: no base is pinned (run record.py init --base <the commit before the feature> in a new output directory)"
    feature = {name for name in feature_files(cwd, meta["base"], meta["head"]) if not is_test_path(name)}
    if not feature:
        return ("no feature files: every file the pinned change modifies is test code or test "
                "infrastructure; name the criterion in limitations with why no test could be falsified")
    for path in sorted(diff_paths(mutation)):
        if path == OPAQUE_SUBMODULE_CHANGE:
            return "a submodule's commit"
        if is_test_path(path):
            return f"{path} (test code)"
        if path not in feature:
            return f"{path} (not part of the feature)"
    return None


def base_changes_problem(cwd, meta, overlay, required=(), found=None, require_head_tests=False):
    """Why a base checkout is more than the old code with the new tests overlaid, or None. Every
    change must be a test file (or test infrastructure) whose content is exactly its version at
    the pinned head: a runner rewritten to fail, or code edited by hand, shows nothing about the
    feature. For a test run, every test/support file changed by the pinned change must be
    brought to head's version, including additions and removals. Looking only at work-tree
    changes would accept an untouched old test whose assertion head has since weakened.
    Probe runs do not execute head's tests and keep the base checkout rule alone."""
    top = Path(git(cwd, "rev-parse", "--show-toplevel"))
    # A submodule moved to another commit is listed; files inside one are left to dirty_reason below.
    changed = [name for name in git(cwd, "diff", "--name-only", "-z", "--no-renames", "--ignore-submodules=untracked",
                                    "HEAD", "--").split("\0") if name]
    added = [name for name in git(cwd, "ls-files", "-z", "--others", "--exclude-per-directory=.gitignore",
                                  "--full-name", "--", ":/").split("\0") if name and not workstation_file(name)]
    # A file the change adds or modifies that the base's own rules ignore is still a copy to check.
    tracked = set(git(cwd, "ls-files", "-z", "--full-name", "--", ":/").split("\0"))
    changes_at_head = [name for name in git(cwd, "diff", "--name-only", "-z", "--no-renames",
                                            meta["base"], meta["head"], "--").split("\0") if name]
    hidden = [name for name in changes_at_head if name not in tracked and os.path.lexists(top / name)]
    head_tests = [name for name in changes_at_head if require_head_tests and is_test_path(name)
                  and not SETUP_NAME.match(PurePosixPath(name).name)]
    # The overlay is excused by its own name only (it is named without symlinks): never a copy
    # found before the run (REQUIRED, which must still be there, unchanged), nor a link to it.
    overlaid = {Path(os.path.abspath(path)) for path in overlay}
    names = [name for name in dict.fromkeys([*changed, *added, *hidden])
             if Path(os.path.abspath(top / name)) not in overlaid]
    names = list(dict.fromkeys([*names, *required, *head_tests]))
    wanted, required_tests = set(names), set(head_tests)
    if found is not None:
        found.extend(names)                                 # FOUND gets them, for the check after
    file_mode = bool(names) and git(cwd, "config", "--bool", "--default", "true", "core.fileMode") == "true"
    head = {}
    for entry in git(cwd, "ls-tree", "-r", "-t", "-z", "--full-tree", meta["head"]).split("\0") if names else ():
        info, _, name = entry.partition("\t")
        if name in wanted:
            head[name] = info.split()
    # One snapshot for the whole batch, including repositories with many filtered test files.
    with contextlib.ExitStack() as stack:
        attributes = stack.enter_context(pinned_attributes(top, meta["head"])) if names else None
        read_blob = stack.enter_context(git_blob_reader(top)) if names else None
        for name in names:
            path = top / name
            if not is_test_path(name):
                return f"{name} is not test code (a leftover from an earlier run is deleted first)"
            if SETUP_NAME.match(PurePosixPath(name).name):
                return (f"{name} sets up how tests run, which stays base's own (only the e2e overlay is "
                        "named with --overlay)")
            if name in head and head[name][1] == "tree":
                # A removed test/support file may now be the parent of head's new tests.
                # Only that pinned directory replaces it; each copied descendant is still
                # checked separately, including hidden additions and required head tests.
                if path.is_symlink() or not path.is_dir():
                    return f"{name} is removed or not a directory at the pinned head"
                continue
            if name in required_tests and name not in head:
                if os.path.lexists(path):
                    return f"{name} was deleted at the pinned head; remove the old test copy"
                continue
            problem = head_test_copy_problem(top, meta["head"], name, head.get(name), file_mode,
                                             attributes, read_blob)
            if problem:
                return problem
    # Anything else the copied tests could hide behind (an untracked .gitignore beside them, a file
    # inside a submodule) is judged as a head run's checkout is.
    besides = dirty_reason(cwd, [*overlay, *(top / name for name in names)], tracked=False)
    if besides:
        return besides
    return None


def head_test_copy_problem(top, head, name, entry, file_mode, attributes=None, read_blob=None):
    """A test copy is a regular head file with the same bytes and tracked executable bit."""
    if not entry or entry[1] != "blob":
        return f"{name} is not a file at the pinned head (tests inside a submodule cannot be overlaid)"
    if entry[0] not in ("100644", "100755"):
        return f"{name} is not a regular file at the pinned head"
    path = top / name
    if path.is_symlink() or not path.is_file():
        return f"{name} is removed or not a regular file"
    if file_mode and (entry[0] == "100755") != bool(path.stat().st_mode & 0o100):
        return f"{name} differs from its version at the pinned head in its executable bit"
    # Compare the bytes actually read, allowing head's checkout conversion but not an arbitrary
    # clean filter that drops changed bytes and makes them hash alike.
    blob = read_blob(entry[2]) if read_blob is not None else None
    if not checked_out_copy(top, head, name, attributes, blob):
        return f"{name} differs from its version at the pinned head"
    return None


def reported_base_test_problem(cwd, meta, results, command, cwd_in_repo):
    """JUnit or the command can identify a changed test outside filename conventions.

    Such a source is not automatically allowed as an overlay: if base ran another version,
    retain the run and its JUnit, but do not use that result as a before or counterexample."""
    top = Path(git(cwd, "rev-parse", "--show-toplevel")).resolve()
    changed = [name for name in git(cwd, "diff", "--name-only", "-z", "--no-renames", meta["base"],
                                    meta["head"], "--").split("\0")
               if name and not is_test_path(name) and not SETUP_NAME.match(PurePosixPath(name).name)]
    if not changed:
        return None
    named = set(runner_paths(changed, command, cwd_in_repo))
    seen, resolved = set(), {}
    for case in results["cases"]:
        file = case.get("file", "")
        classname = case.get("classname", "")
        # A suite can report thousands of cases from the same source. Only these
        # two fields identify its test code; names and outcomes do not affect it.
        identity = (file, classname)
        if identity in seen:
            continue
        seen.add(identity)
        files = {file}
        if "/" in classname or re.search(r"\.(?:[cm]?[jt]sx?|py|rb)$", classname):
            files.add(classname)
        # Reporters use both repository-relative and command-relative file paths, or absolute
        # paths. Normalize the latter two as well; keep the original for root-relative reporters.
        # Reuse only within this capture check: a later check must resolve symlinks again.
        for name in tuple(files):
            if name:
                if name not in resolved:
                    resolved[name] = None
                    with contextlib.suppress(ValueError, OSError, RuntimeError):
                        resolved[name] = (cwd / name).resolve().relative_to(top).as_posix()
                if resolved[name] is not None:
                    files.add(resolved[name])
        named.update(name for name in changed
                     if any(mutates_test(file, classname, [name]) for file in files))
    if not named:
        return None
    entries = {}
    for entry in git(cwd, "ls-tree", "-r", "-z", "--full-tree", meta["head"]).split("\0"):
        info, _, name = entry.partition("\t")
        if name in named:
            entries[name] = info.split()
    file_mode = git(cwd, "config", "--bool", "--default", "true", "core.fileMode") == "true"
    with pinned_attributes(top, meta["head"]) as attributes, git_blob_reader(top) as read_blob:
        for name in sorted(named):
            problem = head_test_copy_problem(top, meta["head"], name, entries.get(name), file_mode,
                                             attributes, read_blob)
            if problem:
                return f"the base run used a different reported test: {problem}"
    return None


@contextlib.contextmanager
def git_blob_reader(repo):
    """Read raw blobs through one Git 2.30-compatible process for this check only.

    Request full object IDs from ls-tree, never paths (which can contain newlines).
    Read each response before sending the next request so neither pipe can fill
    while we write, and retain at most one blob rather than the whole test suite.
    Keep stderr off a pipe too: a corrupt object can produce diagnostics while
    stdout is being read. Early refusals and exceptions must reap the process.
    """
    env = git_env()
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(["git", *GIT_ISOLATION, "-C", str(repo), "cat-file", "--batch"],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, env=env)
        except OSError as exc:
            raise RecordError(f"cannot run git: {exc}", code=2) from exc

        def failure(detail):
            if process.poll() is None:
                process.kill()
            process.wait()
            errors.seek(0)
            diagnostic = errors.read().decode(errors="replace").strip()
            return RecordError(f"git cat-file --batch failed in {repo}: {detail}"
                               + (f": {diagnostic}" if diagnostic else ""), code=2)

        def read_blob(oid):
            if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", oid):
                raise failure("invalid blob object ID")
            try:
                process.stdin.write(oid.encode("ascii") + b"\n")
                process.stdin.flush()
                header = process.stdout.readline(256)
                fields = header.split()
                if (not header.endswith(b"\n") or len(fields) != 3
                        or fields[0] != oid.encode("ascii") or fields[1] != b"blob"
                        or not fields[2].isdigit()):
                    raise failure(f"invalid blob response for {oid}")
                size = int(fields[2])
                content = process.stdout.read(size)
                if len(content) != size or process.stdout.read(1) != b"\n":
                    raise failure(f"incomplete blob response for {oid}")
                return content
            except OSError as exc:
                raise failure(str(exc)) from exc

        try:
            yield read_blob
            try:
                process.stdin.close()
            except OSError as exc:
                raise failure(str(exc)) from exc
            if process.wait():
                raise failure("reader exited unsuccessfully")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            for stream in (process.stdin, process.stdout):
                with contextlib.suppress(OSError):
                    stream.close()


def checked_out_copy(top, head, name, attributes=None, blob=None):
    """True for head's blob or its checkout bytes under head's own pinned attributes."""
    work = (top / name).read_bytes()
    if blob is None:
        blob = git_bytes(top, "cat-file", "blob", f"{head}:{name}")
    if work == blob:
        return True
    if attributes is not None:
        return work == attributes.bytes("cat-file", "--filters", f"{head}:{name}")
    with pinned_attributes(top, head) as attributes:
        return work == attributes.bytes("cat-file", "--filters", f"{head}:{name}")


def feature_files(cwd, base, head, prefix=""):
    """The files the change base..head modifies. A submodule it moves stands for the files changed
    between its two commits inside it, recursively (all of them when the change adds it, BASE
    None); when those commits are not available, for none, so no file inside counts as the feature."""
    if base:
        # :old-mode new-mode old-id new-id status NUL path NUL
        fields = git(cwd, "diff", "--raw", "-z", "--no-renames", "--no-abbrev", "--ignore-submodules=none",
                     base, head, "--").split("\0")
        # A submodule that replaced a file or directory (old mode not 160000) is new: no old commit.
        entries = [(info.split()[1], info.split()[2] if info.split()[0] == ":160000" else None, info.split()[3], name)
                   for info, name in zip(fields[0::2], fields[1::2]) if info.startswith(":")]
    else:
        # mode type id TAB path NUL
        entries = [(info.split()[0], None, info.split()[2], name) for info, _, name in
                   (entry.partition("\t") for entry in git(cwd, "ls-tree", "-r", "-z", head).split("\0") if entry)]
    files = set()
    for mode, old, new, name in entries:
        if mode != "160000":
            files.add(prefix + name)
            continue
        old = None if not old or set(old) == {"0"} else old
        try:
            files |= feature_files(Path(git(cwd, "rev-parse", "--show-toplevel")) / name, old, new, f"{prefix}{name}/")
        except RecordError:
            continue
    return files


def snapshot(source, destination):
    """Copy before taking the record lock; parsing and hashing use these same bytes."""
    before = file_state(source)
    if before is None:
        raise RecordError(f"{source}: not a regular file")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    if file_state(source) != before:
        raise RecordError(f"{source}: changed while being captured")
    return destination


def scenario_path(cwd, name, directories=None):
    """Resolve a canonical checkout-relative path without following any symlink.

    A manifest may refer only to the explicitly collected directories. This also
    gives capture a complete pre-run snapshot, so a recent, unchanged attachment
    cannot be borrowed from an earlier attempt.
    """
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise RecordError("scenario evidence needs a canonical relative path")
    relative = PurePosixPath(name)
    if relative.is_absolute() or ".." in relative.parts or relative.as_posix() != name:
        raise RecordError(f"{name}: scenario evidence must be a canonical relative path inside the checkout")
    path = cwd / name
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError) as exc:
        raise RecordError(f"{name}: cannot resolve scenario evidence without symlinks ({exc})") from exc
    if resolved != path or path == cwd or cwd not in path.parents:
        raise RecordError(f"{name}: scenario evidence must stay inside the checkout without symlinks")
    if directories is not None and not any(directory in path.parents for directory in directories):
        raise RecordError(f"{name}: scenario evidence must be inside a --collect directory")
    return path


def scenario_file_states(directories):
    """All regular result files, including DB JSON that ordinary media collection skips."""
    states = {}
    def report_error(error):
        if not isinstance(error, FileNotFoundError):
            raise error
    for directory in directories:
        for parent, children, files in os.walk(directory, followlinks=False, onerror=report_error):
            children[:] = sorted(child for child in children if not (Path(parent) / child).is_symlink())
            for name in sorted(files):
                path = Path(parent) / name
                state = file_state(path)
                if state is not None:
                    states[path] = state
    return states


def merge_attachments(media, attachments, scenario_kinds):
    """Use the manifest's frozen copies, preserving remove-then-append order.

    Each source replaces collected paths whose absolute spelling equals it,
    without following symlinks. Replacements follow attachment order, with the
    last matching copy winning. A relative source is not made absolute for that
    comparison, though a later absolute source may replace it.
    """
    if not attachments:
        return media
    if len(attachments) == 1:
        source, frozen = attachments[0]
        scenario_kinds[source] = MEDIA_SUFFIXES.get(source.suffix.lower(), "other")
        if not media:
            return [attachments[0]]
        source_key = str(source)
        media = [(path, kept) for path, kept in media if os.path.abspath(path) != source_key]
        media.append((source, frozen))
        return media
    # Walk backwards to keep only attachments no later source would replace.
    # The source set then filters ordinary collection once, instead of once per
    # attachment. Keep their tuples too; no frozen file or provenance is changed.
    # POSIX abspath already normalizes the left-hand spelling. String keys avoid
    # rebuilding Paths while preserving relative sources and leading // roots.
    later, retained = set(), []
    for item in reversed(attachments):
        source = item[0]
        if os.path.abspath(source) not in later:
            retained.append(item)
        later.add(str(source))
    media = [item for item in media if os.path.abspath(item[0]) not in later]
    media.extend(reversed(retained))
    for source, _ in attachments:
        scenario_kinds[source] = MEDIA_SUFFIXES.get(source.suffix.lower(), "other")
    return media


def capture_scenario(path, plan, token, cwd, directories, before, wall, ended, scratch):
    """Freeze test-written results and every referenced file before locking the record.

    Keep the raw manifest even when its structure or attachments are unusable;
    callers record the failure rather than erasing an already executed run.
    """
    from scenarios import validate_manifest
    raw, manifest, attachments = None, None, []
    try:
        # The command may replace a parent after the initial path validation.
        scenario_path(cwd, path.relative_to(cwd).as_posix())
        state = file_state(path)
        if state is None or state == before.get(path) or not wall - 1 <= state[3] / 1e9 <= ended + 1:
            raise RecordError(f"{path}: scenario results were not written by this run")
        if state[2] > SCENARIO_BYTES:
            raise RecordError(f"{path}: scenario results exceed {SCENARIO_BYTES} bytes")
        raw = snapshot(path, scratch / "scenario" / "source.json")
        manifest = parse_json(raw.read_text(encoding="utf-8"))
        validate_manifest(manifest, plan)
        if manifest["use_case"] != plan["id"] or manifest["run_token"] != token:
            raise RecordError("scenario results do not identify this use case and recorder-issued run token")
        names = set()
        for checkpoint in manifest["checkpoints"]:
            names.update(checkpoint.get("evidence", []))
            if checkpoint.get("video"):
                names.add(checkpoint["video"]["path"])
        names.update(step["screenshot"] for step in manifest.get("steps", []) if "screenshot" in step)
        for index, name in enumerate(sorted(names)):
            source = scenario_path(cwd, name, directories)
            if source == path:
                raise RecordError("scenario results cannot cite themselves as checkpoint evidence")
            state = file_state(source)
            if state is None or state == before.get(source) or not wall - 1 <= state[3] / 1e9 <= ended + 1:
                raise RecordError(f"{name}: scenario attachment was not written by this run")
            frozen = snapshot(source, scratch / "scenario" / str(index) / source.name)
            attachments.append((source, frozen))
        return raw, manifest, attachments, None
    except (RecordError, OSError, ValueError, RuntimeError) as exc:
        return raw, None, attachments, str(exc)


def register_scenario(out, record, run, plan, token, raw, manifest, collected, problem, scratch, origin, allocator=None):
    """Only the recorder translates manifest paths into run-owned artifact IDs."""
    from scenarios import plan_digest, validate_manifest
    details = {"use_case": plan["id"], "run_token": token, "plan_sha256": plan_digest(plan)}
    run["scenario"] = details
    if raw is not None:
        details["source_artifact"] = register_artifact(
            out, record, raw, "other", allocator=allocator, run=run["id"], commit=run["commit"], origin=str(origin))["id"]
    if manifest is not None and not problem:
        try:
            by_origin = {art.get("origin"): art for art in collected}
            normalized = copy.deepcopy(manifest)
            for checkpoint in normalized["checkpoints"]:
                checkpoint["evidence"] = [by_origin[str(Path(run["cwd"]) / name)]["id"]
                                          for name in checkpoint.get("evidence", [])]
                if checkpoint.get("video"):
                    clip = checkpoint["video"]
                    art = by_origin[str(Path(run["cwd"]) / clip.pop("path"))]
                    if art["kind"] != "video":
                        raise RecordError(f"{checkpoint['id']}: video does not name a captured video")
                    clip["artifact"] = art["id"]
            for index, step in enumerate(normalized.get("steps", []), 1):
                if "screenshot" in step:
                    art = by_origin[str(Path(run["cwd"]) / step["screenshot"])]
                    if art["kind"] != "screenshot":
                        raise RecordError(f"step {index}: screenshot does not name a captured image")
                    step["screenshot"] = art["id"]
            validate_manifest(normalized, plan, normalized=True)
            kept = scratch / "scenario" / "manifest.json"
            kept.write_text(json.dumps(normalized, ensure_ascii=False, sort_keys=True),
                            encoding="utf-8", errors="backslashreplace")
            artifact = register_artifact(out, record, kept, "other", allocator=allocator, run=run["id"],
                                         commit=run["commit"], origin="scenario-manifest.json")
            details.update(manifest=normalized, manifest_artifact=artifact["id"])
        except (RecordError, KeyError, OSError, ValueError) as exc:
            problem = f"cannot bind scenario evidence to this run: {exc}"
    if problem:
        run["scenario_problem"] = problem
    return problem


def capture_demo(path, plans, token, cwd, directories, before, wall, ended, scratch):
    """Freeze the demo manifest and its one continuous recording, as capture_scenario does for an attempt."""
    from scenarios import validate_demo_manifest
    raw, manifest, attachments = None, None, []
    try:
        scenario_path(cwd, path.relative_to(cwd).as_posix())
        state = file_state(path)
        if state is None or state == before.get(path) or not wall - 1 <= state[3] / 1e9 <= ended + 1:
            raise RecordError(f"{path}: demo results were not written by this run")
        if state[2] > SCENARIO_BYTES:
            raise RecordError(f"{path}: demo results exceed {SCENARIO_BYTES} bytes")
        raw = snapshot(path, scratch / "demo" / "source.json")
        manifest = parse_json(raw.read_text(encoding="utf-8"))
        validate_demo_manifest(manifest, plans)
        if manifest["run_token"] != token:
            raise RecordError("demo results do not repeat this run's recorder-issued run token")
        source = scenario_path(cwd, manifest["video"], directories)
        if source == path:
            raise RecordError("demo results cannot cite themselves as the recording")
        state = file_state(source)
        if state is None or state == before.get(source) or not wall - 1 <= state[3] / 1e9 <= ended + 1:
            raise RecordError(f"{manifest['video']}: demo recording was not written by this run")
        attachments.append((source, snapshot(source, scratch / "demo" / "video" / source.name)))
        return raw, manifest, attachments, None
    except (RecordError, OSError, ValueError, RuntimeError) as exc:
        return raw, None, attachments, str(exc)


def register_demo(out, record, run, raw, manifest, collected, problem, scratch, origin, token, allocator=None):
    """Bind the demo manifest's recording to this run's artifact, like register_scenario."""
    from scenarios import plans_digest, validate_demo_manifest
    details = {"run_token": token, "plans_sha256": plans_digest(record.get("use_cases", []))}
    run["demo"] = details
    if raw is not None:
        details["source_artifact"] = register_artifact(
            out, record, raw, "other", allocator=allocator, run=run["id"], commit=run["commit"], origin=str(origin))["id"]
    if manifest is not None and not problem:
        try:
            by_origin = {art.get("origin"): art for art in collected}
            normalized = copy.deepcopy(manifest)
            art = by_origin[str(Path(run["cwd"]) / normalized["video"])]
            if art["kind"] != "video":
                raise RecordError("video does not name a captured video")
            normalized["video"] = art["id"]
            validate_demo_manifest(normalized, record.get("use_cases", []), normalized=True)
            kept = scratch / "demo" / "manifest.json"
            kept.write_text(json.dumps(normalized, ensure_ascii=False, sort_keys=True),
                            encoding="utf-8", errors="backslashreplace")
            artifact = register_artifact(out, record, kept, "other", allocator=allocator, run=run["id"],
                                         commit=run["commit"], origin="demo-manifest.json")
            details.update(manifest=normalized, manifest_artifact=artifact["id"])
        except (RecordError, KeyError, OSError, ValueError) as exc:
            problem = f"cannot bind the demo recording to this run: {exc}"
    if problem:
        run["demo_problem"] = problem
    return problem


def check_capture_storage(out, args):
    """Refuse known storage failures before executing a command whose results could be lost.

    Probe every kind this invocation may register: a JUnit file may need a path
    snapshot, and collection may discover any supported media kind. The check
    cannot reserve future disk space or prevent later permission/path changes.
    """
    kinds = {"log"}
    if args.junit:
        kinds.update(("junit", "other"))
    if (args.level == PERF_LEVEL or args.overlay or args.label == "mutant" or args.proof_report
            or args.scenario_results or args.demo_results or args.demo_spec or args.video_spec):
        kinds.add("other")
    if args.output:
        kinds.add("output")
    if args.collect:
        kinds.update(MEDIA_SUFFIXES.values())
    created = []
    try:
        evidence = out / "evidence"
        if evidence.is_symlink() or not evidence.is_dir():
            raise RecordError(f"{evidence}: expected an evidence directory without symlinks")
        # Saving verification.json needs a writable output root as well.
        directories = [out, evidence]
        for kind in sorted(kinds):
            directory = safe_artifact_path(out, f"evidence/{kind}/.capture-preflight").parent
            if not directory.exists():
                directory.mkdir()
                created.append(directory)
            directories.append(directory)
        for directory in directories:
            with tempfile.TemporaryFile(dir=directory) as probe:
                probe.write(b"capture storage check\n")
                probe.flush()
                os.fsync(probe.fileno())
    except (OSError, RecordError) as exc:
        raise RecordError(f"{out}: cannot write evidence ({exc}); command was not started", code=2) from exc
    finally:
        # Preflight adds no evidence or permanent directories, including on refusal.
        for directory in reversed(created):
            with contextlib.suppress(OSError):
                directory.rmdir()


def capture(args):
    if args.rehearse:
        return rehearse(args)
    ports = normalize_port_names(getattr(args, "port", ()))
    # A thread wait (the perf timer) cannot take more than TIMEOUT_MAX; refuse it before anything runs.
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= threading.TIMEOUT_MAX:
        raise RecordError(f"--timeout must be a number greater than zero and at most {threading.TIMEOUT_MAX:g} seconds")
    if not args.command:
        raise RecordError("no command given; put it after `--`")
    if bool(args.use_case) != bool(args.scenario_results):
        raise RecordError("--use-case and --scenario-results must be supplied together")
    if args.use_case and args.level != "e2e":
        raise RecordError("--use-case and --scenario-results belong to an e2e run")
    if args.demo_results and (args.use_case or args.level != "e2e" or args.label != "head"):
        raise RecordError("--demo-results belongs to a head e2e run without --use-case: a demo run records every "
                          "use case in one continuous recording")
    if args.demo_spec and not args.demo_results:
        raise RecordError("--demo-spec belongs to a demo run (--demo-results); a use-case attempt names "
                          "its untracked spec with --video-spec")
    if args.video_spec and not args.use_case:
        raise RecordError("--video-spec belongs to a use-case attempt (--use-case and --scenario-results)")
    probe = args.level in PROBE_LEVELS
    if not args.junit and not probe:
        raise RecordError("--junit PATH is required: a run whose results cannot be read counts for nothing, and a "
                          "head run without them keeps its level from ok in this output directory")
    if probe and (args.junit or args.label == "mutant"):
        raise RecordError(f"a {args.level} run times or records a probe at head and at base: it takes no --junit "
                          "and has no mutant label")
    if args.proof_report and args.level != "unit":
        raise RecordError("--proof-report belongs to a unit run of a proof checker (--level unit)")
    if args.output and args.level != "output":
        raise RecordError("--output belongs to an output run (--level output)")
    if args.level != PERF_LEVEL and (args.repeat is not None or args.warmup is not None or args.metrics):
        raise RecordError("--repeat, --warmup and --metrics belong to a perf run (--level perf)")
    if args.level == PERF_LEVEL:
        args.repeat = 5 if args.repeat is None else args.repeat
        args.warmup = 1 if args.warmup is None else args.warmup
        if args.repeat < 1 or args.warmup < 0:
            raise RecordError("--repeat must be at least 1 and --warmup at least 0")
    out = Path(args.out)
    initial = load(out)
    meta = initial["meta"]
    if meta.get("require_use_cases") and args.level == "e2e" and not (args.use_case or args.demo_results):
        raise RecordError("this record requires --use-case and --scenario-results (or --demo-results) for every e2e run")
    if args.demo_results and not initial.get("use_cases"):
        raise RecordError("--demo-results records planned use cases; merge their plans first")
    args.demo_plans = initial.get("use_cases", [])
    args.scenario_plan = None
    if args.use_case:
        args.scenario_plan = next((plan for plan in initial.get("use_cases", [])
                                   if plan["id"] == args.use_case), None)
        if args.scenario_plan is None:
            raise RecordError(f"{args.use_case}: merge its use-case plan before running it")
    cwd = Path(args.cwd or meta["repo"]).resolve()
    for name in (args.scenario_results, args.demo_results):
        if name:
            scenario_path(cwd, name)
    # The command's results are lost if they cannot be written, so find that out before running it.
    with locked(out):
        check_capture_storage(out, args)
    with capture_lock(cwd, args.timeout) as lock_fd:
        checkout = Path(git(cwd, "rev-parse", "--show-toplevel")).resolve()
        with isolated_environment(checkout, ports) as environment:
            return capture_in_checkout(args, out, meta, cwd, checkout, lock_fd, environment)


def untracked_input(args, meta, cwd, given, path, flag, what, how=None):
    """Check an untracked file a run uses on purpose (FLAG GIVEN): named without symlinks, neither
    tracked nor committed at the pinned head, and (with HOW) named by the command itself."""
    # Spelled without symlinks, so the name checked against git is the file the command reads.
    if Path(os.path.abspath(cwd / given)) != path:
        raise RecordError(f"{given}: {flag} must name its file without symlinks")
    # A new, untracked file: excusing a tracked one would excuse its edits.
    if path.exists() and git(cwd, "ls-files", "-z", "--", str(path)):
        raise RecordError(f"{given} is tracked; {flag} names an untracked {what}, and a "
                          "tracked one is used as committed")
    # ...nor one the pinned head commits (untracked in a base worktree): that file is head's.
    top = Path(git(cwd, "rev-parse", "--show-toplevel")).resolve()
    with contextlib.suppress(ValueError):
        name = path.relative_to(top).as_posix()
        if git(top, "ls-tree", "-z", "--name-only", meta["head"], "--", name):
            raise RecordError(f"{given} is committed at the pinned head; {flag} names a new, untracked {what}")
    # The command must load the file, so the exemption covers what the run actually reads:
    # an argument (or the value of --opt=VALUE) that resolves to this exact file.
    if how is None:
        return
    candidates = [part for arg in args.command for part in (arg, arg.partition("=")[2]) if part]
    if not any((cwd / candidate).resolve() == path for candidate in candidates):
        raise RecordError(f"{given}: the command does not name this {how}")


def untracked_specs(args, meta, cwd, checkout_top, given_paths, flag, kind):
    """The resolved files of a repeatable FLAG: the untracked spec the command runs, then its helpers."""
    paths = [(cwd / path).resolve() for path in given_paths]
    if len(set(paths)) != len(paths):
        raise RecordError(f"{flag} names each {kind} file once")
    for index, (path, given) in enumerate(zip(paths, given_paths)):
        if index == 0 and not OVERLAY_TEST_NAME.search(path.name):
            raise RecordError(f"{path.name}: the first {flag} names the {kind}'s test spec such as "
                              f"{kind}.spec.ts; its helpers follow")
        if not path.is_file():
            raise RecordError(f"{given}: {flag} names an existing file")
        if checkout_top not in path.parents:
            raise RecordError(f"{given}: {flag} names a file inside the checkout")
        untracked_input(args, meta, cwd, given, path, flag, f"{kind} file",
                        f"{kind} spec (pass {given} to the test runner)" if index == 0 else None)
    return paths


def check_video_files(paths):
    """A video run counts as evidence, so its untracked files cannot reconfigure the committed tests."""
    for path in paths:
        if SETUP_NAME.match(path.name) or path.name == "conftest.py":
            raise RecordError(f"{path.name}: --video-spec names a spec or its helper, not test configuration")
        if paths[0].parent not in path.parents:
            raise RecordError(f"{path}: a --video-spec helper stays in the spec's directory or below it")


def capture_in_checkout(args, out, meta, cwd, checkout_top, lock_fd=None, environment=None):
    overlay = [(cwd / path).resolve() for path in args.overlay]
    if len(overlay) > 1:
        raise RecordError("--overlay names one runner config; a second untracked file is an uncommitted change")
    for path, given in zip(overlay, args.overlay):
        # An overlay is a runner config; naming a test or source file would hide an uncommitted change.
        if not OVERLAY_NAME.fullmatch(path.name) or OVERLAY_TEST_NAME.search(path.name):
            raise RecordError(f"{path.name}: --overlay names a runner config such as playwright.verify.config.ts, "
                              "not a test or source file")
        untracked_input(args, meta, cwd, given, path, "--overlay", "runner config",
                        f"overlay (pass it as --config {given})")
    demo_spec = untracked_specs(args, meta, cwd, checkout_top, args.demo_spec, "--demo-spec", "demo")
    video_spec = untracked_specs(args, meta, cwd, checkout_top, args.video_spec, "--video-spec", "video")
    check_video_files(video_spec)
    excused = overlay + demo_spec + video_spec
    overlay_hashes = {str(path): sha256_file(path) for path in overlay}
    demo_spec_hashes = {str(path): sha256_file(path) for path in demo_spec}
    video_spec_hashes = {path.relative_to(checkout_top).as_posix(): sha256_file(path) for path in video_spec}
    if args.use_case:
        conflict = video_spec_conflict(load(Path(args.out))["runs"], args.use_case, video_spec_hashes)
        if conflict:
            raise RecordError(f"{conflict}; restore those files, or start over in a new output directory")
    # The demo spec is excused from the check so that any other uncommitted file still names itself.
    commit, dirty_before = git_commit(cwd), dirty_reason(cwd, excused)
    dirty = dirty_before is not None or bool(demo_spec)
    before_diff = git_tree_digest(cwd)
    if args.label != "base" and commit != meta["head"]:
        raise RecordError(f"{cwd} is at {commit[:12]}, not the pinned head {meta['head'][:12]}")
    if args.label == "base" and "base" not in meta:
        raise RecordError("no base is pinned; run record.py init --base <the commit before the feature> in a new output directory")
    if args.label == "base" and commit != meta["base"]:
        raise RecordError(f"{cwd} is at {commit[:12]}, not the pinned base; use a worktree at meta.base")
    copies = []
    if args.label == "base":
        changes = base_changes_problem(cwd, meta, excused, found=copies,
                                       require_head_tests=args.level not in PROBE_LEVELS)
        if changes:
            raise RecordError(f"a base run is the old code with the new tests copied from the pinned head, but "
                              f"{changes}; copy the tests from head unchanged (git checkout {meta['head'][:12]} -- "
                              "<test files>) and change nothing else")
    # A submodule's changes are spelled out file by file, so a test edited inside one is seen.
    mutation = tracked_diff(cwd) if args.label == "mutant" else ""
    if args.label == "mutant" and not mutation.strip():
        # An untracked file alone breaks nothing; the mutation is a change to tracked code, kept as evidence.
        raise RecordError(f"{cwd} has no tracked change; a mutant run needs the feature broken in this checkout first")
    cwd_in_repo = Path(os.path.relpath(cwd.resolve(), checkout_top)).as_posix()
    # A worktree inside the requester's checkout is an untracked directory there: later head runs
    # in it would be dirty.
    requester = (checkout_top if Path(meta["repo"]).resolve() == cwd
                 else Path(git(meta["repo"], "rev-parse", "--show-toplevel")).resolve())
    if args.label != "head" and (checkout_top == requester or requester in checkout_top.parents):
        where = "is" if checkout_top == requester else "is inside"
        raise RecordError(f"{cwd} {where} the requester's checkout; make the worktree outside it "
                          f"(git worktree add --detach <scratch>/{args.label} "
                          f"{(meta['head'] if args.label == 'mutant' else meta.get('base', ''))[:12]}) and pass --cwd")
    if args.label == "mutant":
        # The mutation is the whole change: a new conftest.py or runner beside it is not in the diff
        # the report keeps, and could make the test fail by itself.
        besides = dirty_reason(cwd, excused, tracked=False)
        if besides:
            raise RecordError(f"a mutant run changes tracked feature code only, but {besides}; remove it and capture again")
        outside = mutation_outside_feature(cwd, meta, mutation)
        runners = runner_paths(diff_paths(mutation), args.command, cwd_in_repo)
        if runners and not outside:
            outside = f"it changes {runners[0]}, which the command runs"
        if outside:
            raise RecordError(f"a mutant run cannot prove anything here: {outside}. Break only the feature's own "
                              "code, a file the change itself modified (git diff --name-only <base> <head>), "
                              "never tests or their runner")
    junit = (cwd / args.junit) if args.junit else None
    junit_target = file_target(junit) if junit else None
    before_junit = file_state(junit_target) if junit else None
    proof_report = (cwd / args.proof_report) if args.proof_report else None
    proof_target = file_target(proof_report) if proof_report else None
    before_proofs = file_state(proof_target) if proof_report else None
    directories = []
    for name in args.collect:
        directory = collection_directory(cwd / name)
        if directory != cwd and cwd not in directory.parents:
            raise RecordError(f"{directory}: --collect must stay inside the checkout without symlinks")
        if directory not in directories:
            directories.append(directory)
    before_media = {path: file_state(path) for directory in directories for path in media_files(directory)}
    scenario_directories = [directory.resolve() for directory in directories]
    scenario_source = scenario_path(cwd, args.scenario_results) if args.scenario_plan else None
    demo_source = scenario_path(cwd, args.demo_results) if args.demo_results else None
    before_scenario = scenario_file_states(scenario_directories) if scenario_source or demo_source else {}
    for source in (scenario_source, demo_source):
        if source:
            before_scenario[source] = file_state(source)
    scenario_token = secrets.token_hex(24) if scenario_source or demo_source else None
    extra_env = dict(environment.env) if environment is not None else {}
    pass_fds = environment.pass_fds if environment is not None else ()
    if scenario_source:
        extra_env.update(FEATURE_VERIFY_RUN_TOKEN=scenario_token, FEATURE_VERIFY_USE_CASE=args.use_case)
    elif demo_source:
        extra_env.update(FEATURE_VERIFY_RUN_TOKEN=scenario_token, FEATURE_VERIFY_DEMO="1")
    outputs = list(dict.fromkeys(cwd / name for name in args.output))
    output_targets = {path: file_target(path) for path in outputs}
    before_outputs = {path: file_state(target) for path, target in output_targets.items()}
    metrics = (cwd / args.metrics) if args.metrics else None
    started, wall, monotonic = utc_now(), time.time(), time.monotonic()
    if lock_fd is not None:
        wall = min(wall, filesystem_now(lock_fd))
    with tempfile.TemporaryDirectory() as scratch_name:
        scratch = Path(scratch_name)
        log_path = scratch / "output.log"
        frozen_overlay = [snapshot(path, scratch / "overlay" / path.name) for path in overlay]
        frozen_demo_spec = [snapshot(path, scratch / "demo-spec" / str(index) / path.name)
                            for index, path in enumerate(demo_spec)]
        frozen_video_spec = [snapshot(path, scratch / "video-spec" / str(index) / path.name)
                             for index, path in enumerate(video_spec)]
        if mutation:
            (scratch / "mutation.diff").write_text(mutation, encoding="utf-8", errors="surrogateescape")
        samples, capture_problems = [], []
        with log_path.open("wb") as log, live(out, args.level, args.label, args.command, args.use_case):
            if args.level == PERF_LEVEL:
                exit_code, timed_out = timed_repetitions(args, cwd, log, lock_fd, metrics, samples,
                                                         capture_problems, extra_env=extra_env, pass_fds=pass_fds)
            else:
                exit_code, timed_out = execute(args.command, cwd, log, args.timeout, lock_fd,
                                               extra_env=extra_env, pass_fds=pass_fds)
        ended = time.time()
        if lock_fd is not None:
            ended = max(ended, filesystem_now(lock_fd))
        duration = round(time.monotonic() - monotonic, 2)
        checkout_problem, dirty_after = None, None
        try:
            after_commit = git_commit(cwd)
            dirty_after = dirty_reason(cwd, excused)
            dirty = dirty or dirty_after is not None
            after_diff = git_tree_digest(cwd)
            after_overlays = {str(path): sha256_file(path) for path in overlay}
            after_demo_spec = {str(path): sha256_file(path) for path in demo_spec}
            after_video_spec = {path.relative_to(checkout_top).as_posix(): sha256_file(path) for path in video_spec}
            if (after_commit != commit or after_diff != before_diff or after_overlays != overlay_hashes
                    or after_demo_spec != demo_spec_hashes or after_video_spec != video_spec_hashes):
                checkout_problem = "checkout, overlay, demo spec or video spec changed while the command ran"
            # Copied tests are untracked, outside the tree digest: they are checked again as a whole.
            changes = (base_changes_problem(cwd, meta, excused, copies,
                                            require_head_tests=args.level not in PROBE_LEVELS)
                       if args.label == "base" else None)
            if changes and not checkout_problem:
                checkout_problem = f"the base checkout changed while the command ran: {changes}"
        except (RecordError, OSError) as exc:
            checkout_problem = f"cannot verify checkout after execution: {exc}"
        captured_junit, results, junit_problem = None, None, None
        junit_paths, junit_path_problem = {}, None
        if junit:
            try:
                if file_target(junit) != junit_target:
                    raise RecordError(f"{junit}: result parent changed while the command ran")
                state = file_state(junit)
                if state is None:
                    raise RecordError(f"{junit} was not created by this run (missing or not a regular file)")
                if state == before_junit:
                    raise RecordError(f"{junit} was not written by this run (unchanged)")
                if not wall - 1 <= state[3] / 1e9 <= ended + 1:
                    raise RecordError(f"{junit} was written at {state[3] / 1e9:.1f}, outside this run "
                                      f"({wall:.1f}-{ended:.1f})")
                captured_junit = snapshot(junit, scratch / "junit" / junit.name)
                results = parse_junit(captured_junit)
                junit_paths = capture_junit_paths(results, str(checkout_top), str(cwd))
                if any(path is None for path in junit_paths.values()):
                    junit_path_problem = ("a JUnit file identity could not be bound to the checkout; "
                                          "capture again with paths inside the checkout in a new output directory")
                    capture_problems.append(junit_path_problem)
            except (RecordError, OSError) as exc:
                junit_problem = str(exc)
        captured_proofs, proofs = None, None
        if proof_report:
            try:
                if file_target(proof_report) != proof_target:
                    raise RecordError(f"{proof_report}: result parent changed while the command ran")
                state = file_state(proof_report)
                if state is None or state == before_proofs or not wall - 1 <= state[3] / 1e9 <= ended + 1:
                    raise RecordError(f"{proof_report} was not written by this run")
                captured_proofs = snapshot(proof_report, scratch / "proofs" / proof_report.name)
                proofs = parse_proofs(captured_proofs)
            except (RecordError, OSError) as exc:
                captured_proofs, proofs = None, None
                capture_problems.append(f"proof report: {exc}")
        if args.label == "base" and results is not None and not checkout_problem:
            try:
                checkout_problem = reported_base_test_problem(cwd, meta, results, args.command, cwd_in_repo)
            except (RecordError, OSError) as exc:
                checkout_problem = f"cannot verify reported base tests: {exc}"
        media, seen = [], set()
        for index, path in enumerate(outputs):
            # Written by this run, as the JUnit file is: never a file left from before.
            try:
                if file_target(path) != output_targets[path]:
                    raise RecordError(f"{path}: result parent changed while the command ran")
                state = file_state(path)
                if state is None or state == before_outputs[path] or not wall - 1 <= state[3] / 1e9 <= ended + 1:
                    capture_problems.append(f"{path} was not written by this run")
                    continue
                # A file also under a --collect directory is registered once, as an output.
                seen.add(file_target(path))
                media.append((path, snapshot(path, scratch / "output" / str(index) / path.name)))
            except (RecordError, OSError) as exc:
                capture_problems.append(str(exc))
        for directory in directories:
            try:
                for path in fresh_files(directory, wall - 1, before_media, ended + 1):
                    if path in seen:
                        continue
                    seen.add(path)
                    try:
                        frozen = snapshot(path, scratch / "media" / str(len(media)) / path.name)
                        media.append((path, frozen))
                    except (RecordError, OSError) as exc:
                        capture_problems.append(str(exc))
            except (RecordError, OSError) as exc:
                # Collection failure must not erase a command that has already run.
                capture_problems.append(str(exc))
        scenario_raw, scenario_manifest, scenario_problem = None, None, None
        scenario_kinds = {}
        if scenario_source:
            scenario_raw, scenario_manifest, attachments, scenario_problem = capture_scenario(
                scenario_source, args.scenario_plan, scenario_token, cwd, scenario_directories,
                before_scenario, wall, ended, scratch)
            media = merge_attachments(media, attachments, scenario_kinds)
            if scenario_problem:
                capture_problems.append(scenario_problem)
        demo_raw, demo_manifest, demo_problem = None, None, None
        if demo_source:
            demo_raw, demo_manifest, attachments, demo_problem = capture_demo(
                demo_source, args.demo_plans, scenario_token, cwd, scenario_directories,
                before_scenario, wall, ended, scratch)
            media = merge_attachments(media, attachments, scenario_kinds)
            if demo_problem:
                capture_problems.append(demo_problem)
        with locked(out):
            record = load(out)
            with registering(out, record) as allocator:
                run_id = next_id("RUN", record["runs"])
                run = {"id": run_id, "level": args.level, "label": args.label, "command": args.command,
                       "cwd": str(cwd), "cwd_in_repo": cwd_in_repo, "commit": commit, "dirty": dirty,
                       "exit_code": exit_code,
                       "timed_out": timed_out, "started": started, "duration_s": duration}
                if environment is not None:
                    run["environment"] = environment.metadata
                if dirty:
                    run["dirty_reason"] = (dirty_before or dirty_after
                                           or (demo_spec_reason(demo_spec) if demo_spec else "checkout changed"))
                if demo_spec:
                    run["demo_spec"] = [str(path) for path in demo_spec]
                    run["demo_spec_sha256"] = demo_spec_hashes
                    run["demo_spec_artifacts"] = [
                        register_artifact(out, record, frozen, "other", allocator=allocator, run=run_id,
                                          commit=commit, origin=str(path))["id"]
                        for path, frozen in zip(demo_spec, frozen_demo_spec)]
                if video_spec:
                    run["video_spec"] = list(video_spec_hashes)
                    run["video_spec_sha256"] = video_spec_hashes
                    run["video_spec_artifacts"] = [
                        register_artifact(out, record, frozen, "other", allocator=allocator, run=run_id,
                                          commit=commit, origin=str(path))["id"]
                        for path, frozen in zip(video_spec, frozen_video_spec)]
                if overlay:
                    run["overlay"] = [str(path) for path in overlay]
                    run["overlay_sha256"] = overlay_hashes
                    run["overlay_artifact"] = register_artifact(out, record, frozen_overlay[0], "other",
                                                                allocator=allocator, run=run_id, commit=commit,
                                                                origin=str(overlay[0]))["id"]
                if mutation:
                    run["mutation"] = register_artifact(out, record, scratch / "mutation.diff", "other", allocator=allocator,
                                                        run=run_id, commit=commit, origin="mutation.diff")["id"]
                if checkout_problem:
                    run["checkout_problem"] = checkout_problem
                run["log"] = register_artifact(out, record, log_path, "log", allocator=allocator,
                                               run=run_id, commit=commit)["id"]
                if results is not None:
                    run["junit"] = results
                    run["junit_paths_version"] = 2
                if junit_problem:
                    run["junit_problem"] = junit_problem
                if captured_junit is not None:
                    run["junit_artifact"] = register_artifact(out, record, captured_junit, "junit", allocator=allocator,
                                                              run=run_id, commit=commit, origin=str(junit))["id"]
                if junit_paths:
                    kept = scratch / "junit-paths.json"
                    kept.write_text(json.dumps({"version": 2, "root": str(checkout_top), "cwd": str(cwd),
                                                "junit_sha256": sha256_file(captured_junit),
                                                "paths": junit_paths}), encoding="utf-8")
                    run["junit_paths_artifact"] = register_artifact(out, record, kept, "other", allocator=allocator,
                                                                    run=run_id, commit=commit,
                                                                    origin="junit-paths.json")["id"]
                if proofs is not None:
                    run["proofs"] = proofs
                    run["proofs_artifact"] = register_artifact(out, record, captured_proofs, "other",
                                                               allocator=allocator, run=run_id, commit=commit,
                                                               origin=str(proof_report))["id"]
                if args.level == PERF_LEVEL:
                    run.update(samples=samples, host=host(), warmup=args.warmup)
                    kept = scratch / "perf-samples.json"
                    kept.write_text(json.dumps({"samples": samples, "host": run["host"]}), encoding="utf-8")
                    run["samples_artifact"] = register_artifact(out, record, kept, "other", allocator=allocator,
                                                                run=run_id, commit=commit, origin="perf-samples.json")["id"]
                collected = []
                for path, frozen in media:
                    kind = ("output" if path in before_outputs else scenario_kinds[path]
                            if path in scenario_kinds else MEDIA_SUFFIXES[path.suffix.lower()])
                    try:
                        collected.append(register_artifact(out, record, frozen, kind, allocator=allocator,
                                                           run=run_id, commit=commit, origin=str(path)))
                    except RecordError as exc:
                        # One unregistrable file must not erase a command that has already run.
                        capture_problems.append(str(exc))
                if scenario_source:
                    scenario_problem = register_scenario(
                        out, record, run, args.scenario_plan, scenario_token, scenario_raw,
                        scenario_manifest, collected, scenario_problem, scratch, scenario_source, allocator=allocator)
                    if scenario_problem and scenario_problem not in capture_problems:
                        capture_problems.append(scenario_problem)
                if demo_source:
                    demo_problem = register_demo(out, record, run, demo_raw, demo_manifest, collected,
                                                 demo_problem, scratch, demo_source, scenario_token, allocator=allocator)
                    if demo_problem and demo_problem not in capture_problems:
                        capture_problems.append(demo_problem)
                if capture_problems:
                    run["capture_problems"] = capture_problems
                run["artifacts"] = [entry["id"] for entry in collected]
                record["runs"].append(run)
                save(out, record)
    summary = run.get("junit")
    timed = [sample["wall_s"] for sample in run.get("samples", [])]
    # A dirty head run is already left out of every check, so it cannot block a level.
    unusable = (run_problem(run, {}) or junit_path_problem
                if args.label == "head" and not run.get("dirty") else None)
    # File names, a dirty reason and a JUnit problem are the code under test's text: one line each.
    print(one_line(f"{run_id} {args.level}/{args.label} exit={exit_code} "
          + (f"tests={summary['tests']} passed={summary['passed']} failed={summary['failures']} "
             f"errors={summary['errors']} skipped={summary['skipped']}" if summary else
             f"samples={len(timed)} wall_s min={min(timed):.4g} max={max(timed):.4g}" if timed else
             "" if args.level in PROBE_LEVELS else f"no junit ({run.get('junit_problem', 'none given')})")
          + f" artifacts={len(collected)}"
          + (f" DEMO SPEC ({run['dirty_reason']})" if demo_spec_only(run) else
             f" DIRTY ({run['dirty_reason']}): this head run does not count"
             if run.get("dirty") and args.label == "head" else "")))
    # Which test attached each file (from the JUnit just captured), so citing a picture for a
    # criterion starts from the test that took it rather than from its file name.
    producers = produced_by({"runs": [run], "artifacts": collected + [
        art for art in record["artifacts"] if art["id"] == run.get("junit_artifact")]}) if collected else {}
    for entry in collected:
        tests = "; ".join(f"{p['test']} ({p['status']})" for p in producers.get(entry["id"], []))
        print("  " + one_line(f"{entry['id']} {entry['kind']} {entry.get('origin', '')}"
                              + (f" <- test {tests}" if tests else "")))
    for problem in run.get("capture_problems", []):
        print(f"  problem: {one_line(problem)}")
    scenario_gap = run.get("scenario_problem")
    if scenario_gap and args.label == "mutant":
        # Only head and base runs are use-case attempts: a mutant's own tests decide what it shows.
        print(f"  note: scenario ({one_line(scenario_gap)}): a mutant run is never a use-case attempt")
    code = run_outcome(args, run, unusable, junit_path_problem)
    if run.get("demo_problem"):
        print(f"UNUSABLE demo ({one_line(run['demo_problem'])}): demo_video.py cannot present this run")
        return 3
    if scenario_gap and args.label != "mutant":
        # After the run's own diagnosis, which still holds for its checks (a base that proves nothing).
        print(f"UNUSABLE scenario ({one_line(scenario_gap)}): this use-case attempt is incomplete")
        return 3
    if args.use_case and args.label != "mutant" and attempt_outcome(out, record, run, args.use_case):
        return 3
    return code


def attempt_outcome(out, record, run, use_case):
    """Judge the attempt just recorded as the gate will, printing why; true when it cannot count."""
    from scenarios import review_context
    # Only this run's evidence: hashing every earlier artifact again belongs to the gate.
    alone = {**record, "runs": [run], "artifacts": [art for art in record["artifacts"] if art.get("run") == run["id"]]}
    attempt = review_context(out, alone, use_case, run["id"], evaluation={})
    base = attempt["state"] == "before"
    for item in attempt["checkpoints"]:
        for note in item["problems"]:
            values = (f": actual {json.dumps(item['actual'], ensure_ascii=False, sort_keys=True)}, "
                      f"planned {json.dumps(item['expected'], ensure_ascii=False, sort_keys=True)}" if note == VALUE_MISMATCH else "")
            print(f"  {item['id']} ({item['criterion']}): {one_line(note + values)}")
    if base:
        unusable = not attempt["integrity_ok"] or not any(item.get("evidence_ok") for item in attempt["checkpoints"])
    else:
        unusable = attempt["status"] not in ("ok", "failed")
    if not (attempt["manifest"] or {}).get("steps"):
        print("  no screen-transition steps in the manifest: the gate requires them at head and at base "
              "(reference/cross-application.md, Record the screen transitions)")
    whole = [note for note in attempt["problems"] if not re.match(r"CP-\d+: ", note)]
    if unusable:
        print(f"UNUSABLE scenario ({one_line('; '.join(whole) or 'see the checkpoints above')}): this {run['label']} "
              f"use-case attempt does not count"
              + ("; capture it again" if base else ", and no later one replaces it in this output directory"))
    elif attempt["status"] == "failed":
        print(f"FAILED scenario ({', '.join(sorted(set(attempt['failed_criteria'])))}): the feature did not give the planned "
              "values, and this attempt is evidence of it")
    else:
        print(f"scenario {use_case}: usable {attempt['state']} attempt")
    return unusable


def rehearse(args):
    """Run the capture against a throwaway copy of the plan: same checks and diagnosis, nothing kept."""
    if not (args.use_case or args.demo_results) or args.label == "mutant":
        raise RecordError("--rehearse belongs to a head or base run with --use-case or --demo-results")
    record = load(Path(args.out))
    plan = {**{key: [] for key in ("runs", "artifacts", "limitations", "decisions", "next_steps")},
            **{key: record[key] for key in ("schema_version", "meta", "use_cases") if key in record},
            "criteria": [{key: value for key, value in criterion.items() if key not in ("checks", "observations")}
                         for criterion in record["criteria"]]}
    with tempfile.TemporaryDirectory(prefix="feature-verify-rehearsal-") as scratch:
        (Path(scratch) / "evidence").mkdir()
        save(Path(scratch), plan)
        args.out, args.rehearse = scratch, False
        code = capture(args)
    print("REHEARSAL: nothing above was recorded, and none of it can be cited; "
          + ("the harness is ready, run the same command without --rehearse" if not code else "fix the cause and rehearse again"))
    return code


def run_outcome(args, run, unusable, junit_path_problem):
    """The exit code of the recorded run by itself (0 it counts, 3 it cannot), printing why."""
    if unusable and args.level == "output":
        # An output level has no checks: only an observation citing this run's files is weak.
        print(f"UNUSABLE ({one_line(unusable)}): this output run cannot be cited; fix the cause and capture it again")
        return 3
    if unusable:
        # Every clean head run of a level counts against that level's checks (record-schema.md).
        print(f"UNUSABLE ({one_line(unusable)}): no {args.level} check can be ok in this output directory; fix the "
              "cause and start over in a new one (record-schema.md, Resolving violations)")
        return 3
    if args.label == "head" and run.get("dirty") and not demo_spec_only(run):
        return 3
    if args.level in PROBE_LEVELS:
        problem = run_problem(run, {}) if args.label != "head" else None
        if problem:
            print(f"UNUSABLE ({one_line(problem)}): this {args.label} run cannot be compared with head; fix the cause and "
                  "capture it again")
            return 3
        return 0
    problem = (run_problem(run, {}) or junit_path_problem) if args.label != "head" else None
    if args.label != "head" and not problem and not run["junit"]["failures"] + run["junit"]["errors"]:
        problem = "every case passed"
    if problem == "every case passed":
        what = ("the tests pass without the feature, so they do not depend on it. Try a mutant run"
                if args.label == "base" else "the mutation broke no test, so the tests do not catch it. Break "
                "the code the criterion is about")
        print(f"NO COUNTEREXAMPLE ({problem}): {what}, or name the criterion in limitations with why; never "
              "change tests or their runner to make a test fail")
        return 3
    if problem:
        print(f"NO COUNTEREXAMPLE ({one_line(problem)}): this {args.label} run cannot show a test failing; fix the "
              "cause and capture it again")
        return 3
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    command = argv[argv.index("--") + 1:] if "--" in argv else []
    options = argv[:argv.index("--")] if "--" in argv else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--level", choices=RUN_LEVELS, required=True)
    parser.add_argument("--label", choices=RUN_LABELS, required=True)
    parser.add_argument("--cwd")
    parser.add_argument("--junit")
    parser.add_argument("--proof-report", help="feature-verify-proofs/1 JSON a proof checker's unit run writes")
    parser.add_argument("--collect", action="append", default=[])
    parser.add_argument("--overlay", action="append", default=[])
    parser.add_argument("--demo-spec", action="append", default=[],
                        help="the untracked spec a demo run executes, then any untracked helper only it uses; "
                             "copied into the evidence, never committed")
    parser.add_argument("--video-spec", action="append", default=[],
                        help="the untracked spec that records a use-case attempt, then any untracked helper beside or "
                             "below it; copied into the evidence, never committed")
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--port", action="append", default=[], metavar="NAME",
                        help="lease a private loopback port as FEATURE_VERIFY_PORT_NAME / FEATURE_VERIFY_URL_NAME; "
                             "repeat for each service")
    parser.add_argument("--output", action="append", default=[])
    parser.add_argument("--repeat", type=int)
    parser.add_argument("--warmup", type=int)
    parser.add_argument("--metrics")
    parser.add_argument("--use-case", help="planned UC-NNN recorded by this e2e invocation")
    parser.add_argument("--scenario-results", help="fresh JSON results written by the use-case test")
    parser.add_argument("--rehearse", action="store_true",
                        help="try a use-case or demo command: the same checks and messages, nothing recorded")
    parser.add_argument("--demo-results", help="fresh JSON a demo run writes: one continuous recording of every "
                        "use case and where each checkpoint happens on it")
    args = parser.parse_args(options)
    args.command = command
    # A harness timeout or a closed terminal sends SIGTERM/SIGHUP: unwind like Ctrl-C, so the test's
    # process group is killed and nothing is half-registered.
    previous = {sig: signal.signal(sig, interrupted) for sig in (signal.SIGTERM, signal.SIGHUP)}
    previous[signal.SIGCHLD] = wait_for_own_children()
    try:
        code = capture(args)
    except RecordError as exc:
        print(f"{'unreadable' if exc.code == 2 else 'refused'}: {one_line(exc)}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {one_line(exc)}", file=sys.stderr)
        return 2
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return code


def interrupted(signum, frame):
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    sys.exit(main())
