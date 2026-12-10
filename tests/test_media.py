"""Image metadata, keyframe extraction and the media parts of the dashboard."""
import base64
import copy
import hashlib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import wave
import zlib

import test_pipeline as fixtures

import imagediff
import keyframes
import narrate
import render
import vrecord

FFMPEG = shutil.which("ffmpeg")


def gif(width, height):
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00" * 8


def jpeg(width, height):
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9
    sof0 = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + sof0 + b"\xff\xd9"


def webp_vp8x(width, height):
    body = b"VP8X" + struct.pack("<I", 10) + b"\x00" * 4 + (width - 1).to_bytes(3, "little") \
        + (height - 1).to_bytes(3, "little")
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


class ImageSize(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def size(self, data):
        path = self.tmp / "image"
        path.write_bytes(data)
        return vrecord.image_size(path)

    def test_headers_of_each_format(self):
        self.assertEqual(self.size(fixtures.PNG), (1, 1))
        self.assertEqual(self.size(gif(321, 123)), (321, 123))
        self.assertEqual(self.size(jpeg(640, 360)), (640, 360))
        self.assertEqual(self.size(webp_vp8x(1280, 720)), (1280, 720))

    def test_unknown_or_truncated_input_has_no_size(self):
        for data in (b"", b"not an image", jpeg(640, 360)[:12], b"RIFF\x00\x00\x00\x00WEBPVP8 "):
            with self.subTest(data=data):
                self.assertIsNone(self.size(data))

    def test_registered_images_carry_their_size(self):
        record = {"artifacts": []}
        out = self.tmp / "out"
        (out / "evidence").mkdir(parents=True)
        source = self.tmp / "shot.png"
        source.write_bytes(fixtures.PNG)
        entry = vrecord.register_artifact(out, record, source, "screenshot")
        self.assertEqual((entry["width"], entry["height"]), (1, 1))
        log = self.tmp / "output.log"
        log.write_bytes(fixtures.PNG)
        self.assertNotIn("width", vrecord.register_artifact(out, record, log, "log"))
        with self.assertRaises(vrecord.RecordError):
            vrecord.register_artifact(out, record, source, "screenshot", width=9)


def paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def png(rows, color=6, filters=(0,), palette=b"", alphas=b""):
    """A PNG of `rows` (bytes in the colour type's layout), each row filtered with the next of
    `filters` in turn, so a decoder is checked against every filter an encoder may choose."""
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    width, prev, raw = len(rows[0]) // bpp, bytes(len(rows[0])), b""
    for i, row in enumerate(rows):
        kind = filters[i % len(filters)]
        left = [row[j - bpp] if j >= bpp else 0 for j in range(len(row))]
        corner = [prev[j - bpp] if j >= bpp else 0 for j in range(len(row))]
        guess = {0: [0] * len(row), 1: left, 2: list(prev),
                 3: [(a + b) >> 1 for a, b in zip(left, prev)],
                 4: [paeth(a, b, c) for a, b, c in zip(left, prev, corner)]}[kind]
        raw += bytes([kind]) + bytes((v - g) & 255 for v, g in zip(row, guess))
        prev = row

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (imagediff.SIGNATURE + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, color, 0, 0, 0))
            + (chunk(b"PLTE", palette) if palette else b"") + (chunk(b"tRNS", alphas) if alphas else b"")
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class ImageDiff(unittest.TestCase):
    # A 3×3 picture in RGBA with varied values, so every filter predicts something non-trivial.
    RGBA = [b"".join(bytes((x * 70 + y * 20, y * 90, (x + y) * 40, 255)) for x in range(3)) for y in range(3)]

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, name, data):
        path = self.tmp / name
        path.write_bytes(data)
        return path

    def test_every_filter_and_colour_type_decodes_to_the_same_pixels(self):
        reference = self.write("ref.png", png(self.RGBA))
        rgb = [bytes(b for i, b in enumerate(row) if i % 4 != 3) for row in self.RGBA]
        palette = b"".join(row[i:i + 3] for row in self.RGBA for i in range(0, 12, 4))
        indexed = [bytes(range(y * 3, y * 3 + 3)) for y in range(3)]
        variants = {f"filter-{k}.png": png(self.RGBA, filters=(k,)) for k in range(5)}
        variants["mixed.png"] = png(self.RGBA, filters=(4, 1, 3))
        variants["rgb.png"] = png(rgb, color=2, filters=(2, 4))
        variants["palette.png"] = png(indexed, color=3, palette=palette, filters=(1,))
        for name, data in variants.items():
            with self.subTest(name):
                self.assertEqual(imagediff.compare(reference, self.write(name, data))["status"], "identical")
        grey = png([bytes((10, 20)), bytes((30, 40))], color=0, filters=(3,))
        self.assertEqual(imagediff.decode(self.write("grey.png", grey))[2][1], bytes((30, 30, 30, 255, 40, 40, 40, 255)))

    def test_a_change_is_counted_boxed_and_drawn(self):
        changed = [bytearray(row) for row in self.RGBA]
        changed[1][4:8] = b"\x00\x00\x00\xff"     # (1, 1)
        changed[2][8:12] = b"\x00\x00\x00\xff"    # (2, 2)
        before = self.write("before.png", png(self.RGBA))
        after = self.write("after.png", png([bytes(r) for r in changed], filters=(4,)))
        result = imagediff.compare(before, after)
        self.assertEqual(result, {"status": "changed", "changed": 2, "total": 9, "size": (3, 3), "box": (1, 1, 2, 2),
                                  "regions": [(1, 1, 2, 2, 2)], "unmarked": 0})
        width, height, rows = imagediff.decode(self.write("diff.png", imagediff.composite(before, after, result)))
        self.assertEqual((width, height), (3, 3))
        self.assertEqual(rows[1][4:7], bytes(imagediff.MARK))      # a changed pixel
        self.assertEqual(rows[2][4:7], bytes(imagediff.MARK))      # the box's edge
        self.assertEqual(rows[0][0:3], bytes(imagediff.FADE[v] for v in self.RGBA[0][0:3]))  # outside: faded

    def test_grey_and_rgb_transparency_keys_decode_to_the_same_rgba_pixels(self):
        cases = [(0, b"\x07\x08", (7,), bytes((7, 7, 7, 0, 8, 8, 8, 255))),
                 (2, bytes((255, 0, 0, 254, 0, 0, 255, 1, 0, 255, 0, 1)), (255, 0, 0),
                  bytes((255, 0, 0, 0, 254, 0, 0, 255, 255, 1, 0, 255, 255, 0, 1, 255)))]
        for color, pixels, key, rgba in cases:
            reference = self.write(f"rgba-{color}.png", png([rgba]))
            # PNG uses two bytes per tRNS sample even at depth 8; unused high bits are masked.
            for high_bits in (0, 0xAB00):
                with self.subTest(color=color, high_bits=high_bits):
                    transparency = struct.pack(">" + "H" * len(key), *(v | high_bits for v in key))
                    keyed = self.write(f"key-{color}-{high_bits}.png", png([pixels], color=color, alphas=transparency))
                    self.assertEqual(imagediff.decode(keyed)[2], [rgba])
                    self.assertEqual(imagediff.compare(reference, keyed)["status"], "identical")

    def test_a_grey_or_rgb_transparency_change_is_a_pixel_change(self):
        for color, pixels, key in ((0, b"\x07\x08", (7,)),
                                   (2, bytes((255, 0, 0, 0, 255, 0)), (255, 0, 0))):
            with self.subTest(color=color):
                before = self.write(f"opaque-{color}.png", png([pixels], color=color))
                after = self.write(f"transparent-{color}.png", png(
                    [pixels], color=color, alphas=struct.pack(">" + "H" * len(key), *key)))
                result = imagediff.compare(before, after)
                self.assertEqual(result["status"], "changed")
                self.assertEqual((result["changed"], result["box"]), (1, (0, 0, 1, 1)))

    def test_invisible_colours_are_identical_without_changing_the_decoded_pixels(self):
        reference = self.write("transparent-reference.png", png([bytes((0, 0, 0, 0))]))
        variants = [(png([bytes((255, 0, 0, 0))]), bytes((255, 0, 0, 0))),
                    (png([bytes((7, 0))], color=4), bytes((7, 7, 7, 0))),
                    (png([b"\x00"], color=3, palette=bytes((0, 0, 255)), alphas=b"\x00"),
                     bytes((0, 0, 255, 0))),
                    (png([b"\x08"], color=0, alphas=struct.pack(">H", 8)), bytes((8, 8, 8, 0))),
                    (png([bytes((0, 255, 0))], color=2, alphas=struct.pack(">HHH", 0, 255, 0)),
                     bytes((0, 255, 0, 0)))]
        for index, (encoded, rgba) in enumerate(variants):
            with self.subTest(index=index):
                image = self.write(f"transparent-{index}.png", encoded)
                self.assertEqual(imagediff.decode(image)[2], [rgba])
                self.assertEqual(imagediff.compare(reference, image), {"status": "identical", "total": 1})
                self.assertIsNone(imagediff.composite(reference, image))
                self.assertEqual(imagediff.decode(image)[2], [rgba])  # comparison never mutates the cache

    def test_visible_colour_and_alpha_changes_are_still_counted(self):
        cases = [((100, 0, 0, 1), (101, 0, 0, 1)),
                 ((255, 0, 0, 0), (255, 0, 0, 1)),
                 ((255, 0, 0, 128), (255, 0, 0, 129)),
                 ((255, 0, 0, 255), (0, 0, 255, 255))]
        for index, (old, new) in enumerate(cases):
            with self.subTest(index=index):
                before = self.write(f"visible-before-{index}.png", png([bytes(old)]))
                after = self.write(f"visible-after-{index}.png", png([bytes(new)]))
                result = imagediff.compare(before, after)
                self.assertEqual(result["status"], "changed")
                self.assertEqual((result["changed"], result["box"]), (1, (0, 0, 1, 1)))

    def test_invisible_changes_do_not_enlarge_regions_or_show_in_the_composite(self):
        old = [bytearray(bytes((128, 128, 128, 255)) * 64) for _ in range(3)]
        old[0][50 * 4:51 * 4] = bytes((255, 0, 0, 0))
        old[2][60 * 4:62 * 4] = bytes((255, 0, 0, 0, 0, 0, 255, 128))
        new = [bytearray(row) for row in old]
        new[0][50 * 4:51 * 4] = bytes((0, 0, 255, 0))  # invisible, far from the real change
        new[1][4:8] = bytes((255, 0, 0, 255))
        before = self.write("mixed-before.png", png(old))
        after = self.write("mixed-after.png", png(new))
        result = imagediff.compare(before, after)
        self.assertEqual(result, {"status": "changed", "changed": 1, "total": 192, "size": (64, 3),
                                  "box": (1, 1, 1, 1), "regions": [(1, 1, 1, 1, 1)], "unmarked": 0})
        rows = imagediff.decode(self.write("mixed-diff.png", imagediff.composite(before, after, result)))[2]
        self.assertEqual(rows[1][4:7], bytes(imagediff.MARK))
        self.assertEqual(rows[0][50 * 4:50 * 4 + 3], b"\xff\xff\xff")
        self.assertEqual(rows[2][60 * 4:60 * 4 + 3], b"\xff\xff\xff")
        self.assertEqual(rows[2][61 * 4:61 * 4 + 3], bytes((204, 204, 255)))
        self.assertEqual(rows[2][:3], bytes((imagediff.FADE[128],) * 3))

    def test_a_malformed_grey_or_rgb_transparency_key_is_unsupported(self):
        for color, pixels, key in ((0, b"\x07", b"\x07"),
                                   (2, bytes((255, 0, 0)), b"\x00\xff\x00\x00\x00")):
            with self.subTest(color=color):
                plain = self.write(f"plain-{color}.png", png([pixels], color=color))
                invalid = self.write(f"invalid-{color}.png", png([pixels], color=color, alphas=key))
                self.assertEqual(imagediff.compare(plain, invalid)["status"], "unsupported")

    def encoded(self, name, width, height, compressed):
        def chunk(kind, body):
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
        return self.write(name, imagediff.SIGNATURE
                          + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
                          + chunk(b"IDAT", compressed) + chunk(b"IEND", b""))

    def test_truncated_png_dimensions_are_checked_before_allocating_rows(self):
        before = self.write("ordinary.png", png([bytes((0, 0, 0, 0))]))
        imagediff.decode(before)
        unfilter = imagediff._unfilter

        def bounded_unfilter(raw, width, height, bpp):
            self.assertLessEqual(width * bpp, len(raw), "a truncated image must not allocate its claimed row")
            return unfilter(raw, width, height, bpp)

        # The upper dimensions are legal PNG values; no real huge buffer is allocated in this test.
        for index, (width, height) in enumerate(((100_000_000, 1), (2**31 - 1, 2**31 - 1), (0, 1), (1, 0))):
            with self.subTest(width=width, height=height):
                after = self.encoded(f"short-{index}.png", width, height, zlib.compress(b""))
                with mock.patch.object(imagediff, "_unfilter", side_effect=bounded_unfilter):
                    self.assertEqual(imagediff.compare(before, after)["status"], "unsupported")

    def test_png_decompression_stops_at_the_declared_image_size(self):
        before = self.write("one-pixel.png", png([bytes((0, 0, 0, 0))]))
        imagediff.decode(before)
        after = self.encoded("overfull.png", 1, 1, zlib.compress(bytes(1024 * 1024)))
        decompressobj, sizes = zlib.decompressobj, []

        class BoundedInflater:
            def __init__(self):
                self.reader = decompressobj()

            def decompress(self, data, max_length=0):
                self.assert_bound(max_length)
                result = self.reader.decompress(data, max_length)
                sizes.append(len(result))
                return result

            def assert_bound(self, maximum):
                if not 0 < maximum <= 6:  # filter byte + RGBA pixel + one overflow-detection byte
                    raise AssertionError(f"unbounded PNG expansion: {maximum}")

            def __getattr__(self, name):
                return getattr(self.reader, name)

        with mock.patch.object(imagediff.zlib, "decompressobj", BoundedInflater):
            self.assertEqual(imagediff.compare(before, after)["status"], "unsupported")
        self.assertTrue(sizes)
        self.assertLessEqual(sum(sizes), 6)

    def test_png_image_data_must_complete_with_the_right_length(self):
        raw = bytes((0, 10, 20, 30, 255))
        before = self.write("complete.png", png([raw[1:]]))
        compressed = zlib.compress(raw)
        invalid = (compressed[:-1], zlib.compress(raw[:-1]), zlib.compress(raw + b"x"))
        for i, data in enumerate(invalid):
            with self.subTest(index=i):
                after = self.encoded(f"invalid-stream-{i}.png", 1, 1, data)
                self.assertEqual(imagediff.compare(before, after)["status"], "unsupported")

    def test_unused_bytes_after_the_png_zlib_stream_are_ignored(self):
        # PNG 3e 11.2.3 permits unused trailing bytes in the final IDAT chunk.
        raw = bytes((0, 10, 20, 30, 255))
        before = self.write("unpadded.png", png([raw[1:]]))
        for i, padding in enumerate((b"\0\0", b"trailing", zlib.compress(raw))):
            with self.subTest(padding=padding):
                after = self.encoded(f"padded-{i}.png", 1, 1, zlib.compress(raw) + padding)
                self.assertEqual(imagediff.compare(before, after)["status"], "identical")

    def test_changes_far_apart_are_separate_regions_and_specks_are_left_unmarked(self):
        width, height = 120, 60
        blank = [bytes(width * 4) for _ in range(height)]

        def paint(rows, x, y, w, h):
            rows = [bytearray(r) for r in rows]
            for yy in range(y, y + h):
                rows[yy][x * 4:(x + w) * 4] = b"\xff\x00\x00\xff" * w
            return rows
        after = paint(blank, 4, 4, 10, 3)             # a label at the top left
        after = paint(after, 17, 5, 4, 2)             # its next word, 3 px on: the same region
        after = paint(after, 90, 40, 20, 12)          # a button far away: a region of its own
        after = paint(after, 60, 55, 1, 1)            # one stray pixel: noise
        before = self.write("blank.png", png(blank))
        result = imagediff.compare(before, self.write("changed.png", png([bytes(r) for r in after])))
        self.assertEqual(result["changed"], 30 + 8 + 240 + 1)
        self.assertEqual(result["regions"], [(4, 4, 17, 3, 38), (90, 40, 20, 12, 240)])
        self.assertEqual(result["unmarked"], 1)
        # A lone speck is still marked when it is the only change.
        speck = self.write("speck.png", png([bytes(r) for r in paint(blank, 60, 55, 1, 1)]))
        self.assertEqual(imagediff.compare(before, speck)["regions"], [(60, 55, 1, 1, 1)])

    def test_other_sizes_and_formats_are_not_compared(self):
        small = self.write("small.png", png(self.RGBA[:2]))
        self.assertEqual(imagediff.compare(small, self.write("big.png", png(self.RGBA))),
                         {"status": "resized", "before_size": (3, 2), "after_size": (3, 3)})
        result = imagediff.compare(small, self.write("photo.jpg", jpeg(3, 2)))
        self.assertEqual(result["status"], "unsupported")
        whole = png(self.RGBA)
        for cut in (20, len(whole) - 30):
            with self.subTest(cut=cut):
                self.assertEqual(imagediff.compare(small, self.write(f"cut-{cut}.png", whole[:cut]))["status"],
                                 "unsupported")
        self.assertIsNone(imagediff.composite(small, small))


