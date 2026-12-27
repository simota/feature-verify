#!/usr/bin/env python3
"""Run every test that `unittest discover` finds, spread over several processes.

    python3 scripts/ci/run_tests.py [--jobs N] [--shuffle SEED] [--durations N] [--tests DIR] [NAME...]

Without NAME this is `python3 -m unittest discover -s tests -v` in parallel: the same tests, the
same outcome lines and failure reports, and exit code 1 for any failure. NAME narrows the run as
unittest does (`test_media`, `test_media.Dashboard`). The tests spend a fair part of their time
waiting (for disks, processes and deadlines they check), so `--jobs` defaults to one and a half
times the CPUs this process may use; `--jobs 1` runs them one after another. `--shuffle` runs them
in a random order that SEED repeats, `--durations` lists the N slowest.

Each worker process loads all tests and is handed one at a time, so a slow file does not hold up a
whole share of the run. The tests of a class with setUpClass (or a module with setUpModule) stay
together. Workers start without GIT_* variables. What a test prints is shown under its own outcome line. A worker that dies fails the
test it was running, and a new one goes on with the rest. No test result is stored between runs.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import queue
import random
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings

REPO = Path(__file__).resolve().parents[2]
TESTS = REPO / "tests"
SCRIPTS = REPO / "skills" / "feature-verify" / "scripts"
# Tests that encode real video take many times longer than any other. Started last they would run
# alone at the end; this order changes nothing but the elapsed time.
LONGEST = ("test_before_after_video.RealMovie", "test_use_case_video.RealReviewVideo",
           "test_review_encoding.ReviewEncoding", "test_demo_video.RealDemoVideo")
RULE, LINE = "=" * 70, "-" * 70


def compile_sources(directories):
    """Leave current bytecode of our own modules in __pycache__ (ignored by Git).

    The tests start the skill's scripts hundreds of times under PYTHONDONTWRITEBYTECODE, which would
    compile vrecord.py and its neighbours anew in every process. The bytecode carries the hash of its
    source and Python compares it on every import, so an edit is never missed, whatever its time stamp."""
    for source in (path for directory in directories for path in sorted(directory.glob("*.py"))):
        cached = Path(importlib.util.cache_from_source(str(source)))
        try:
            header = importlib.util.MAGIC_NUMBER + (0b11).to_bytes(4, "little") + importlib.util.source_hash(source.read_bytes())
            if not cached.is_file() or cached.read_bytes()[:16] != header:
                py_compile.compile(str(source), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH)
        except (OSError, py_compile.PyCompileError):
            pass                       # a read-only checkout only loses the speed; the tests report a broken file


def load(names, tests):
    """The discovered tests as groups that must share a process, in unittest's own order."""
    loader = unittest.TestLoader()
    if names:
        sys.path.insert(0, str(tests))
        suite = loader.loadTestsFromNames(names)
    else:
        suite = loader.discover(str(tests))
    groups = {}

    def add(item):
        if isinstance(item, unittest.TestSuite):
            for inner in item:
                add(inner)
            return
        kind, module = type(item), sys.modules.get(type(item).__module__)
        if hasattr(module, "setUpModule") or hasattr(module, "tearDownModule"):
            key = kind.__module__
        elif any(getattr(kind, hook).__func__ is not getattr(unittest.TestCase, hook).__func__
                 for hook in ("setUpClass", "tearDownClass")):
            key = kind
        else:
            key = len(groups), "alone"
        groups.setdefault(key, []).append(item)
    add(suite)
    return list(groups.values())


