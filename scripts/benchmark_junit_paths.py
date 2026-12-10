#!/usr/bin/env python3
"""Measure capture-time JUnit path binding and the resulting case identities.

Run this same script with each revision's --scripts and one shared absolute
--fixture directory. Defaults: 1,000 distinct internal files, 1,000 citations
of one internal file, a fixed boundary/alias control, and seven timing samples.
The fixture and its hashes are prepared outside the timers. Both helpers run
with cwd == root; capture_junit_paths is called with two arguments so older
and newer revisions receive the same input.

The newer implementation deliberately validates more paths. Different output
digests are expected; these are correctness costs, not a claim of equivalent
work or a speedup. Null control identities represent unbound snapshot entries;
case_identity is not called with them, as evidence validation would reject them.
This benchmark excludes JUnit parsing, snapshot serialization and validation,
evidence capture, Git checks, complete evaluation, rendering, and test execution.
Use benchmark_capture.py separately for complete-capture measurements.
"""
import argparse
import contextlib
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
import stat
import statistics
import sys
import tempfile
import time
import tracemalloc


MARKER = "benchmark-junit-paths.json"
FIXTURE_VERSION = 1


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def file_digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def filesystem(directory):
    """Describe every fixture entry without following its symlinks."""
    found = []
    pending = [directory]
    while pending:
        parent = pending.pop()
        for path in sorted(parent.iterdir()):
            if path == directory / MARKER:
                continue
            relative = path.relative_to(directory).as_posix()
            mode = path.lstat().st_mode
            entry = {"path": relative, "mode": stat.S_IMODE(mode)}
            if stat.S_ISLNK(mode):
                entry.update(kind="symlink", target=os.readlink(path))
            elif stat.S_ISDIR(mode):
                entry["kind"] = "directory"
                pending.append(path)
            elif stat.S_ISREG(mode):
                entry.update(kind="file", sha256=file_digest(path))
            else:
                raise ValueError(f"fixture has an unexpected special file: {relative}")
            found.append(entry)
    return sorted(found, key=lambda entry: entry["path"])


def fixture(directory, cases):
    settings = {"version": FIXTURE_VERSION, "cases": cases, "cwd_equals_root": True}
    marker = directory / MARKER
    root = directory / "app"
    if marker.exists():
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if saved.get("settings") != settings or saved.get("root") != str(root):
            raise ValueError("--fixture settings or location changed; use the original fixture or a new directory")
        actual = filesystem(directory)
        if saved.get("filesystem") != actual:
            raise ValueError("--fixture files, modes or symlink targets changed; use an intact fixture")
    else:
        if any(directory.iterdir()):
            raise ValueError("--fixture must be empty or contain a completed JUnit-path fixture")
        (root / "tests").mkdir(parents=True)
        (root / "nested").mkdir()
        (directory / "outside").mkdir()
        for index in range(cases):
            (root / "tests" / f"test_{index:05d}.py").write_text(
                f"# Synthetic test source {index}\n", encoding="utf-8")
        (directory / "outside" / "test_external.py").write_text("# Outside the checkout\n", encoding="utf-8")
        (root / "alias-internal").symlink_to("tests/test_00000.py")
        (root / "alias-external").symlink_to("../outside/test_external.py")
        (directory / "outside-alias").symlink_to("app/tests/test_00000.py")
        actual = filesystem(directory)
        saved = {"settings": settings, "root": str(root), "filesystem": actual}
        marker.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
    return root, saved


def workloads(directory, root, cases):
    def junit(files):
        return {"cases": [{"name": f"test_{index:05d}", "classname": "suite", "status": "passed",
                           **({"file": file} if file is not None else {})}
                          for index, file in enumerate(files)]}
    controls = [
        ("relative internal", "tests/test_00000.py"),
        ("absolute internal", str(root / "tests/test_00000.py")),
        ("normalized relative spelling", "./tests//test_00000.py"),
        ("relative internal symlink", "alias-internal"),
        ("absolute internal symlink", str(root / "alias-internal")),
        ("external alias into checkout", str(directory / "outside-alias")),
        ("relative parent escape", "../outside/test_external.py"),
        ("absolute parent escape", str(root / "nested/../../outside/test_external.py")),
        ("absolute external", str(directory / "outside/test_external.py")),
        ("relative escaping symlink", "alias-external"),
        ("absolute escaping symlink", str(root / "alias-external")),
        ("missing ordinary virtual file", "generated/virtual_case.py"),
        ("missing parent traversal", "../missing.py"),
        ("empty file attribute", ""),
        ("no file attribute", None),
    ]
    return {
        "distinct_internal": (junit([f"tests/test_{index:05d}.py" for index in range(cases)]), None),
        "repeated_internal": (junit(["tests/test_00000.py"] * cases), None),
        "boundary_alias_control": (junit([file for _, file in controls]), [label for label, _ in controls]),
    }


