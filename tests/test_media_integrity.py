"""Media failures and extreme metadata must not corrupt verification output."""
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock
import wave

import test_pipeline as fixtures
import keyframes
import narrate
import use_case_video
import vrecord


FFMPEG = shutil.which("ffmpeg")


class DecoderResults(unittest.TestCase):
    def test_existing_caption_rounding_at_half_units_is_preserved(self):
        self.assertEqual(narrate.stamp(0.0005), "00:00:00.000")
        self.assertEqual(narrate.stamp(0.0025), "00:00:00.002")
        self.assertIn("Dialogue: 0,0:00:02.68,0:00:03.00,", narrate.ass([(2.675, 3.0, "observation")]))

    def test_existing_speech_start_rounding_at_half_a_sample_is_preserved(self):
        def speak(command, timeout, what):
            with wave.open(command[0], "wb") as clip:
                clip.setparams((1, 2, 1000, 0, "NONE", "not compressed"))
                clip.writeframes(b"\x01\x00")

        with tempfile.TemporaryDirectory() as name, mock.patch.object(narrate, "run", side_effect=speak):
            output, until = narrate.speak_all([(0.0005, 1.0, "observed")], lambda text, wav: [str(wav)], Path(name), 10)
            with wave.open(str(output), "rb") as reader:
                self.assertEqual(reader.getnframes(), 1)
                self.assertEqual(reader.readframes(10), b"\x01\x00")
            self.assertEqual(until, 0.001)

    def test_zero_exit_decoder_errors_are_errors_in_every_media_pipeline(self):
        for level in ("error", "fatal", "panic"):
            for prefix in ("", "[h264 @ 0x1234] ", "[vost#0:0 @ 0x1234] [enc:libx264 @ 0x5678] "):
                with self.subTest(level=level, prefix=prefix):
                    result = subprocess.CompletedProcess([], 0, "", prefix + "[" + level + "] damaged packet\n")
                    self.assertTrue(keyframes.ffmpeg_failed(result))
                    with mock.patch.object(use_case_video, "ffmpeg", return_value=result):
                        with self.assertRaises(vrecord.RecordError):
                            use_case_video.run_ffmpeg("ffmpeg", [], 1)

    def test_metadata_error_words_are_not_decoder_errors(self):
        log = ("[info]     title: error report [error]\n[info]     comment: [fatal] is literal text\n"
               "[info] [error] is literal text, not a second log level\n")
        self.assertFalse(keyframes.ffmpeg_failed(subprocess.CompletedProcess([], 0, "", log)))

    def test_large_finite_times_remain_renderable_and_pagination_is_finite(self):
        lined = [(0.0, 1e308, ["observation " + str(index) for index in range(12)])]
        pages = narrate.paged(lined)
        self.assertEqual(pages[-1][1], 1e308)
        self.assertTrue(all(math.isfinite(start) and math.isfinite(end) and start < end
                            for start, end, _ in pages))
        self.assertTrue(narrate.player_captions(lined).startswith("WEBVTT\n"))
        self.assertIn("Dialogue:", narrate.ass(pages))

    def test_level_prefixed_logs_keep_measured_times_and_duration(self):
        with tempfile.TemporaryDirectory() as name:
            scratch = Path(name)
            (scratch / "frame-001.png").write_bytes(fixtures.PNG)
            (scratch / "frame-002.png").write_bytes(fixtures.PNG)
            log = ("[info]   Duration: 00:00:02.50, start: 0.000000, bitrate: 1 kb/s\n"
                   "[Parsed_showinfo_1 @ 0x1234] [info] n: 0 pts: 0 pts_time:0\n"
                   "[Parsed_showinfo_1 @ 0x1234] [info] n: 1 pts: 15 pts_time:1.5\n")
            args = SimpleNamespace(scene=None, every=1.5, max=2, timeout=10)
            with mock.patch.object(keyframes, "ffmpeg", return_value=subprocess.CompletedProcess([], 0, "", log)):
                frames, exact, duration = keyframes.extract("ffmpeg", scratch / "source.mp4", scratch, args)
            self.assertEqual([at for _, at in frames], [0.0, 1.5])
            self.assertTrue(exact)
            self.assertEqual(duration, 2.5)

    def test_narration_checks_video_even_when_it_will_copy_the_stream(self):
        failure = subprocess.CompletedProcess([], 0, "frame=10\nprogress=end\n",
                                              "[h264 @ 0x1234] [error] concealed damaged frame\n")
        with mock.patch.object(keyframes, "ffmpeg", return_value=failure), mock.patch.object(narrate, "ffmpeg") as mux:
            with self.assertRaisesRegex(vrecord.RecordError, "did not decode completely"):
                narrate.mux("ffmpeg", Path("source.mp4"), Path("speech.wav"), Path("captions.ass"),
                            "en", Path("narrated.mp4"), 10)
        mux.assert_not_called()

    def test_impossible_narration_timeline_is_refused_before_allocating_silence(self):
        def speak(command, timeout, what):
            with wave.open(command[0], "wb") as clip:
                clip.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                clip.writeframes(b"\x01\x00" * 80)

        with tempfile.TemporaryDirectory() as name, mock.patch.object(narrate, "run", side_effect=speak):
            scratch = Path(name)
            with self.assertRaisesRegex(vrecord.RecordError, "timeline is too long"):
                narrate.speak_all([(1e308, 1e308, "observed")], lambda text, wav: [str(wav)], scratch, 10)
            self.assertFalse((scratch / "narration.wav").exists())