class Outcomes(unittest.TestResult):
    """What unittest's verbose runner would print, as [status, test, details]."""
    describe = unittest.TextTestResult(unittest.runner._WritelnDecorator(sys.stderr), True, 2).getDescription

    def __init__(self):
        super().__init__()
        self.found = []

    def note(self, status, test, details=""):
        self.found.append([status, self.describe(test), details])

    def addSuccess(self, test):
        self.note("ok", test)

    def addError(self, test, err):
        self.note("ERROR", test, self._exc_info_to_string(err, test))

    def addFailure(self, test, err):
        self.note("FAIL", test, self._exc_info_to_string(err, test))

    def addSubTest(self, test, subtest, err):
        if err is not None:
            self.note("FAIL" if issubclass(err[0], test.failureException) else "ERROR", subtest,
                      self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        self.note("skipped", test, reason)

    def addExpectedFailure(self, test, err):
        self.note("expected failure", test)

    def addUnexpectedSuccess(self, test):
        self.note("unexpected success", test)


def work(names, tests):
    """A worker: take group numbers from stdin, answer each with one line of JSON on the inherited pipe."""
    # Neither pipe may reach a test's own child processes: one could read a number or hold it open.
    inherited = int(os.environ.pop("RUN_TESTS_ANSWERS"))
    orders, answers = os.fdopen(os.dup(0), "r"), os.fdopen(os.dup(inherited), "w")
    os.close(inherited)
    with open(os.devnull) as nothing:
        os.dup2(nothing.fileno(), 0)
    if not sys.warnoptions:
        warnings.simplefilter("default")                      # as unittest's own command line does
    groups = load(names, tests)

    def answer(value):
        sys.stdout.flush()
        sys.stderr.flush()
        answers.write(json.dumps(value) + "\n")
        answers.flush()
    answer([[test.id() for test in group] for group in groups])
    for line in orders:
        outcomes = Outcomes()
        group = groups[int(line)]
        start = time.monotonic()
        unittest.TestSuite(group).run(outcomes)
        answer([outcomes.testsRun, outcomes.found, time.monotonic() - start])


def without_git_variables():
    """This environment as CI has it. Run from a git hook, GIT_DIR and GIT_INDEX_FILE would turn the
    fixtures' git commands on this repository; an agent's GIT_CONFIG_* would configure them."""
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


class Worker:
    def __init__(self, command):
        self.output = tempfile.TemporaryFile("a+b", buffering=0)
        read, write = os.pipe()
        self.process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--worker", *command], stdin=subprocess.PIPE,
            stdout=self.output, stderr=self.output, text=True, pass_fds=(write,),
            env={**without_git_variables(), "RUN_TESTS_ANSWERS": str(write)})
        os.close(write)
        self.answers = os.fdopen(read, "r")

    def answer(self):
        """The worker's next answer, or None when it has died."""
        line = self.answers.readline()
        return json.loads(line) if line.endswith("\n") else None

    def ask(self, number):
        try:
            self.process.stdin.write(f"{number}\n")
            self.process.stdin.flush()
        except BrokenPipeError:
            return None
        return self.answer()

    def printed(self):
        """What the worker and its tests have written since the last call."""
        self.output.seek(0)
        text = self.output.read().decode("utf-8", "replace")
        self.output.truncate(0)
        return text

    def finish(self):
        self.process.stdin.close()
        self.answers.close()
        return self.process.wait()


def shuffled_or_longest_first(groups, seed):
    order = list(range(len(groups)))
    if seed is not None:
        random.Random(seed).shuffle(order)
        return order
    return sorted(order, key=lambda number: not groups[number][0].startswith(LONGEST))


def drive(command, seed, state, events, workers):
    """One thread per worker: hand out groups until none is left."""
    try:
        worker = None
        while True:
            if worker is None:
                if state["stopped"]:
                    return
                worker = Worker(command)
                workers.append(worker)
                groups = worker.answer()
                if groups is None:
                    code = worker.finish()
                    raise RuntimeError(f"a test worker exited with {code} while loading the tests\n{worker.printed()}")
                with state["lock"]:
                    if state["groups"] is None:
                        state["groups"], state["order"] = groups, shuffled_or_longest_first(groups, seed)[::-1]
                if groups != state["groups"]:
                    raise RuntimeError("the test workers did not load the same tests")
            with state["lock"]:
                number = state["order"].pop() if state["order"] else None
            if number is None:
                worker.finish()
                break
            answer = worker.ask(number)
            if answer is None:
                code = worker.finish()
                tests = ", ".join(groups[number])
                events.put(([len(groups[number]), [["ERROR", tests, f"the test worker exited with {code}\n"]], 0.0],
                            worker.printed()))
                worker = None
            else:
                events.put((answer, worker.printed()))
        events.put(None)
    except BaseException as exc:
        events.put(exc)


