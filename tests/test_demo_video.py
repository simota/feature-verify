"""The happy-path demo presents one continuous demo-run recording, uncut, with subtitles; the gate keeps it fresh."""
import copy
import json
import os
import sys
import textwrap
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_scenario_capture as capture_fixtures
import test_use_case_video as movie_tests

import contract_check
import demo_video
import render
import scenarios
import use_case_video
import vrecord

# A demo harness: one recording of every planned use case, and where each checkpoint happens on it.
# It lives outside the fixture checkout, so running it never makes the pinned head dirty.
DEMO_SUITE = textwrap.dedent('''\
    import json, os, subprocess, sys
    from pathlib import Path
    mode = os.environ.get("DEMO_MODE", "normal")
    cases = os.environ.get("DEMO_CASES", "UC-001").split(",")
    result = Path("out")
    result.mkdir(exist_ok=True)
    (result / "junit.xml").write_text("<testsuites><testsuite name='demo'><testcase classname='demo' name='walk'/>"
                                      "</testsuite></testsuites>")
    seconds = 4.0 * len(cases)
    if os.environ.get("DEMO_FFMPEG"):
        subprocess.run([os.environ["DEMO_FFMPEG"], "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=s=640x360:r=25:d=%g" % seconds, "-c:v", "libvpx", "-threads", "1",
                        str(result / "demo.webm")], check=True)
    elif mode != "stale-video":
        (result / "demo.webm").write_bytes(b"\\x1a\\x45\\xdf\\xa3demo")
    actual = {"state": "pending", "same_order": True}
    use_cases = []
    for index, uid in enumerate(cases):
        start = index * 4.0
        correlation = "order-%d" % index
        checkpoints = [{"id": "CP-%03d" % n, "correlation_id": correlation, "actual": dict(actual),
                        "start_s": start + n - 1 + 0.2, "end_s": start + n - 1 + 0.9} for n in (1, 2, 3)]
        use_cases.append({"use_case": uid, "correlation_id": correlation,
                          "systems": {"shop": "v1", "db": "v1", "admin": "v1"},
                          "start_s": start, "end_s": start + 3.5, "checkpoints": checkpoints})
    if mode == "mismatch":
        use_cases[0]["checkpoints"][1]["actual"]["state"] = "missing"
    if mode == "reordered":
        first, second = use_cases[0]["checkpoints"][:2]
        first["id"], second["id"] = second["id"], first["id"]
    manifest = {"run_token": "old-token" if mode == "wrong-token" else os.environ["FEATURE_VERIFY_RUN_TOKEN"],
                "video": "out/demo.webm", "use_cases": use_cases}
    (result / "demo.json").write_text(json.dumps(manifest))
''')


def gate(out):
    record = vrecord.load(out)
    evaluation, broken, _ = vrecord.evaluate_all(out, record)
    return list(contract_check.record_violations(record, evaluation, broken))