def describe_samples(values):
    return {"samples_s": values, "median_s": statistics.median(values),
            "min_s": min(values), "max_s": max(values)}


def measure(action, samples):
    """Hash results outside the timers; trace memory in a separate invocation."""
    expected_digest = fingerprint(action())  # One untimed warm-up per helper.
    wall, cpu = [], []
    for _ in range(samples):
        gc.collect()
        started_wall = time.perf_counter()
        started_cpu = time.process_time()
        result = action()
        elapsed_cpu = time.process_time() - started_cpu
        elapsed_wall = time.perf_counter() - started_wall
        if fingerprint(result) != expected_digest:
            raise RuntimeError("the helper changed its result between timing samples")
        wall.append(elapsed_wall)
        cpu.append(elapsed_cpu)
        del result
    gc.collect()
    tracemalloc.start()
    try:
        result = action()
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    if fingerprint(result) != expected_digest:
        raise RuntimeError("the allocation measurement changed the helper's result")
    return {"wall": describe_samples(wall), "cpu": describe_samples(cpu),
            "python_peak_allocation_bytes": peak, "allocation_samples": 1}, expected_digest


def identities(vrecord, junit, root, paths):
    return [None if case.get("file") in paths and paths[case["file"]] is None
            else vrecord.case_identity(case, str(root), paths=paths) for case in junit["cases"]]


def benchmark(directory, args):
    import vrecord

    root, saved = fixture(directory, args.cases)
    fixture_digest = fingerprint(saved)
    scenarios = {}
    for name, (junit, labels) in workloads(directory, root, args.cases).items():
        input_digest = fingerprint({"fixture_digest": fixture_digest, "root": str(root),
                                    "cwd": str(root), "junit": junit})
        paths = vrecord.capture_junit_paths(junit, str(root))
        identified = identities(vrecord, junit, root, paths)
        capture_timing, paths_digest = measure(
            lambda: vrecord.capture_junit_paths(junit, str(root)), args.samples)
        identity_timing, identities_digest = measure(
            lambda: identities(vrecord, junit, root, paths), args.samples)
        result = {
            "cases": len(junit["cases"]),
            "unique_nonempty_file_spellings": len({case["file"] for case in junit["cases"] if case.get("file")}),
            "input_digest": input_digest, "paths_digest": paths_digest, "identities_digest": identities_digest,
            "captured_file_spellings": len(paths),
            "unbound_file_spellings": sum(value is None for value in paths.values()),
            "case_identity_calls_per_sample": sum(value is not None for value in identified),
            "capture_junit_paths": capture_timing, "case_identities": identity_timing,
        }
        if labels is not None:
            result["controls"] = [
                {"label": label, "file": case.get("file"), "captured": case.get("file") in paths,
                 "snapshot_identity": paths.get(case.get("file")), "case_identity": identity}
                for label, case, identity in zip(labels, junit["cases"], identified)]
        scenarios[name] = result
    if filesystem(directory) != saved["filesystem"]:
        raise RuntimeError("benchmark execution changed the fixture")
    print(json.dumps({
        "format": "feature-verify-junit-path-benchmark/1",
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "vrecord_sha256": file_digest(Path(vrecord.__file__)),
        "benchmark_sha256": file_digest(Path(__file__)),
        "fixture": str(directory), "fixture_digest": fixture_digest,
        "cases": args.cases, "timing_samples": args.samples,
        "conditions": {
            "cwd_equals_root": True, "warmup_calls_per_helper": 1,
            "os_file_cache_cleared": False, "allocation_measurement_separate": True,
            "memory_scope": "Python allocations during one helper call, excluding prebuilt inputs; not process RSS",
            "timed_scope": "capture_junit_paths; separately, case_identity for each bound or unsnapshotted case",
            "excluded": ["fixture construction and validation", "digest checks", "JUnit parsing",
                         "snapshot persistence and validation", "Git", "complete capture/evaluation", "rendering"],
            "output_equivalence_required_between_revisions": False,
            "comparison_note": "New capture validates every file spelling; output and work differences are expected.",
        }, "scenarios": scenarios,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--fixture", type=Path, help="absolute directory to create once and reuse unchanged")
    parser.add_argument("--cases", type=positive, default=1000)
    parser.add_argument("--samples", type=positive, default=7)
    args = parser.parse_args()
    if args.fixture is not None and not args.fixture.is_absolute():
        parser.error("--fixture must be an absolute path")
    sys.path.insert(0, str(args.scripts.resolve()))
    context = (contextlib.nullcontext(args.fixture) if args.fixture is not None else
               tempfile.TemporaryDirectory(prefix="feature-verify-junit-paths-"))
    with context as location:
        directory = Path(location).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        benchmark(directory, args)


if __name__ == "__main__":
    main()