def run(command, jobs, seed, slowest):
    start, events, workers = time.monotonic(), queue.Queue(), []
    state = {"lock": threading.Lock(), "groups": None, "order": [], "stopped": False}
    ran, counts, problems, durations, running = 0, {}, [], [], jobs
    for _ in range(jobs):
        threading.Thread(target=drive, args=(command, seed, state, events, workers), daemon=True).start()
    try:
        while running:
            event = events.get()
            if event is None:
                running -= 1
                continue
            if isinstance(event, BaseException):
                raise event
            (count, found, seconds), printed = event
            ran += count
            durations.append((seconds, found[0][1].split("\n")[0] if found else "?"))
            for status, test, details in found:
                counts[status] = counts.get(status, 0) + 1
                print(f"{test} ... {status}" + (f" {details!r}" if status == "skipped" else ""), file=sys.stderr)
                if status in ("ERROR", "FAIL", "unexpected success"):
                    problems.append((status, test, details, printed))
            if printed:
                print(printed, end="" if printed.endswith("\n") else "\n", file=sys.stderr)
            sys.stderr.flush()
    except BaseException:
        # Ctrl-C has already reached the workers, a signal to this process alone has not: they get the
        # same interrupt then. SIGKILL comes last, since it leaves a test's own processes running.
        state["stopped"] = True
        for wait_s, number in ((1, signal.SIGINT), (10, signal.SIGKILL)):
            deadline = time.monotonic() + wait_s
            for worker in workers:
                try:
                    worker.process.wait(timeout=max(0, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    worker.process.send_signal(number)
        raise
    for status, test, details, printed in problems:
        print(f"{RULE}\n{status}: {test}\n{LINE}\n{details}" + (f"\nOutput:\n{printed}" if printed else ""), file=sys.stderr)
    if slowest:
        print(f"{LINE}\nSlowest tests, of {sum(seconds for seconds, _ in durations):.1f}s in all", file=sys.stderr)
        for seconds, test in sorted(durations, reverse=True)[:slowest]:
            print(f"{seconds:8.3f}s {test}", file=sys.stderr)
    print(f"{LINE}\nRan {ran} tests in {time.monotonic() - start:.3f}s ({jobs} processes)\n", file=sys.stderr)
    failed = bool(problems)
    if len(durations) != len(state["groups"]):
        print("some tests have no result", file=sys.stderr)
        failed = True
    if not state["groups"]:
        print("no tests were found", file=sys.stderr)
        failed = True
    names_of = (("FAIL", "failures"), ("ERROR", "errors"), ("skipped", "skipped"),
                ("expected failure", "expected failures"), ("unexpected success", "unexpected successes"))
    notes = ", ".join(f"{label}={counts[status]}" for status, label in names_of if counts.get(status))
    print(("FAILED" if failed else "OK") + (f" ({notes})" if notes else ""), file=sys.stderr)
    return 1 if failed else 0


def usable_cpus():
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:                                    # macOS
        return os.cpu_count() or 1


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", metavar="NAME")
    parser.add_argument("--jobs", type=positive, default=max(1, usable_cpus() * 3 // 2))
    parser.add_argument("--shuffle", type=int, metavar="SEED")
    parser.add_argument("--durations", type=positive, metavar="N", help="list the N slowest tests")
    parser.add_argument("--tests", type=Path, default=TESTS, metavar="DIR", help="the directory to discover tests in")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        return work(args.names, args.tests)
    signal.signal(signal.SIGTERM, lambda number, frame: sys.exit(128 + number))
    try:
        compile_sources([SCRIPTS, args.tests])
        return run(["--tests", str(args.tests), *args.names], args.jobs, args.shuffle, args.durations)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
