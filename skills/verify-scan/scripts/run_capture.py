#!/usr/bin/env python3
"""Run one test command and record what actually happened.

    python3 run_capture.py OUT --level unit|e2e --label head|base|mutant \
        [--cwd DIR] [--junit PATH] [--collect DIR ...] [--timeout SECONDS] -- COMMAND [ARG ...]

The command runs in DIR (default: the record's `meta.repo`). The script, not
the agent, writes the run record: commit and dirty state of DIR, the exact
argv, exit code, duration, the combined stdout/stderr log, and the parsed
JUnit XML at PATH. Results the agent types by hand are never evidence.

Freshness: the JUnit file and every collected file must have been written
after the command started; an older file is refused or skipped, so a report
from an earlier run cannot be passed off as this one. `--collect` registers
new screenshots (.png .jpg .jpeg .webp), videos (.webm .mp4 .mov) and traces
(.zip) under DIR as artifacts of this run, e.g. Playwright's `test-results/`.

Labels: `head` runs prove the feature at `meta.head`; `base` runs execute the
new tests against `meta.base` (a worktree with the tests overlaid) and are
expected to fail; `mutant` runs execute them against a deliberately broken
feature. See reference/falsification.md.

The test command's own exit code is recorded, not returned. Exit codes: 0
recorded, 1 refused (reason on stderr), 2 unreadable record or input.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    RecordError, git_commit, git_dirty, load, next_id, register_artifact, save, utc_now,
)

MEDIA = {".png": "screenshot", ".jpg": "screenshot", ".jpeg": "screenshot", ".webp": "screenshot",
         ".webm": "video", ".mp4": "video", ".mov": "video", ".zip": "trace"}


def parse_junit(path):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise RecordError(f"{path}: not readable JUnit XML ({exc})")
    cases = []
    for case in root.iter("testcase"):
        tags = {child.tag for child in case}
        status = ("failed" if "failure" in tags else "error" if "error" in tags
                  else "skipped" if "skipped" in tags else "passed")
        entry = {"name": case.get("name", ""), "classname": case.get("classname", ""), "status": status}
        if case.get("file"):
            entry["file"] = case.get("file")
        cases.append(entry)
    count = lambda s: sum(1 for c in cases if c["status"] == s)  # noqa: E731
    return {"tests": len(cases), "passed": count("passed"), "failures": count("failed"),
            "errors": count("error"), "skipped": count("skipped"), "cases": cases}


def fresh_files(directory, since):
    for path in sorted(Path(directory).rglob("*")):
        if path.suffix.lower() in MEDIA and path.is_file() and not path.is_symlink() \
                and path.stat().st_mtime >= since:
            yield path


def capture(args):
    out = Path(args.out)
    record = load(out)
    if not args.command:
        raise RecordError("no command given; put it after `--`")
    cwd = Path(args.cwd or record["meta"]["repo"]).resolve()
    commit, dirty = git_commit(cwd), git_dirty(cwd)
    if args.label == "head" and commit != record["meta"]["head"]:
        raise RecordError(f"{cwd} is at {commit[:12]}, not the pinned head {record['meta']['head'][:12]}")
    if args.label == "base" and commit != record["meta"].get("base"):
        raise RecordError(f"{cwd} is at {commit[:12]}, not the pinned base; use a worktree at meta.base")
    junit = Path(args.junit) if args.junit else None
    if junit and not junit.is_absolute():
        junit = cwd / junit

    started, wall = utc_now(), time.time()
    since = wall - 1  # filesystem mtime granularity
    with tempfile.TemporaryDirectory() as scratch:
        log_path = Path(scratch) / "output.log"
        timed_out = False
        with open(log_path, "wb") as log:
            try:
                proc = subprocess.run(args.command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                      timeout=args.timeout, env={**os.environ, "CI": "1"})
                exit_code = proc.returncode
            except subprocess.TimeoutExpired:
                exit_code, timed_out = None, True
            except OSError as exc:
                raise RecordError(f"cannot start {args.command[0]!r}: {exc}")
        duration = round(time.time() - wall, 2)
        run_id = next_id("RUN", record["runs"])
        run = {"id": run_id, "level": args.level, "label": args.label, "command": args.command,
               "cwd": str(cwd), "commit": commit, "dirty": dirty, "exit_code": exit_code,
               "timed_out": timed_out, "started": started, "duration_s": duration}
        run["log"] = register_artifact(out, record, log_path, "log", run=run_id, commit=commit)["id"]

    if junit:
        if not junit.is_file() or junit.stat().st_mtime < since:
            run["junit_problem"] = f"{junit} was not written by this run"
        else:
            run["junit"] = parse_junit(junit)
            run["junit_artifact"] = register_artifact(out, record, junit, "junit", run=run_id, commit=commit)["id"]
    collected = []
    for directory in args.collect:
        for path in fresh_files(cwd / directory, since):
            collected.append(register_artifact(out, record, path, MEDIA[path.suffix.lower()],
                                               run=run_id, commit=commit)["id"])
    run["artifacts"] = collected
    record["runs"].append(run)
    save(out, record)
    summary = run.get("junit")
    print(f"{run_id} {args.level}/{args.label} exit={exit_code} "
          + (f"tests={summary['tests']} passed={summary['passed']} failed={summary['failures']} "
             f"errors={summary['errors']} skipped={summary['skipped']}" if summary else
             f"no junit ({run.get('junit_problem', 'none given')})")
          + f" artifacts={len(collected)}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    command = argv[argv.index("--") + 1:] if "--" in argv else []
    options = argv[:argv.index("--")] if "--" in argv else argv
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--level", choices=("unit", "e2e"), required=True)
    parser.add_argument("--label", choices=("head", "base", "mutant"), required=True)
    parser.add_argument("--cwd")
    parser.add_argument("--junit")
    parser.add_argument("--collect", action="append", default=[])
    parser.add_argument("--timeout", type=float, default=1800)
    args = parser.parse_args(options)
    args.command = command
    try:
        capture(args)
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
