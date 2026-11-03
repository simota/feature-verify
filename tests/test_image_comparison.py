"""Fast picture equality and change-region grouping preserve visible pixel semantics."""
import itertools
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_media
from test_png_gate import png as raw_png

import imagediff


class ImageEquality(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        imagediff._cache.clear()
        self.addCleanup(imagediff._cache.clear)

    def write(self, name, content):
        path = self.directory / name
        path.write_bytes(content)
        return path

    def assert_equality(self, before, after, expected):
        # Compare fresh decodes and cached decodes against the full display diff.
        imagediff._cache.clear()
        self.assertIs(imagediff.same_pixels(before, after), expected)
        self.assertIs(imagediff.same_pixels(before, after), expected)
        self.assertEqual(imagediff.compare(before, after)["status"] == "identical", expected)

    def test_filter_and_colour_encodings_have_the_same_visible_pixels(self):
        rgba = [bytes((10, 10, 10, 255, 20, 20, 20, 255)),
                bytes((30, 30, 30, 255, 40, 40, 40, 255))]
        reference = self.write("reference.png", test_media.png(rgba))
        encodings = [(6, rgba, {}),
                     (2, [row[:3] + row[4:7] for row in rgba], {}),
                     (0, [bytes((10, 20)), bytes((30, 40))], {}),
                     (4, [bytes((10, 255, 20, 255)), bytes((30, 255, 40, 255))], {}),
                     (3, [bytes((0, 1)), bytes((2, 3))],
                      {"palette": bytes((10, 10, 10, 20, 20, 20, 30, 30, 30, 40, 40, 40))})]
        for color, rows, options in encodings:
            for kind in range(5):
                with self.subTest(color=color, filter=kind):
                    encoded = self.write(f"color-{color}-filter-{kind}.png",
                                         test_media.png(rows, color=color, filters=(kind,), **options))
                    self.assert_equality(reference, encoded, True)

    def test_transparent_colours_are_ignored_but_visible_colours_and_alpha_are_not(self):
        cases = [((255, 0, 0, 0), (0, 255, 0, 0), True),
                 ((100, 0, 0, 1), (101, 0, 0, 1), False),
                 ((255, 0, 0, 0), (255, 0, 0, 1), False),
                 ((255, 0, 0, 128), (255, 0, 0, 129), False),
                 ((255, 0, 0, 255), (0, 0, 255, 255), False)]
        for index, (old, new, expected) in enumerate(cases):
            with self.subTest(index=index):
                before = self.write(f"before-{index}.png", test_media.png([bytes(old)]))
                after = self.write(f"after-{index}.png", test_media.png([bytes(new)]))
                self.assert_equality(before, after, expected)
                self.assertEqual(imagediff.decode(before)[2], [bytes(old)])
                self.assertEqual(imagediff.decode(after)[2], [bytes(new)])

    def test_transparency_keys_and_palettes_match_rgba(self):
        reference = self.write("clear.png", test_media.png([bytes((0, 0, 0, 0))]))
        encodings = [(0, b"\x08", {"alphas": b"\x00\x08"}),
                     (2, bytes((0, 255, 0)), {"alphas": b"\x00\x00\x00\xff\x00\x00"}),
                     (3, b"\x00", {"palette": bytes((0, 0, 255)), "alphas": b"\x00"})]
        for color, pixels, options in encodings:
            with self.subTest(color=color):
                encoded = self.write(f"transparent-{color}.png",
                                     test_media.png([pixels], color=color, **options))
                self.assert_equality(reference, encoded, True)

    def test_different_dimensions_and_last_row_changes_are_detected(self):
        row = bytes((1, 2, 3, 255))
        reference = self.write("two-rows.png", test_media.png([row, row]))
        shorter = self.write("one-row.png", test_media.png([row]))
        changed = self.write("last-row.png", test_media.png([row, bytes((1, 2, 4, 255))]))
        self.assert_equality(reference, shorter, False)
        self.assert_equality(reference, changed, False)

    def test_unsupported_corrupt_and_unreadable_images_cannot_establish_equality(self):
        reference = self.write("reference.png", test_media.png([bytes((1, 2, 3, 255))]))
        bad_crc = bytearray(reference.read_bytes())
        bad_crc[-1] ^= 1
        variants = {"not-png": b"not a PNG", "truncated.png": reference.read_bytes()[:-1],
                    "bad-crc.png": bytes(bad_crc),
                    "sixteen-bit.png": raw_png(b"\x00\x00\x01", depth=16, color=0)}
        paths = [self.write(name, content) for name, content in variants.items()]
        paths.append(self.directory / "missing.png")
        for path in paths:
            with self.subTest(path=path.name):
                self.assert_equality(reference, path, False)
                self.assert_equality(path, reference, False)

    def test_equality_does_not_construct_display_regions(self):
        before = self.write("before.png", test_media.png([bytes((1, 2, 3, 255))]))
        after = self.write("after.png", test_media.png([bytes((4, 5, 6, 255))]))
        with mock.patch.object(imagediff, "_regions", side_effect=AssertionError("display-only work")):
            self.assertFalse(imagediff.same_pixels(before, after))


class ChangeRegions(unittest.TestCase):
    @staticmethod
    def cell(x, y, count=64):
        edge = 0 if count == 1 else 7
        return (x, y), [count, x * 8, y * 8, x * 8 + edge, y * 8 + edge]

    def test_diagonal_reach_and_separation_are_independent_of_insertion_order(self):
        # Two-cell horizontal/vertical/diagonal gaps connect; a three-cell gap does not.
        cells = [self.cell(0, 0), self.cell(2, 2), self.cell(4, 0),
                 self.cell(7, 0), self.cell(9, 2)]
        expected = ([(0, 0, 40, 24, 192), (56, 0, 24, 24, 128)], 0)
        for order in itertools.permutations(cells):
            with self.subTest(order=[key for key, _ in order]):
                self.assertEqual(imagediff._regions(dict(order)), expected)

    def test_horizontal_and_vertical_neighbours_connect_at_the_distance_limit(self):
        cells = [self.cell(0, 0), self.cell(2, 0), self.cell(2, 2), self.cell(2, 5)]
        expected = ([(0, 0, 24, 24, 192), (16, 40, 8, 8, 64)], 0)
        for order in itertools.permutations(cells):
            self.assertEqual(imagediff._regions(dict(order)), expected)

    def test_noise_and_overflow_still_count_as_unmarked(self):
        cells = [self.cell(index * 3, 0, count=4 if index < 14 else 1) for index in range(15)]
        expected = ([(index * 24, 0, 8, 8, 4) for index in range(12)], 3)
        self.assertEqual(imagediff._regions(dict(cells)), expected)
        self.assertEqual(imagediff._regions(dict(reversed(cells))), expected)
        self.assertEqual(imagediff._regions(dict([self.cell(3, 4, count=1)])),
                         ([(24, 32, 1, 1, 1)], 0))


if __name__ == "__main__":
    unittest.main()