class OutputPreviews(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def record(self, *contents):
        artifacts, observations = [], []
        for i, content in enumerate(contents, 1):
            art = {"id": f"ART-{i:03d}", "kind": "output", "path": f"evidence/output/{i}.txt"}
            path = self.tmp / art["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            artifacts.append(art)
            observations.append({"artifact": art["id"], "level": "output", "state": "before" if i == 1 else "after"})
        return {"artifacts": artifacts, "criteria": [{"observations": observations}]}, [(o, None) for o in observations]

    def test_reading_an_output_preview_has_a_byte_budget(self):
        payload = b"x" * (256 * 1024) + b"TAIL"
        record, items = self.record(payload)
        test = self

        class BudgetedReader(io.BytesIO):
            def read(self, size=-1):
                test.assertGreaterEqual(size, 0, "the preview must not read the whole file")
                test.assertLessEqual(self.tell() + size, 256 * 1024 + 1,
                                     "only one extra byte is needed to detect truncation")
                return super().read(size)

        with mock.patch.object(Path, "open", return_value=BudgetedReader(payload)):
            texts = render.read_texts(self.tmp, record, {})
        pane = render.output_panes(items, texts, render.TEXT["en"])[("before", "ART-001")]
        self.assertNotIn("TAIL", pane)
        self.assertIn("rest is not previewed or compared", pane)

    def test_json_preview_does_not_drop_duplicate_keys_or_change_numbers(self):
        inputs = [b'{"status":"error","status":"ok"}', b'{"loss":1e400}',
                  b'{"value":0.123456789012345678901}', b'{"value":1e-400}',
                  b'{"value":NaN}', b'{"value":Infinity}']
        for payload in inputs:
            with self.subTest(payload=payload):
                record, _ = self.record(payload)
                text = render.read_texts(self.tmp, record, {})["ART-001"]
                self.assertEqual(text["lines"], [payload.decode()])
                self.assertFalse(text["truncated"])

    def test_distinct_json_numbers_remain_distinct_in_the_before_after_diff(self):
        before = b'{"value":0.123456789012345678901}'
        after = b'{"value":0.12345678901234568}'
        record, items = self.record(before, after)
        texts = render.read_texts(self.tmp, record, {})
        self.assertNotEqual(texts["ART-001"]["lines"], texts["ART-002"]["lines"])
        for lang in ("en", "ja"):
            panes = render.output_panes(items, texts, render.TEXT[lang])
            self.assertIn('class="del"', panes[("before", "ART-001")])
            self.assertIn("0.123456789012345678901", panes[("before", "ART-001")])
            self.assertIn('class="add"', panes[("after", "ART-002")])
            self.assertIn("0.12345678901234568", panes[("after", "ART-002")])

    def test_json_integer_negative_zero_keeps_its_sign(self):
        for negative in (b"-0", b'{"value":-0}', b'{"values":[1,-0]}'):
            with self.subTest(payload=negative):
                record, items = self.record(negative, negative.replace(b"-0", b"0"))
                texts = render.read_texts(self.tmp, record, {})
                self.assertEqual(texts["ART-001"]["lines"], [negative.decode()])
                self.assertNotEqual(texts["ART-001"]["lines"], texts["ART-002"]["lines"])
                panes = render.output_panes(items, texts, render.TEXT["en"])
                self.assertIn('class="del"', panes[("before", "ART-001")])
                self.assertIn('class="add"', panes[("after", "ART-002")])
        # Ordinary string content is unrelated, and a float's negative zero already survives JSON encoding.
        record, _ = self.record(b'{"text":"-0","number":-0.0}')
        self.assertEqual(render.read_texts(self.tmp, record, {})["ART-001"]["lines"],
                         ['{', '  "number": -0.0,', '  "text": "-0"', '}'])

    def test_ordinary_json_is_still_indented_with_sorted_keys(self):
        record, _ = self.record(b'{"z":[true,null,0.1,1e2],"a":"text"}')
        lines = render.read_texts(self.tmp, record, {})["ART-001"]["lines"]
        self.assertEqual(lines, ['{', '  "a": "text",', '  "z": [', '    true,', '    null,',
                                 '    0.1,', '    100.0', '  ]', '}'])

    def test_json_indentation_does_not_expand_the_preview_past_its_byte_budget(self):
        payload = b"[" * 500 + b"0" + b"]" * 500
        record, _ = self.record(payload)
        self.assertEqual(render.read_texts(self.tmp, record, {})["ART-001"]["lines"], [payload.decode()])

    def test_byte_truncation_is_reported_only_when_the_file_has_a_remainder(self):
        for size in (256 * 1024 - 1, 256 * 1024, 256 * 1024 + 1):
            with self.subTest(size=size):
                record, items = self.record(b"x" * size)
                texts = render.read_texts(self.tmp, record, {})
                pane = render.output_panes(items, texts, render.TEXT["en"])[("before", "ART-001")]
                self.assertEqual("rest is not previewed or compared" in pane, size > 256 * 1024)

    def test_output_comparisons_only_process_the_visible_lines(self):
        record, items = self.record(b"old\n" + b"repeat\n" * 4000,
                                    b"new\n" + b"repeat\n" * 3999 + b"unseen change\n")
        texts = render.read_texts(self.tmp, record, {})
        matcher = render.difflib.SequenceMatcher
        for limit in (200, 12):
            with self.subTest(limit=limit):
                def bounded_matcher(junk, before, after, **kwargs):
                    self.assertLessEqual(len(before), limit, "hidden repeated lines must not enter the quadratic diff")
                    self.assertLessEqual(len(after), limit, "hidden repeated lines must not enter the quadratic diff")
                    return matcher(junk, before, after, **kwargs)

                with mock.patch.object(render.difflib, "SequenceMatcher", side_effect=bounded_matcher):
                    panes = render.output_panes(items, texts, render.TEXT["en"], limit=limit)
                self.assertIn('<span class="del">old</span>', panes[("before", "ART-001")])
                self.assertIn('<span class="add">new</span>', panes[("after", "ART-002")])
                self.assertIn(f"{4001 - limit} more lines not shown or compared", panes[("after", "ART-002")])
                self.assertNotIn("unseen change", panes[("after", "ART-002")])


def showinfo_log(times):
    return "".join(f"[Parsed_showinfo_1 @ 0x1234] n:{index:4d} pts:{index:7d} pts_time:{value} fmt:rgb24\n"
                   for index, value in enumerate(times))


class KeyframeLogParsing(unittest.TestCase):
    def extract(self, log, count=3, maximum=3, scene=None):
        with tempfile.TemporaryDirectory() as directory:
            scratch = Path(directory)
            for index in range(1, count + 1):
                (scratch / f"frame-{index:03d}.png").write_bytes(fixtures.PNG)
            args = SimpleNamespace(scene=scene, every=2.0, max=maximum, timeout=10)
            with mock.patch.object(keyframes, "ffmpeg", return_value=subprocess.CompletedProcess([], 0, "", log)):
                frames, exact, duration = keyframes.extract("ffmpeg", scratch / "source.mp4", scratch, args)
            return [at for _, at in frames], exact, duration

    def test_decimal_and_exponent_times_keep_millisecond_precision(self):
        tokens = ("0", "1e-05", "2E-05", "+1.25e+1", "2.5E+02", "1e+06", ".25", "1.")
        times, exact, _ = self.extract(showinfo_log(tokens), count=len(tokens), maximum=len(tokens))
        self.assertEqual(times, [0, 0, 0, 12.5, 250, 1000000, .25, 1])
        self.assertTrue(exact)

    def test_metadata_cannot_supply_frame_times_or_video_duration(self):
        metadata = ("Input #0, mov, from 'source.mp4':\n  Metadata:\n"
                    "    title           : pts_time:1234 Duration: 99:00:00.00\n"
                    "    comment         : [Parsed_showinfo_1 @ 0x1234] n:0 pts:0 pts_time:999\n")
        for maximum in (2, 5):
            with self.subTest(maximum=maximum):
                times = (0, 1, 2) if maximum == 2 else (0, 1)
                log = metadata + "  Duration: 00:00:03.00, start: 0.000000, bitrate: 1 kb/s\n"
                log += showinfo_log(times) + "    title           : pts_time:4321\n"
                self.assertEqual(self.extract(log, count=2, maximum=maximum), ([0, 1], True, 3))

    def test_metadata_without_measurements_leaves_times_estimated_and_duration_unknown(self):
        log = "    title : pts_time:9 Duration: 00:02:03.00\n    comment : pts_time:11\n"
        self.assertEqual(self.extract(log, count=2, maximum=2), ([0, 2], False, None))
        self.assertEqual(self.extract(log, count=2, maximum=2, scene=.02), ([None, None], False, None))

    def test_invalid_time_tokens_cannot_shift_later_frames_into_their_place(self):
        for token in ("N/A", "NOPTS", "nan", "inf", "-inf", "1e999", "-0.1", ".", "1.2.3",
                      "1e", "1e+", "1e-03junk", "1_000"):
            for scene in (None, .02):
                with self.subTest(token=token, scene=scene):
                    log = showinfo_log((token, 1, 2, 3))
                    expected = [0, 2, 4] if scene is None else [None] * 3
                    self.assertEqual(self.extract(log, scene=scene), (expected, False, None))

    def test_missing_repeated_and_out_of_order_frame_records_are_not_exact(self):
        log = showinfo_log((0, 1, 2, 3))
        broken = (log.replace("pts_time:0", "missing_time:0"),
                  log.replace("n:   1", "n:   2"),
                  log.replace("n:   1", "n:   0"),
                  "".join(log.splitlines(keepends=True)[1:]))
        for text in broken:
            with self.subTest(log=text):
                self.assertEqual(self.extract(text), ([0, 2, 4], False, None))

    def test_only_maximum_frame_limit_allows_unused_lookahead_records(self):
        log = showinfo_log((0, 1.2, 2.5, "N/A"))
        self.assertEqual(self.extract(log), ([0, 1.2, 2.5], True, None))
        self.assertEqual(self.extract(log, maximum=5), ([0, 2, 4], False, None))

    def test_numbering_is_checked_before_discarding_lookahead_records(self):
        genuine = showinfo_log((0, 1, 2))
        forged = showinfo_log((900, 901, 902))
        for log in (forged + genuine, genuine + forged):
            with self.subTest(log=log):
                self.assertEqual(self.extract(log), ([0, 2, 4], False, None))

    def test_oversized_frame_number_is_rejected_without_integer_conversion(self):
        log = showinfo_log((0, 1, 2)).replace("n:   0", "n:" + "9" * 5000)
        self.assertEqual(self.extract(log), ([0, 2, 4], False, None))

    def test_multiple_duration_headers_are_ambiguous_even_if_one_is_unknown(self):
        forged = "  Duration: 99:00:00.00, start: 0\n"
        for genuine in ("  Duration: 00:00:03.00, start: 0\n", "  Duration: N/A, start: 0\n",
                        "  Duration: unreadable\n"):
            for log in (forged + genuine, genuine + forged):
                with self.subTest(log=log):
                    self.assertEqual(self.extract(log + showinfo_log((0, 1, 2))), ([0, 1, 2], True, None))


class Keyframes(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge

    def video(self, scene_change=True):
        clip = self.scratch / "clip.webm"
        inputs = ["-f", "lavfi", "-i", "testsrc=duration=3:size=160x120:rate=10"]
        if scene_change:
            inputs += ["-f", "lavfi", "-i", "color=c=red:duration=2:size=160x120:rate=10",
                       "-filter_complex", "[0][1]concat=n=2:v=1"]
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", *inputs, "-c:v", "libvpx", str(clip)], check=True)
        code, text = fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(clip))
        self.assertEqual(code, 0, text)
        return "ART-001"

    def artifacts(self):
        return json.loads((self.out / vrecord.RECORD).read_text())["artifacts"]

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_interval_frames_carry_ffmpeg_times_and_a_contact_sheet(self):
        video = self.video()
        code, text = fixtures.quiet(keyframes.main, str(self.out), video, "--every", "1.5", "--max", "3")
        self.assertEqual(code, 0, text)
        frames = [a for a in self.artifacts() if a["kind"] == "keyframe"]
        self.assertEqual([f.get("at_s") for f in frames[:-1]], [0.0, 1.5, 3.0])
        self.assertTrue(all((f["width"], f["height"]) == (160, 120) for f in frames[:-1]))
        sheet = frames[-1]
        self.assertTrue(sheet["sheet"])
        self.assertEqual(sheet["frames"], [f["id"] for f in frames[:-1]])
        self.assertTrue(all(f["derived_from"] == video and not f.get("at_s_estimated") for f in frames))

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_interval_frames_show_the_picture_on_screen_at_their_time(self):
        # Blue until 1.4 s, then red: the frame at t=1 is still blue, not the red one from 0.4 s later.
        clip = self.scratch / "late.webm"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:d=1.4:s=64x48:r=10",
                        "-f", "lavfi", "-i", "color=c=red:d=1.6:s=64x48:r=10", "-filter_complex", "[0][1]concat=n=2:v=1",
                        "-c:v", "libvpx", str(clip)], check=True)
        self.assertEqual(fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(clip))[0], 0)
        code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", "1", "--no-sheet")
        self.assertEqual(code, 0, text)
        colours = {}
        for frame in (a for a in self.artifacts() if a["kind"] == "keyframe"):
            _, _, rows = imagediff.decode(self.out / frame["path"])
            red, _, blue = rows[24][128:131]
            colours[frame["at_s"]] = "red" if red > blue else "blue"
        self.assertEqual(colours, {0: "blue", 1: "blue", 2: "red"})

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_scene_mode_finds_the_transition(self):
        video = self.video()
        code, text = fixtures.quiet(keyframes.main, str(self.out), video, "--scene", "0.3", "--no-sheet")
        self.assertEqual(code, 0, text)
        self.assertEqual([a.get("at_s") for a in self.artifacts() if a["kind"] == "keyframe"], [0.0, 3.0])

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_forced_log_colors_do_not_hide_recorded_scene_times(self):
        video = self.video()
        with mock.patch.dict(os.environ, {"AV_LOG_FORCE_COLOR": "1"}):
            os.environ.pop("AV_LOG_FORCE_NOCOLOR", None)
            code, text = fixtures.quiet(keyframes.main, str(self.out), video, "--scene", "0.3", "--no-sheet")
            self.assertEqual(code, 0, text)
            self.assertNotIn("AV_LOG_FORCE_NOCOLOR", os.environ)
        frames = [a for a in self.artifacts() if a["kind"] == "keyframe"]
        self.assertEqual([a.get("at_s") for a in frames], [0, 3])
        self.assertTrue(all(not a.get("at_s_estimated") for a in frames))

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_frames_that_stop_before_the_end_are_reported(self):
        video = self.video()                                 # 5 s
        code, text = fixtures.quiet(keyframes.main, str(self.out), video, "--every", "1", "--max", "2", "--no-sheet")
        self.assertEqual(code, 0, text)
        self.assertIn("frames stop at t=1s of a 5s video", text)
        self.assertTrue(all(a.get("video_duration_s") == 5 for a in self.artifacts() if a["kind"] == "keyframe"))
        code, text = fixtures.quiet(keyframes.main, str(self.out), video, "--every", "1", "--max", "12", "--no-sheet")
        self.assertNotIn("frames stop", text)

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_real_scientific_times_keep_their_scale_when_registered(self):
        clip = self.scratch / "fast.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=16x16:rate=100000", "-frames:v", "3", "-c:v", "libx264",
                        "-threads", "1", "-video_track_timescale", "100000", str(clip)], check=True)
        code, text = fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(clip))
        self.assertEqual(code, 0, text)
        code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", ".00001",
                                    "--max", "3", "--no-sheet")
        self.assertEqual(code, 0, text)
        frames = [a for a in self.artifacts() if a["kind"] == "keyframe"]
        self.assertEqual([a.get("at_s") for a in frames], [0, 0, 0])  # Existing millisecond precision.
        self.assertTrue(all(not a.get("at_s_estimated") for a in frames))

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_real_metadata_cannot_move_registered_frames_or_captions(self):
        clip = self.scratch / "metadata.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=duration=3:size=32x32:rate=2", "-c:v", "libx264", "-threads", "1",
                        "-metadata", "title=pts_time:1234 Duration: 99:00:00.00", str(clip)], check=True)
        code, text = fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(clip))
        self.assertEqual(code, 0, text)
        code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", "1",
                                    "--max", "2", "--no-sheet")
        self.assertEqual(code, 0, text)
        record = vrecord.load(self.out)
        frames = [a for a in record["artifacts"] if a["kind"] == "keyframe"]
        self.assertEqual([(a.get("at_s"), a.get("video_duration_s")) for a in frames], [(0, 3), (1, 3)])
        self.assertTrue(all(not a.get("at_s_estimated") for a in frames))
        record["criteria"] = [{"id": "AC-001", "statement": "A transition is visible", "observations":
                               [{"artifact": frames[-1]["id"], "observed": "The view changes"}]}]
        self.assertEqual([(start, end) for start, end, _ in narrate.cues(record, "ART-001")], [(0, 1), (1, 3)])
        arts = {a["id"]: a for a in record["artifacts"]}
        page = render.filmstrip(arts["ART-001"], arts, {}, set(), render.TEXT["en"])
        self.assertIn("#t=1", page)
        self.assertNotIn("#t=1234", page)

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_real_metadata_keys_with_newlines_make_log_times_ambiguous(self):
        clip = self.scratch / "ambiguous.mp4"
        key = ("custom\n  Duration: 99:00:00.00, start: 0\n"
               "[Parsed_showinfo_1 @ 0x1234] n:0 pts:0 pts_time:999\n"
               "[Parsed_showinfo_1 @ 0x1234] n:1 pts:1 pts_time:1000\n")
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=duration=3:size=16x16:rate=3", "-c:v", "libx264", "-threads", "1",
                        "-metadata", key + "=injected", "-movflags", "use_metadata_tags", str(clip)], check=True)
        code, text = fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(clip))
        self.assertEqual(code, 0, text)
        code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", "1",
                                    "--max", "2", "--no-sheet")
        self.assertEqual(code, 0, text)
        frames = [a for a in self.artifacts() if a["kind"] == "keyframe"]
        self.assertEqual([(a.get("at_s"), a.get("at_s_estimated"), a.get("video_duration_s"))
                          for a in frames], [(0, True, None), (1, True, None)])

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_a_manifest_disguised_as_a_video_cannot_pull_in_other_files(self):
        secret = self.tmp / "secret.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=duration=1:size=160x120:rate=10", str(secret)], check=True)
        manifest = self.scratch / "capture.webm"
        manifest.write_text(
            '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
            'mediaPresentationDuration="PT1S" minBufferTime="PT1S" profiles="urn:mpeg:dash:profile:isoff-on-demand:2011">'
            '<Period><AdaptationSet mimeType="video/mp4"><Representation id="1" bandwidth="1000" width="160" '
            f'height="120"><BaseURL>file://{secret}</BaseURL></Representation></AdaptationSet></Period></MPD>')
        code, text = fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(manifest))
        self.assertEqual(code, 1, text)
        self.assertIn("content is not a video", text)
        # Registered by other means (a test run's media), ffmpeg still reads only the file itself.
        record = vrecord.load(self.out)
        vrecord.register_artifact(self.out, record, manifest, "video", commit=record["meta"]["head"], manual=True)
        vrecord.save(self.out, record)
        code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--max", "2")
        self.assertEqual(code, 3, text)
        self.assertEqual([a["kind"] for a in self.artifacts()], ["video"])

    def test_invalid_scene_threshold_is_refused(self):
        for value in ("0", "1", "-0.2", "nan"):
            with self.subTest(value=value), mock.patch.object(keyframes.subprocess, "run") as execute:
                self.assertEqual(fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--scene", value)[0], 1)
                execute.assert_not_called()

    def test_frames_without_reported_times_are_marked_estimated(self):
        source = self.scratch / "clip.webm"
        source.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(source))

        def fake_ffmpeg(command, **kwargs):
            pattern = Path(command[-1])
            for index in (1, 2):
                (pattern.parent / f"frame-{index:03d}.png").write_bytes(fixtures.PNG)
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(keyframes.subprocess, "run", side_effect=fake_ffmpeg):
            code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", "2", "--no-sheet")
        self.assertEqual(code, 0, text)
        frames = [a for a in self.artifacts() if a["kind"] == "keyframe"]
        self.assertEqual([(f["at_s"], f["at_s_estimated"]) for f in frames], [(0, True), (2, True)])

    def test_frames_cut_off_by_max_keep_their_reported_times(self):
        source = self.scratch / "clip.webm"
        source.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(source))

        def one_ahead(command, **kwargs):
            # ffmpeg 6 decoding H.264 has filtered one frame past -frames:v when it stops: showinfo
            # logs one time more than the frames written.
            for index in (1, 2, 3):
                (Path(command[-1]).parent / f"frame-{index:03d}.png").write_bytes(fixtures.PNG)
            log = "  Duration: 00:00:10.00, start\n" + showinfo_log((0, 1.2, 2.5, 3.1))
            return subprocess.CompletedProcess(command, 0, "", log)

        with mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(keyframes.subprocess, "run", side_effect=one_ahead):
            code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--scene", "0.02", "--max", "3",
                                        "--no-sheet")
        self.assertEqual(code, 0, text)
        frames = [a for a in self.artifacts() if a["kind"] == "keyframe"]
        self.assertEqual([(f.get("at_s"), f.get("at_s_estimated")) for f in frames],
                         [(0, None), (1.2, None), (2.5, None)])
        self.assertIn("frames stop at t=2.5s of a 10s video (--max 3 reached)", text)

    def test_scene_threshold_that_lets_almost_nothing_through_warns(self):
        source = self.scratch / "clip.webm"
        source.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(source))

        def one_frame(command, **kwargs):
            (Path(command[-1]).parent / "frame-001.png").write_bytes(fixtures.PNG)
            return subprocess.CompletedProcess(command, 0, "", showinfo_log((0,)))

        with mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(keyframes.subprocess, "run", side_effect=one_frame):
            code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--scene", "0.3", "--no-sheet")
        self.assertEqual(code, 0, text)
        self.assertIn("only 1 frame(s) passed --scene 0.3", text)

    def test_scene_mode_keeps_frame_times_on_old_and_new_ffmpeg(self):
        source = self.scratch / "clip.webm"
        source.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(source))
        # ffmpeg 4.x lacks -fps_mode; later releases dropped -vsync.
        for known, unknown in (("-fps_mode", "vsync"), ("-vsync", "fps_mode")):
            calls = []

            def ffmpeg(command, **kwargs):
                calls.append(command)
                if known not in command:
                    return subprocess.CompletedProcess(command, 1, "", f"Unrecognized option '{unknown}'.\n"
                                                                       "Error splitting the argument list")
                (Path(command[-1]).parent / "frame-001.png").write_bytes(fixtures.PNG)
                return subprocess.CompletedProcess(command, 0, "", showinfo_log((0,)))

            with self.subTest(option=known), mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                    mock.patch.object(keyframes.subprocess, "run", side_effect=ffmpeg):
                code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--scene", "0.3", "--no-sheet")
                self.assertEqual(code, 0, text)
                self.assertIn(known, calls[-1])
                self.assertEqual(calls[-1][calls[-1].index(known) + 1], "vfr")

    def test_video_changed_during_extraction_is_refused(self):
        source = self.scratch / "clip.webm"
        source.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(source))
        evidence = self.out / self.artifacts()[0]["path"]

        def tamper(command, **kwargs):
            evidence.write_bytes(b"replaced")
            (Path(command[-1]).parent / "frame-001.png").write_bytes(fixtures.PNG)
            return subprocess.CompletedProcess(command, 0, "pts_time:0", "pts_time:0")

        with mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(keyframes.subprocess, "run", side_effect=tamper):
            code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--no-sheet")
        self.assertEqual(code, 1, text)
        self.assertEqual([a["kind"] for a in self.artifacts()], ["video"])