class MediaRegistration(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge

    def capture(self, path):
        code, text = fixtures.quiet(fixtures.artifact_capture.main, str(self.out), "--kind", "video", str(path))
        self.assertEqual(code, 0, text)

    def legacy_review(self):
        """An existing review can predate strict decoding; narration must still validate it."""
        record = vrecord.load(self.out)
        frame = self.scratch / "frame.png"
        frame.write_bytes(fixtures.PNG)
        vrecord.register_artifact(self.out, record, frame, "keyframe", derived_from="ART-001",
                                  commit=record["meta"]["head"], at_s=0.0, video_duration_s=2.0)
        vrecord.save(self.out, record)
        code, text = self.merge({"criteria": [{"id": "AC-001", "statement": "A test pattern plays",
                                                "levels": ["unit", "video"], "expected": {"video": "pattern"}}]})
        self.assertEqual(code, 0, text)
        code, text = self.merge({"criteria": [{"id": "AC-001", "observations": [
            {"artifact": "ART-002", "level": "video", "expected": "pattern", "observed": "pattern", "matches": True}]}]})
        self.assertEqual(code, 0, text)

    def test_zero_exit_decoder_error_registers_no_keyframes(self):
        source = self.scratch / "source.webm"
        source.write_bytes(fixtures.WEBM)
        self.capture(source)
        original = (self.out / vrecord.RECORD).read_bytes()

        def damaged(_binary, arguments, _timeout):
            (Path(arguments[-1]).parent / "frame-001.png").write_bytes(fixtures.PNG)
            return subprocess.CompletedProcess([], 0, "", "[h264 @ 0x1234] [error] concealed damaged frame\n")

        with mock.patch.object(keyframes.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(keyframes, "ffmpeg", side_effect=damaged):
            code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--no-sheet")
        self.assertEqual(code, 3, text)
        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)
        self.assertEqual([artifact["kind"] for artifact in vrecord.load(self.out)["artifacts"]], ["video"])

    def test_large_finite_frame_times_do_not_crash_the_dashboard(self):
        source = self.scratch / "source.webm"
        source.write_bytes(fixtures.WEBM)
        self.capture(source)
        self.legacy_review()
        record = vrecord.load(self.out)
        record["artifacts"][-1]["at_s"] = 1e308
        record["artifacts"][-1]["video_duration_s"] = 1e308
        vrecord.save(self.out, record)
        code, text = fixtures.quiet(fixtures.render.main, str(self.out))
        self.assertEqual(code, 0, text)
        self.assertTrue((self.out / "dashboard.html").is_file())

    @unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
    def test_real_damaged_packets_register_neither_keyframes_nor_narration(self):
        source = self.scratch / "damaged.mp4"
        subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-threads", "1", "-filter_threads", "1",
                        "-f", "lavfi", "-i", "testsrc2=duration=2:size=64x48:rate=30", "-an",
                        "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", str(source)],
                       check=True, capture_output=True, timeout=30)
        data = bytearray(source.read_bytes())
        offset = data.index(b"mdat") + 4
        end = offset - 8 + struct.unpack_from(">I", data, offset - 8)[0]
        units = []
        while offset + 4 < end:
            size = struct.unpack_from(">I", data, offset)[0]
            self.assertGreater(size, 0)
            self.assertLessEqual(offset + 4 + size, end)
            units.append((offset, 4 + size))
            offset += 4 + size
        self.assertGreater(len(units), 20)
        # Destroy one inter-frame packet while retaining enough valid frames
        # for ffmpeg's ordinary decoder to report overall success.
        offset, size = units[15]
        data[offset:offset + size] = bytes(size)
        source.write_bytes(data)
        ordinary = subprocess.run([FFMPEG, "-nostdin", "-v", "level+info", "-i", str(source),
                                   "-map", "0:v:0", "-an", "-f", "null", "-"],
                                  capture_output=True, text=True, timeout=30)
        self.assertEqual(ordinary.returncode, 0, ordinary.stderr)
        self.assertTrue(keyframes.FFMPEG_ERRORS.search(ordinary.stderr), ordinary.stderr)
        self.capture(source)
        original = (self.out / vrecord.RECORD).read_bytes()
        code, text = fixtures.quiet(keyframes.main, str(self.out), "ART-001", "--every", "0.1", "--max", "30",
                                    "--no-sheet", "--timeout", "30")
        self.assertEqual(code, 3, text)
        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)

        self.legacy_review()
        original = (self.out / vrecord.RECORD).read_bytes()
        tone = ("import sys,wave\nwith wave.open(sys.argv[1], 'wb') as w:\n"
                " w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b'\\0\\0' * 80)")
        with mock.patch.object(narrate, "synthesizer", return_value=("fixture", "en", lambda text, wav:
                               [sys.executable, "-c", tone, str(wav)])):
            code, text = fixtures.quiet(narrate.main, str(self.out), "ART-001", "--timeout", "30")
        self.assertEqual(code, 3, text)
        self.assertIn("did not decode completely", text)
        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)
        self.assertNotIn("narration", [artifact["kind"] for artifact in vrecord.load(self.out)["artifacts"]])


