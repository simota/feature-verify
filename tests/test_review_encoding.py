"""Real pixels and timestamps from review encoding, using only synthetic media."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import test_pipeline as fixtures

import use_case_video as movie
from vrecord import RecordError


FFMPEG = shutil.which("ffmpeg")
SUBTITLES = bool(FFMPEG) and movie.has_subtitles(FFMPEG, 30)


@unittest.skipUnless(FFMPEG, "ffmpeg not installed")
class ReviewEncoding(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="review-encoding-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def ffmpeg(self, *args, data=None, verbose=False):
        result = subprocess.run(
            [FFMPEG, "-nostdin", "-y", "-v", "info" if verbose else "error", "-threads", "1",
             "-filter_threads", "1", *map(str, args)], input=data, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        return result

    def source(self, fps, start, end):
        # The exact source frame is recoverable from the white marker's x position.
        # Red/blue surrounding the intended green interval expose an incorrect seek.
        width, height = 160, 90
        frames = bytearray()
        for frame in range(2 * fps):
            colour = (220, 0, 0) if frame < round(start * fps) else (
                (0, 160, 0) if frame < round(end * fps) else (0, 0, 220))
            pixels = bytearray(bytes(colour) * width * height)
            for y in range(8):
                pixels[y * width * 3:(y + 1) * width * 3] = bytes((240, 240, 0)) * width
            for y in range(84, 90):
                pixels[y * width * 3:(y + 1) * width * 3] = bytes((240, 0, 240)) * width
            for y in range(40, 56):
                position = (y * width + 8 + 2 * frame) * 3
                pixels[position:position + 12] = bytes((255, 255, 255)) * 4
            frames.extend(pixels)
        path = self.tmp / f"source-{fps}.mp4"
        self.ffmpeg("-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "160x90", "-r", fps,
                    "-i", "pipe:0", "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12",
                    "-pix_fmt", "yuv420p", "-threads", "1", path, data=frames)
        return path

    def inspect(self, path):
        # showinfo sees the original decoded size/rate before the small raw output.
        # No fps filter is used: duplicates, drops and timeline gaps stay observable.
        result = self.ffmpeg("-i", path, "-map", "0:v:0", "-an", "-vf", "showinfo,scale=2:2",
                             "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1", verbose=True)
        log = result.stderr.decode("utf-8", "replace")
        frames = re.findall(r"\bn:\s*(\d+)\s+pts:\s*\S+\s+pts_time:(\S+).*?\bs:(\d+)x(\d+)", log)
        self.assertTrue(frames, log)
        self.assertEqual(len(result.stdout), len(frames) * 2 * 2 * 3)
        self.assertRegex(log, r"frame_rate:\s*24/1")
        for index, (number, at_s, width, height) in enumerate(frames):
            self.assertEqual(int(number), index)
            self.assertEqual((int(width), int(height)), (1280, 720))
            self.assertAlmostEqual(float(at_s), index / 24, delta=0.00001)
        return len(frames)

    @staticmethod
    def clip(start, end, checkpoint="CP-001"):
        return {"kind": "clip", "checkpoint": checkpoint, "artifact": "ART-001",
                "start_s": start, "end_s": end,
                "label": "CP-001 | Application UI | AC-001 | 1 / 1 | PASS | ART-001"}

    @staticmethod
    def card(seconds, checkpoint=None):
        value = {"kind": "card", "card": {"title": ["Synthetic review"], "lines": ["Fixture only"],
                                            "footer": "Derived review", "duration_s": seconds}}
        if checkpoint:
            value["checkpoint"] = checkpoint
        return value

    @unittest.skipUnless(SUBTITLES, "ffmpeg has no subtitles filter (libass)")
    def test_nonzero_intervals_keep_source_time_ui_pixels_and_24fps_output(self):
        for fps, start, end in ((30, 0.6, 1.6), (25, 0.52, 1.68)):
            with self.subTest(source_fps=fps):
                source = self.source(fps, start, end)
                original = hashlib.sha256(source.read_bytes()).hexdigest()
                scratch = self.tmp / f"encode-{fps}"
                scratch.mkdir()
                path, chapters, duration = movie.encode(FFMPEG, scratch, [self.clip(start, end)],
                                                       {"ART-001": source}, 30)
                count = self.inspect(path)
                self.assertAlmostEqual(count / 24, end - start, delta=1 / 24)
                self.assertAlmostEqual(duration, count / 24, places=6)
                self.assertEqual(chapters, [{"checkpoint": "CP-001", "start_s": 0.0, "end_s": duration}])
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), original)

                # 160x90 fits as 1120x630 at x=80, y=0; a source pixel is 7 output pixels.
                # Inspect every output frame, not just the endpoints of a constant-colour clip.
                rows = self.ffmpeg("-i", path, "-an", "-vf", "crop=1280:2:0:336", "-fps_mode", "passthrough",
                                   "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1").stdout
                row_bytes = 1280 * 2 * 3
                self.assertEqual(len(rows), count * row_bytes)
                source_frames = []
                for index in range(count):
                    row = rows[index * row_bytes:(index + 1) * row_bytes]
                    red, green, blue = row[200 * 3:200 * 3 + 3]
                    self.assertLess(red, 50)
                    self.assertGreater(green, 100)
                    self.assertLess(blue, 50)
                    marker = [x for x in range(80, 1200)
                              if all(channel > 200 for channel in row[x * 3:x * 3 + 3])]
                    self.assertGreater(len(marker), 20)
                    centre = (marker[0] + marker[-1]) / 2
                    source_frame = ((centre - 80) / 7 - 9.5) / 2
                    source_frames.append(source_frame)
                    self.assertAlmostEqual(source_frame, (start + index / 24) * fps, delta=1.2)
                self.assertTrue(all(a <= b for a, b in zip(source_frames, source_frames[1:])))
                self.assertAlmostEqual(source_frames[-1] - source_frames[0], (count - 1) * fps / 24, delta=1.2)

                frame = self.ffmpeg("-i", path, "-an", "-frames:v", "1", "-f", "rawvideo",
                                    "-pix_fmt", "rgb24", "pipe:1").stdout
                self.assertEqual(len(frame), 1280 * 720 * 3)
                # The UI's top and bottom rows survive. Caption pixels stay in the
                # reserved 90px band at the bottom, rather than obscuring the application.
                for x in range(100, 1180, 10):
                    for y in (6, 20, 42):
                        red, green, blue = frame[(y * 1280 + x) * 3:(y * 1280 + x) * 3 + 3]
                        self.assertGreater(red, 180)
                        self.assertGreater(green, 180)
                        self.assertLess(blue, 80)
                    red, green, blue = frame[(620 * 1280 + x) * 3:(620 * 1280 + x) * 3 + 3]
                    self.assertGreater(red, 180)
                    self.assertLess(green, 80)
                    self.assertGreater(blue, 180)
                band = frame[1280 * 630 * 3:]
                self.assertGreater(sum(1 for offset in range(0, len(band), 3)
                                       if all(channel > 180 for channel in band[offset:offset + 3])), 100)

    @unittest.skipUnless(SUBTITLES, "ffmpeg has no subtitles filter (libass)")
    def test_mixed_cards_and_clips_use_decoded_frame_counts_for_chapters(self):
        source = self.source(30, 0.6, 1.6)
        scratch = self.tmp / "mixed"
        scratch.mkdir()
        segments = [self.card(0.13), self.card(0.17, "CP-001"), self.clip(0.6, 1.6),
                    self.card(0.23, "CP-002"), self.card(0.11)]
        path, chapters, duration = movie.encode(FFMPEG, scratch, segments, {"ART-001": source}, 30)
        counts = [self.inspect(scratch / f"segment-{index:04d}.mp4") for index in range(len(segments))]
        self.assertEqual(self.inspect(path), sum(counts))
        self.assertAlmostEqual(duration, sum(counts) / 24, places=6)
        self.assertEqual(chapters, [
            {"checkpoint": "CP-001", "start_s": round(counts[0] / 24, 6),
             "end_s": round(sum(counts[:3]) / 24, 6)},
            {"checkpoint": "CP-002", "start_s": round(sum(counts[:3]) / 24, 6),
             "end_s": round(sum(counts[:4]) / 24, 6)},
        ])

    def test_damaged_source_cannot_be_published_as_a_review(self):
        source = self.source(30, 0.6, 1.6)
        data = bytearray(source.read_bytes())
        offset = data.index(b"mdat") + 4
        # Retain the container and codec declarations while corrupting packet bytes.
        finish = min(len(data) - 128, offset + 1500)
        data[offset + 32:finish] = b"\x00" * (finish - offset - 32)
        source.write_bytes(data)
        scratch = self.tmp / "damaged"
        scratch.mkdir()
        with self.assertRaises(RecordError):
            movie.encode(FFMPEG, scratch, [self.clip(0.6, 1.6)], {"ART-001": source}, 30)
        self.assertFalse((scratch / "review.mp4").exists())


if __name__ == "__main__":
    unittest.main()