class Narration(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge

    def observed_video(self, observed="Toast <b>Saved</b> --> shown"):
        """A video (ART-001) with keyframes at 0, 1.5 (cited) and 3.0 of a 4-second video."""
        video = self.scratch / "clip.webm"
        video.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(video))
        record = json.loads((self.out / vrecord.RECORD).read_text())
        frame = self.scratch / "frame-001.png"
        frame.write_bytes(fixtures.PNG)
        for at in (0.0, 1.5, 3.0):                                   # ART-002..004
            vrecord.register_artifact(self.out, record, frame, "keyframe", derived_from="ART-001",
                                      commit=record["meta"]["head"], at_s=at, video_duration_s=4.0)
        vrecord.save(self.out, record)
        self.merge({"criteria": [{"id": "AC-001", "statement": "A toast confirms the save", "levels": ["unit", "video"],
                                  "expected": {"video": "toast appears"}}]})
        self.observe(observed)

    def observe(self, observed):
        code, text = self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-003", "level": "video", "expected": "toast appears", "observed": observed,
             "matches": True}]}]})
        self.assertEqual(code, 0, text)

    def record(self):
        return json.loads((self.out / vrecord.RECORD).read_text())

    def fake_tools(self, calls, speech=b"\x01\x00" * 4000):
        def execute(command, **kwargs):
            calls.append(command)
            if "-o" in command:                                      # say: a short WAV per cue
                with wave.open(command[command.index("-o") + 1], "wb") as clip:
                    clip.setnchannels(1)
                    clip.setsampwidth(2)
                    clip.setframerate(8000)
                    clip.writeframes(speech)
            elif command[-1] == "-":                                # ffmpeg: decode validation
                return subprocess.CompletedProcess(command, 0, "frame=40\nprogress=end\n", "")
            else:                                                    # ffmpeg: the narrated copy
                Path(command[-1]).write_bytes(fixtures.WEBM + b" narrated")
            return subprocess.CompletedProcess(command, 0, "", "")
        return execute

    def narrate(self, *extra, speech=b"\x01\x00" * 4000):
        calls = []
        with mock.patch.object(narrate.shutil, "which", side_effect=lambda name: name if name in ("say", "ffmpeg") else None), \
                mock.patch.object(narrate.subprocess, "run", side_effect=self.fake_tools(calls, speech)):
            code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001", "--voice", "Kyoko", *extra)
        return code, text, calls

    def test_captions_open_with_the_criteria_then_say_what_each_cited_frame_shows(self):
        self.observed_video()
        timed = narrate.cues(self.record(), "ART-001")
        self.assertEqual(timed, [(0.0, 1.5, "AC-001: A toast confirms the save"),
                                 (1.5, 4.0, "AC-001 (変更後): Toast <b>Saved</b> --> shown")])
        captions = narrate.webvtt(timed)
        self.assertTrue(captions.startswith("WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.500\n"), captions)
        self.assertIn("00:00:01.500 --> 00:00:04.000\nAC-001 (変更後): Toast &lt;b&gt;Saved&lt;/b&gt; → shown\n",
                      captions)

    def test_player_captions_show_two_lines_at_a_time_and_leave_the_spoken_cues_alone(self):
        lined = [(0.0, 3.0, ["AC-001: one", "AC-002: two", "AC-003: <three>"]), (3.0, 4.0, ["AC-001 (変更後): shown"])]
        self.assertEqual(narrate.player_captions(lined),
                         "WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.500\nAC-001: one\nAC-002: two\n\n"
                         "2\n00:00:01.500 --> 00:00:03.000\nAC-003: &lt;three&gt;\n\n"
                         "3\n00:00:03.000 --> 00:00:04.000\nAC-001 (変更後): shown\n")
        self.assertIn(",AC-001: one\\NAC-002: two\n", narrate.ass(narrate.paged(lined)))
        self.observed_video()
        record = self.record()
        self.assertEqual(narrate.cues(record, "ART-001"),
                         [(start, end, " / ".join(lines)) for start, end, lines in narrate.cue_lines(record, "ART-001")])

    def test_narration_is_a_copy_beside_the_video_never_evidence(self):
        self.observed_video()
        code, text, calls = self.narrate()
        self.assertEqual(code, 0, text)
        self.assertEqual([c[0] for c in calls], ["say", "say", "ffmpeg", "ffmpeg"])
        self.assertIn("Kyoko", calls[0])
        mux = calls[-1]
        self.assertIn("-c:v", mux)
        self.assertEqual(mux[mux.index("-c:v") + 1], "copy")
        self.assertEqual(mux[mux.index("-c:s") + 1], "copy")         # WebM keeps the escaped WebVTT as is
        self.assertEqual(mux[mux.index("-disposition:a"):][:4], ["-disposition:a", "0", "-disposition:a:0", "default"])
        record = self.record()
        video, narration = record["artifacts"][0], record["artifacts"][-1]
        self.assertEqual(video["sha256"], hashlib.sha256(fixtures.WEBM).hexdigest())
        self.assertEqual((narration["kind"], narration["derived_from"], narration["tts"], narration["voice"]),
                         ("narration", "ART-001", "say", "Kyoko"))
        self.assertTrue(narration["path"].startswith("evidence/narration/ART-005-clip-narrated"), narration["path"])
        captions = narrate.webvtt(narrate.cues(record, "ART-001"))
        self.assertEqual(narration["cues_sha256"], narrate.cues_digest(captions))
        code, _ = self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-005", "level": "video", "expected": "toast appears", "observed": "toast appears",
             "matches": True}]}]})
        self.assertEqual(code, 0)
        evaluated = vrecord.evaluate(self.out, self.record())[0]["AC-001"]
        self.assertEqual(evaluated["levels"]["video"],
                         ("weak", "ART-005 is not a keyframe extracted from a captured video"))

    def test_the_dashboard_captions_every_player_and_flags_an_outdated_narration(self):
        self.observed_video()
        self.assertEqual(self.narrate()[0], 0)
        fixtures.quiet(render.main, str(self.out), "--lang", "en")
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("media-src 'self' data:;", page)
        vtt = base64.b64encode(narrate.player_captions(narrate.cue_lines(self.record(), "ART-001")).encode()).decode()
        # The captions are in the record's language (ja), whatever the page's.
        self.assertEqual(page.count(f'<track kind="captions" default srclang="ja" label="Captions" '
                                    f'src="data:text/vtt;base64,{vtt}">'), 2)
        self.assertIn('src="evidence/narration/ART-005-clip-narrated.webm"', page)
        self.assertNotIn("run narrate.py again", page)
        self.observe("Toast Saved shown, then gone")
        fixtures.quiet(render.main, str(self.out), "--lang", "en")
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("run narrate.py again", page)
        self.assertEqual(page.count("<track "), 1)                  # an outdated narration speaks alone

    def test_a_lone_surrogate_in_observed_text_is_captioned_as_its_escape(self):
        # A non-UTF-8 file name pasted into `observed` is kept by the record as \udcXX; the captions,
        # their digest and the spoken text spell it as its escape instead of failing to encode it.
        self.observed_video("file caf\udce9.png shown")
        captions = narrate.webvtt(narrate.cues(self.record(), "ART-001"))
        self.assertIn("file caf\\udce9.png shown", captions)
        self.assertEqual(self.narrate()[0], 0)
        code, text = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, text)
        shown = narrate.player_captions(narrate.cue_lines(self.record(), "ART-001"))
        self.assertIn("file caf\\udce9.png shown", shown)
        self.assertIn(base64.b64encode(shown.encode()).decode(), (self.out / "dashboard.html").read_text())

    def test_a_keyframe_changed_since_capture_says_nothing(self):
        self.observed_video()
        self.assertEqual(self.narrate()[0], 0)
        record = self.record()
        (self.out / record["artifacts"][2]["path"]).write_bytes(fixtures.PNG + b"tampered")      # ART-003
        broken = vrecord.artifact_problems(self.out, record)
        self.assertEqual(narrate.cues(record, "ART-001", broken), [])
        fixtures.quiet(render.main, str(self.out), "--lang", "en")
        page = (self.out / "dashboard.html").read_text()
        self.assertNotIn("<track ", page)
        self.assertIn("run narrate.py again", page)
        code, text, _ = self.narrate()
        self.assertEqual(code, 1, text)
        self.assertIn("every keyframe of ART-001 the observations cite changed since capture: ART-003", text)

    def test_mov_text_captions_are_given_as_ass_that_keeps_every_character(self):
        text = 'AC-001 (After): {"total": 1200} {\\i1}x back\\slash \\N y'
        script = narrate.ass([(0.0, 1.5, "AC-001: opening"), (1.5, 3.0, text)])
        self.assertIn("Style: Default,Arial,16,", script)          # without it the first caption has size 0
        dialogue = script.splitlines()[-1]
        self.assertEqual(dialogue.split(",,", 2)[0], "Dialogue: 0,0:00:01.50,0:00:03.00,Default")
        shown = dialogue.split(",,0,0,0,,", 1)[1]
        self.assertEqual(shown.replace(narrate.WORD_JOINER, ""), text)
        self.assertNotIn("{\\", shown)                               # no override block
        self.assertNotRegex(shown, r"\\[nN]")                        # no line break

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_an_mp4_narration_is_the_track_played_and_shows_its_captions_as_written(self):
        clip = self.scratch / "clip.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=duration=3:size=160x120:rate=10", "-f", "lavfi", "-i", "sine=duration=3",
                        "-shortest", str(clip)], check=True)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(clip))
        self.assertEqual(fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", "1", "--no-sheet")[0], 0)
        self.merge({"criteria": [{"id": "AC-001", "statement": "A test pattern plays", "levels": ["unit", "video"],
                                  "expected": {"video": "pattern"}}]})
        observed = 'Panel shows {"total": 1200} & {\\i1}<b>'
        self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-003", "level": "video", "expected": "pattern", "observed": observed, "matches": True}]}]})
        tone = ("import sys, wave\nwith wave.open(sys.argv[1], 'wb') as w:\n"
                "    w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b'\\x10\\x00' * 4000)")

        def speak(text_file, wav):
            return [sys.executable, "-c", tone, str(wav)]
        with mock.patch.object(narrate, "synthesizer", return_value=("espeak-ng", "ja", speak)):
            code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001")
        self.assertEqual(code, 0, text)
        narrated = self.out / self.record()["artifacts"][-1]["path"]
        probe = subprocess.run([FFMPEG, "-hide_banner", "-i", str(narrated)], capture_output=True, text=True).stderr
        audio = [line for line in probe.splitlines() if "Audio:" in line]
        self.assertEqual(len(audio), 2, probe)
        self.assertIn("(jpn): Audio", audio[0])                        # the narration comes first...
        self.assertIn("(default)", audio[0])                           # ...and is the one played
        self.assertNotIn("(default)", audio[1], probe)
        samples = self.scratch / "captions.bin"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-i", str(narrated), "-map", "0:s", "-c:s", "copy",
                        "-f", "data", str(samples)], check=True)
        data, cues = samples.read_bytes(), []
        while data:                                                    # tx3g samples: a 16-bit length, then the text
            size = int.from_bytes(data[:2], "big")
            cues.append(data[2:2 + size].decode().replace(narrate.WORD_JOINER, ""))
            data = data[2 + size:]
        self.assertEqual(cues, ["AC-001: A test pattern plays", f"AC-001 (変更後): {observed}"])

    def test_a_synthesizer_that_writes_no_audio_makes_no_narration(self):
        self.observed_video()
        code, text, calls = self.narrate(speech=b"")
        self.assertEqual(code, 3, text)
        self.assertIn("speech synthesis wrote no audio", text)
        self.assertNotIn("ffmpeg", [c[0] for c in calls])
        self.assertNotIn("narration", [a["kind"] for a in self.record()["artifacts"]])

    def test_missing_or_unreadable_speech_preserves_the_synthesis_error(self):
        self.observed_video()
        original = (self.out / vrecord.RECORD).read_bytes()
        overrun_chunk = b"RIFF" + struct.pack("<I", 12) + b"WAVEJUNK" + struct.pack("<I", 100)
        for payload in (None, b"not a WAV", b"RIFF", overrun_chunk):
            for bad_cue in (0, 1):
                with self.subTest(payload=payload, bad_cue=bad_cue):
                    calls = []
                    normal = self.fake_tools(calls)

                    def execute(command, **kwargs):
                        if "-o" in command and len(calls) == bad_cue:
                            calls.append(command)
                            if payload is not None:
                                Path(command[command.index("-o") + 1]).write_bytes(payload)
                            return subprocess.CompletedProcess(command, 0, "", "")
                        return normal(command, **kwargs)

                    with mock.patch.object(narrate.shutil, "which", side_effect=lambda name: name), \
                            mock.patch.object(narrate.subprocess, "run", side_effect=execute):
                        code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001", "--voice", "Kyoko")
                    self.assertEqual(code, 3, text)
                    self.assertIn("speech synthesis wrote no readable WAV", text)
                    self.assertNotIn("ffmpeg", [c[0] for c in calls])
                    self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)

    def test_truncated_speech_is_refused_before_mux_or_registration(self):
        self.observed_video()
        original = (self.out / vrecord.RECORD).read_bytes()
        for remaining in (0, 3, 4):
            for bad_cue in (0, 1):
                with self.subTest(remaining=remaining, bad_cue=bad_cue):
                    calls = []
                    normal = self.fake_tools(calls, speech=b"\x01\x00" * 80)

                    def execute(command, **kwargs):
                        index = len(calls)
                        result = normal(command, **kwargs)
                        if "-o" in command and index == bad_cue:
                            clip = Path(command[command.index("-o") + 1])
                            clip.write_bytes(clip.read_bytes()[:44 + remaining])
                        return result

                    with mock.patch.object(narrate.shutil, "which", side_effect=lambda name: name), \
                            mock.patch.object(narrate.subprocess, "run", side_effect=execute):
                        code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001", "--voice", "Kyoko")
                    self.assertEqual(code, 3, text)
                    self.assertIn("speech synthesis wrote incomplete audio", text)
                    self.assertNotIn("ffmpeg", [c[0] for c in calls])
                    self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)

    def test_invalid_speech_frame_layout_or_sample_rate_is_refused(self):
        self.observed_video()
        original = (self.out / vrecord.RECORD).read_bytes()
        for problem in ("partial frame", "zero sample rate"):
            with self.subTest(problem=problem):
                calls = []
                normal = self.fake_tools(calls, speech=b"\x01\x00" * 80)

                def execute(command, **kwargs):
                    result = normal(command, **kwargs)
                    if "-o" in command:
                        clip = Path(command[command.index("-o") + 1])
                        data = bytearray(clip.read_bytes())
                        if problem == "partial frame":
                            data.pop()
                            struct.pack_into("<I", data, 4, len(data) - 8)
                            struct.pack_into("<I", data, 40, 159)
                        else:
                            struct.pack_into("<I", data, 24, 0)
                        clip.write_bytes(data)
                    return result

                with mock.patch.object(narrate.shutil, "which", side_effect=lambda name: name), \
                        mock.patch.object(narrate.subprocess, "run", side_effect=execute):
                    code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001", "--voice", "Kyoko")
                self.assertEqual(code, 3, text)
                self.assertIn("speech synthesis wrote", text)
                self.assertNotIn("ffmpeg", [c[0] for c in calls])
                self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)

    def test_unwritable_pcm_formats_are_refused_before_joining(self):
        self.observed_video()
        original = (self.out / vrecord.RECORD).read_bytes()
        for channels, width, rate in ((1, 5, 8000), (1, 8, 8000), (65535, 2, 8), (1, 2, 0xffffffff)):
            with self.subTest(channels=channels, width=width, rate=rate):
                calls = []
                frame_bytes = channels * width
                fmt = struct.pack("<HHIIHH", 1, channels, rate, min(rate * frame_bytes, 0xffffffff),
                                  min(frame_bytes, 65535), width * 8)
                body = b"WAVEfmt " + struct.pack("<I", len(fmt)) + fmt
                body += b"data" + struct.pack("<I", frame_bytes) + b"\x01" * frame_bytes
                payload = b"RIFF" + struct.pack("<I", len(body)) + body

                def execute(command, **kwargs):
                    calls.append(command)
                    Path(command[command.index("-o") + 1]).write_bytes(payload)
                    return subprocess.CompletedProcess(command, 0, "", "")

                with mock.patch.object(narrate.shutil, "which", side_effect=lambda name: name), \
                        mock.patch.object(narrate.subprocess, "run", side_effect=execute):
                    code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001", "--voice", "Kyoko")
                self.assertEqual(code, 3, text)
                self.assertIn("speech synthesis wrote no readable WAV", text)
                self.assertNotIn("ffmpeg", [c[0] for c in calls])
                self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)

    def test_joined_speech_keeps_samples_and_does_not_overlap_cues(self):
        scratch = self.scratch / "speech"
        scratch.mkdir()
        samples = [b"\x01\x00" * 4, b"\x02\x00" * 2, b"\x03\x00" * 2]

        def execute(command, timeout, what):
            with wave.open(command[0], "wb") as clip:
                clip.setparams((1, 2, 8, 0, "NONE", "not compressed"))
                clip.writeframes(samples.pop(0))

        with mock.patch.object(narrate, "run", side_effect=execute):
            track, until = narrate.speak_all([(0.0, 0.25, "one"), (0.25, 1.0, "two"), (1.0, 2.0, "three")],
                                             lambda text, wav: [str(wav)], scratch, 5)
        with wave.open(str(track), "rb") as reader:
            self.assertEqual(reader.getparams()[:4], (1, 2, 8, 10))
            self.assertEqual(reader.readframes(10), b"\x01\x00" * 4 + b"\x02\x00" * 2
                             + b"\x00\x00" * 2 + b"\x03\x00" * 2)
        self.assertEqual(until, 1.25)

    def test_a_voice_of_the_language_is_found_however_its_line_is_spaced(self):
        listing = ("Albert              en_US    # Hello! My name is Albert.\n"
                   "Eddy (日本語（日本）) ja_JP    # こんにちは！\n")
        with mock.patch.object(narrate.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, listing, "")):
            self.assertEqual(narrate.default_say_voice("say", "ja", 5), "Eddy (日本語（日本）)")
            self.assertEqual(narrate.default_say_voice("say", "en", 5), "Albert")

    def test_a_video_no_observation_cites_is_refused(self):
        video = self.scratch / "clip.webm"
        video.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(video))
        code, text, calls = self.narrate()
        self.assertEqual(code, 1, text)
        self.assertIn("no observation cites a keyframe of ART-001", text)
        self.assertEqual(calls, [])

    def test_without_a_synthesizer_the_narration_is_not_made(self):
        self.observed_video()
        with mock.patch.object(narrate.shutil, "which", side_effect=lambda name: "ffmpeg" if name == "ffmpeg" else None):
            code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001")
        self.assertEqual(code, 3, text)
        self.assertIn("no speech synthesizer", text)
        self.assertNotIn("narration", [a["kind"] for a in self.record()["artifacts"]])

    @unittest.skipUnless(FFMPEG and (shutil.which("say") or shutil.which("espeak-ng")),
                         "ffmpeg or a speech synthesizer is not installed")
    def test_a_real_video_gets_spoken_captions(self):
        clip = self.scratch / "clip.webm"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=duration=3:size=160x120:rate=10", "-c:v", "libvpx", str(clip)], check=True)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(clip))
        self.assertEqual(fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", "1", "--no-sheet")[0], 0)
        self.merge({"criteria": [{"id": "AC-001", "statement": "A test pattern plays", "levels": ["unit", "video"],
                                  "expected": {"video": "pattern"}}]})
        self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-003", "level": "video", "expected": "pattern", "observed": "colour bars <b> & more",
             "matches": True}]}]})
        code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001")
        if code == 3 and "speech synthesis wrote no audio" in text:
            self.skipTest("the speech synthesizer makes no sound here (a sandboxed say)")
        self.assertEqual(code, 0, text)
        narrated = self.out / self.record()["artifacts"][-1]["path"]
        probe = subprocess.run([FFMPEG, "-hide_banner", "-i", str(narrated)], capture_output=True, text=True).stderr
        self.assertIn("Audio: opus", probe)
        self.assertIn("Subtitle: webvtt", probe)
        subtitles = subprocess.run([FFMPEG, "-v", "error", "-i", str(narrated), "-map", "0:s", "-c:s", "copy",
                                    "-f", "webvtt", "-"], capture_output=True, text=True).stdout
        self.assertIn("colour bars &lt;b&gt; &amp; more", subtitles)