class DemoVideo(unittest.TestCase):
    setUp = capture_fixtures.ScenarioCapture.setUp
    capture = capture_fixtures.ScenarioCapture.capture

    def demo_run(self, mode="normal", cases="UC-001", extra_env=None):
        suite = self.tmp / "demo_suite.py"
        suite.write_text(DEMO_SUITE)
        args = [str(self.out), "--level", "e2e", "--label", "head", "--junit", "out/junit.xml",
                "--collect", "out", "--demo-results", "out/demo.json"]
        with mock.patch.dict(os.environ, {"DEMO_MODE": mode, "DEMO_CASES": cases, **(extra_env or {})}):
            return fixtures.quiet(fixtures.run_capture.main, *args, "--", sys.executable, str(suite))

    def generate(self, duration=8.0):
        def encode(binary, scratch, source, subtitles, length, timeout):
            self.subtitles, self.source_sha256 = subtitles, vrecord.sha256_file(source)
            target = scratch / "happy-path-demo.mp4"
            target.write_bytes(b"\x00\x00\x00\x18ftypmp42demo fixture")
            return target, length
        with mock.patch.object(demo_video.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(demo_video, "decoded_duration", return_value=duration), \
                mock.patch.object(demo_video, "encode", side_effect=encode):
            return fixtures.quiet(demo_video.main, str(self.out))

    def test_presents_the_whole_recording_with_burned_in_and_webvtt_subtitles(self):
        code, message = self.demo_run()
        self.assertEqual(code, 0, message)
        code, message = self.generate()
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        run = record["runs"][-1]
        demo, track = record["artifacts"][-1], record["artifacts"][-2]
        self.assertEqual((demo["kind"], demo["runs"], demo["commit"]), ("demo_video", [run["id"]], record["meta"]["head"]))
        self.assertEqual(track["kind"], "captions")
        self.assertEqual(demo["captions"], track["id"])
        self.assertEqual(demo["chapters"], [{"use_case": "UC-001", "start_s": 0.0, "end_s": 3.5}])
        self.assertEqual(demo["video_duration_s"], 8.0)
        # The one recording is encoded whole: its frozen copy is the encoder's only input.
        video = run["demo"]["manifest"]["video"]
        self.assertEqual(demo["sources"], sorted({video, run["demo"]["manifest_artifact"], run["demo"]["source_artifact"]}))
        self.assertEqual(self.source_sha256, {a["id"]: a for a in record["artifacts"]}[video]["sha256"])
        vtt = vrecord.safe_artifact_path(self.out, track["path"]).read_text()
        self.assertTrue(vtt.startswith("WEBVTT"))
        for text in ("1/1 UC-001: Place and inspect an order", "CP-001 Check the same order in shop",
                     'Db Actual: same_order: true, state: "pending"', "End of demo"):
            self.assertIn(text, vtt)
            self.assertIn(text, self.subtitles)
        self.assertIn("00:00:00.200 --> 00:00:01.200", vtt)          # up until the next checkpoint starts
        self.assertIn("00:00:02.200 --> 00:00:04.700", vtt)          # a short last checkpoint stays up to be read
        self.assertNotIn('Shop Actual', vtt)                          # a UI checkpoint is seen, not quoted
        self.assertFalse(any("demo video" in v for v in gate(self.out)))
        self.assertEqual(vrecord.artifact_problems(self.out, record), {})

    def test_cues_follow_the_recording_and_page_long_text(self):
        record = vrecord.load(self.out)
        plan = record["use_cases"][0]
        manifest = {"use_cases": [{"use_case": "UC-001", "start_s": 2.0, "end_s": 9.0, "checkpoints": [
            {"id": cp["id"], "actual": {"note": "x" * 400}, "start_s": 3.0 + i, "end_s": 3.5 + i}
            for i, cp in enumerate(plan["checkpoints"])]}]}
        cues = demo_video.cues(record, manifest, 10.0, "ja")
        titles = [c for c in cues if c["track"] == "title"]
        self.assertEqual([c["lines"][0] for c in titles],
                         ["正常系デモ: cross-application order", "1/1 UC-001: Place and inspect an order", "デモ終了"])
        captions = [c for c in cues if c["track"] == "caption"]
        self.assertTrue(all(len(c["lines"]) <= demo_video.CAPTION_LINES for c in captions))
        self.assertTrue(all(a["end_s"] <= b["start_s"] + 1e-9 for a, b in zip(captions, captions[1:])))
        shown = "".join(line for c in captions for line in c["lines"])
        self.assertEqual(shown.count("x"), 400)                       # paged through its time, never shortened

    def test_refuses_without_a_demo_run_and_the_gate_asks_for_one(self):
        code, message = self.generate()
        self.assertEqual(code, 1, message)
        self.assertIn("--demo-results", message)
        self.assertIn("no full happy-path demo video; record one continuous demo run", "\n".join(gate(self.out)))

    def test_a_demo_run_that_is_not_the_happy_path_is_refused(self):
        for mode, expected in (("mismatch", "actual does not equal the planned after value"),
                               ("reordered", "every planned checkpoint, in plan order"),
                               ("wrong-token", "run token"),
                               ("stale-video", "was not written by this run")):
            with self.subTest(mode=mode):
                code, message = self.demo_run(mode)
                self.assertEqual(code, 3 if mode != "mismatch" else 0, message)
                code, message = self.generate()
                self.assertEqual(code, 1, message)
                self.assertIn(expected, message)
                self.assertTrue(any("demo run cannot be presented" in v and expected in v for v in gate(self.out)))

    def test_a_manifest_that_ends_after_the_recording_is_refused(self):
        self.assertEqual(self.demo_run()[0], 0)
        code, message = self.generate(duration=2.0)
        self.assertEqual(code, 1, message)
        self.assertIn("ends after the recording", message)

    def test_gate_keeps_the_demo_fresh_and_bound_to_its_run(self):
        self.assertEqual(self.demo_run()[0], 0)
        self.assertEqual(self.generate()[0], 0)
        self.assertFalse(any("demo video" in v for v in gate(self.out)))
        original = vrecord.load(self.out)
        for change in ("commit", "captions", "sources", "chapters"):
            with self.subTest(change=change):
                record = copy.deepcopy(original)
                demo = record["artifacts"][-1]
                if change == "commit":
                    demo["commit"] = record["meta"]["base"]
                elif change == "captions":
                    del demo["captions"]
                elif change == "sources":
                    demo["sources"] = demo["sources"][1:]
                else:
                    demo["chapters"] = []
                vrecord.save(self.out, record)
                self.assertTrue(any("demo video is stale" in v for v in gate(self.out)))
        vrecord.save(self.out, original)
        self.assertEqual(self.demo_run()[0], 0)
        self.assertTrue(any("demo video is stale" in v for v in gate(self.out)))

    def test_every_use_case_plays_in_plan_order_on_one_recording(self):
        second = capture_fixtures.plan()
        second["id"], second["title"] = "UC-002", "Inspect another order"
        fragment = self.tmp / "second-plan.json"
        fragment.write_text(json.dumps({"use_cases": [second]}))
        code, message = fixtures.quiet(fixtures.record.main, "merge", str(self.out), str(fragment))
        self.assertEqual(code, 0, message)
        code, message = self.demo_run(cases="UC-001")
        self.assertEqual(code, 3, message)
        self.assertIn("every planned use case, in plan order", message)
        self.assertEqual(self.demo_run(cases="UC-001,UC-002")[0], 0)
        code, message = self.generate()
        self.assertEqual(code, 0, message)
        demo = vrecord.load(self.out)["artifacts"][-1]
        self.assertEqual([c["use_case"] for c in demo["chapters"]], ["UC-001", "UC-002"])
        self.assertEqual(len(demo["runs"]), 1)

    def spec_run(self, spec="demo.spec.py", extra=(), names_spec=True):
        (self.repo / "demo.spec.py").write_text(DEMO_SUITE)
        args = [str(self.out), "--level", "e2e", "--label", "head", "--junit", "out/junit.xml",
                "--collect", "out", "--demo-results", "out/demo.json", "--demo-spec", spec, *extra]
        command = [sys.executable, "demo.spec.py" if names_spec else str(self.tmp / "demo_suite.py")]
        (self.tmp / "demo_suite.py").write_text(DEMO_SUITE)
        with mock.patch.dict(os.environ, {"DEMO_MODE": "normal", "DEMO_CASES": "UC-001"}):
            return fixtures.quiet(fixtures.run_capture.main, *args, "--", *command)

    def test_an_untracked_demo_spec_is_presented_but_never_counts_as_evidence(self):
        code, message = self.spec_run()
        self.assertEqual(code, 0, message)
        self.assertIn("DEMO SPEC", message)
        record = vrecord.load(self.out)
        run = record["runs"][-1]
        self.assertTrue(run["dirty"])
        self.assertTrue(vrecord.demo_spec_only(run))
        self.assertEqual(vrecord.clean_head_runs({run["id"]: run}, "e2e", record["meta"]), [])
        [spec_id] = run["demo_spec_artifacts"]
        spec = {a["id"]: a for a in record["artifacts"]}[spec_id]
        self.assertEqual((self.out / spec["path"]).read_text(), DEMO_SUITE)
        self.assertEqual(self.generate()[0], 0)
        demo = vrecord.load(self.out)["artifacts"][-1]
        self.assertIn(spec_id, demo["sources"])
        self.assertFalse(any("demo" in v for v in gate(self.out)))
        fixtures.quiet(render.main, str(self.out))
        self.assertIn("demo spec", (self.out / "dashboard.html").read_text())
        # The copy of the spec is part of what the demo shows: altering it makes the demo unpresentable.
        (self.out / spec["path"]).write_text("changed")
        self.assertTrue(any("demo run cannot be presented" in v for v in gate(self.out)))

    def test_a_demo_spec_excuses_no_other_uncommitted_file(self):
        (self.repo / "extra.txt").write_text("not committed\n")
        code, message = self.spec_run()
        self.assertEqual(code, 3, message)
        run = vrecord.load(self.out)["runs"][-1]
        self.assertIn("extra.txt", run["dirty_reason"])
        self.assertFalse(vrecord.demo_spec_only(run))
        code, message = self.generate()
        self.assertEqual(code, 1, message)
        self.assertIn("not at the clean pinned head", message)

    def test_helpers_only_the_demo_uses_stay_uncommitted_when_named(self):
        (self.repo / "demo_helpers.py").write_text("STEP = 'walk'\n")
        code, message = self.spec_run(extra=("--demo-spec", "demo_helpers.py"))
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        run = record["runs"][-1]
        self.assertTrue(vrecord.demo_spec_only(run))
        self.assertEqual(len(run["demo_spec_artifacts"]), 2)
        arts = {a["id"]: a for a in record["artifacts"]}
        self.assertEqual((self.out / arts[run["demo_spec_artifacts"][1]]["path"]).read_text(), "STEP = 'walk'\n")
        self.assertEqual(self.generate()[0], 0)
        self.assertTrue(set(run["demo_spec_artifacts"]) <= set(vrecord.load(self.out)["artifacts"][-1]["sources"]))
        # A helper left unnamed is any other uncommitted file: the demo is refused.
        code, message = self.spec_run()
        self.assertEqual(code, 3, message)
        self.assertIn("demo_helpers.py", vrecord.load(self.out)["runs"][-1]["dirty_reason"])

    def test_a_demo_spec_is_one_untracked_spec_the_demo_command_runs(self):
        for spec, extra, names_spec, expected in (
                ("demo.spec.py", (), False, "does not name this demo spec"),
                ("scenario_suite.py", (), True, "names the demo's test spec"),
                ("demo.spec.py", ("--demo-spec", "demo.spec.py"), True, "names each demo file once"),
                ("demo.spec.py", ("--demo-spec", "missing_helper.py"), True, "names an existing file")):
            with self.subTest(expected=expected):
                code, message = self.spec_run(spec, extra, names_spec)
                self.assertEqual(code, 1, message)
                self.assertIn(expected, message)
        (self.repo / "demo.spec.py").write_text(DEMO_SUITE)
        code, message = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "e2e", "--label", "head",
                                       "--junit", "out/junit.xml", "--demo-spec", "demo.spec.py", "--",
                                       sys.executable, "demo.spec.py")
        self.assertEqual(code, 1, message)
        self.assertIn("--demo-spec belongs to a demo run", message)

    def test_a_demo_run_is_never_a_use_case_attempt(self):
        self.assertEqual(self.demo_run()[0], 0)
        record = vrecord.load(self.out)
        results = scenarios.evaluate_use_cases(self.out, record)
        self.assertEqual(results["UC-001"]["attempts"], [])

    def test_new_evidence_during_encoding_registers_no_outdated_demo(self):
        self.assertEqual(self.demo_run()[0], 0)

        def encode(binary, scratch, *args):
            self.assertEqual(self.demo_run()[0], 0)
            target = scratch / "happy-path-demo.mp4"
            target.write_bytes(b"demo")
            return target, 8.0
        with mock.patch.object(demo_video.shutil, "which", return_value="ffmpeg"), \
                mock.patch.object(demo_video, "decoded_duration", return_value=8.0), \
                mock.patch.object(demo_video, "encode", side_effect=encode):
            code, message = fixtures.quiet(demo_video.main, str(self.out))
        self.assertEqual(code, 1, message)
        self.assertIn("changed while generating", message)
        self.assertFalse(any(a["kind"] == "demo_video" for a in vrecord.load(self.out)["artifacts"]))

    def test_dashboard_plays_the_demo_with_its_captions_and_a_jump_per_use_case(self):
        from html.parser import HTMLParser

        class Links(HTMLParser):
            def __init__(self, page):
                super().__init__()
                self.links, self.current = [], None
                self.feed(page)

            def handle_starttag(self, tag, attrs):
                if tag == "a":
                    self.current = {"href": dict(attrs).get("href"), "text": ""}

            def handle_data(self, data):
                if self.current is not None:
                    self.current["text"] += data

            def handle_endtag(self, tag):
                if tag == "a" and self.current is not None:
                    self.links.append(self.current)
                    self.current = None

        self.assertEqual(self.demo_run()[0], 0)
        for lang, missing in (("en", "has not been generated"), ("ja", "未生成")):
            self.assertEqual(fixtures.quiet(render.main, str(self.out), "--lang", lang)[0], 0)
            self.assertIn(missing, (self.out / "dashboard.html").read_text())
        self.assertEqual(self.generate()[0], 0)
        record = vrecord.load(self.out)
        movie = record["artifacts"][-1]
        plan = record["use_cases"][0]
        jump_href = movie["path"] + "#t=0"
        for lang, heading in (("en", "Happy-path demo"), ("ja", "正常系デモ")):
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
            self.assertEqual(code, 0, message)
            page = (self.out / "dashboard.html").read_text()
            for part in (heading, 'id="demo"', 'evidence/demo_video/',
                         '<track kind="captions" default srclang="en"', "(WebVTT)"):
                self.assertIn(part, page)
            jumps = [link for link in Links(page).links if link["href"] == jump_href]
            self.assertEqual(len(jumps), 1)
            self.assertIn(plan["id"], jumps[0]["text"])
            self.assertIn(plan["title"], jumps[0]["text"])
            self.assertEqual(page.count("<script"), 1)
            self.assertIn(f"script-src 'sha256-{render.SCRIPT_HASH}'", page)
            self.assertNotIn("script-src 'unsafe-inline'", page)
        # A newer demo run invalidates this presentation's chapter positions.
        self.assertEqual(self.demo_run()[0], 0)
        for lang in ("en", "ja"):
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
            self.assertEqual(code, 0, message)
            page = (self.out / "dashboard.html").read_text()
            self.assertIn(render.TEXT[lang]["demo_stale"], page)
            self.assertFalse(any(link["href"] == jump_href for link in Links(page).links))


