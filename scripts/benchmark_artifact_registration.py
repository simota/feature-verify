#!/usr/bin/env python3
"""Measure a batch of evidence registrations, including copies and SHA-256 hashes.

Use this same script with each revision's --scripts and identical parameters.
Fixture setup, cleanup and output validation are outside the measured sections.
These are synthetic registration timings, not application or full-report times.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import statistics
import sys
import tempfile
import time

from benchmark import positive
from benchmark_scenarios import fingerprint


PAYLOAD = b"capture evidence\n"
ORPHAN = b"unfinished capture\n"


def nonnegative(value):
    result = int(value)
    if result < 0:
        raise argparse.ArgumentTypeError("must be nonnegative")
    return result


def expected_ids(existing, count, reserved):
    candidate = existing + 1
    result = []
    for _ in range(count):
        while candidate in reserved:
            candidate += 1
        result.append(f"ART-{candidate:03d}")
        candidate += 1
    return result


def benchmark(directory, args):
    import vrecord

    source = directory / "capture.log"
    source.write_bytes(PAYLOAD)
    reserved = {args.existing + 1, args.existing + 7,
                args.existing + args.artifacts // 2 + 1}
    expected = expected_ids(args.existing, args.artifacts, reserved)
    settings = {"artifacts": args.artifacts, "existing": args.existing,
                "payload_sha256": hashlib.sha256(PAYLOAD).hexdigest(),
                "payload_bytes": len(PAYLOAD), "orphan_ids": sorted(reserved)}
    durations, expected_digest = [], None

    # One untimed warm-up, then independent batches with the same inputs.
    for sample in range(args.samples + 1):
        out = directory / f"sample-{sample}"
        out.mkdir()
        record = {"artifacts": []}
        for _ in range(args.existing):
            vrecord.register_artifact(out, record, source, "log")
        orphan_dir = out / "evidence" / "other"
        orphan_dir.mkdir(parents=True, exist_ok=True)
        for number in reserved:
            (orphan_dir / f"ART-{number:03d}-orphan.bin").write_bytes(ORPHAN)

        # The caller's record lock is established outside the timed section, as
        # it is for the registration portion of a real capture transaction.
        with vrecord.locked(out):
            start = time.perf_counter()
            with vrecord.registering(out, record) as allocator:
                # Older revisions yield None and retain their original path.
                options = {"allocator": allocator} if allocator is not None else {}
                for _ in range(args.artifacts):
                    vrecord.register_artifact(out, record, source, "log", **options)
            elapsed = time.perf_counter() - start

        artifacts = record["artifacts"]
        if [art["id"] for art in artifacts[args.existing:]] != expected:
            raise RuntimeError("Registration changed artifact IDs or reused an orphan ID")
        if vrecord.artifact_problems(out, record):
            raise RuntimeError("Registered evidence failed its integrity checks")
        if any(path.read_bytes() != ORPHAN for path in orphan_dir.iterdir()):
            raise RuntimeError("Registration modified an orphan file")
        if len(list((out / "evidence").glob("*/*"))) != len(artifacts) + len(reserved):
            raise RuntimeError("Registration left unexpected evidence files")
        # Absolute source paths and capture timestamps vary between batches;
        # compare every stable identity/integrity field and verify actual bytes.
        result = [{key: art[key] for key in ("id", "kind", "path", "sha256", "bytes")}
                  for art in artifacts]
        digest = fingerprint(result)
        if expected_digest is None:
            expected_digest = digest
        elif digest != expected_digest:
            raise RuntimeError("Registration changed its result between samples")
        if sample:
            durations.append(elapsed)
        shutil.rmtree(out)

    print(json.dumps({
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "settings": settings,
        "input_digest": fingerprint(settings), "artifacts_digest": expected_digest,
        "registration": {"median_s": statistics.median(durations), "samples_s": durations},
    }, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--artifacts", type=positive, default=2000)
    parser.add_argument("--existing", type=nonnegative, default=0)
    parser.add_argument("--samples", type=positive, default=5)
    args = parser.parse_args()
    sys.path.insert(0, str(args.scripts.resolve()))
    with tempfile.TemporaryDirectory(prefix="feature-verify-registration-") as temporary:
        benchmark(Path(temporary), args)


if __name__ == "__main__":
    main()
