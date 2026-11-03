"""Image scans agree with pixel-by-pixel visible differences and the displayed composite."""
from pathlib import Path
import random
import tempfile
import unittest
from unittest import mock

from test_media import png

import imagediff


def visible_change(before, after):
    """Only colour behind two completely transparent pixels is invisible."""
    return before != after and not (before[3] == after[3] == 0)


def encoded_rows(pixels):
    return [bytes(channel for pixel in row for channel in pixel) for row in pixels]


def expected_composite(pixels, changed, box):
    """The display contract, expressed one pixel at a time without scan/grid operations."""
    left, top, width, height = box
    right, bottom = left + width - 1, top + height - 1
    result = []
    for y, row in enumerate(pixels):
        display = []
        for x, (red, green, blue, alpha) in enumerate(row):
            white = [(channel * alpha + 255 * (255 - alpha) + 127) // 255
                     for channel in (red, green, blue)]
            colour = tuple(255 - (255 - channel) * 2 // 5 for channel in white)
            on_border = (left <= x <= right and top <= y <= bottom
                         and (x in (left, right) or y in (top, bottom)))
            if (x, y) in changed or on_border:
                colour = (230, 0, 126)
            display.extend((*colour, 255))
        result.append(bytes(display))
    return result


class ImageScan(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.sequence = 0
        for name, value in (("_cache", {}), ("_cache_bytes", 0)):
            patch = mock.patch.object(imagediff, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, content):
        self.sequence += 1
        path = self.directory / f"image-{self.sequence}.png"
        path.write_bytes(content)
        return path

    def assert_pair(self, before, after):
        height, width = len(before), len(before[0])
        before_rows, after_rows = encoded_rows(before), encoded_rows(after)
        before_path, after_path = self.write(png(before_rows)), self.write(png(after_rows))
        changed = {(x, y) for y in range(height) for x in range(width)
                   if visible_change(before[y][x], after[y][x])}
        result = imagediff.compare(before_path, after_path)
        self.assertIs(imagediff.same_pixels(before_path, after_path), not changed)
        if not changed:
            self.assertEqual(result, {"status": "identical", "total": width * height})
            self.assertIsNone(imagediff.composite(before_path, after_path, result))
        else:
            xs, ys = [x for x, _ in changed], [y for _, y in changed]
            box = (min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
            self.assertEqual(result["status"], "changed")
            self.assertEqual(result["changed"], len(changed))
            self.assertEqual(result["total"], width * height)
            self.assertEqual(result["size"], (width, height))
            self.assertEqual(result["box"], box)
            composite = self.write(imagediff.composite(before_path, after_path, result))
            self.assertEqual(imagediff.decode(composite),
                             (width, height, expected_composite(after, changed, box)))
        # Scanning and composing must not zero hidden colours in the cached evidence.
        self.assertEqual(imagediff.decode(before_path), (width, height, before_rows))
        self.assertEqual(imagediff.decode(after_path), (width, height, after_rows))
        return result

    def test_each_rgba_bit_is_detected_even_in_the_last_pixel_of_a_cell(self):
        for width in (1, 7, 8, 9, 17, 33):
            for channel in range(4):
                for bit in range(8):
                    with self.subTest(width=width, channel=channel, bit=bit):
                        before = [[(17, 63, 191, 128)] * width]
                        after = [before[0][:]]
                        pixel = list(after[0][-1])
                        pixel[channel] ^= 1 << bit
                        after[0][-1] = tuple(pixel)
                        result = self.assert_pair(before, after)
                        self.assertEqual(result["changed"], 1)
                        self.assertEqual(result["regions"], [(width - 1, 0, 1, 1, 1)])

    def test_hidden_rgb_bits_do_not_count_but_any_alpha_bit_does(self):
        for channel in range(4):
            for bit in range(8):
                with self.subTest(channel=channel, bit=bit):
                    before = [[(17, 63, 191, 0)]]
                    pixel = list(before[0][0])
                    pixel[channel] ^= 1 << bit
                    result = self.assert_pair(before, [[tuple(pixel)]])
                    self.assertEqual(result["status"], "changed" if channel == 3 else "identical")

    def test_dense_sparse_and_checkerboard_changes_match_the_pixel_oracle(self):
        randomizer = random.Random(731904)
        for width, height in ((1, 1), (7, 9), (8, 8), (9, 7), (17, 17), (33, 9)):
            for opacity in ("opaque", "mixed", "transparent"):
                def pixel():
                    alpha = (255 if opacity == "opaque" else 0 if opacity == "transparent"
                             else randomizer.choice((0, 1, 63, 127, 128, 254, 255)))
                    return tuple(randomizer.randrange(256) for _ in range(3)) + (alpha,)

                before = [[pixel() for _ in range(width)] for _ in range(height)]
                for pattern in ("dense", "sparse", "checkerboard"):
                    with self.subTest(width=width, height=height, opacity=opacity, pattern=pattern):
                        after = [row[:] for row in before]
                        for y in range(height):
                            for x in range(width):
                                selected = (pattern == "dense"
                                            or (pattern == "sparse" and randomizer.randrange(19) == 0)
                                            or (pattern == "checkerboard" and (x + y) % 2 == 0))
                                if selected:
                                    after[y][x] = pixel()
                        self.assert_pair(before, after)

    def test_cell_boundaries_separated_regions_and_noise_keep_exact_counts(self):
        before = [[(20, 40, 60, 255)] * 73 for _ in range(33)]
        after = [row[:] for row in before]
        # The first 2x2 patch crosses both 8-pixel cell boundaries. The other patch
        # and the isolated one-pixel speck are separated by more than the join reach.
        changes = {(7, 7), (8, 7), (7, 8), (8, 8),
                   (40, 1), (41, 1), (40, 2), (41, 2), (72, 32)}
        for x, y in changes:
            after[y][x] = (90, 70, 50, 255)
        result = self.assert_pair(before, after)
        self.assertEqual(result["changed"], 9)
        self.assertEqual(result["box"], (7, 1, 66, 32))
        self.assertEqual(result["regions"], [(40, 1, 2, 2, 4), (7, 7, 2, 2, 4)])
        self.assertEqual(result["unmarked"], 1)

    def test_composite_blends_unchanged_alpha_values_and_marks_only_the_change_box(self):
        alphas = (0, 1, 63, 127, 128, 254, 255)
        before = [[(31 + x, 71 + y, 151 - x, alphas[x % len(alphas)])
                   for x in range(17)] for y in range(9)]
        after = [row[:] for row in before]
        after[3][7] = (10, 20, 30, 255)
        after[5][9] = (40, 50, 60, 128)
        # Hidden changes outside the box cannot enlarge it or produce magenta marks.
        after[0][0] = (250, 240, 230, 0)
        result = self.assert_pair(before, after)
        self.assertEqual(result["box"], (7, 3, 3, 3))
        self.assertEqual(result["changed"], 2)

    def test_equal_ranked_regions_preserve_the_first_seen_order_and_limit(self):
        # An isolated small patch and a surrounding connected component have
        # the same pixel count and bounding-box origin, but different extents.
        cells = {(0, 0): [4, 0, 0, 1, 1],
                 (3, 0): [1, 24, 0, 24, 0], (3, 2): [1, 24, 16, 24, 16],
                 (0, 3): [1, 0, 24, 0, 24], (2, 3): [1, 16, 24, 16, 24]}
        small, surrounding = (0, 0, 2, 2, 4), (0, 0, 25, 25, 4)
        for ordered, expected in ((cells, [small, surrounding]),
                                  (dict(reversed(list(cells.items()))), [surrounding, small])):
            with self.subTest(order=list(ordered)):
                self.assertEqual(imagediff._regions(ordered), (expected, 0))
                with mock.patch.object(imagediff, "MAX_REGIONS", 1):
                    self.assertEqual(imagediff._regions(ordered), (expected[:1], 1))

    def test_repeated_alpha_spans_across_rows_keep_the_same_blended_pixels(self):
        for width, height in ((9, 9), (33, 5)):
            with self.subTest(width=width, height=height):
                before = [[(x * 7 % 256, y * 31 % 256, (x + y) * 17 % 256,
                            127 if x % 2 else 128)
                           for x in range(width)] for y in range(height)]
                after = [row[:] for row in before]
                after[height // 2][width // 2] = (250, 240, 230, 255)
                self.assert_pair(before, after)


if __name__ == "__main__":
    unittest.main()