@unittest.skipUnless(movie_tests.SUBTITLES, "ffmpeg with a subtitles filter (libass) not installed")
class RealDemoVideo(unittest.TestCase):
    setUp = capture_fixtures.ScenarioCapture.setUp
    demo_run = DemoVideo.demo_run

    def test_real_cli_reencodes_the_whole_recording_at_1080p(self):
        code, message = self.demo_run(extra_env={"DEMO_FFMPEG": movie_tests.FFMPEG})
        self.assertEqual(code, 0, message)
        code, message = fixtures.quiet(demo_video.main, str(self.out), "--timeout", "120")
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        demo = record["artifacts"][-1]
        path = vrecord.safe_artifact_path(self.out, demo["path"])
        duration = use_case_video.decoded_duration(movie_tests.FFMPEG, path, 30)
        self.assertAlmostEqual(duration, 4.0, delta=0.1)              # the whole 4 s recording, nothing cut
        self.assertAlmostEqual(demo["video_duration_s"], duration, delta=0.1)
        probe = use_case_video.run_ffmpeg(movie_tests.FFMPEG, ["-i", str(path), "-f", "null", "-"], 30)
        self.assertIn("1920x1080", probe.stderr)
        self.assertIn("h264", probe.stderr)
        self.assertFalse(any("demo video" in v for v in gate(self.out)))


if __name__ == "__main__":
    unittest.main()