class Dashboard(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge
    merge_criterion = fixtures.Pipeline.merge_criterion
    criterion = fixtures.Pipeline.criterion
    run_suite = fixtures.Pipeline.run_suite
    base_worktree = fixtures.Pipeline.base_worktree
    full_run = fixtures.Pipeline.full_run
    capture_video = fixtures.Pipeline.capture_video

    def page(self):
        code, text = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, text)
        return (self.out / "dashboard.html").read_text(), text

    def test_observation_card_index_lightbox_and_cases(self):
        self.full_run()
        self.merge_criterion(verdict="Partial")
        page, text = self.page()
        self.assertIn('<div class="obs after">', page)
        self.assertIn('<div class="obs before">', page)
        self.assertIn('<span class="state before">Before</span>', page)
        self.assertIn('<div class="cmp-col before">', page)       # the before column beside the after one
        self.assertIn('<div class="cmp-col after">', page)
        self.assertIn('id="compare"', page)                       # the overview of every pair
        self.assertIn('href="#compare"', page)
        self.assertIn("<th>Before (base)</th><th>After (head)</th>", page)
        self.assertIn('href="#RUN-004">RUN-004</a> <span class="chip failed">', page)  # the unit test before
        # Each level's before picture comes ahead of (left of) its after picture.
        self.assertLess(page.index('href="#lb-ART-012"'), page.index('href="#lb-ART-006"'))
        self.assertIn('href="#lb-ART-006"', page)
        self.assertIn('id="lb-ART-006"', page)
        self.assertIn("1×1", page)
        self.assertIn('id="evidence"', page)
        self.assertIn("not cited", page)                     # ART-003: a screenshot no criterion cites
        self.assertIn('<tr class="cited">', page)            # cart::test_total in a run's case table
        self.assertIn("The declared verdict differs from the computed one", page)
        self.assertIn("Content-Security-Policy", page)
        # The only script is the fixed one, and the policy allows exactly it by hash.
        self.assertEqual(page.count("<script"), 1)
        self.assertIn(f"<script>{render.SCRIPT}</script>", page)
        self.assertIn(f"script-src 'sha256-{render.SCRIPT_HASH}'", page)
        self.assertEqual(render.SCRIPT_HASH, base64.b64encode(hashlib.sha256(render.SCRIPT.encode()).digest()).decode())
        self.assertIn("Partial 1", text)                    # the more cautious declared verdict is counted
        self.assertIn("AC-001 Partial: The cart shows the total — declared Partial (evidence: Verified)", text)

    def test_each_image_pair_switches_between_2up_swipe_onion_skin_and_difference(self):
        self.full_run()
        self.merge_criterion()
        page, _ = self.page()
        overview = page[page.index('id="compare"'):page.index('<section class="crit')]
        # 2-up, the pictures side by side, is the default; the modes switch as radio buttons, without script.
        self.assertIn('<input type="radio" class="m-2up" name="m-AC-001-visual" id="m-AC-001-visual-2up" checked>', overview)
        for mode, label in (("swipe", "Swipe"), ("onion", "Onion skin"), ("diff", "Difference")):
            self.assertIn(f'<label class="l-{mode}" for="m-AC-001-visual-{mode}">{label}</label>', overview)
        self.assertIn('<p class="diff-note">100.00% of pixels changed · box x=0 y=0 1×1</p>', overview)
        self.assertIn('<div class="view v-2up pair-body"><div class="before"><span class="state before">Before</span>'
                      '<span class="shot" style="aspect-ratio:1/1;width:min(100%,calc(62vh*1.0000))"><a href="#lb-ART-012">',
                      overview)
        # The changed regions are numbered over every view of the pair, listed as text, and can be hidden.
        box = ('<span class="marks" aria-hidden="true"><span class="rg" style="left:0.000%;top:0.000%;width:100.000%;'
               'height:100.000%"><b>1</b></span></span>')
        visual = overview[:overview.index('id="lb-diff-AC-001-visual"')]
        self.assertEqual(visual.count(box), 5)        # 2-up before and after, swipe, onion skin, difference
        self.assertIn('<ol class="regions" aria-label="Changed regions"><li><b>1</b>x=0 y=0 1×1 (1 px)</li></ol>', overview)
        self.assertIn('<input type="checkbox" class="m-marks" id="m-AC-001-visual-marks" checked>', overview)
        self.assertIn('<label class="toggle" for="m-AC-001-visual-marks">Mark changes</label>', overview)
        self.assertIn('<p class="dims">1×1 px · 70 B</p>', overview)
        # Swipe and onion skin lay the after picture over the before one; the sliders are the script's.
        self.assertIn('<img src="evidence/screenshot/ART-012-cart.png" alt="ART-012">'
                      '<img class="top-img" src="evidence/screenshot/ART-006-cart.png" alt="ART-006">', overview)
        # Before and after are named above the stage, so no label covers a picture or its marks.
        self.assertIn('<p class="stage-head" style="width:min(100%,calc(62vh*1.0000))"><span class="state before">Before</span>'
                      '<span class="state after">After</span></p><div class="stage checker"', overview)
        self.assertNotRegex(overview, r'<div class="stage checker"(?:(?!</div>).)*class="state ')
        self.assertIn('data-mix="swipe"', overview)
        self.assertIn('data-mix="onion"', overview)
        self.assertIn('<a href="#lb-diff-AC-001-visual"><img class="checker" loading="lazy" src="data:image/png;base64,', overview)
        self.assertIn('id="lb-diff-AC-001-video"', overview)
        self.assertIn("ART-012 → ART-006", overview)
        self.assertIn('href="#compare"><span>Before and after</span><span class="count">2</span></a>', page)

    def test_the_same_picture_before_and_after_shows_no_change(self):
        with mock.patch.object(fixtures, "PNG_BEFORE", fixtures.PNG):
            self.full_run()
        self.merge_criterion()
        page, text = self.page()
        self.assertIn('<p class="diff-note weak">Before and after have the same pixels: no change is shown</p>', page)
        self.assertNotIn('class="m-diff"', page)                 # no Difference mode without a difference
        self.assertIn('class="m-swipe"', page)
        self.assertNotIn('class="marks"', page)
        self.assertIn("visual: the before and after visual pictures are the same (ART-012 = ART-006)", text)
        self.assertIn("video: the before and after video pictures are the same (ART-016 = ART-014)", text)

    def test_a_transparency_key_and_an_alpha_channel_cannot_fake_a_visual_change(self):
        before = png([bytes((255, 0, 0))], color=2, alphas=struct.pack(">HHH", 255, 0, 0))
        after = png([bytes((255, 0, 0, 0))])
        with mock.patch.object(fixtures, "PNG_BEFORE", before), mock.patch.object(fixtures, "PNG", after):
            self.full_run()
        self.merge_criterion()
        result = vrecord.evaluate(self.out, vrecord.load(self.out))[0]["AC-001"]
        self.assertEqual(result["levels"]["visual"][0], "weak")
        self.assertEqual(result["levels"]["video"][0], "weak")
        page, _ = self.page()
        self.assertIn("Before and after have the same pixels: no change is shown", page)
        code, text = fixtures.quiet(fixtures.contract_check.main, str(self.out))
        self.assertEqual(code, 1, text)
        self.assertIn("declares Verified but the evidence supports Partial", text)

    def test_invisible_colour_changes_cannot_make_visual_evidence_verified(self):
        before = png([bytes((255, 0, 0, 0))])
        after = png([bytes((0, 0, 255, 0))])
        with mock.patch.object(fixtures, "PNG_BEFORE", before), mock.patch.object(fixtures, "PNG", after):
            self.full_run()
        self.assertEqual(self.merge_criterion()[0], 0)
        result = vrecord.evaluate(self.out, vrecord.load(self.out))[0]["AC-001"]
        self.assertEqual(result["computed"], "Partial")
        self.assertEqual(result["levels"]["visual"][0], "weak")
        self.assertEqual(result["levels"]["video"][0], "weak")
        page, _ = self.page()
        self.assertIn("Before and after have the same pixels: no change is shown", page)
        self.assertNotIn('class="m-diff"', page)
        code, text = fixtures.quiet(fixtures.contract_check.main, str(self.out))
        self.assertEqual(code, 1, text)
        self.assertIn("declares Verified but the evidence supports Partial", text)

    def test_a_required_level_with_nothing_cited_shows_as_an_empty_pair(self):
        self.merge({"criteria": [{"id": "AC-001", "statement": "The cart shows the total",
                                  "levels": ["unit", "visual"], "verdict": "Unverified"}]})
        page, _ = self.page()
        overview = page[page.index('id="compare"'):page.index('<section class="crit')]
        self.assertIn('<span class="lvl">visual</span>', overview)
        self.assertEqual(overview.count('<p class="cmp-none">none cited</p>'), 2)      # before and after
        self.assertIn('<div class="cmp-col before"><span class="state before">Before</span>'
                      '<p class="cmp-none">none cited</p></div>', page)                 # in the criterion too

    def test_the_overview_shows_a_mismatch_before_a_match(self):
        self.full_run()
        mismatch = {"artifact": "ART-009", "level": "visual", "expected": "total 1,200", "observed": "total 0",
                    "matches": False}
        self.merge_criterion(verdict="Failed", observations=[*self.criterion()["observations"], mismatch])
        page, _ = self.page()
        overview = page[page.index('id="compare"'):page.index('<section class="crit')]
        self.assertIn('href="#lb-ART-009"', overview)
        self.assertNotIn('href="#lb-ART-006"', overview)
        self.assertIn('<span class="failed">✕</span> total 0', overview)
        # A match hidden behind the thumbnail is counted, a hidden mismatch is named.
        self.assertIn('<span class="note"> +1</span>', overview)
        second = {**mismatch, "artifact": "ART-003", "observed": "no total"}
        self.merge_criterion(verdict="Failed", observations=[second, *self.criterion()["observations"], mismatch])
        page, _ = self.page()
        overview = page[page.index('id="compare"'):page.index('<section class="crit')]
        self.assertIn('href="#lb-ART-003"', overview)                           # the first mismatch
        self.assertIn('<span class="note"> +2 · <span class="failed">✕ 1</span></span>', overview)

    def test_conclusion_says_whether_there_is_a_problem(self):
        self.full_run()
        self.merge_criterion()
        page, _ = self.page()
        self.assertIn('<h1 id="verdict">No problems found</h1>', page)
        self.assertIn("The one acceptance criterion is verified by evidence.", page)
        self.assertNotIn("VIOLATION", page)
        # A verified row has nothing to explain: no reason under it, not "no required levels".
        self.assertNotIn('<span class="why">', page)
        self.assertNotIn("no required levels", page)
        self.merge({"criteria": [{"id": "AC-002", "statement": "coupon", "levels": ["unit", "e2e"], "verdict": "Partial",
                                  "checks": [{"run": "RUN-001", "test": "cart::test_other", "level": "unit"}]}]})
        page, _ = self.page()
        self.assertIn('<h1 id="verdict">Needs attention: not fully verified</h1>', page)
        self.assertIn("No failure was found.", page)
        self.assertIn("1 acceptance criterion is not fully verified.", page)
        self.assertIn("The gate reports 1 violation.", page)
        self.assertIn('<dd>1 violation</dd>', page)
        self.assertIn("AC-002 is Partial; name it in limitations or decisions", page)   # the gate at render time
        (self.out / "evidence/screenshot/ART-006-cart.png").write_bytes(b"edited")
        page, _ = self.page()
        self.assertIn('<h1 id="verdict">Problems found</h1>', page)
        self.assertIn("1 evidence file changed or went missing since capture.", page)
        code, _ = fixtures.quiet(render.main, str(self.out), "--lang", "ja")
        self.assertEqual(code, 0)
        self.assertIn('<span class="vio">違反</span>', (self.out / "dashboard.html").read_text())

    def test_matrix_viewer_and_status_messages_reach_keyboard_and_screen_readers(self):
        self.full_run()
        self.merge_criterion(verdict="Partial")
        page, _ = self.page()
        # The reason sits under its criterion, and only the levels some criterion requires get a column.
        matrix = page[page.index('id="criteria"'):page.index('data-empty="criteria"')]
        self.assertIn('<span class="why">Reason: declared Partial (evidence: Verified)</span>', matrix)
        self.assertNotIn("<th>Reason</th>", matrix)
        self.assertNotIn("<th>perf</th>", matrix)
        # The image viewer is a named modal dialog; the script moves focus into it and keeps Tab there.
        self.assertIn('<div class="lb" id="lb-ART-006" role="dialog" aria-modal="true" aria-label="ART-006">', page)
        self.assertIn('else if(e.key==="Tab")', render.SCRIPT)
        # Filtering and copying report their outcome in status regions; no one-key shortcut is bound.
        self.assertIn('<p class="empty js-only" role="status" data-empty="criteria" data-label="Nothing matches"></p>', page)
        self.assertIn('<p class="sr-only" role="status" data-live></p>', page)
        self.assertIn('data-fail="Copy failed"', page)
        self.assertNotIn('e.key==="/"', render.SCRIPT)
        # Sorting goes through a real button, and the transparent swipe slider shows its focus.
        self.assertIn('btn.className="sort"', render.SCRIPT)
        self.assertIn(".stage:has(input[type=range]:focus-visible){outline:", render.CSS)

    def test_light_theme_status_text_meets_text_contrast(self):
        def rgb(value):
            value = value.lstrip("#")
            value = value if len(value) == 6 else "".join(c * 2 for c in value)
            return [int(value[i:i + 2], 16) for i in (0, 2, 4)]

        def luminance(colour):
            linear = [c / 255 / 12.92 if c / 255 <= 0.03928 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in colour]
            return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

        def mix(colour, base, share):
            return [c * share + b * (1 - share) for c, b in zip(colour, base)]

        root = dict(re.findall(r"--([a-z-]+):(#[0-9a-f]{3,6})\b", render.CSS.split("}")[0]))
        surface = rgb(root["surface"])
        for name, cell in (("ok", 0.09), ("weak", 0.11), ("failed", 0.11), ("na", 0)):
            ink, tone = rgb(root[name + "-ink"]), rgb(root[name])
            # The chip's tint mixes its own ink into the cell's tint of the tone: the worst case on the page.
            background = mix(ink, mix(tone, surface, cell), 0.11)
            light, dark = sorted((luminance(ink), luminance(background)), reverse=True)
            self.assertGreaterEqual((light + 0.05) / (dark + 0.05), 4.5, name)

    def test_both_languages_have_the_same_labels_and_counts_agree_in_english(self):
        self.assertEqual(set(render.TEXT["ja"]), set(render.TEXT["en"]))
        en, ja = render.TEXT["en"], render.TEXT["ja"]
        self.assertEqual(render.counted(en, "gate_n", 1), "1 violation")
        self.assertEqual(render.counted(en, "gate_n", 0), "0 violations")
        self.assertEqual(render.counted(en, "truncated", 2), "2 more lines not shown or compared")
        self.assertEqual(render.counted(ja, "gate_n", 1), "違反 1 件")
        self.assertEqual(render.counted(en, "empty", 0), "No acceptance criteria are recorded.")

    def test_each_review_is_labelled_by_who_made_it_and_counted_without_a_tone(self):
        self.assertEqual(render.reviewer_kind({}, "Claude Code (m)"), "self")       # names no one: the assessor's
        self.assertEqual(render.reviewer_kind({"reviewer": " Claude Code (m) "}, "Claude Code (m)"), "self")
        self.assertEqual(render.reviewer_kind({"reviewer": "fresh-reviewer"}, "Claude Code (m)"), "other")
        self.assertEqual(render.reviewer_kind({"reviewer": "agent"}, ""), "unknown")   # nothing to compare with
        obs = {"artifact": "ART-001", "level": "visual", "expected": "total", "observed": "total", "matches": True}
        card = render.observation_card(obs, "ok", "", {}, {}, [], render.TEXT["en"], assessor="Claude Code (m)")
        self.assertIn('<dd>—<span class="rv rv-self">self-review (the assessor)</span></dd>', card)
        self.full_run()
        self.merge_criterion()
        page, _ = self.page()
        # The fixture records no assessor, so its "agent" reviews can be neither self nor another's.
        self.assertEqual(page.count('<span class="rv rv-unknown">no assessor recorded to compare with</span>'), 4)
        self.assertIn('<dl class="kpi"><dt>Observations by another reviewer</dt><dd>0<small> / 4</small></dd></dl>', page)

    def test_the_page_says_how_to_check_it_without_trusting_its_author(self):
        self.full_run()
        self.merge_criterion()
        page, _ = self.page()
        record = json.loads((self.out / vrecord.RECORD).read_text())
        digest = hashlib.sha256((self.out / vrecord.RECORD).read_bytes()).hexdigest()
        self.assertIn('href="#recheck"', page)
        # Folded under the conclusion, ahead of the decisions and the evidence.
        self.assertLess(page.index('<section class="hero'), page.index('id="recheck"'))
        self.assertLess(page.index('id="recheck"'), page.index('id="decisions"'))
        self.assertIn('<code class="cmd">python3 &lt;skill&gt;/scripts/contract_check.py .</code>', page)
        self.assertIn(f"its SHA-256 must be {digest} (sha256sum on Linux)", page)
        self.assertIn('<code class="cmd">shasum -a 256 verification.json</code>', page)
        # The example file is a cited picture, with the hash the record holds for it.
        cited = {obs["artifact"] for obs in record["criteria"][0]["observations"]}
        art = next(a for a in record["artifacts"] if a["id"] in cited and a["kind"] in render.IMAGE_KINDS)
        self.assertIn(f"Evidence {art['id']}: its SHA-256 must be {art['sha256']}", page)
        self.assertIn(f'<code class="cmd">shasum -a 256 {art["path"]}</code>', page)
        self.assertIn("it is not a signature", page)
        # A changed file is never offered as the example to compare with.
        (self.out / art["path"]).write_bytes(b"edited")
        page, _ = self.page()
        self.assertNotIn(f"Evidence {art['id']}:", page)
        self.assertIn("Evidence ART-", page)

    def test_localized_labels_long_text_non_image_citations_and_run_commands(self):
        self.full_run()
        long = "x" * 400
        self.merge({"criteria": [{"id": "AC-001", "statement": long, "levels": ["unit", "e2e", "visual"],
                                  "expected": {"visual": "total"}}], "limitations": [long]})
        self.merge({"criteria": [{"id": "AC-001", "verdict": "Partial", "observations": [
            {"artifact": "ART-001", "level": "visual", "expected": "total", "observed": "a log", "matches": True}]}]})
        code, _ = fixtures.quiet(render.main, str(self.out))       # the record's language, ja
        self.assertEqual(code, 0)
        page = (self.out / "dashboard.html").read_text()
        self.assertIn("件 / 全 1 件", page)
        self.assertIn("件成功", page)
        self.assertNotIn(" passed, ", page)
        self.assertNotIn('<img loading="lazy" src="evidence/log/', page)   # a cited log is a link, not an image
        self.assertIn('<a href="evidence/log/ART-001-output.log.txt">ART-001</a>', page)
        self.assertIn('<code class="cmd">', page)
        self.assertIn("suite.py", page)
        self.assertIn(".obs>*{min-width:0}", page)
        self.assertIn('href="#next_steps"', page)

    def test_a_skipped_case_is_not_counted_as_failing_in_a_runs_details(self):
        run = {"id": "RUN-001", "label": "head", "command": ["pytest"], "cwd": "/repo",
               "junit": {"cases": [{"name": "a", "classname": "t", "status": "passed"},
                                   {"name": "b", "classname": "t", "status": "skipped"}]}}
        folded = render.run_details(run, {}, {}, {}, render.TEXT["en"])
        self.assertTrue(folded.startswith("<details><summary>"), folded[:80])   # nothing failed: closed
        self.assertNotIn("✕", folded.split("</summary>")[0])
        run["junit"]["cases"][1]["status"] = "flaky"
        folded = render.run_details(run, {}, {}, {}, render.TEXT["en"])
        self.assertIn('<details open><summary>Test cases 2 · <span class="failed">✕ 1</span>', folded)

    def test_a_dirty_head_run_is_not_counted_and_says_why(self):
        (self.repo / "stray.py").write_text("x = 1\n")      # untracked and not ignored: the run is dirty
        code, _ = self.run_suite("unit", "head")
        self.assertEqual(code, 3)
        page, _ = self.page()
        self.assertIn('<dl class="kpi cool"><dt>Runs that count</dt><dd>0<small> / 1</small>', page)
        row = page.split('<tr id="RUN-001">', 1)[1].split("</tr>", 1)[0]
        self.assertIn('data-label="Why it does not count"', row)
        self.assertIn('<span class="chip failed">✕</span> RUN-001 ran on a changed checkout; '
                      'a dirty head run never counts</td>', row)

    def test_summary_names_each_criterion_that_is_not_verified(self):
        self.run_suite("unit", "head")
        self.merge({"criteria": [{"id": "AC-001", "statement": "total", "levels": ["unit", "e2e"],
                                  "checks": [{"run": "RUN-001", "test": "cart::test_total", "level": "unit"}],
                                  "verdict": "Partial"}]})
        _, text = self.page()
        self.assertIn("Partial 1", text)
        self.assertIn("AC-001 Partial: total — e2e: no evidence cited", text)

    def test_summary_gives_the_rationale_of_a_not_applicable_criterion(self):
        self.merge({"criteria": [{"id": "AC-001", "statement": "Old export", "levels": ["unit"],
                                  "verdict": "NotApplicable", "rationale": "export was removed"}],
                    "decisions": ["AC-001 is out of scope"]})
        page, text = self.page()
        self.assertIn("AC-001 NotApplicable: Old export — export was removed", text)
        self.assertNotIn("no evidence cited", text)

    def test_summary_gives_a_reason_for_every_criterion_it_names(self):
        self.merge({"criteria": [{"id": "AC-001", "statement": "total", "verdict": "Unverified"},
                                 {"id": "AC-002", "statement": "export", "levels": ["unit", "visual"],
                                  "expected": {"before:visual": "the old total"}, "verdict": "Unverified"}]})
        self.merge({"criteria": [{"id": "AC-002", "observations": [
            {"artifact": "ART-009", "level": "visual", "state": "before", "expected": "the old total",
             "observed": "the old total", "matches": True}]}]})
        _, text = self.page()
        self.assertIn("AC-001 Unverified: total — no required levels", text)
        # A cited before picture is evidence; what is missing is the picture after the change.
        self.assertIn("AC-002 Unverified: export — unit: no evidence cited; visual: no after visual at the pinned head cited",
                      text)

    def test_a_non_utf8_name_in_the_record_is_printed_as_its_escape(self):
        # A checkout under a non-UTF-8 directory keeps the name as a lone surrogate; a strict UTF-8
        # stdout (any UTF-8 locale but C) must not turn the summary or the gate into a traceback.
        self.run_suite("unit", "head")
        self.merge({"criteria": [{"id": "AC-001", "statement": "total", "levels": ["unit"], "verdict": "Verified",
                                  "checks": [{"run": "RUN-001", "test": "caf\udce9::total", "level": "unit"}]}]})
        env = {**os.environ, "PYTHONIOENCODING": "utf-8:strict"}
        for script, args in (("render.py", ["--lang", "en"]), ("contract_check.py", ["--no-render"])):
            with self.subTest(script=script):
                proc = subprocess.run([sys.executable, str(fixtures.SCRIPTS / script), str(self.out), *args],
                                      capture_output=True, env=env)
                self.assertNotIn(b"Traceback", proc.stderr, proc.stderr)
                self.assertIn(b"caf\\udce9::total is not in RUN-001", proc.stdout)
                self.assertEqual(proc.returncode, 0 if script == "render.py" else 1, proc.stderr)

    def test_keyframes_link_into_their_video_and_credit_it(self):
        video = self.scratch / "clip.webm"
        video.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(video))
        record = json.loads((self.out / vrecord.RECORD).read_text())
        frame = self.scratch / "frame-001.png"
        frame.write_bytes(fixtures.PNG)
        for at in (0.0, 2.5, 2.5):                           # a repeated extraction of t=2.5
            vrecord.register_artifact(self.out, record, frame, "keyframe", derived_from="ART-001",
                                      commit=record["meta"]["head"], at_s=at)
        vrecord.save(self.out, record)
        self.merge({"criteria": [{"id": "AC-001", "statement": "toast", "levels": ["unit", "video"],
                                  "expected": {"video": "toast appears"}}]})
        self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-004", "level": "video", "expected": "toast appears", "observed": "toast appears",
             "matches": True}]}]})
        page, _ = self.page()
        self.assertIn("evidence/video/ART-001-clip.webm#t=2.5", page)
        self.assertIn('poster="evidence/keyframe/ART-002-frame-001.png"', page)
        strip = page.split('<div class="strip">', 1)[1].split("</div></div>", 1)[0]
        self.assertEqual(strip.count("<figure>"), 2, strip)  # t=2.5 shown once, the cited frame
        self.assertIn("ART-004", strip)
        self.assertNotIn("ART-003", strip)
        self.assertIn("(via ART-004)", page)


    def test_contact_sheet_is_an_overview_not_evidence_and_matches_the_cited_extraction(self):
        video = self.scratch / "clip.webm"
        video.write_bytes(fixtures.WEBM)
        fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(video))
        record = json.loads((self.out / vrecord.RECORD).read_text())
        frame = self.scratch / "frame-001.png"
        frame.write_bytes(fixtures.PNG)
        head = record["meta"]["head"]
        for at in (0.0, 1.0):                                # first extraction: ART-002, ART-003
            vrecord.register_artifact(self.out, record, frame, "keyframe", derived_from="ART-001", commit=head,
                                      at_s=at)
        vrecord.register_artifact(self.out, record, frame, "keyframe", derived_from="ART-001", commit=head,
                                  sheet=True, frames=["ART-002", "ART-003"])          # ART-004
        vrecord.register_artifact(self.out, record, frame, "keyframe", derived_from="ART-001", commit=head,
                                  at_s=5.0)                                           # ART-005
        vrecord.register_artifact(self.out, record, frame, "keyframe", derived_from="ART-001", commit=head,
                                  sheet=True, frames=["ART-005"])                     # ART-006, newest
        vrecord.save(self.out, record)
        self.merge({"criteria": [{"id": "AC-001", "statement": "toast", "levels": ["unit", "video"],
                                  "expected": {"video": "toast appears"}}]})

        def observe(artifact):
            code, text = self.merge({"criteria": [{"id": "AC-001", "observations": [
                {"artifact": artifact, "level": "video", "expected": "toast appears", "observed": "toast appears",
                 "matches": True}]}]})
            if code:
                return code, "refused"
            return vrecord.evaluate(self.out, json.loads((self.out / vrecord.RECORD).read_text()))[0]["AC-001"]

        self.assertEqual(observe("ART-004")["levels"]["video"][0], "weak")
        mismatch = self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-004", "level": "video", "expected": "toast appears", "observed": "no toast",
             "matches": False}]}]})
        self.assertEqual(mismatch[0], 0, mismatch[1])
        evaluated = vrecord.evaluate(self.out, json.loads((self.out / vrecord.RECORD).read_text()))[0]["AC-001"]
        self.assertEqual(evaluated["levels"]["video"][0], "failed")    # a mismatch seen on a sheet counts
        self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-004", "level": "video", "expected": "toast appears", "observed": "no toast",
             "matches": False},
            {"artifact": "ART-003", "level": "video", "expected": "toast appears", "observed": "toast appears",
             "matches": True}]}]})
        self.assertEqual(observe("ART-003")[1], "refused")                 # the failure stays cited
        page, _ = self.page()
        sheet = page.split("<details><summary>Contact sheet", 1)[1].split("</details>", 1)[0]
        self.assertIn("ART-004", sheet)
        self.assertNotIn("ART-006", sheet)


