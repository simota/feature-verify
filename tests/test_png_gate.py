"""Recognized PNG corruption cannot become positive visual evidence at the gate."""
import struct
import unittest
from unittest import mock
import zlib

import test_pipeline as fixtures

import imagediff
import vrecord


def png(raw, *, depth=8, color=6, interlace=0):
    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body)))
    header = struct.pack(">IIBBBBB", 1, 1, depth, color, 0, 0, interlace)
    return (imagediff.SIGNATURE + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class PngEvidenceGate(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge
    merge_criterion = fixtures.Pipeline.merge_criterion
    criterion = fixtures.Pipeline.criterion
    run_suite = fixtures.Pipeline.run_suite
    base_worktree = fixtures.Pipeline.base_worktree
    full_run = fixtures.Pipeline.full_run
    capture_video = fixtures.Pipeline.capture_video
    gate = fixtures.Pipeline.gate

    def record_pictures(self, before, after):
        # Capture the bytes as-is, including their correct hashes; this is a bad
        # captured image, not a modification of an artifact after registration.
        with mock.patch.object(fixtures, "PNG_BEFORE", before), mock.patch.object(fixtures, "PNG", after):
            self.full_run()
        code, message = self.merge_criterion()
        self.assertEqual(code, 0, message)
        return vrecord.evaluate(self.out, vrecord.load(self.out))

    def assert_corrupt_head_is_not_verified(self, after):
        evaluation, broken = self.record_pictures(fixtures.PNG, after)
        self.assertIn("ART-006", broken)
        self.assertIn("ART-014", broken)
        result = evaluation["AC-001"]
        self.assertEqual(result["levels"]["visual"][0], "weak")
        self.assertEqual(result["levels"]["video"][0], "weak")
        self.assertEqual(result["computed"], "Partial")
        code, message = self.gate()
        self.assertEqual(code, 1, message)
        self.assertIn("corrupt PNG", message)
        self.assertIn("declares Verified but the evidence supports Partial", message)

    def test_a_crc_only_difference_cannot_prove_a_visual_change(self):
        after = bytearray(fixtures.PNG)
        offset = after.index(b"IDAT")
        length = struct.unpack(">I", after[offset - 4:offset])[0]
        after[offset + 4 + length] ^= 1
        self.assert_corrupt_head_is_not_verified(bytes(after))

    def test_a_truncated_end_chunk_cannot_prove_a_visual_change(self):
        self.assert_corrupt_head_is_not_verified(fixtures.PNG[:-1])

    def assert_invalid_header_is_not_verified(self, field):
        after = bytearray(fixtures.PNG)
        after[16 + field] = 1
        after[29:33] = struct.pack(">I", zlib.crc32(after[12:29]))
        self.assert_corrupt_head_is_not_verified(bytes(after))

    def test_an_invalid_compression_method_cannot_prove_a_visual_change(self):
        self.assert_invalid_header_is_not_verified(10)

    def test_an_invalid_filter_method_cannot_prove_a_visual_change(self):
        self.assert_invalid_header_is_not_verified(11)

    def assert_valid_unsupported_keeps_visual_review(self, before, after):
        evaluation, broken = self.record_pictures(before, after)
        self.assertEqual(broken, {})
        self.assertEqual(evaluation["AC-001"]["computed"], "Verified")
        code, message = self.gate()
        self.assertEqual(code, 0, message)

    def test_valid_sixteen_bit_png_keeps_the_existing_visual_review_path(self):
        self.assert_valid_unsupported_keeps_visual_review(
            png(b"\x00\x00\x00", depth=16, color=0),
            png(b"\x00\xff\xff", depth=16, color=0))

    def test_valid_interlaced_png_keeps_the_existing_visual_review_path(self):
        # A 1x1 Adam7 image has one scanline in its first pass; every other pass is empty.
        self.assert_valid_unsupported_keeps_visual_review(
            png(b"\x00\x00\x00\x00\xff", interlace=1),
            png(b"\x00\xff\xff\xff\xff", interlace=1))


if __name__ == "__main__":
    unittest.main()
