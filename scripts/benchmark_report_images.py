#!/usr/bin/env python3
"""Measure complete report rendering with repeated or distinct screenshot pairs.

These are synthetic offline timings, not application or production measurements.
The real recorder captures two passing head runs and one failing base run; the
screenshots change every pixel. Capture, fixture construction and output digest
checks are outside the timed section. The fixture deliberately omits videos, so
the gate retains its two missing-video messages even though the criteria verify.
No browser, video encoder or third-party packages are needed.

Use this same script and absolute --fixture directory with each revision's
--scripts to compare identical evidence, evaluation, gate messages and HTML.
The default repeats one screenshot pair across all criteria. --unique-pairs
creates a separate pair per criterion as a control, using another fixture.
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import sys
import tempfile

from benchmark import git, invoke, positive
from benchmark_scenarios import fingerprint, measure


SUITE = '''from pathlib import Path
import struct, sys, zlib

width, height, count = map(int, sys.argv[1:])
before = Path("status.txt").read_text().strip() == "fail"
out = Path("out")
(out / "media").mkdir(parents=True, exist_ok=True)

def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

cases = []
for index in range(count):
    # The first two channels identify each pair; the blue channel changes every pixel.
    colour = bytes((index % 256, index // 256 % 256, 40 if before else 180))
    raw = (b"\\x00" + colour * width) * height
    png = (b"\\x89PNG\\r\\n\\x1a\\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    (out / "media" / f"picture-{index:05d}.png").write_bytes(png)
    failure = "<failure message='feature is absent'/>" if before else ""
    cases.append(f"<testcase classname='pictures' name='test_{index:05d}'>{failure}</testcase>")
(out / "junit.xml").write_text("<testsuites><testsuite name='pictures'>" + "".join(cases)
                               + "</testsuite></testsuites>", encoding="utf-8")
sys.exit(1 if before else 0)
'''


def plan(criteria):
    return [{"id": f"AC-{index + 1:03d}", "statement": f"The picture shows change {index + 1}",
             "levels": ["e2e", "visual"],
             "expected": {"before:visual": "The blue channel is 40", "visual": "The blue channel is 180"}}
            for index in range(criteria)]


def capture_fixture(directory, settings, criteria):
    import record
    import run_capture
    import vrecord

    repo, base, out = directory / "app", directory / "base", directory / "report"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    for name, content in ((".gitignore", "out/\n"), ("suite.py", SUITE), ("status.txt", "fail\n")):
        (repo / name).write_text(content, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "Record the image report fixture")
    (repo / "status.txt").write_text("pass\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "Enable the picture change")
    git(repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
    invoke(record.main, "init", out, "--feature", "Synthetic image report", "--repo", repo,
           "--head", "HEAD", "--base", "HEAD~1", "--lang", "en")
    # The recorder allows at most five new criteria per fragment and freezes the
    # expected text before accepting observations of the captured screenshots.
    for start in range(0, len(criteria), 5):
        fragment = directory / f"plan-{start:05d}.json"
        fragment.write_text(json.dumps({"criteria": criteria[start:start + 5]}), encoding="utf-8")
        invoke(record.main, "merge", out, fragment)
    count = settings["criteria"] if settings["unique_pairs"] else 1
    for label, cwd in (("head", repo), ("head", repo), ("base", base)):
        invoke(run_capture.main, out, "--level", "e2e", "--label", label, "--cwd", cwd,
               "--junit", "out/junit.xml", "--collect", "out/media", "--", sys.executable,
               "suite.py", settings["width"], settings["height"], count)
    data = vrecord.load(out)
    runs = {state: data["runs"][index]["id"] for state, index in (("after", 0), ("before", 2))}
    pictures = {(artifact["run"], Path(artifact["source"]).name): artifact["id"]
                for artifact in data["artifacts"] if artifact["kind"] == "screenshot"}
    cited = []
    for index, criterion in enumerate(criteria):
        picture = index if settings["unique_pairs"] else 0
        observations = []
        for state in ("before", "after"):
            expected = criterion["expected"]["before:visual" if state == "before" else "visual"]
            observations.append({"artifact": pictures[(runs[state], f"picture-{picture:05d}.png")],
                                 "level": "visual", "state": state, "expected": expected,
                                 "observed": expected, "matches": True, "reviewer": "synthetic fixture"})
        cited.append({"id": criterion["id"], "verdict": "Verified", "observations": observations,
                      "checks": [{"run": runs["after"], "test": f"pictures::test_{picture:05d}",
                                  "level": "e2e", "proof": True}]})
    fragment = directory / "observations.json"
    fragment.write_text(json.dumps({"criteria": cited}), encoding="utf-8")
    invoke(record.main, "merge", out, fragment)
    return out


def benchmark(directory, args):
    import contract_check
    import render
    import vrecord

    criteria = plan(args.criteria)
    settings = {"version": 1, "criteria": args.criteria, "width": args.width, "height": args.height,
                "unique_pairs": args.unique_pairs, "generator_digest": fingerprint([SUITE, criteria])}
    marker = directory / "benchmark.json"
    if marker.exists():
        saved = json.loads(marker.read_text(encoding="utf-8"))
        if saved["settings"] != settings:
            raise ValueError("--fixture settings differ; use the original parameters or a new directory")
        out = directory / "report"
        if vrecord.sha256_file(out / vrecord.RECORD) != saved["record_digest"]:
            raise ValueError("--fixture verification.json changed; use a new directory")
    else:
        if any(path.name != "state" for path in directory.iterdir()):
            raise ValueError("--fixture must be empty or contain a completed benchmark fixture")
        out = capture_fixture(directory, settings, criteria)
        marker.write_text(json.dumps({"settings": settings,
                                     "record_digest": vrecord.sha256_file(out / vrecord.RECORD)}, indent=2),
                          encoding="utf-8")
    original_record = (out / vrecord.RECORD).read_bytes()
    data = vrecord.load(out)
    evaluated = vrecord.evaluate_all(out, data)
    evaluation, broken, invalid = evaluated
    if (broken or invalid or len(evaluation) != args.criteria
            or any(item["effective"] != "Verified" for item in evaluation.values())):
        raise RuntimeError("The synthetic image evidence did not verify")

    def draw():
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            render.render(out, "en")

    def rendered(_):
        if (out / vrecord.RECORD).read_bytes() != original_record:
            raise RuntimeError("Rendering changed the captured verification.json")
        return {name: vrecord.sha256_file(out / (name + ".html")) for name in ("dashboard", "summary")}

    timing, pages = measure(draw, args.samples, rendered)
    gate = list(contract_check.violations(out, [], True))
    if {message.split(";", 1)[0] for message in gate} != {
            "no reviewed video evidence", "no reviewed before video evidence"} or len(gate) != 2:
        raise RuntimeError("The fixture should retain only its two missing-video gate messages")
    if (out / vrecord.RECORD).read_bytes() != original_record:
        raise RuntimeError("Evaluation changed the captured verification.json")
    print(json.dumps({
        "synthetic": True, "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "fixture": str(directory), "settings": settings,
        "scope": "complete dashboard and summary rendering; capture and digest checks excluded",
        "runs": len(data["runs"]), "artifacts": len(data["artifacts"]), "pairs": args.criteria,
        "distinct_pairs": args.criteria if args.unique_pairs else 1, "samples": args.samples,
        "record_digest": hashlib.sha256(original_record).hexdigest(),
        "evaluation_digest": fingerprint(evaluated), "dashboard_digest": pages["dashboard"],
        "summary_digest": pages["summary"], "gate_digest": fingerprint(gate), "gate_problems": len(gate),
        "render": timing,
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts", help="skill scripts from the revision to measure")
    parser.add_argument("--fixture", type=Path, help="absolute directory to create once and reuse across revisions")
    parser.add_argument("--criteria", type=positive, default=12)
    parser.add_argument("--width", type=positive, default=1280)
    parser.add_argument("--height", type=positive, default=720)
    parser.add_argument("--unique-pairs", action="store_true", help="capture a different pair per criterion")
    parser.add_argument("--samples", type=positive, default=5)
    args = parser.parse_args()
    if args.width * args.height > 4_000_000:
        parser.error("--width times --height must not exceed the 4,000,000-pixel display-diff limit")
    if args.fixture is not None and not args.fixture.is_absolute():
        parser.error("--fixture must be an absolute path")
    sys.path.insert(0, str(args.scripts.resolve()))
    context = (contextlib.nullcontext(str(args.fixture)) if args.fixture is not None else
               tempfile.TemporaryDirectory(prefix="feature-verify-report-images-"))
    with context as directory:
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        state = directory / "state"
        state.mkdir(mode=0o700, exist_ok=True)
        previous_state = os.environ.get("FEATURE_VERIFY_STATE_DIR")
        os.environ["FEATURE_VERIFY_STATE_DIR"] = str(state)
        try:
            benchmark(directory, args)
        finally:
            if previous_state is None:
                os.environ.pop("FEATURE_VERIFY_STATE_DIR", None)
            else:
                os.environ["FEATURE_VERIFY_STATE_DIR"] = previous_state


if __name__ == "__main__":
    main()