class ReviewChapterDashboard(unittest.TestCase):
    """Chapter links always name the player for the same use case and run."""

    def setUp(self):
        import test_scenario_capture as capture_fixtures
        self.capture = lambda *args, **kwargs: capture_fixtures.ScenarioCapture.capture(self, *args, **kwargs)
        capture_fixtures.ScenarioCapture.setUp(self)
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.capture()[0], 0)
        base = self.tmp / "base"
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        self.assertEqual(self.capture("missing-db", label="base", cwd=base)[0], 0)
        self.record = vrecord.load(self.out)
        import scenarios
        for run in self.record["runs"]:
            scenario = run["scenario"]
            sources = {scenario["source_artifact"], scenario["manifest_artifact"]}
            for checkpoint in scenario["manifest"]["checkpoints"]:
                sources.update(checkpoint.get("evidence", []))
                if checkpoint.get("video"):
                    sources.add(checkpoint["video"]["artifact"])
            path = self.tmp / f"{run['id']}-review.mp4"
            path.write_bytes(b"\x00\x00\x00\x18ftypmp42review fixture")
            vrecord.register_artifact(
                self.out, self.record, path, "review_video", run=run["id"], commit=run["commit"],
                use_case="UC-001", sources=sorted(sources),
                input_sha256=scenarios.use_case_input_digest(self.out, self.record, "UC-001", run),
                chapters=[{"checkpoint": cp["id"], "start_s": 3.123456 + 4 * index,
                           "end_s": 7.123456 + 4 * index}
                          for index, cp in enumerate(capture_fixtures.plan()["checkpoints"])],
                video_duration_s=20)
        vrecord.save(self.out, self.record)

    class Elements(HTMLParser):
        def __init__(self, page):
            super().__init__()
            self.attempt, self.stack, self.count = None, [], 0
            self.players, self.links = {}, []
            self.feed(page)

        def handle_starttag(self, tag, pairs):
            attrs = dict(pairs)
            if tag == "details":
                self.stack.append(self.attempt)
                if attrs.get("class") == "uc-attempt":
                    self.attempt = self.count
                    self.count += 1
            if tag == "video" and attrs.get("id", "").startswith("review-"):
                self.players[attrs["id"]] = (self.attempt, attrs)
            if tag == "a" and "data-review-player" in attrs:
                self.links.append((self.attempt, attrs))

        def handle_endtag(self, tag):
            if tag == "details":
                self.attempt = self.stack.pop()

    def page(self, lang="en"):
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
        self.assertEqual(code, 0, message)
        return (self.out / "dashboard.html").read_text()

    def test_each_checkpoint_seeks_its_own_run_and_keeps_an_offline_link(self):
        movies = [a for a in self.record["artifacts"] if a["kind"] == "review_video"]
        for lang in ("ja", "en"):
            page = self.page(lang)
            parsed = self.Elements(page)
            self.assertEqual(len(parsed.players), 3)
            self.assertEqual(len(parsed.links), 9)  # includes the unreached before database checkpoint
            for attempt, link in parsed.links:
                movie = movies[attempt]
                player_attempt, player = parsed.players[link["data-review-player"]]
                self.assertEqual(player_attempt, attempt)
                self.assertEqual(player["id"], f'review-UC-001-{movie["run"]}-{movie["id"]}')
                self.assertEqual(link["aria-controls"], player["id"])
                self.assertEqual(link["href"], player["src"] + "#t=" + link["data-review-start"])
                self.assertEqual(float(link["data-review-start"]),
                                 next(c["start_s"] for c in movie["chapters"]
                                      if c["checkpoint"] in link["aria-label"]))
                self.assertIn(movie["run"], link["aria-label"])
                self.assertIn(movie["run"], player["aria-label"])
                self.assertEqual(player["tabindex"], "0")
                self.assertIn("controls", player)
                self.assertNotIn("onclick", link)
            self.assertIn("#t=3.123456", page)  # no six-significant-digit truncation
            self.assertEqual(page.count("<script"), 1)
            self.assertIn(f"<script>{render.SCRIPT}</script>", page)
            self.assertIn(f"script-src 'sha256-{render.SCRIPT_HASH}'", page)
            self.assertNotIn("script-src 'unsafe-inline'", page)

    def test_stale_and_broken_movies_never_supply_checkpoint_jumps(self):
        self.assertEqual(self.capture()[0], 0)  # a new attempt makes every older movie stale
        parsed = self.Elements(self.page())
        self.assertEqual(len(parsed.players), 3)
        self.assertEqual(parsed.links, [])
        self.assertIn(render.TEXT["en"]["uc_stale"], self.page())
        movie = next(a for a in self.record["artifacts"] if a["kind"] == "review_video")
        vrecord.safe_artifact_path(self.out, movie["path"]).write_bytes(b"broken")
        parsed = self.Elements(self.page())
        self.assertEqual(len(parsed.players), 2)
        self.assertEqual(parsed.links, [])

    def test_wrong_checkpoint_order_does_not_offer_misleading_jumps(self):
        movie = next(a for a in self.record["artifacts"] if a["kind"] == "review_video")
        movie["chapters"][0]["checkpoint"], movie["chapters"][1]["checkpoint"] = "CP-002", "CP-001"
        vrecord.save(self.out, self.record)
        parsed = self.Elements(self.page())
        self.assertEqual(len(parsed.players), 3)
        self.assertEqual(len(parsed.links), 6)
        self.assertTrue(all(attempt != 0 for attempt, _ in parsed.links))

    def test_invalid_movie_provenance_warns_and_never_supplies_checkpoint_jumps(self):
        for change in ("empty-sources", "missing-source", "unknown-source", "foreign-source",
                       "presentation-source", "missing-commit", "foreign-commit", "missing-chapter"):
            for lang in ("ja", "en"):
                with self.subTest(change=change, lang=lang):
                    record = copy.deepcopy(self.record)
                    run, foreign = record["runs"][:2]
                    movie = next(a for a in record["artifacts"] if a["kind"] == "review_video" and a["run"] == run["id"])
                    if change == "empty-sources":
                        movie["sources"] = []
                    elif change == "missing-source":
                        movie["sources"].remove(run["scenario"]["manifest_artifact"])
                    elif change == "unknown-source":
                        movie["sources"].append("ART-999999")
                    elif change == "foreign-source":
                        movie["sources"].append(foreign["scenario"]["manifest_artifact"])
                    elif change == "presentation-source":
                        movie["sources"].append(movie["id"])
                    elif change == "missing-commit":
                        del movie["commit"]
                    elif change == "foreign-commit":
                        movie["commit"] = record["meta"]["base"]
                    else:
                        movie["chapters"].pop(1)
                    vrecord.save(self.out, record)
                    page = self.page(lang)
                    parsed = self.Elements(page)
                    self.assertEqual(len(parsed.players), 3)  # retain the invalid movie for diagnosis
                    self.assertEqual(page.count(render.TEXT[lang]["uc_stale"]), 1)
                    self.assertEqual(len(parsed.links), 6)
                    self.assertTrue(all(attempt != 0 for attempt, _ in parsed.links))

    def test_a_newer_invalid_movie_does_not_replace_a_current_movie(self):
        movie = next(a for a in self.record["artifacts"] if a["kind"] == "review_video")
        path = self.tmp / "invalid-review.mp4"
        path.write_bytes(b"\x00\x00\x00\x18ftypmp42invalid review fixture")
        vrecord.register_artifact(self.out, self.record, path, "review_video", run=movie["run"], commit=movie["commit"],
                                  use_case=movie["use_case"], sources=[], input_sha256=movie["input_sha256"],
                                  chapters=movie["chapters"], video_duration_s=movie["video_duration_s"])
        vrecord.save(self.out, self.record)
        page = self.page()
        parsed = self.Elements(page)
        first = [player for attempt, player in parsed.players.values() if attempt == 0]
        self.assertEqual([p["id"] for p in first], [f'review-UC-001-{movie["run"]}-{movie["id"]}'])
        self.assertEqual(len(parsed.links), 9)
        self.assertNotIn(render.TEXT["en"]["uc_stale"], page)

    def test_current_failure_movies_keep_checkpoint_navigation_without_completion_reviews(self):
        import scenarios
        import test_scenario_capture as capture_fixtures
        suite = capture_fixtures.SCENARIO_SUITE.replace('"missing" if before else "pending"',
                                                       '"missing" if before else "unexpected"')
        with mock.patch.object(capture_fixtures, "SCENARIO_SUITE", suite):
            self.setUp()
        result = scenarios.evaluate_use_cases(self.out, self.record)["UC-001"]
        self.assertEqual(result["status"], "Failed")
        self.assertEqual(result["videos"], [])  # completion requires passing/reviewed evidence
        page = self.page()
        parsed = self.Elements(page)
        self.assertEqual(len(parsed.players), 3)
        self.assertEqual(len(parsed.links), 9)  # current failure and partial-before presentations remain navigable
        self.assertNotIn(render.TEXT["en"]["uc_stale"], page)


