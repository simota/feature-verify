#!/usr/bin/env python3
"""Time the local verification of two or more revisions: elapsed time of whole commands.

    python3 scripts/benchmark_check.py REF... [--samples 5] [--condition unchanged|first|leaf|core|single]

Each REF (or `.` for this checkout as it is, uncommitted files included) is copied into its own
temporary directory, so no result depends on this checkout. Samples alternate between the
revisions. `first` uses a new copy for every sample; the other conditions first let the revision's
test runner prepare its bytecode, if it keeps any. `leaf` and `core` change one constant of
statechart.py or vrecord.py to a value no earlier sample used; `single` changes core likewise and
runs one test module instead of `make check`, with scripts/ci/run_tests.py where the revision has it.

Prints JSON: elapsed and CPU seconds per sample, with the median, minimum and maximum elapsed time.
A run that exits non-zero is reported and never counted. Run nothing else meanwhile.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = Path("skills/feature-verify/scripts")
CHANGED = {"leaf": SCRIPTS / "statechart.py", "core": SCRIPTS / "vrecord.py", "single": SCRIPTS / "vrecord.py"}
RUNNER = Path("scripts/ci/run_tests.py")


def git(*args, **options):
    return subprocess.run(["git", "-C", str(REPO), *args], check=True, stdout=subprocess.PIPE, **options).stdout


def copy(ref, target):
    target.mkdir()
    if ref == ".":
        for name in git("ls-files", "-z", "--cached", "--others", "--exclude-standard").decode().split("\0"):
            if name and (REPO / name).is_file():
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(REPO / name, target / name)
        return
    archive = git("archive", ref)
    subprocess.run(["tar", "-xf", "-", "-C", str(target)], input=archive, check=True)


def sample(tree, condition, log):
    if condition in CHANGED:
        with (tree / CHANGED[condition]).open("a", encoding="utf-8") as source:
            source.write(f'\n_BENCHMARK_CHANGE = "{uuid.uuid4().hex}"\n')
    command, cwd = ["make", "check"], tree
    if condition == "single" and (tree / RUNNER).is_file():
        command = [sys.executable, str(RUNNER), "test_pipeline"]
    elif condition == "single":
        command, cwd = [sys.executable, "-m", "unittest", "test_pipeline"], tree / "tests"
    before, start = resource.getrusage(resource.RUSAGE_CHILDREN), time.monotonic()
    with log.open("wb") as output:
        code = subprocess.run(command, cwd=cwd, stdout=output, stderr=output,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}).returncode
    elapsed, after = time.monotonic() - start, resource.getrusage(resource.RUSAGE_CHILDREN)
    return {"elapsed_s": round(elapsed, 2), "exit": code,
            "cpu_s": round(after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("refs", nargs="+")
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--condition", choices=("unchanged", "first", *CHANGED), default="unchanged")
    args = parser.parse_args()
    results = {ref: [] for ref in args.refs}
    with tempfile.TemporaryDirectory(prefix="feature-verify-benchmark-") as directory:
        root = Path(directory)
        for number in range(args.samples):
            for index, ref in enumerate(args.refs):
                tree = root / (f"{index}-{number}" if args.condition == "first" else str(index))
                if not tree.exists():
                    copy(ref, tree)
                    if args.condition != "first" and (tree / RUNNER).is_file():
                        subprocess.run([sys.executable, str(RUNNER), "test_evals"], cwd=tree, check=True,
                                       capture_output=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
                log = root / "output.log"
                result = sample(tree, args.condition, log)
                if result["exit"]:
                    print(log.read_text(errors="replace")[-4000:], file=sys.stderr)
                results[ref].append(result)
                print(f"{ref} {args.condition} {number + 1}/{args.samples}: {result}", file=sys.stderr, flush=True)
    report = {"condition": args.condition, "machine": f"{platform.platform()} {os.cpu_count()} CPUs",
              "python": platform.python_version(), "revisions": {}}
    for ref, samples in results.items():
        times = [item["elapsed_s"] for item in samples if not item["exit"]]
        report["revisions"][ref] = {
            "samples": samples, "failed": len(samples) - len(times),
            **({"median_s": round(statistics.median(times), 2), "min_s": min(times), "max_s": max(times)} if times else {})}
    print(json.dumps(report, indent=2))
    return 1 if any(item["exit"] for samples in results.values() for item in samples) else 0


if __name__ == "__main__":
    sys.exit(main())