@unittest.skipUnless(FFMPEG, "ffmpeg is not installed")
class ReviewEncodingPaths(unittest.TestCase):
    def test_relative_encoder_paths_are_resolved_before_changing_directory(self):
        if not use_case_video.has_subtitles(FFMPEG, 30):
            self.skipTest("ffmpeg has no subtitles filter (libass)")
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "bin").mkdir()
            (root / "bin" / "ffmpeg").symlink_to(FFMPEG)
            previous = Path.cwd()
            try:
                os.chdir(root)
                with mock.patch.dict(os.environ, {"PATH": "bin"}):
                    self.assertEqual(shutil.which("ffmpeg"), "bin/ffmpeg")
                    for index, binary in enumerate(("bin/ffmpeg", "ffmpeg")):
                        with self.subTest(binary=binary):
                            scratch = root / ("encoding-" + str(index))
                            scratch.mkdir()
                            segments = [{"kind": "card", "card": {"title": ["Review"], "lines": ["Fixture"],
                                                                     "footer": "Review", "duration_s": 0.2}}]
                            movie, _, duration = use_case_video.encode(binary, scratch, segments, {}, 30)
                            self.assertGreater(movie.stat().st_size, 0)
                            self.assertAlmostEqual(duration, 0.2, delta=1 / use_case_video.FPS)
            finally:
                os.chdir(previous)

    def test_special_characters_in_temporary_parent_do_not_become_filter_syntax(self):
        if not use_case_video.has_subtitles(FFMPEG, 30):
            self.skipTest("ffmpeg has no subtitles filter (libass)")
        with tempfile.TemporaryDirectory() as name:
            scratch = Path(name) / "parent with:colon'quote,comma[brackets]"
            scratch.mkdir()
            segments = [{"kind": "card", "card": {"title": ["Review"], "lines": ["Fixture"],
                                                     "footer": "Derived review", "duration_s": 0.2}}]
            movie, chapters, duration = use_case_video.encode(FFMPEG, scratch, segments, {}, 30)
            self.assertGreater(movie.stat().st_size, 0)
            self.assertEqual(chapters, [])
            self.assertAlmostEqual(duration, 0.2, delta=1 / use_case_video.FPS)


if __name__ == "__main__":
    unittest.main()
