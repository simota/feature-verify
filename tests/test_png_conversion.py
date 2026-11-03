"""PNG colour conversion preserves every sample, transparency key and palette boundary."""
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

from test_media import png

import imagediff


class PngConversion(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.sequence = 0
        for name, value in (("_cache", {}), ("_cache_bytes", 0)):
            patch = mock.patch.object(imagediff, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, rows, **options):
        self.sequence += 1
        path = self.directory / f"image-{self.sequence}.png"
        path.write_bytes(png(rows, **options))
        return path

    def test_every_palette_index_keeps_its_colour_and_declared_alpha(self):
        colours = [(index, index * 3 % 256, index * 7 % 256) for index in range(256)]
        palette = bytes(channel for colour in colours for channel in colour)
        rows = [bytes((index + offset) % 256 for index in range(256)) for offset in range(5)]
        for alphas in (b"", b"\x00\x80\xff", bytes(range(128)), bytes(range(256))):
            with self.subTest(alpha_entries=len(alphas)):
                path = self.write(rows, color=3, palette=palette, alphas=alphas,
                                  filters=(0, 1, 2, 3, 4))
                expected = [bytes(channel for index in row
                                  for channel in (*colours[index],
                                                  alphas[index] if index < len(alphas) else 255))
                            for row in rows]
                self.assertEqual(imagediff.decode(path), (256, 5, expected))
                # Reading cached data must preserve hidden RGB values under zero alpha too.
                self.assertEqual(imagediff.decode(path), (256, 5, expected))

    def test_partial_palettes_accept_the_last_entry_and_reject_the_next(self):
        for entries in (1, 2, 17, 127, 255):
            palette = bytes(channel for index in range(entries)
                            for channel in (index, 255 - index, index // 2))
            for filtering in range(5):
                with self.subTest(entries=entries, filtering=filtering):
                    valid = self.write([bytes((0, entries - 1))], color=3, palette=palette,
                                       filters=(filtering,))
                    expected = bytes((0, 255, 0, 255, entries - 1, 256 - entries,
                                      (entries - 1) // 2, 255))
                    self.assertEqual(imagediff.decode(valid), (2, 1, [expected]))
                    invalid = self.write([bytes((0, entries - 1)), bytes((0, entries))],
                                         color=3, palette=palette, filters=(filtering,))
                    with self.assertRaisesRegex(imagediff.Corrupt, "palette index out of range"):
                        imagediff.decode(invalid)
                    self.assertFalse(any(key[0] == str(invalid) for key in imagediff._cache))

    def test_missing_or_incomplete_palette_entries_cannot_supply_a_pixel(self):
        for palette, index in ((b"", 0), (bytes(4), 1), (bytes(5), 1)):
            with self.subTest(palette_bytes=len(palette)):
                path = self.write([bytes((index,))], color=3, palette=palette)
                with self.assertRaisesRegex(imagediff.Corrupt, "palette index out of range"):
                    imagediff.decode(path)

    def test_greyscale_transparency_keys_preserve_all_256_grey_values(self):
        row = bytes(range(256))
        for key in (0, 127, 255):
            for high_bits in (0, 0xab00):
                with self.subTest(key=key, high_bits=high_bits):
                    path = self.write([row] * 5, color=0,
                                      alphas=struct.pack(">H", key | high_bits),
                                      filters=(0, 1, 2, 3, 4))
                    expected = bytes(channel for grey in range(256)
                                     for channel in (grey, grey, grey, 0 if grey == key else 255))
                    self.assertEqual(imagediff.decode(path), (256, 5, [expected] * 5))

    def test_rgb_transparency_requires_all_three_samples_to_match(self):
        key = (17, 128, 255)
        colours = [key, (18, 128, 255), (17, 129, 255), (17, 128, 254), (0, 0, 0), key]
        row = bytes(channel for colour in colours for channel in colour)
        expected = bytes(channel for colour in colours
                         for channel in (*colour, 0 if colour == key else 255))
        for high_bits in (0, 0xab00):
            with self.subTest(high_bits=high_bits):
                path = self.write([row] * 5, color=2,
                                  alphas=struct.pack(">HHH", *(sample | high_bits for sample in key)),
                                  filters=(0, 1, 2, 3, 4))
                self.assertEqual(imagediff.decode(path), (len(colours), 5, [expected] * 5))

    def test_alpha_channels_preserve_hidden_colours_and_partial_opacity(self):
        alphas = (0, 1, 127, 128, 254, 255)
        rgba = bytes(channel for index, alpha in enumerate(alphas)
                     for channel in (index + 1, index + 11, index + 21, alpha))
        greyscale_alpha = bytes(channel for index, alpha in enumerate(alphas)
                                for channel in (index + 31, alpha))
        grey_rgba = bytes(channel for index, alpha in enumerate(alphas)
                          for channel in (index + 31, index + 31, index + 31, alpha))
        for color, row, expected in ((6, rgba, rgba), (4, greyscale_alpha, grey_rgba)):
            with self.subTest(color=color):
                path = self.write([row] * 5, color=color, filters=(0, 1, 2, 3, 4))
                self.assertEqual(imagediff.decode(path), (len(alphas), 5, [expected] * 5))


if __name__ == "__main__":
    unittest.main()
