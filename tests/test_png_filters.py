"""PNG scanline filters preserve bytes across channel, row and integer boundaries."""
from pathlib import Path
import random
import tempfile
import unittest
from unittest import mock

from test_media import png

import imagediff


class PngFilters(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.sequence = 0
        for name, value in (("_cache", {}), ("_cache_bytes", 0)):
            patch = mock.patch.object(imagediff, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def assert_decodes(self, rows, color, channels, filters):
        # png() is an independent scalar encoder; expected pixels come directly
        # from its input, never from another decoder or the optimized helpers.
        self.sequence += 1
        path = self.directory / f"filters-{self.sequence}.png"
        path.write_bytes(png(rows, color=color, filters=filters))
        expected = []
        for row in rows:
            pixels = []
            for offset in range(0, len(row), channels):
                pixel = tuple(row[offset:offset + channels])
                if color in (0, 4):
                    pixels.extend((pixel[0], pixel[0], pixel[0], pixel[1] if color == 4 else 255))
                else:
                    pixels.extend(pixel if color == 6 else (*pixel, 255))
            expected.append(bytes(pixels))
        self.assertEqual(imagediff.decode(path), (len(rows[0]) // channels, len(rows), expected))

    def test_every_filter_preserves_random_rows_at_pixel_boundaries(self):
        random_bytes = random.Random(20261103)
        for color, channels in ((0, 1), (4, 2), (2, 3), (6, 4)):
            widths = sorted({1, 2, 3, 31, 32, 33, 63, 64, 65, 255, 256, 257,
                             32 // channels - 1, 32 // channels, 32 // channels + 1})
            for width in widths:
                rows = [bytes(random_bytes.randrange(256) for _ in range(width * channels))
                        for _ in range(4)]
                for filtering in range(5):
                    with self.subTest(color=color, width=width, filtering=filtering):
                        self.assert_decodes(rows, color, channels, (filtering,))

    def test_up_preserves_every_pair_of_byte_values_without_carry(self):
        # Each previous byte and each filtered byte occurs together exactly once.
        # In particular 127/128 and 255/0 boundaries must not affect adjacent bytes.
        previous = bytes(value for value in range(256) for _ in range(256))
        current = bytes((value + delta) & 255 for value in range(256) for delta in range(256))
        self.assert_decodes([previous, current], 0, 1, (2,))

    def test_sub_preserves_independent_channel_prefixes_in_wide_rows(self):
        for color, channels in ((0, 1), (4, 2), (2, 3), (6, 4)):
            with self.subTest(color=color):
                rows = [bytes((start + x * step) & 255
                              for x in range(4097)
                              for start, step in ((255, 127), (128, 255), (127, 129), (0, 1))[:channels]),
                        bytes([255]) * (4097 * channels), bytes(4097 * channels)]
                self.assert_decodes(rows, color, channels, (1,))

    def test_up_and_sub_preserve_pixels_across_block_boundaries(self):
        random_bytes = random.Random(4096)
        for color, channels in ((0, 1), (4, 2), (2, 3), (6, 4)):
            boundary = 4096 // channels
            for width in (boundary - 1, boundary, boundary + 1, 2 * boundary + 1):
                first = bytes(random_bytes.randrange(256) for _ in range(width * channels))
                rows = [first, bytes((value + 127) & 255 for value in first), first[::-1],
                        bytes(width * channels)]
                for filters in ((1,), (2,), (4, 2, 1, 3)):
                    with self.subTest(color=color, width=width, filters=filters):
                        self.assert_decodes(rows, color, channels, filters)

    def test_filter_transitions_preserve_repeated_rows_and_later_changes(self):
        random_bytes = random.Random(1366)
        filters = tuple(kind for first in range(5) for second in range(5) for kind in (first, second))
        for color, channels in ((0, 1), (4, 2), (2, 3), (6, 4)):
            with self.subTest(color=color):
                rows = []
                for index in range(len(filters)):
                    # Repeated rows exercise zero residuals for Up and Paeth.
                    # Later nonzero rows must not overwrite any retained row.
                    if index % 2:
                        row = rows[-1]
                    elif index % 4:
                        row = bytes(257 * channels)
                    else:
                        row = bytes(random_bytes.randrange(256) for _ in range(257 * channels))
                    rows.append(row)
                self.assert_decodes(rows, color, channels, filters)


if __name__ == "__main__":
    unittest.main()
