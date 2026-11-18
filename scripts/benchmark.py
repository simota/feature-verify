#!/usr/bin/env python3
"""Reproduce evaluation and image-comparison timings with offline synthetic evidence.

Run the same script with --scripts pointing at each revision's skill scripts.
Setup/capture and image generation are outside the measured sections. Each timing
is a median of repeated wall-clock samples; output also includes every sample and
an evaluation digest so revisions can be compared without ignoring verdict changes.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import tempfile
import time


SUITE = '''from pathlib import Path
import sys

failed = Path("status.txt").read_text().strip() == "fail"
body = "<failure message='feature is absent'/>" if failed else ""
cases = "".join(
    f"<testcase classname='suite' name='test_{i:05d}' file='tests/test_suite.py'>{body}</testcase>"
    for i in range(int(sys.argv[1])))
Path("out").mkdir(exist_ok=True)
Path("out/junit.xml").write_text("<testsuites><testsuite name='suite'>" + cases
                                 + "</testsuite></testsuites>")
sys.exit(1 if failed else 0)
'''


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=benchmark",
                    "-c", "user.email=benchmark@example.invalid", *args],
                   check=True, capture_output=True)


def invoke(main, *args):
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        status = main([str(arg) for arg in args])
    if status:
        raise RuntimeError(output.getvalue())


def evidence(directory, case_count, check_count):
    import record
    import run_capture
    import vrecord

    repo, base, out = directory / "app", directory / "base", directory / "report"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text("out/\n", encoding="utf-8")
    (repo / "suite.py").write_text(SUITE, encoding="utf-8")
    (repo / "status.txt").write_text("fail\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Record the base fixture")
    (repo / "status.txt").write_text("pass\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "Enable the fixture feature")
    git(repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
    invoke(record.main, "init", out, "--feature", "benchmark", "--repo", repo,
           "--head", "HEAD", "--base", "HEAD~1", "--lang", "en")
    for label, cwd in (("head", repo), ("head", repo), ("base", base)):
        invoke(run_capture.main, out, "--level", "e2e", "--label", label,
               "--cwd", cwd, "--junit", "out/junit.xml", "--",
               sys.executable, "suite.py", str(case_count))
    data = vrecord.load(out)
    # Synthetic criteria are kept in memory; all run evidence comes from the
    # real recorder and is hashed and reparsed by evaluate_all on every sample.
    data["criteria"] = [
        {"id": f"AC-{i + 1:03d}", "statement": f"Case {i} passes",
         "levels": ["e2e"], "checks": [
             {"run": data["runs"][0]["id"], "test": f"suite::test_{i:05d}",
              "level": "e2e", "proof": True}]}
        for i in range(check_count)]
    return out, data


def measure(action, samples, prepare=lambda: None):
    prepare()
    expected = action()
    durations = []
    for _ in range(samples):
        prepare()
        start = time.perf_counter()
        result = action()
        durations.append(time.perf_counter() - start)
        if result != expected:
            raise RuntimeError("The benchmark changed its result between samples")
    return {"median_s": statistics.median(durations), "samples_s": durations}, expected


def positive(value):
    result = int(value)
    if result <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts",
                        help="skill scripts from the revision to measure")
    parser.add_argument("--cases", type=positive, default=1000)
    parser.add_argument("--checks", type=positive, default=50)
    parser.add_argument("--samples", type=positive, default=5)
    args = parser.parse_args()
    if args.checks > args.cases:
        parser.error("--checks must not exceed --cases")
    sys.path.insert(0, str(args.scripts.resolve()))
    import imagediff
    import vrecord

    with tempfile.TemporaryDirectory(prefix="feature-verify-benchmark-") as temp:
        directory = Path(temp)
        previous_state = os.environ.get("FEATURE_VERIFY_STATE_DIR")
        # Keep recorder locks inside this benchmark's temporary directory.
        state = directory / "state"
        state.mkdir(mode=0o700)
        os.environ["FEATURE_VERIFY_STATE_DIR"] = str(state)
        try:
            out, data = evidence(directory, args.cases, args.checks)
            evaluation_time, result = measure(lambda: vrecord.evaluate_all(out, data), args.samples)
            evaluation, broken, invalid = result
            if broken or invalid or any(item["effective"] != "Verified" for item in evaluation.values()):
                raise RuntimeError("The synthetic evidence did not verify: " + repr(result))
            digest = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()

            width, height = 1280, 720
            paths, artifacts = [], []
            pictures = directory / "evidence" / "screenshot"
            pictures.mkdir(parents=True)
            for name, rgb in (("before", bytes((20, 40, 60))), ("after", bytes((60, 80, 100)))):
                path = pictures / (name + ".png")
                path.write_bytes(imagediff._png(width, height, [rgb * width] * height))
                paths.append(path)
                artifacts.append({"path": path.relative_to(directory).as_posix(),
                                  "sha256": vrecord.sha256_file(path)})

            def clear_pixels():
                imagediff._cache.clear()
                imagediff._cache_bytes = 0

            def warm_pixels():
                clear_pixels()
                for path in paths:
                    imagediff.decode(path)

            def equal():
                return vrecord.same_pixels(directory, *artifacts)

            cold, identical = measure(equal, args.samples, clear_pixels)
            warm, warm_identical = measure(equal, args.samples, warm_pixels)
            difference, comparison = measure(lambda: imagediff.compare(*paths), args.samples, warm_pixels)
            if (identical or warm_identical or comparison["status"] != "changed"
                    or comparison["changed"] != width * height):
                raise RuntimeError("The synthetic image comparison did not detect the change")
            image_digest = hashlib.sha256(json.dumps(comparison, sort_keys=True).encode()).hexdigest()
            print(json.dumps({
                "python": platform.python_version(), "platform": platform.platform(),
                "scripts": str(args.scripts.resolve()), "cases_per_run": args.cases,
                "checks": args.checks, "runs": 3, "image_size": [width, height],
                "evaluation_digest": digest, "image_diff_digest": image_digest,
                "evaluation": evaluation_time,
                "image_equality_cold": cold, "image_equality_warm": warm,
                "image_diff_warm": difference,
            }, indent=2))
        finally:
            if previous_state is None:
                os.environ.pop("FEATURE_VERIFY_STATE_DIR", None)
            else:
                os.environ["FEATURE_VERIFY_STATE_DIR"] = previous_state


if __name__ == "__main__":
    main()
