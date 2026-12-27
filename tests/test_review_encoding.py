"""Real pixels and timestamps from review encoding, using only synthetic media."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import test_pipeline as fixtures

import before_after_video as compare
import use_case_video as movie
import video_scenes as scenes
from vrecord import RecordError


FFMPEG = shutil.which("ffmpeg")
SUBTITLES = bool(FFMPEG) and scenes.has_subtitles(FFMPEG, 30)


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
        # Only the number of raw frames is read, so neither their checksums nor a fine scaler are needed.
        result = self.ffmpeg("-i", path, "-map", "0:v:0", "-an", "-vf", "showinfo=checksum=0,scale=2:2:flags=neighbor",
                             "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1", verbose=True)
        log = result.stderr.decode("utf-8", "replace")
        frames = re.findall(r"\bn:\s*(\d+)\s+pts:\s*\S+\s+pts_time:(\S+).*?\bs:(\d+)x(\d+)", log)
        self.assertTrue(frames, log)
        self.assertEqual(len(result.stdout), len(frames) * 2 * 2 * 3)
        self.assertRegex(log, r"frame_rate:\s*30/1")
        for index, (number, at_s, width, height) in enumerate(frames):
            self.assertEqual(int(number), index)
            self.assertEqual((int(width), int(height)), (1920, 1080))
            self.assertAlmostEqual(float(at_s), index / 30, delta=0.00001)
        return len(frames)

    @staticmethod
    def clip(start, end, box=scenes.STAGE, artifact="ART-001"):
        return {"artifact": artifact, "start_s": start, "end_s": end, "box": box, "note_at": (1864, 1020)}

    def footage(self, *clips, checkpoint="CP-001"):
        return {"checkpoint": checkpoint, "clips": list(clips), "watch_s": 0, "result_s": 0,
                "items": [*scenes.header([("After", "after")], "Synthetic check", 1, 1),
                          *movie.footer("Look at", "the marker", span=("play", 0, 1)),
                          *movie.footer("As expected", "it moved", "ok", ("result", 0, 1))]}

    @staticmethod
    def card(seconds, checkpoint=None):
        value = {"duration_s": seconds, "items": [scenes.text_item("Fixture only", 60, 60, 30)]}
        return {**value, "checkpoint": checkpoint} if checkpoint else value

    def encode(self, name, parts, sources):
        scratch = self.tmp / name
        scratch.mkdir()
        return scratch, *scenes.encode(FFMPEG, scratch, parts, sources, 30, movie.TEXT["en"])

    def source_frames(self, path, count, left=192, scale=9.6, row=557):
        """The source frame each output frame shows, read from the white marker's position."""
        data = self.ffmpeg("-i", path, "-an", "-vf", f"crop=1920:2:0:{row - 1}", "-fps_mode", "passthrough",
                           "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1").stdout
        size = 1920 * 2 * 3
        self.assertEqual(len(data), count * size)
        found = []
        for index in range(count):
            line = data[index * size:index * size + 1920 * 3]
            marker = [x for x in range(left, round(left + 160 * scale)) if min(line[x * 3:x * 3 + 3]) > 200]
            self.assertTrue(marker, index)
            found.append((((marker[0] + marker[-1]) / 2 - left) / scale - 9.5) / 2)
        return found

    @unittest.skipUnless(SUBTITLES, "ffmpeg has no subtitles filter (libass)")
    def test_short_interval_is_held_slowed_and_held_without_covering_the_application(self):
        for fps, start, end in ((30, 0.6, 1.6), (25, 0.52, 1.68)):
            with self.subTest(source_fps=fps):
                source = self.source(fps, start, end)
                original = hashlib.sha256(source.read_bytes()).hexdigest()
                _, path, chapters, duration = self.encode(f"encode-{fps}", [self.footage(self.clip(start, end))],
                                                          {"ART-001": source})
                count = self.inspect(path)
                play_end = scenes.LEAD_SECONDS + (end - start) / 0.5
                self.assertAlmostEqual(duration, play_end + scenes.MIN_HOLD_SECONDS, delta=2 / 30)
                self.assertAlmostEqual(duration, count / 30, places=5)
                self.assertEqual(chapters, [{"checkpoint": "CP-001", "start_s": 0.0, "end_s": duration}])
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), original)
                shown = self.source_frames(path, count)
                for index, frame in enumerate(shown):
                    at_s = min(max(index / 30 - scenes.LEAD_SECONDS, 0) * 0.5, end - start)
                    self.assertAlmostEqual(frame, min((start + at_s) * fps, round(end * fps) - 1), delta=1.3)
                self.assertTrue(all(a <= b + 0.1 for a, b in zip(shown, shown[1:])))
                frame = self.ffmpeg("-i", path, "-an", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1").stdout
                for x in range(210, 1700, 25):
                    red, green, blue = frame[(110 * 1920 + x) * 3:(110 * 1920 + x) * 3 + 3]
                    self.assertTrue(red > 180 and green > 180 and blue < 90, (x, red, green, blue))
                    red, green, blue = frame[(945 * 1920 + x) * 3:(945 * 1920 + x) * 3 + 3]
                    self.assertTrue(red > 180 and green < 90 and blue > 180, (x, red, green, blue))
                for top, bottom in ((20, 90), (965, 1075)):
                    band = frame[1920 * top * 3:1920 * bottom * 3]
                    self.assertGreater(sum(min(band[o:o + 3]) > 180 for o in range(0, len(band), 3)), 100)

    @unittest.skipUnless(SUBTITLES, "ffmpeg has no subtitles filter (libass)")
    def test_two_recordings_start_together_and_the_shorter_waits_on_its_last_frame(self):
        source = self.source(30, 0.0, 2.0)
        left, right = compare.PANELS["before"], compare.PANELS["after"]
        _, path, _, duration = self.encode("pair", [self.footage(self.clip(0.0, 0.8, left), self.clip(0.0, 1.8, right))],
                                           {"ART-001": source})
        count = self.inspect(path)
        row, scale = left[1] + left[3] // 2, left[2] / 160
        before = self.source_frames(path, count, left[0], scale, row)
        after = self.source_frames(path, count, right[0], scale, row)
        lead = round(scenes.LEAD_SECONDS * 30)
        self.assertAlmostEqual(before[lead], after[lead], delta=1.3)
        middle = lead + 45
        self.assertAlmostEqual(before[middle], after[middle], delta=1.3)
        self.assertAlmostEqual(before[-1], 23, delta=1.3)
        self.assertAlmostEqual(after[-1], 53, delta=1.3)
        self.assertAlmostEqual(before[lead + 60], before[-1], delta=1.3)
        self.assertAlmostEqual(duration, scenes.LEAD_SECONDS + 3.6 + scenes.MIN_HOLD_SECONDS, delta=2 / 30)

    @unittest.skipUnless(SUBTITLES, "ffmpeg has no subtitles filter (libass)")
    def test_an_empty_opening_page_is_skipped_and_an_idle_stretch_is_shortened(self):
        moving = self.source(30, 0.0, 2.0)
        source = self.tmp / "idle.mp4"
        self.ffmpeg("-f", "lavfi", "-i", "color=c=white:s=160x90:r=30:d=0.5", "-i", moving, "-filter_complex",
                    "[1:v]tpad=stop_mode=clone:stop_duration=6[m];[0:v]setsar=1[b];[m]setsar=1[c];[b][c]concat=n=2:v=1[o]",
                    "-map", "[o]", "-c:v", "libx264", "-crf", "12", "-pix_fmt", "yuv420p", source)
        self.assertAlmostEqual(scenes.blank_seconds(FFMPEG, source, 0, 8.5, 30), 0.5, delta=1 / 30)
        seconds, stills = scenes.inspect_source(FFMPEG, source, 30)
        self.assertAlmostEqual(seconds, 8.5, delta=1 / 30)
        self.assertEqual(len(stills), 1)
        self.assertAlmostEqual(stills[0][0], 2.5, delta=0.1)
        _, path, _, duration = self.encode("idle", [self.footage(self.clip(0, 8.5))], {"ART-001": source})
        expected = scenes.LEAD_SECONDS + 2 + 2 * scenes.STILL_KEEP_SECONDS + scenes.STILL_SKIP_SECONDS + scenes.MIN_HOLD_SECONDS
        self.assertAlmostEqual(duration, expected, delta=0.2)
        self.assertLess(self.source_frames(path, self.inspect(path))[0], 2)

    @unittest.skipUnless(SUBTITLES, "ffmpeg has no subtitles filter (libass)")
    def test_mixed_cards_and_clips_use_decoded_frame_counts_for_chapters(self):
        source = self.source(30, 0.6, 1.6)
        parts = [self.card(0.13), self.card(0.17, "CP-001"), self.footage(self.clip(0.6, 1.6)),
                 self.card(0.23, "CP-002"), self.card(0.11)]
        scratch, path, chapters, duration = self.encode("mixed", parts, {"ART-001": source})
        counts = [self.inspect(scratch / f"segment-{index:04d}.mp4") for index in range(len(parts))]
        self.assertEqual(self.inspect(path), sum(counts))
        self.assertAlmostEqual(duration, sum(counts) / 30, places=5)
        self.assertEqual([(c["checkpoint"], round(c["start_s"] * 30), round(c["end_s"] * 30)) for c in chapters],
                         [("CP-001", counts[0], sum(counts[:3])), ("CP-002", sum(counts[:3]), sum(counts[:4]))])

    def test_damaged_source_cannot_be_published_as_a_review(self):
        source = self.source(30, 0.6, 1.6)
        data = bytearray(source.read_bytes())
        offset = data.index(b"mdat") + 4
        # Retain the container and codec declarations while corrupting packet bytes.
        finish = min(len(data) - 128, offset + 1500)
        data[offset + 32:finish] = b"\x00" * (finish - offset - 32)
        source.write_bytes(data)
        with self.assertRaises(RecordError):
            self.encode("damaged", [self.footage(self.clip(0.6, 1.6))], {"ART-001": source})
        self.assertFalse((self.tmp / "damaged" / "review.mp4").exists())


if __name__ == "__main__":
    unittest.main()
