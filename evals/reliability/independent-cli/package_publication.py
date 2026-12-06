#!/usr/bin/env python3
"""Package already-locked evaluation artifacts for repository publication.

This script never executes or changes a test, expected result, or grade.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tarfile

ROOT = Path(__file__).resolve().parent


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    else:
        shutil.copy2(source, target)


def compressed(path, members):
    def selected(info):
        if "__pycache__" in Path(info.name).parts or info.name.endswith(".pyc"):
            return None
        return info
    with tarfile.open(path, "w:gz", compresslevel=6) as archive:
        for member in members:
            archive.add(ROOT / member, arcname=member, recursive=True, filter=selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", default="qualification-fixed")
    args = parser.parse_args()
    scored = ROOT / "results" / args.label
    locked = scored / "scores-locked.json"
    if not locked.is_file():
        raise SystemExit("Cannot publish scores before all evaluations are locked")
    expected = (scored / "scores-locked.sha256").read_text().split()[0]
    if digest(locked) != expected:
        raise SystemExit("The locked score file changed")
    destination = ROOT / "publication" / "independent-cli-qualification"
    if destination.exists():
        raise SystemExit("Publication directory already exists; do not overwrite prior artifacts")
    destination.mkdir(parents=True)
    names = ["assets", "baseline", "build_assets.py", "grading.py", "run_suite.py", "calibrate.py",
             "calibration.json", "README.md", "SCORING_REVISION.json", "ASSETS.sha256", "SEAL.json",
             "run_blinded.py", "BLINDED_SCHEDULE.json", "BLINDED_SCHEDULE.sha256", "ISOLATION_NOTE.json",
             "LAUNCH_EVENTS.json", "ANONYMOUS_BINDING.json", "package_publication.py"]
    for name in names:
        copy(ROOT / name, destination / name)
    for name in ("scores-locked.json", "scores-locked.sha256", "binding.json"):
        copy(scored / name, destination / "final" / name)
    for name in ("ANONYMOUS_RESULTS.md", "TRIAL_RESULTS.csv", "CASE_RESULTS.csv", "STUDY_LIMITATIONS.md",
                 "CONDITION_MAPPING.json", "CONDITION_RESULTS.md", "RESIDUAL_REPRODUCTION.md"):
        if (ROOT / name).exists():
            copy(ROOT / name, destination / name)
    compressed(destination / "qualification-all-trials.tar.gz", [str(scored.relative_to(ROOT))])
    supporting = ["archive-v1", "fixture-probe"]
    supporting += [str(path.relative_to(ROOT)) for path in sorted((ROOT / "results").iterdir())
                   if path.is_dir() and path != scored]
    compressed(destination / "preparation-and-interrupted-runs.tar.gz", supporting)
    bindings = json.loads((ROOT / "ANONYMOUS_BINDING.json").read_text())
    with tarfile.open(destination / "frozen-subject-snapshots.tar.gz", "w:gz", compresslevel=6) as archive:
        for entry in bindings:
            archive.add(entry["supplied_path"], arcname=entry["anonymous_label"], recursive=True)
    manifest = {"format": "independent-cli-qualification-publication/1",
                "sealed_assets_sha256": json.loads((ROOT / "SEAL.json").read_text())["asset_set_sha256"],
                "randomized_schedule_sha256": digest(ROOT / "BLINDED_SCHEDULE.json"),
                "locked_score_sha256": expected,
                "all_trials_preserved": True,
                "files": {str(p.relative_to(destination)): {"sha256": digest(p), "bytes": p.stat().st_size}
                          for p in sorted(destination.rglob("*")) if p.is_file()}}
    (destination / "PUBLICATION_MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=True, indent=2) + "\n")
    print(json.dumps({"publication_directory": str(destination), "files": len(manifest["files"]),
                      "manifest_sha256": digest(destination / "PUBLICATION_MANIFEST.json"),
                      "archives": {p.name: p.stat().st_size for p in destination.glob("*.tar.gz")}}))


if __name__ == "__main__":
    main()
