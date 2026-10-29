"""PNG integrity stays bounded without losing pixel-encoding corruption checks."""
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock
import zlib

import test_pipeline as fixtures
from test_media import png
from test_png_gate import highly_compressed_png

import imagediff


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def image(raw, *, width=1, height=1, depth=8, color=0, interlace=0, palette=b"", alphas=None):
    header = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, interlace)
    return (imagediff.SIGNATURE + chunk(b"IHDR", header)
            + (chunk(b"PLTE", palette) if palette else b"")
            + (chunk(b"tRNS", alphas) if alphas is not None else b"")
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def split_idat(content):
    result, offset = bytearray(content[:8]), 8
    while offset < len(content):
        length, kind = struct.unpack(">I4s", content[offset:offset + 8])
        body = content[offset + 8:offset + 8 + length]
        if kind == b"IDAT":
            for value in body:
                result.extend(chunk(kind, bytes((value,))))
        else:
            result.extend(chunk(kind, body))
        offset += length + 12
    return bytes(result)


class PngResources(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        for name, value in (("_cache", {}), ("_cache_bytes", 0)):
            patch = mock.patch.object(imagediff, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, name, content):
        path = self.directory / name
        path.write_bytes(content)
        return path

    def test_integrity_checks_every_filter_and_color_without_decoding_or_caching_rgba(self):
        with mock.patch.object(imagediff, "_unfilter", side_effect=AssertionError("full rows")), \
                mock.patch.object(imagediff, "_to_rgba", side_effect=AssertionError("RGBA")), \
                mock.patch.object(imagediff, "STREAM_BYTES", 7):
            for color, channels in ((0, 1), (2, 3), (3, 1), (4, 2), (6, 4)):
                rows = [bytes((x + y) % 3 for x in range(9 * channels)) for y in range(3)]
                palette = bytes(range(9)) if color == 3 else b""
                for filtering in range(5):
                    with self.subTest(color=color, filtering=filtering):
                        content = png(rows, color=color, palette=palette, filters=(filtering,))
                        self.assertIsNone(imagediff.validate(self.write("valid.png", split_idat(content))))
                        self.assertEqual(imagediff._cache, {})

    def test_partial_palette_indices_are_checked_across_filters_rows_and_blocks(self):
        with mock.patch.object(imagediff, "STREAM_BYTES", 7):
            for filtering in range(5):
                for invalid in (False, True):
                    with self.subTest(filtering=filtering, invalid=invalid):
                        rows = [bytes((x + y) % 3 for x in range(53)) for y in range(3)]
                        if invalid:
                            rows[1] = rows[1][:-1] + b"\x03"
                        content = png(rows, color=3, palette=bytes(range(9)), filters=(filtering,))
                        path = self.write("palette.png", split_idat(content))
                        if invalid:
                            with self.assertRaisesRegex(imagediff.Corrupt, "palette index"):
                                imagediff.validate(path)
                        else:
                            self.assertIsNone(imagediff.validate(path))

    def test_packed_palette_padding_is_not_an_index_but_real_pixels_are(self):
        cases = ((1, 9, 1, b"\x00\x7f", b"\x80\x7f"),
                 (2, 5, 3, b"\x18\xbf", b"\xd8\xbf"),
                 (4, 3, 3, b"\x12\x0f", b"\x32\x0f"))
        with mock.patch.object(imagediff, "STREAM_BYTES", 1):
            for depth, width, entries, valid, invalid in cases:
                for filtering in range(5):
                    for damaged in (False, True):
                        with self.subTest(depth=depth, filtering=filtering, damaged=damaged):
                            rows = [valid, invalid if damaged else valid, valid]
                            encoded = png(rows, color=3, palette=bytes(entries * 3), filters=(filtering,))
                            header = struct.pack(">IIBBBBB", width, len(rows), depth, 3, 0, 0, 0)
                            path = self.write("packed.png", imagediff.SIGNATURE + chunk(b"IHDR", header) + encoded[33:])
                            if damaged:
                                with self.assertRaisesRegex(imagediff.Corrupt, "palette index"):
                                    imagediff.validate(path)
                            else:
                                self.assertIsNone(imagediff.validate(path))

    def test_malformed_transparency_keys_remain_corrupt(self):
        for color, raw, alphas in ((0, b"\x00\x00", b"\x00"),
                                   (2, bytes(4), bytes(5)), (3, bytes(2), bytes(2)),
                                   (4, bytes(3), bytes(2)), (6, bytes(5), bytes(6))):
            with self.subTest(color=color):
                path = self.write("transparency.png", image(raw, color=color, alphas=alphas,
                                                           palette=bytes(3) if color == 3 else b""))
                with self.assertRaisesRegex(imagediff.Corrupt, "transparency"):
                    imagediff.validate(path)

    def test_streaming_checks_all_adam7_pass_boundaries_and_sixteen_bit_rows(self):
        # Independent 9x9 Adam7 pass dimensions; empty passes are covered by 1x1 fixtures.
        passes = ((2, 2), (1, 2), (3, 1), (2, 3), (5, 2), (4, 5), (9, 4))
        adam7 = b"".join((b"\x04" + bytes(width * 4)) * height for width, height in passes)
        cases = ((adam7, dict(width=9, height=9, color=6, interlace=1)),
                 (b"\x04" + bytes(12) + b"\x03" + bytes(12), dict(width=2, height=2, color=2, depth=16)))
        with mock.patch.object(imagediff, "STREAM_BYTES", 7):
            for raw, options in cases:
                for damage in (None, "filter", "short", "long"):
                    with self.subTest(options=options, damage=damage):
                        data = raw if damage is None else b"\x05" + raw[1:] if damage == "filter" else \
                            raw[:-1] if damage == "short" else raw + b"\x00"
                        path = self.write("passes.png", image(data, **options))
                        if damage is None:
                            self.assertIsNone(imagediff.validate(path))
                        else:
                            with self.assertRaises(imagediff.Corrupt):
                                imagediff.validate(path)

    def test_a_huge_truncated_chunk_never_requests_a_huge_read(self):
        content = image(bytes(2))[:33] + struct.pack(">I4s", 0x7fffffff, b"tEXt") + b"truncated"

        class BoundedReader(io.BytesIO):
            def read(self, size=-1):
                if not 0 <= size <= 65536:
                    raise AssertionError(f"unbounded read: {size}")
                return super().read(size)

        with mock.patch.object(Path, "open", return_value=BoundedReader(content)):
            with self.assertRaisesRegex(imagediff.Corrupt, "truncated"):
                imagediff.validate("unused.png")

    def test_palette_budgets_still_check_all_stream_integrity_before_unsupported(self):
        raw = b"\x00\x00\x01\x00\x01" * 2
        valid = image(raw, width=4, height=2, color=3, palette=bytes(6))
        crc = bytearray(valid)
        crc[-13] ^= 1  # IDAT CRC, immediately before IEND.
        cases = ((None, valid), ("crc", bytes(crc)), ("end", valid[:-1]),
                 ("filter", image(b"\x05" + raw[1:], width=4, height=2, color=3, palette=bytes(6))),
                 ("length", image(raw[:-1], width=4, height=2, color=3, palette=bytes(6))))
        for budget in ("PALETTE_WORK_BYTES", "PALETTE_STORAGE_BYTES"):
            with mock.patch.object(imagediff, budget, 1), \
                    mock.patch.object(imagediff.tempfile, "TemporaryFile", side_effect=AssertionError("disk allocation")):
                for damage, content in cases:
                    with self.subTest(budget=budget, damage=damage):
                        path = self.write("limited.png", content)
                        if damage is None:
                            with self.assertRaises(imagediff.Unsupported) as caught:
                                imagediff.validate(path)
                            self.assertNotIsInstance(caught.exception, imagediff.Corrupt)
                            self.assertIn("budget", str(caught.exception))
                        else:
                            with self.assertRaises(imagediff.Corrupt):
                                imagediff.validate(path)

    def test_a_full_palette_needs_no_row_storage_or_reconstruction_budget(self):
        path = self.write("full.png", png([bytes(range(256))] * 3, color=3,
                                          palette=bytes(256 * 3), filters=(4,)))
        with mock.patch.object(imagediff, "PALETTE_WORK_BYTES", 1), \
                mock.patch.object(imagediff, "PALETTE_STORAGE_BYTES", 1), \
                mock.patch.object(imagediff.tempfile, "TemporaryFile", side_effect=AssertionError("disk allocation")):
            self.assertIsNone(imagediff.validate(path))

    def test_pixel_and_row_object_budgets_apply_before_whole_file_or_row_allocation(self):
        wide = self.write("wide.png", image(b"\x00" + bytes(16), width=16))
        tall = self.write("tall.png", image(bytes(2) * 1000, height=1000))
        for path, budget, limit in ((wide, "DECODE_PIXELS", 8), (tall, "DECODE_WORK_BYTES", 100_000)):
            with self.subTest(path=path), mock.patch.object(imagediff, budget, limit), \
                    mock.patch.object(Path, "read_bytes", side_effect=AssertionError("whole file")), \
                    mock.patch.object(imagediff, "_unfilter", side_effect=AssertionError("full rows")):
                with self.assertRaisesRegex(imagediff.Unsupported, "memory budget") as caught:
                    imagediff.decode(path)
                self.assertNotIsInstance(caught.exception, imagediff.Corrupt)
                self.assertEqual(imagediff._cache, {})

    def test_comparison_budget_cannot_hide_corruption(self):
        path = self.write("corrupt.png", image(b"\x05" + bytes(16), width=16))
        with mock.patch.object(imagediff, "DECODE_PIXELS", 8):
            with self.assertRaises(imagediff.Corrupt):
                imagediff.decode(path)

    def test_cache_is_bounded_and_eviction_does_not_change_decoded_pixels(self):
        paths = [self.write(f"cache-{i}.png", png([bytes((i, 0, 0, 255)) * 16] * 16)) for i in range(3)]
        with mock.patch.object(imagediff, "CACHE_BYTES", 4096):
            for index in (0, 1, 2, 0):
                self.assertEqual(imagediff.decode(paths[index])[2][0], bytes((index, 0, 0, 255)) * 16)
                self.assertEqual(len(imagediff._cache), 1)
        imagediff._cache.clear()
        with mock.patch.object(imagediff, "CACHE_BYTES", 1):
            self.assertEqual(imagediff.decode(paths[2])[2][0], bytes((2, 0, 0, 255)) * 16)
            self.assertEqual(imagediff._cache, {})

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux resource-limit semantics")
    def test_highly_compressed_tall_image_has_bounded_memory_and_scanline_work(self):
        content = highly_compressed_png()
        # The same 200 MiB zero stream also represents 69,905,067 rows of two pixels.
        header = struct.pack(">IIBBBBB", 2, 69_905_067, 8, 0, 0, 0, 0)
        path = self.write("tall-limit.png", imagediff.SIGNATURE + chunk(b"IHDR", header) + content[33:])
        program = textwrap.dedent("""\
            import resource, sys
            limit = 128 * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
            resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
            sys.path.insert(0, sys.argv[1])
            import imagediff
            imagediff.validate(sys.argv[2])
            comparison = imagediff.compare(sys.argv[2], sys.argv[2])
            assert comparison['status'] == 'unsupported', comparison
            assert not comparison.get('invalid'), comparison
            assert not imagediff._cache
        """)
        result = subprocess.run([sys.executable, "-c", program, str(fixtures.SCRIPTS), str(path)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