class ReviewChapterScript(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed; HTML fallback and CSP are tested without it")
    def test_seek_events_wait_for_metadata_preserve_fallback_and_never_cross_runs(self):
        # Execute the production SCRIPT with small DOM/media doubles. No browser or npm
        # package is needed; this tests event behaviour rather than matching source strings.
        harness = r'''
const assert=require("assert"),vm=require("vm"),fs=require("fs");
const script=JSON.parse(fs.readFileSync(0,"utf8")),events={},players={};
const document={documentElement:{classList:{add(){}},removeAttribute(){},setAttribute(){}},
  querySelector(){return null;},querySelectorAll(){return [];},
  getElementById(id){return players[id]||null;},addEventListener(name,fn){events[name]=fn;}};
const location={href:""};
vm.runInNewContext(script,{document,location,window:{innerHeight:800,addEventListener(){}},
  requestAnimationFrame(fn){fn();},setTimeout,console});
function player(id,scope){
  const listeners={};return players[id]={tagName:"VIDEO",readyState:1,duration:20,currentTime:0,
    getAttribute(name){return name==="src"?id+".mp4":null;},closest(){return scope;},
    focus(){this.focused=true;},scrollIntoView(){this.scrolled=true;},load(){this.loads=(this.loads||0)+1;},
    addEventListener(name,fn){(listeners[name]||(listeners[name]=new Set())).add(fn);},
    removeEventListener(name,fn){listeners[name].delete(fn);},
    fire(name){Array.from(listeners[name]||[]).forEach(fn=>fn());}};
}
function link(id,scope,start){
  const attrs={"data-review-player":id,"data-review-start":String(start),href:id+".mp4#t="+start};
  return {attrs,get href(){return attrs.href;},getAttribute(name){return attrs[name]??null;},
    closest(selector){return selector==="a[data-review-player]"?this:selector===".uc-attempt"?scope:null;}};
}
function click(target,extra={}){
  const event={target,button:0,prevented:false,preventDefault(){this.prevented=true;},...extra};
  events.click(event);return event;
}
const headScope={},beforeScope={},head=player("head",headScope),before=player("before",beforeScope);
let jump=link("head",headScope,7.123456);
assert(click(jump).prevented);assert.equal(head.currentTime,7.123456);assert.equal(before.currentTime,0);
assert(head.focused&&head.scrolled);
// Enter activates an anchor with the same click event (detail=0); media retains its play state.
jump=link("before",beforeScope,11);
assert(click(jump,{detail:0}).prevented);assert.equal(before.currentTime,11);
const old=head.currentTime;
assert(!click(link("head",headScope,4),{ctrlKey:true}).prevented);
assert(!click(link("head",headScope,4),{button:1}).prevented);
assert(!click(link("head",beforeScope,4)).prevented);assert.equal(head.currentTime,old);
jump=link("head",headScope,4);jump.attrs.href="before.mp4#t=4";
assert(!click(jump).prevented);assert.equal(head.currentTime,old);
for(const bad of ["",-1,"NaN","Infinity",20,21])assert(!click(link("head",headScope,bad)).prevented);
assert(!click(link("unknown",headScope,3)).prevented);
head.readyState=0;
assert(click(link("head",headScope,3)).prevented);
assert(click(link("head",headScope,8)).prevented);assert.equal(head.currentTime,old);
head.readyState=1;head.fire("loadedmetadata");assert.equal(head.currentTime,8);
head.readyState=0;
jump=link("head",headScope,6);assert(click(jump).prevented);
head.fire("error");assert.equal(location.href,jump.href);
location.href="";head.readyState=0;
jump=link("head",headScope,19);assert(click(jump).prevented);
head.duration=10;head.readyState=1;head.fire("loadedmetadata");assert.equal(location.href,jump.href);
// Seeking may be denied by a player; the original anchor then remains a normal MP4 link.
Object.defineProperty(head,"currentTime",{set(){throw Error("not seekable");}});
assert(!click(link("head",headScope,4)).prevented);
'''
        result = subprocess.run([shutil.which("node"), "-e", harness], input=json.dumps(render.SCRIPT),
                                text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
