"""Regression checks for capture boundaries and corrupted visual comparisons."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import zlib

import test_pipeline as fixtures
import test_scenario_capture as scenario_fixtures

import imagediff


class CaptureBoundaries(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp

    def capture(self, source, *options):
        command = (
            "from pathlib import Path; Path('out').mkdir(exist_ok=True); "
            "Path('out/junit.xml').write_text('<testsuite><testcase name=\"current\"/></testsuite>'); "
            + source
        )
        return fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "unit", "--label", "head",
                              "--junit", "out/junit.xml", *options, "--", sys.executable, "-c", command)

    def test_collect_refuses_an_existing_symlink_in_a_parent_directory(self):
        (self.repo / "out/real/media").mkdir(parents=True)
        (self.repo / "out/link").symlink_to("real", target_is_directory=True)
        code, message = self.capture(
            "Path('out/link/media/current.png').write_bytes(bytes.fromhex(%r))" % fixtures.PNG.hex(),
            "--collect", "out/link/media")
        self.assertEqual(code, 1, message)
        self.assertIn("without symlinks", message)
        self.assertEqual(fixtures.vrecord.load(self.out)["runs"], [])
        self.assertFalse((self.repo / "out/junit.xml").exists())

    def test_collect_does_not_borrow_external_files_through_a_replaced_parent(self):
        outside = self.scratch / "external"
        (outside / "media").mkdir(parents=True)
        (outside / "media/old.png").write_bytes(fixtures.PNG)
        code, message = self.capture(
            "Path('out/collection').symlink_to(%r, target_is_directory=True)" % str(outside),
            "--collect", "out/collection/media")
        self.assertEqual(code, 0, message)  # Keep the executed, passing test and its log.
        saved = fixtures.vrecord.load(self.out)
        run = saved["runs"][-1]
        self.assertTrue(run["log"])
        self.assertEqual(run["junit"]["passed"], 1)
        self.assertEqual(run["artifacts"], [])
        self.assertTrue(any("symlink" in problem for problem in run["capture_problems"]))
        self.assertFalse(any(art["kind"] == "screenshot" for art in saved["artifacts"]))

    def test_future_dated_metrics_are_omitted_without_losing_timings(self):
        probe = self.scratch / "future_metrics.py"
        probe.write_text(
            "import os, time\nfrom pathlib import Path\n"
            "Path('out').mkdir(exist_ok=True)\n"
            "Path('out/metrics.json').write_text('{\"cost\": 1}')\n"
            "future = time.time() + 3600\nos.utime('out/metrics.json', (future, future))\n")
        code, message = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "perf",
                                      "--label", "head", "--repeat", "2", "--warmup", "0",
                                      "--metrics", "out/metrics.json", "--", sys.executable, str(probe))
        self.assertEqual(code, 0, message)
        run = fixtures.vrecord.load(self.out)["runs"][-1]
        self.assertEqual(len(run["samples"]), 2)
        self.assertTrue(all(sample["wall_s"] > 0 for sample in run["samples"]))
        self.assertEqual([sample["metrics"] for sample in run["samples"]], [{}, {}])
        self.assertIn("was not written by this repetition", message)
        self.assertTrue(run["capture_problems"])

    def test_output_and_collection_keep_the_same_lexical_path_identity(self):
        code, message = fixtures.quiet(
            fixtures.run_capture.main, str(self.out), "--level", "output", "--label", "head",
            "--output", "out/media/../shot.png", "--collect", "out/media/..", "--", sys.executable, "-c",
            "from pathlib import Path; Path('out/media').mkdir(parents=True); "
            "Path('out/shot.png').write_bytes(bytes.fromhex(%r))" % fixtures.PNG.hex())
        self.assertEqual(code, 0, message)
        saved = fixtures.vrecord.load(self.out)
        run = saved["runs"][-1]
        self.assertEqual(len(run["artifacts"]), 1)
        artifact = next(art for art in saved["artifacts"] if art["id"] == run["artifacts"][0])
        self.assertEqual(artifact["kind"], "output")

    def test_a_missing_dot_segment_cannot_hide_preexisting_collected_files(self):
        (self.repo / "out").mkdir()
        old = self.repo / "out/old.png"
        old.write_bytes(fixtures.PNG)
        code, message = self.capture("Path('out/new').mkdir()", "--collect", "out/new/..")
        self.assertEqual(code, 0, message)
        saved = fixtures.vrecord.load(self.out)
        self.assertEqual(saved["runs"][-1]["artifacts"], [])
        self.assertFalse(any(art["kind"] == "screenshot" for art in saved["artifacts"]))

    def test_a_missing_dot_segment_cannot_reuse_a_previous_junit_result(self):
        (self.repo / "out").mkdir()
        (self.repo / "out/old.xml").write_text('<testsuite><testcase name="previous"/></testsuite>')
        code, message = fixtures.quiet(
            fixtures.run_capture.main, str(self.out), "--level", "unit", "--label", "head",
            "--junit", "out/new/../old.xml", "--", sys.executable, "-c",
            "from pathlib import Path; Path('out/new').mkdir()")
        self.assertEqual(code, 3, message)
        run = fixtures.vrecord.load(self.out)["runs"][-1]
        self.assertTrue(run["log"])
        self.assertNotIn("junit", run)
        self.assertIn("unchanged", run["junit_problem"])

    def test_a_missing_dot_segment_cannot_reuse_previous_output(self):
        (self.repo / "out").mkdir()
        (self.repo / "out/old.png").write_bytes(fixtures.PNG)
        code, message = fixtures.quiet(
            fixtures.run_capture.main, str(self.out), "--level", "output", "--label", "head",
            "--output", "out/new/../old.png", "--", sys.executable, "-c",
            "from pathlib import Path; Path('out/new').mkdir()")
        self.assertEqual(code, 0, message)
        run = fixtures.vrecord.load(self.out)["runs"][-1]
        self.assertTrue(run["log"])
        self.assertEqual(run["artifacts"], [])
        self.assertTrue(run["capture_problems"])

    def test_a_missing_dot_segment_cannot_reuse_previous_metrics(self):
        (self.repo / "out").mkdir()
        (self.repo / "out/metrics.json").write_text('{"cost": 1}')
        code, message = fixtures.quiet(
            fixtures.run_capture.main, str(self.out), "--level", "perf", "--label", "head",
            "--metrics", "out/new/../metrics.json", "--repeat", "2", "--warmup", "0", "--",
            sys.executable, "-c", "from pathlib import Path; Path('out/new').mkdir(exist_ok=True)")
        self.assertEqual(code, 0, message)
        run = fixtures.vrecord.load(self.out)["runs"][-1]
        self.assertEqual([sample["metrics"] for sample in run["samples"]], [{}, {}])
        self.assertTrue(run["capture_problems"])

    def test_retargeted_result_parents_cannot_borrow_another_files_evidence(self):
        (self.repo / "out").mkdir()
        for level, option, data in (
                ("unit", "--junit", '<testsuite><testcase name="previous"/></testsuite>'),
                ("output", "--output", "previous output"), ("perf", "--metrics", '{"cost": 1}')):
            with self.subTest(level=level):
                empty = self.scratch / ("empty-" + level)
                empty.mkdir()
                previous = self.scratch / ("previous-" + level)
                previous.mkdir()
                (previous / "result").write_text(data)
                link = self.repo / "out" / level
                link.symlink_to(empty, target_is_directory=True)
                extra = ["--warmup", "0", "--repeat", "1"] if level == "perf" else []
                code, message = fixtures.quiet(
                    fixtures.run_capture.main, str(self.out), "--level", level, "--label", "head",
                    option, f"out/{level}/result", *extra, "--", sys.executable, "-c",
                    "from pathlib import Path; link = Path(%r); link.unlink(); "
                    "link.symlink_to(%r, target_is_directory=True)" % (str(link), str(previous)))
                self.assertEqual(code, 3 if level == "unit" else 0, message)
                run = fixtures.vrecord.load(self.out)["runs"][-1]
                self.assertTrue(run["log"])
                if level == "unit":
                    self.assertNotIn("junit", run)
                    self.assertIn("parent", run["junit_problem"])
                elif level == "output":
                    self.assertEqual(run["artifacts"], [])
                    self.assertTrue(run["capture_problems"])
                else:
                    self.assertEqual(run["samples"][0]["metrics"], {})
                    self.assertTrue(run["capture_problems"])

    def test_stable_result_parent_symlinks_keep_their_filesystem_meaning(self):
        (self.repo / "out").mkdir()
        target = self.scratch / "target"
        (target / "child").mkdir(parents=True)
        (self.repo / "out/link").symlink_to(target / "child", target_is_directory=True)
        for level, option, data in (
                ("unit", "--junit", '<testsuite><testcase name="current"/></testsuite>'),
                ("output", "--output", "current output"), ("perf", "--metrics", '{"cost": 1}')):
            with self.subTest(level=level):
                source = f"out/link/../{level}.result"
                extra = ["--warmup", "0", "--repeat", "1"] if level == "perf" else []
                code, message = fixtures.quiet(
                    fixtures.run_capture.main, str(self.out), "--level", level, "--label", "head",
                    option, source, *extra, "--", sys.executable, "-c",
                    "from pathlib import Path; Path(%r).write_text(%r)" % (source, data))
                self.assertEqual(code, 0, message)
                self.assertEqual((target / f"{level}.result").read_text(), data)
                self.assertFalse((self.repo / "out" / f"{level}.result").exists())
                saved = fixtures.vrecord.load(self.out)
                run = saved["runs"][-1]
                if level == "perf":
                    self.assertEqual(run["samples"][0]["metrics"], {"cost": 1})
                else:
                    aid = run["junit_artifact"] if level == "unit" else run["artifacts"][0]
                    artifact = next(art for art in saved["artifacts"] if art["id"] == aid)
                    self.assertEqual(artifact["origin"], str(self.repo.resolve() / source))


class ScenarioSourceBoundaries(unittest.TestCase):
    setUp = scenario_fixtures.ScenarioCapture.setUp

    def test_manifest_parent_cannot_become_a_symlink_during_execution(self):
        command = (
            "import runpy\nfrom pathlib import Path\n"
            "try:\n    runpy.run_path('scenario_suite.py', run_name='__main__')\n"
            "except SystemExit as exc:\n    assert exc.code == 0\n"
            "Path('out/new').symlink_to('.', target_is_directory=True)\n"
        )
        code, message = fixtures.quiet(
            fixtures.run_capture.main, str(self.out), "--level", "e2e", "--label", "head",
            "--junit", "out/junit.xml", "--collect", "out", "--use-case", "UC-001",
            "--scenario-results", "out/new/scenario.json", "--", sys.executable, "-c", command)
        self.assertEqual(code, 3, message)
        run = fixtures.vrecord.load(self.out)["runs"][-1]
        self.assertTrue(run["log"])
        self.assertEqual(run["junit"]["passed"], 1)
        self.assertIn("without symlinks", run["scenario_problem"])
        self.assertNotIn("manifest", run["scenario"])


class CorruptPngComparison(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.reference = self.directory / "reference.png"
        self.reference.write_bytes(fixtures.PNG)

    def assert_unsupported(self, name, content, invalid=True):
        candidate = self.directory / name
        candidate.write_bytes(content)
        result = imagediff.compare(self.reference, candidate)
        self.assertEqual(result["status"], "unsupported")
        self.assertEqual(result.get("invalid", False), invalid)
        if invalid:
            with self.assertRaises(imagediff.Corrupt):
                imagediff.decode(candidate)

    def test_truncated_png_chunk_or_missing_end_cannot_compare_identical(self):
        for removed in (1, 4, 8, 12, 13, 16):
            with self.subTest(removed=removed):
                self.assert_unsupported(f"truncated-{removed}.png", fixtures.PNG[:-removed])

    def test_invalid_chunk_crc_cannot_compare_identical(self):
        for kind in (b"IHDR", b"IDAT", b"IEND"):
            corrupt = bytearray(fixtures.PNG)
            offset = corrupt.index(kind)
            length = struct.unpack(">I", corrupt[offset - 4:offset])[0]
            corrupt[offset + 4 + length] ^= 1
            with self.subTest(chunk=kind):
                self.assert_unsupported(kind.decode() + ".png", corrupt)

    def test_invalid_compression_or_filter_method_is_corruption(self):
        for field in (10, 11):
            corrupt = bytearray(fixtures.PNG)
            corrupt[16 + field] = 1
            corrupt[29:33] = struct.pack(">I", zlib.crc32(corrupt[12:29]))
            with self.subTest(field=field):
                self.assert_unsupported(f"method-{field}.png", corrupt)

    def test_invalid_headers_are_corruption_before_unsupported_encoding_checks(self):
        headers = (
            (0, 1, 16, 6, 0, 0, 0), (1, 0, 8, 6, 0, 0, 1),
            (2 ** 31, 1, 8, 6, 0, 0, 0), (1, 2 ** 31, 8, 6, 0, 0, 0),
            (1, 1, 8, 1, 0, 0, 0), (1, 1, 3, 0, 0, 0, 0),
            (1, 1, 4, 2, 0, 0, 0), (1, 1, 16, 3, 0, 0, 0),
            (1, 1, 1, 4, 0, 0, 0), (1, 1, 4, 6, 0, 0, 0),
            (1, 1, 16, 6, 0, 0, 2),
        )
        for index, header in enumerate(headers):
            with self.subTest(header=header):
                corrupt = bytearray(fixtures.PNG)
                corrupt[16:29] = struct.pack(">IIBBBBB", *header)
                corrupt[29:33] = struct.pack(">I", zlib.crc32(corrupt[12:29]))
                self.assert_unsupported(f"header-{index}.png", corrupt)

    def test_valid_unsupported_png_encodings_are_not_corruption(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        formats = [(color, depth, 0) for color, depths in (
            (0, (1, 2, 4, 16)), (2, (16,)), (3, (1, 2, 4)), (4, (16,)), (6, (16,))) for depth in depths]
        formats.append((6, 8, 1))  # A 1x1 Adam7 image has just its first pass's pixel.
        for color, depth, interlace in formats:
            with self.subTest(color=color, depth=depth, interlace=interlace):
                pixel = bytes((imagediff.CHANNELS[color] * depth + 7) // 8)
                palette = chunk(b"PLTE", b"\xff\x00\x00") if color == 3 else b""
                content = (imagediff.SIGNATURE
                           + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, depth, color, 0, 0, interlace))
                           + palette + chunk(b"IDAT", zlib.compress(b"\x00" + pixel)) + chunk(b"IEND", b""))
                self.assert_unsupported(f"valid-{color}-{depth}-{interlace}.png", content, invalid=False)
