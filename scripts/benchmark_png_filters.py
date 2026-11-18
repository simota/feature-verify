#!/usr/bin/env python3
"""Measure PNG filters on synthetic screen-like and noisy RGBA captures.

Use this same script with each revision's --scripts directory. The independent
scalar encoder, fixture construction, cache preparation and digest checks are
outside the timed sections. Cold means an empty decoded-image cache, not an empty
operating-system file cache. These are not browser or full-report timings.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import random
import struct
import sys
import tempfile
import zlib

from benchmark import measure, positive
from benchmark_images import SIGNATURE, benchmark_case


FILTERS = {"none": (0,), "sub": (1,), "up": (2,), "average": (3,),
           "paeth": (4,), "mixed": (0, 1, 2, 3, 4)}


def png(rows, filters):
    """Encode filters from original pixels without using the decoder under test."""
    width, height = len(rows[0]) // 4, len(rows)
    previous = bytes(width * 4)
    raw = bytearray()
    for y, row in enumerate(rows):
        kind = filters[y % len(filters)]
        raw.append(kind)
        if kind == 0:
            raw.extend(row)
        else:
            for index, value in enumerate(row):
                left = row[index - 4] if index >= 4 else 0
                above = previous[index]
                upper_left = previous[index - 4] if index >= 4 else 0
                if kind == 1:
                    predictor = left
                elif kind == 2:
                    predictor = above
                elif kind == 3:
                    predictor = (left + above) // 2
                else:
                    estimate = left + above - upper_left
                    distances = (abs(estimate - left), abs(estimate - above),
                                 abs(estimate - upper_left))
                    predictor = (left, above, upper_left)[distances.index(min(distances))]
                raw.append((value - predictor) % 256)
        previous = row

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body)))

    return (SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def pictures(width, height, pattern):
    """Return two known RGBA images and the exact number of changed visible pixels."""
    if pattern == "screen":
        body = bytes(channel for x in range(width)
                     for channel in (225 + (x // 16) % 12, 235, 245, 255))
        heading = bytes((25, 45, 65, 255)) * width
        divider = bytes((180, 190, 200, 255)) * width
        before = [heading if y < max(1, height // 10) else divider if y % 64 == 0 else body
                  for y in range(height)]
    else:
        rng = random.Random(1729)
        before = []
        for _ in range(height):
            row = bytearray(rng.getrandbits(width * 32).to_bytes(width * 4, "big"))
            row[3::4] = b"\xff" * width
            before.append(bytes(row))
    left, top = width // 3, height // 3
    right = min(width, left + max(1, width // 5))
    bottom = min(height, top + max(1, height // 4))
    after = list(before)
    for y in range(top, bottom):
        row = bytearray(before[y])
        for x in range(left, right):
            row[x * 4] ^= 128
        after[y] = bytes(row)
    return before, after, (right - left) * (bottom - top)


def cold_difference(out, name, width, height, samples):
    import imagediff
    import render

    artifacts = [{"id": f"A-{index:03d}", "width": width, "height": height,
                  "path": f"evidence/screenshot/{name}-{state}.png"}
                 for index, state in enumerate(("before", "after"), 1)]
    fit = render.fit(*artifacts)

    def clear_pixels():
        imagediff._cache.clear()
        imagediff._cache_bytes = 0

    timing, fragments = measure(
        lambda: render.pixel_diff(out, "benchmark-" + name, *artifacts, render.TEXT["en"], fit),
        samples, clear_pixels)
    html = "\n".join(fragments[key] for key in ("note", "marks", "regions", "view", "viewer"))
    return timing, hashlib.sha256(html.encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts")
    parser.add_argument("--width", type=positive, default=1280)
    parser.add_argument("--height", type=positive, default=720)
    parser.add_argument("--samples", type=positive, default=5)
    parser.add_argument("--patterns", nargs="+", choices=("screen", "noise"),
                        default=("screen", "noise"))
    parser.add_argument("--filters", nargs="+", choices=tuple(FILTERS), default=tuple(FILTERS))
    args = parser.parse_args()
    sys.path.insert(0, str(args.scripts.resolve()))
    results = {}
    with tempfile.TemporaryDirectory(prefix="feature-verify-png-filters-") as temp:
        out = Path(temp).resolve()
        for pattern in args.patterns:
            before, after, changed = pictures(args.width, args.height, pattern)
            expected = [hashlib.sha256(b"".join(rows)).hexdigest() for rows in (before, after)]
            for filtering in args.filters:
                name = pattern + "_" + filtering
                images = tuple(png(rows, FILTERS[filtering]) for rows in (before, after))
                result = benchmark_case(out, name, images, changed,
                                        args.width, args.height, args.samples)
                if result["decoded_sha256"] != expected:
                    raise RuntimeError(name + ": decoded pixels differ from the original fixture")
                timing, digest = cold_difference(out, name, args.width, args.height, args.samples)
                if digest != result["html_sha256"]:
                    raise RuntimeError(name + ": cold and warm difference views differ")
                result["pixel_diff_cold"] = timing
                results[name] = result
    print(json.dumps({
        "synthetic": True, "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "image_size": [args.width, args.height],
        "samples": args.samples, "patterns": args.patterns, "filters": args.filters,
        "cold_cache": "decoded image cache only; filesystem cache is not flushed",
        "html_scope": "render.pixel_diff fragments; not a complete report", "cases": results,
    }, indent=2))


if __name__ == "__main__":
    main()
