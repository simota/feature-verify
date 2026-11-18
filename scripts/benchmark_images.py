#!/usr/bin/env python3
"""Measure PNG decoding and difference views on synthetic offline images.

These timings are synthetic, not application or production measurements. Run this
same script with --scripts pointing at each revision's skill scripts. Image setup,
cache preparation and output digests are outside the measured sections. Cold means
an empty decoded-image cache, not an empty operating-system filesystem cache.

Every timing includes its wall-clock median and all samples. Comparison, composite
PNG and HTML-fragment digests let revisions be compared without ignoring output
changes. The fixture names, artifact IDs and HTML are independent of temporary paths.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import struct
import sys
import tempfile
import zlib

from benchmark import measure, positive


SIGNATURE = b"\x89PNG\r\n\x1a\n"


def png(width, height, color, rows, palette=b"", alphas=b""):
    """Encode deterministic filter-0 fixtures without the revision under test."""
    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body)))

    parts = [SIGNATURE, chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color, 0, 0, 0))]
    if palette:
        parts.append(chunk(b"PLTE", palette))
    if alphas:
        parts.append(chunk(b"tRNS", alphas))
    raw = b"".join(b"\x00" + bytes(row) for row in rows)
    parts.extend((chunk(b"IDAT", zlib.compress(raw, 6)), chunk(b"IEND", b"")))
    return b"".join(parts)


def fixtures(width, height):
    """Yield a name, two PNGs and an independently known changed-pixel count."""
    before = [bytes((20, 40, 60)) * width] * height
    after = [bytes((60, 80, 100)) * width] * height
    yield ("dense_rgb", png(width, height, 2, before),
           png(width, height, 2, after), width * height)

    background = bytes((240, 244, 248)) * width
    before = [background] * height
    after = [bytearray(background) for _ in range(height)]
    patches = ((width // 8, height // 6, max(1, width // 16), max(1, height // 18)),
               (width * 5 // 8, height * 2 // 3, max(1, width // 12), max(1, height // 20)))
    changed = set()
    for x, y, w, h in patches:
        for row in range(y, min(height, y + h)):
            end = min(width, x + w)
            after[row][x * 3:end * 3] = bytes((40, 80, 140)) * (end - x)
            changed.update((col, row) for col in range(x, end))
    yield ("sparse_patches", png(width, height, 2, before),
           png(width, height, 2, after), len(changed))

    # The left half changes only invisible colour. The right half changes alpha
    # with the same RGB, and must count as different even when those RGBs match.
    hidden = width // 2
    before = [(bytes((10, 20, 30, 0)) * hidden
               + bytes((40, 80, 120, 96)) * (width - hidden))] * height
    after = [(bytes((100, 110, 120, 0)) * hidden
              + bytes((40, 80, 120, 160)) * (width - hidden))] * height
    yield ("alpha_changes", png(width, height, 6, before),
           png(width, height, 6, after), (width - hidden) * height)

    palette = bytes(value for i in range(256) for value in (i, i * 53 % 256, i * 97 % 256))
    alphas = bytes(0 if i == 0 else 128 if i % 5 == 0 else 255 for i in range(256))
    indices = bytes(range(256)) * ((width + 255) // 256 + 1)
    before = [indices[y % 256:y % 256 + width] for y in range(height)]
    after = [indices[(y + 1) % 256:(y + 1) % 256 + width] for y in range(height)]
    yield ("indexed_palette", png(width, height, 3, before, palette, alphas),
           png(width, height, 3, after, palette, alphas), width * height)


def digest_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def benchmark_case(out, name, images, expected_changed, width, height, samples):
    import imagediff
    import render

    paths, artifacts = [], []
    for index, (state, image) in enumerate(zip(("before", "after"), images), 1):
        path = out / "evidence" / "screenshot" / (name + "-" + state + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(image)
        paths.append(path)
        artifacts.append({"id": f"A-{index:03d}", "path": path.relative_to(out).as_posix(),
                          "width": width, "height": height})

    def clear_pixels():
        imagediff._cache.clear()
        imagediff._cache_bytes = 0

    def decode_pair():
        return tuple(imagediff.decode(path) for path in paths)

    def warm_pixels():
        clear_pixels()
        decode_pair()
        if len(imagediff._cache) != 2:
            raise RuntimeError("Both images must fit in the decode cache for warm timings; "
                               "choose smaller --width and --height")

    cold, decoded = measure(decode_pair, samples, clear_pixels)
    difference, comparison = measure(lambda: imagediff.compare(*paths), samples, warm_pixels)
    if comparison.get("status") != "changed" or comparison.get("changed") != expected_changed:
        raise RuntimeError(f"{name}: synthetic changes were not detected correctly: {comparison!r}")
    composite, image = measure(lambda: imagediff.composite(*paths, result=comparison), samples, warm_pixels)
    if image is None:
        raise RuntimeError(f"{name}: the synthetic difference image was not generated")
    fit = render.fit(*artifacts)
    html_time, fragments = measure(
        lambda: render.pixel_diff(out, "benchmark-" + name, *artifacts, render.TEXT["en"], fit),
        samples, warm_pixels)
    # pixel_diff returns five HTML fragments rather than an entire report. Fixed
    # IDs and relative artifact paths make their digest stable across revisions.
    html = "\n".join(fragments[key] for key in ("note", "marks", "regions", "view", "viewer"))
    if str(out) in html:
        raise RuntimeError("The HTML digest depends on a temporary fixture path")
    return {
        "expected_changed_pixels": expected_changed,
        "comparison": comparison,
        "input_sha256": [hashlib.sha256(image).hexdigest() for image in images],
        "decoded_sha256": [hashlib.sha256(b"".join(rows)).hexdigest() for _, _, rows in decoded],
        "comparison_sha256": digest_json(comparison),
        "composite_sha256": hashlib.sha256(image).hexdigest(),
        "html_sha256": hashlib.sha256(html.encode()).hexdigest(),
        "decode_cold": cold,
        "compare_warm": difference,
        "composite_warm": composite,
        "pixel_diff_warm": html_time,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills" / "feature-verify" / "scripts",
                        help="skill scripts from the revision to measure")
    parser.add_argument("--samples", type=positive, default=5)
    parser.add_argument("--width", type=positive, default=1280)
    parser.add_argument("--height", type=positive, default=720)
    args = parser.parse_args()
    sys.path.insert(0, str(args.scripts.resolve()))
    results = {}
    with tempfile.TemporaryDirectory(prefix="feature-verify-images-") as temp:
        out = Path(temp).resolve()
        for name, before, after, changed in fixtures(args.width, args.height):
            results[name] = benchmark_case(out, name, (before, after), changed,
                                           args.width, args.height, args.samples)
    print(json.dumps({
        "synthetic": True,
        "python": platform.python_version(), "platform": platform.platform(),
        "scripts": str(args.scripts.resolve()), "image_size": [args.width, args.height],
        "samples": args.samples,
        "cold_cache": "decoded image cache only; filesystem cache is not flushed",
        "html_scope": "render.pixel_diff fragments; not a complete report",
        "cases": results,
    }, indent=2))


if __name__ == "__main__":
    main()
