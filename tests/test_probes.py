"""Output and perf runs: a probe (a request, a batch) recorded at head and at base, without a screen.

The probe is a script outside the checkout, so a base worktree stays the old code unchanged. It reads
the fixture's status.txt, which is `fail` at base and `pass` at head, to answer differently.
"""
import json
import math
import os
import sys
import textwrap
import unittest
from unittest import mock
from xml.etree import ElementTree

import test_pipeline as fixtures

PROBE = textwrap.dedent("""\
    import json, os, sys, time
    from pathlib import Path
    status = Path("status.txt").read_text().strip()
    Path("out").mkdir(exist_ok=True)
    if sys.argv[1] == "output":
        Path("out/answer.json").write_text(json.dumps({"total": 1200} if status == "pass" else {"items": 2}))
        print("answered", status)
    else:
        time.sleep(float(os.environ.get("PROBE_DELAY_" + status.upper(), "0.05")))
        Path("out/metrics.json").write_text(json.dumps({"rows": 100}))
        lag = float(os.environ.get("PROBE_CLOCK_LAG", "0"))   # a mount whose clock runs behind
        if lag:
            os.utime("out/metrics.json", (time.time() - lag, time.time() - lag))
        sys.exit(int(os.environ.get("PROBE_EXIT", "0")))
""")

BUDGET = {"wall_s": {"max_regression": 0.5},
          "rows_per_s": {"direction": "higher", "max_regression": 0.5, "derive": "rows / wall_s"}}


class Probes(unittest.TestCase):
    setUp_pipeline = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge
    base_worktree = fixtures.Pipeline.base_worktree

    def setUp(self):
        self.setUp_pipeline()
        self.probe = self.scratch / "probe.py"
        self.probe.write_text(PROBE)

    def capture(self, level, label, *options, env=None):
        cwd = ["--cwd", str(self.base_worktree())] if label == "base" else []
        saved = dict(os.environ)
        os.environ.update(env or {})
        try:
            return fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", level, "--label", label,
                                  *cwd, *options, "--", sys.executable, str(self.probe), level)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def timed(self, label, repeat=5, env=None, *options):
        return self.capture("perf", label, "--repeat", str(repeat), "--warmup", "1",
                            "--metrics", "out/metrics.json", *options, env=env)

    def timed_walls(self, label, walls):
        # Budget decisions require known medians and spread, which host scheduling cannot promise.
        # Execute the real probe and collect its metrics/CPU/memory; fix only wall time before the
        # samples are hashed and saved. The measurement tests continue to use timed() directly.
        execute = fixtures.run_capture.execute
        values = iter([walls[0], *walls])  # timed() has one discarded warm-up.

        def fixed_wall(command, cwd, log, timeout, lock_fd=None, usage=None, extra_env=None, pass_fds=()):
            result = execute(command, cwd, log, timeout, lock_fd, usage, extra_env=extra_env, pass_fds=pass_fds)
            self.assertIn("wall_s", usage)
            usage["wall_s"] = next(values)
            return result

        with mock.patch.object(fixtures.run_capture, "execute", side_effect=fixed_wall):
            result = self.timed(label, repeat=len(walls))
        self.assertEqual(list(values), [])
        return result

    def perf_criterion(self, budget=None):
        code, text = self.merge({"criteria": [{"id": "AC-001", "statement": "The batch keeps its speed",
                                               "levels": ["perf"], "budget": budget or BUDGET}]})
        self.assertEqual(code, 0, text)

    def cite(self, run_id, verdict="Verified"):
        return self.merge({"criteria": [{"id": "AC-001", "checks": [{"run": run_id, "level": "perf"}],
                                         "verdict": verdict}]})

    def evaluate(self):
        record = fixtures.vrecord.load(self.out)
        return fixtures.vrecord.evaluate(self.out, record)[0]["AC-001"]

    # ------------------------------------------------------------------ perf

    def test_samples_carry_time_cpu_memory_and_the_commands_numbers(self):
        self.perf_criterion()
        # This exceeds the short-command bound below, so a constant reported duration cannot pass both.
        code, text = self.timed("head", env={"PROBE_DELAY_PASS": "0.3"})
        self.assertEqual(code, 0, text)
        self.assertIn("samples=5", text)
        run = fixtures.vrecord.load(self.out)["runs"][0]
        self.assertEqual((run["level"], run["warmup"], len(run["samples"])), ("perf", 1, 5))
        for sample in run["samples"]:
            self.assertEqual(sample["exit_code"], 0)
            self.assertGreaterEqual(sample["wall_s"], 0.3)
            self.assertGreater(sample["peak_rss_bytes"], 1024 * 1024)   # a Python process, in bytes
            self.assertGreaterEqual(sample["cpu_s"], 0)
            self.assertEqual(sample["metrics"], {"rows": 100})
            self.assertEqual("recorder_rss_bytes" in sample, os.path.exists("/proc/self/statm"))
        self.assertEqual(set(run["host"]), {"node", "system", "release", "machine", "cpus"})

    def test_metrics_on_a_mount_whose_clock_lags_are_still_this_repetitions(self):
        # Freshness compares file times with the file system's clock, as for JUnit and --output.
        real = fixtures.run_capture.filesystem_now
        with mock.patch.object(fixtures.run_capture, "filesystem_now", side_effect=lambda fd: real(fd) - 3):
            code, text = self.timed("head", repeat=2, env={"PROBE_CLOCK_LAG": "3"})
        self.assertEqual(code, 0, text)
        self.assertNotIn("was not written by this repetition", text)
        run = fixtures.vrecord.load(self.out)["runs"][0]
        self.assertEqual([s["metrics"] for s in run["samples"]], [{"rows": 100}] * 2)

    def test_metrics_nested_past_the_recursion_limit_are_a_problem_not_a_crash(self):
        self.probe.write_text("from pathlib import Path\nPath('out').mkdir(exist_ok=True)\n"
                              "Path('out/metrics.json').write_text('[' * 100000 + ']' * 100000)\n")
        code, text = self.timed("head")
        self.assertEqual(code, 0, text)
        run = fixtures.vrecord.load(self.out)["runs"][0]
        self.assertEqual([s["metrics"] for s in run["samples"]], [{}] * 5)
        self.assertIn("out/metrics.json is not readable JSON", text)

    def test_duplicate_metrics_cannot_hide_a_budget_regression(self):
        self.perf_criterion({"cost": {"max_regression": 0.1, "limit": 2}})
        self.probe.write_text(textwrap.dedent('''\
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            head = Path("status.txt").read_text().strip() == "pass"
            Path("out/metrics.json").write_text('{"cost": 99999, "cost": 1}' if head else '{"cost": 1}')
        '''))
        self.assertEqual(self.timed("base")[0], 0)
        code, text = self.timed("head")
        self.assertEqual(code, 0, text)  # Keep the run's real built-in measurements and log.
        record = fixtures.vrecord.load(self.out)
        run = record["runs"][-1]
        self.assertEqual([sample["metrics"] for sample in run["samples"]], [{}] * 5)
        self.assertIn("duplicate JSON key", text)
        self.assertTrue(run["capture_problems"])
        self.assertEqual(self.cite(run["id"])[0], 0)
        self.assertNotEqual(self.evaluate()["effective"], "Verified")

    def test_nonfinite_metrics_json_is_rejected_without_partial_custom_values(self):
        metrics = self.scratch / "metrics.json"
        for invalid in ("NaN", "Infinity", "-Infinity", "1e999", "9" * 400):
            with self.subTest(value=invalid[:20]):
                metrics.write_text('{"rows": 100, "invalid": ' + invalid + '}')
                problems = []
                values = fixtures.run_capture.read_metrics(metrics, None, 0, problems, "repetition 1")
                self.assertEqual(values, {})
                self.assertIn("not readable JSON", problems[0])

    def test_unreadable_metrics_keep_completed_repetitions_and_warmup_logs(self):
        self.probe.write_text(textwrap.dedent("""\
            import os
            from pathlib import Path
            print("probe ran")
            Path("out").mkdir(exist_ok=True)
            if not os.path.lexists("out/broken"):
                Path("out/broken").symlink_to("broken")
        """))
        # The first execution makes stat fail; subsequent repetitions must keep its evidence.
        for warmup in (0, 1):
            with self.subTest(warmup=warmup):
                code, text = self.capture("perf", "head", "--repeat", "2", "--warmup", str(warmup),
                                          "--metrics", "out/broken/metrics.json")
                self.assertEqual(code, 0, text)
                record = fixtures.vrecord.load(self.out)
                run = record["runs"][-1]
                self.assertEqual([s["metrics"] for s in run["samples"]], [{}, {}])
                self.assertEqual([s["exit_code"] for s in run["samples"]], [0, 0])
                self.assertTrue(all(s["wall_s"] >= 0 and s["peak_rss_bytes"] > 0 for s in run["samples"]))
                self.assertTrue(run["capture_problems"])
                self.assertIn("out/broken/metrics.json", text)
                arts = {a["id"]: a for a in record["artifacts"]}
                self.assertEqual((self.out / arts[run["log"]]["path"]).read_text().count("probe ran"), 2 + warmup)
                self.assertEqual(fixtures.vrecord.artifact_problems(self.out, record), {})

    def test_metrics_repaired_during_a_repetition_need_a_readable_before_snapshot(self):
        self.perf_criterion({"rows": {"max_regression": 0.5}})
        self.probe.write_text(textwrap.dedent("""\
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            counter = Path("out/count")
            count = int(counter.read_text()) + 1 if counter.exists() else 1
            counter.write_text(str(count))
            print("probe ran", count)
            directory = Path("out/broken")
            if Path("status.txt").read_text().strip() == "pass" and count == 1:
                directory.symlink_to("broken")
            else:
                if directory.is_symlink():
                    directory.unlink()
                directory.mkdir(exist_ok=True)
                (directory / "metrics.json").write_text('{"rows": 100}')
        """))
        for label in ("base", "head"):
            code, text = self.capture("perf", label, "--repeat", "5", "--warmup", "0",
                                      "--metrics", "out/broken/metrics.json")
            self.assertEqual(code, 0, text)
        record = fixtures.vrecord.load(self.out)
        run = record["runs"][-1]
        # The repaired second result has no comparable pre-run snapshot; later fresh results do.
        self.assertEqual([s["metrics"] for s in run["samples"]], [{}, {}, *[{"rows": 100}] * 3])
        self.assertTrue(run["capture_problems"])
        self.assertEqual(self.cite(run["id"])[0], 0)
        status, note = self.evaluate()["levels"]["perf"]
        self.assertEqual(status, "weak", note)
        self.assertIn("rows", note)

    def test_peak_memory_includes_a_grandchild(self):
        # The measurement the perf level rests on: a shell's child allocating 64 MB shows in the peak.
        allocate = f"{sys.executable} -c 'b = bytearray(64 * 1024 * 1024)'"
        code, text = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "perf", "--label", "head",
                                    "--repeat", "1", "--warmup", "0", "--", "sh", "-c", allocate)
        self.assertEqual(code, 0, text)
        sample = fixtures.vrecord.load(self.out)["runs"][0]["samples"][0]
        self.assertGreater(sample["peak_rss_bytes"], 64 * 1024 * 1024)

    @unittest.skipUnless(os.path.exists("/proc/self/statm"), "the recorder's memory is read from /proc")
    def test_a_small_commands_peak_memory_is_the_recorders_and_is_kept_beside_it(self):
        # A forked command starts with the recorder's pages: with 128 MB held here (the recorder runs
        # in this process), `true` reports at least that much, and the sample says so.
        held = bytearray(128 * 1024 * 1024)
        held[::4096] = b"\x01" * len(held[::4096])
        code, text = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "perf", "--label", "head",
                                    "--repeat", "1", "--warmup", "0", "--", "true")
        self.assertEqual(code, 0, text)
        sample = fixtures.vrecord.load(self.out)["runs"][0]["samples"][0]
        self.assertGreater(sample["recorder_rss_bytes"], 128 * 1024 * 1024)
        self.assertGreater(sample["peak_rss_bytes"], 128 * 1024 * 1024)
        self.assertLessEqual(sample["peak_rss_bytes"], sample["recorder_rss_bytes"])
        self.assertTrue(fixtures.vrecord.recorder_bound(sample))
        del held

    def test_a_peak_no_larger_than_the_recorder_has_no_value(self):
        self.perf_criterion({"peak_rss_bytes": {"max_regression": 0.5, "limit": 1}})
        # Measured as usual, then compared with a recorder of 1 PB: every peak is only the recorder's.
        with mock.patch.object(fixtures.run_capture, "recorder_rss", return_value=10 ** 15):
            self.assertEqual(self.timed("base")[0], 0)
            self.assertEqual(self.timed("head")[0], 0)
        self.assertEqual(self.cite("RUN-002", "Unverified")[0], 0)
        result = self.evaluate()
        # A 1-byte limit is past every recorded peak, yet none of them is the command's.
        self.assertEqual(result["levels"]["perf"],
                         ("weak", "peak_rss_bytes: a peak_rss_bytes sample is no larger than the recorder's own "
                                  "memory as it started the command, so it measured the recorder, not the command; "
                                  "budget the memory of a probe that needs more"))
        self.assertEqual(result["perf"][0][0]["head"], [None] * 5)
        code, text = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertNotIn("evidence shows a failure", text)

    def test_a_peak_above_the_recorder_is_the_commands(self):
        self.perf_criterion({"peak_rss_bytes": {"max_regression": 0.5, "limit": 1}})
        with mock.patch.object(fixtures.run_capture, "recorder_rss", return_value=0):
            self.assertEqual(self.timed("base")[0], 0)
            self.assertEqual(self.timed("head")[0], 0)
        self.assertEqual(self.cite("RUN-002", "Failed")[0], 0)
        status, note = self.evaluate()["levels"]["perf"]
        self.assertEqual(status, "failed")
        self.assertIn("past the limit 1", note)

    def test_recording_the_process_group_is_not_timed(self):
        # The capture lock records the group with `ps` (macOS) while the command runs; a slow one must
        # not show in the wall time of a command that ends first.
        slow = mock.patch.object(fixtures.run_capture, "process_start",
                                 side_effect=lambda pid: fixtures.time.sleep(0.3) or "")
        with slow:
            code, text = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "perf", "--label",
                                        "head", "--repeat", "2", "--warmup", "0", "--", "true")
        self.assertEqual(code, 0, text)
        walls = [s["wall_s"] for s in fixtures.vrecord.load(self.out)["runs"][0]["samples"]]
        self.assertTrue(all(wall < 0.2 for wall in walls), walls)

    def test_head_within_budget_of_base_is_verified(self):
        self.perf_criterion()
        self.assertEqual(self.timed_walls("base", [0.1] * 5)[0], 0)
        self.assertEqual(self.timed_walls("head", [0.11] * 5)[0], 0)
        self.assertEqual(self.cite("RUN-002")[0], 0)
        result = self.evaluate()
        self.assertEqual(result["levels"]["perf"][0], "ok", result["levels"])
        self.assertEqual(result["computed"], "Verified")
        details = {d["metric"]: d for d in result["perf"][0]}
        self.assertEqual(set(details), {"wall_s", "rows_per_s"})
        self.assertEqual((details["wall_s"]["base_runs"], details["wall_s"]["head_runs"]), (["RUN-001"], ["RUN-002"]))
        self.assertEqual(details["wall_s"]["base"], [0.1] * 5)
        self.assertEqual(details["wall_s"]["head"], [0.11] * 5)
        self.assertAlmostEqual(details["rows_per_s"]["head_median"], 100 / 0.11)
        code, output = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertNotIn("budget", output)
        self.assertNotIn("falsified", output)             # perf has no test to falsify
        self.assertNotIn("no before result", output)      # its base run is its before

    def test_a_regression_past_the_budget_fails(self):
        self.perf_criterion({"wall_s": {"max_regression": 0.2}})
        self.timed_walls("base", [0.05] * 5)
        self.timed_walls("head", [0.15] * 5)
        self.cite("RUN-002", "Failed")
        result = self.evaluate()
        self.assertEqual(result["levels"]["perf"][0], "failed")
        self.assertIn("worse than the budget", result["levels"]["perf"][1])

    def test_a_faster_head_is_not_a_regression_of_a_higher_is_better_metric(self):
        self.perf_criterion({"rows_per_s": {"direction": "higher", "max_regression": 0.1, "derive": "rows / wall_s"}})
        self.timed_walls("base", [0.15] * 5)
        self.timed_walls("head", [0.05] * 5)
        self.cite("RUN-002")
        self.assertEqual(self.evaluate()["levels"]["perf"][0], "ok")

    def test_the_worst_sample_past_the_limit_fails(self):
        self.perf_criterion({"wall_s": {"max_regression": 1.0, "limit": 0.01}})
        self.timed("base")
        self.timed("head")
        self.cite("RUN-002", "Failed")
        result = self.evaluate()
        self.assertEqual(result["levels"]["perf"][0], "failed")
        self.assertIn("past the limit 0.01", result["levels"]["perf"][1])

    def test_citing_a_run_that_cannot_count_does_not_hide_a_limit_failure(self):
        self.perf_criterion({"wall_s": {"max_regression": 1.0, "limit": 0.01}})
        self.timed("base")
        self.timed("head")                                      # RUN-002: clean, past the limit
        (self.repo / "stray.py").write_text("x = 1\n")
        code, text = self.timed("head")                         # RUN-003: the same probe, dirty
        self.assertEqual(code, 3, text)
        self.assertEqual(self.cite("RUN-003", "Unverified")[0], 0)
        status, note = self.evaluate()["levels"]["perf"]
        self.assertEqual(status, "failed", note)
        self.assertIn("past the limit 0.01", note)
        code, text = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        self.assertIn("AC-001 declares Unverified but its evidence shows a failure", text)
        # The failure stays cited: the merge refuses to drop the check that shows it.
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "checks": []}]})[0], 1)
        # Nor does a base run of the probe, cited in its place, hide it.
        record = fixtures.vrecord.load(self.out)
        record["criteria"][0]["checks"] = [{"run": "RUN-001", "level": "perf"}]
        status, note = fixtures.vrecord.evaluate(self.out, record)[0]["AC-001"]["levels"]["perf"]
        self.assertEqual(status, "failed", note)

    def test_a_head_past_the_limit_fails_when_the_base_measured_zero(self):
        # The old code wrote no errors (base median 0): no relative change can be measured, but the
        # absolute limit needs no base, and a head past it is a failure, not a weak level.
        self.probe.write_text(textwrap.dedent("""\
            import json
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            errors = 3 if Path("status.txt").read_text().strip() == "pass" else 0
            Path("out/metrics.json").write_text(json.dumps({"errors": errors}))
        """))
        self.perf_criterion({"errors": {"max_regression": 0.1, "limit": 0}})
        self.timed("base")
        self.timed("head")
        self.cite("RUN-002", "Failed")
        status, note = self.evaluate()["levels"]["perf"]
        self.assertEqual(status, "failed", note)
        self.assertIn("past the limit 0", note)

    def test_large_finite_samples_cannot_turn_a_regression_into_verified(self):
        self.probe.write_text(textwrap.dedent("""\
            import json
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            cost = 1.1e308 if Path("status.txt").read_text().strip() == "pass" else 1e308
            Path("out/metrics.json").write_text(json.dumps({"cost": cost}))
        """))
        self.perf_criterion({"cost": {"max_regression": 0.05}})
        self.assertEqual(self.timed("base", repeat=6)[0], 0)
        self.assertEqual(self.timed("head", repeat=6)[0], 0)
        self.assertEqual(self.cite("RUN-002", "Failed")[0], 0)
        result = self.evaluate()
        self.assertEqual(result["computed"], "Failed", result["levels"])
        self.assertEqual(result["levels"]["perf"][0], "failed")

    def test_without_base_or_with_few_samples_it_is_not_ok(self):
        self.perf_criterion()
        self.timed_walls("head", [0.1] * 3)
        self.cite("RUN-001", "Partial")
        self.assertEqual(self.evaluate()["levels"]["perf"][0], "missing")       # nothing to compare with
        self.timed_walls("base", [0.1] * 5)
        self.assertEqual(self.evaluate()["levels"]["perf"], ("weak", "3 head sample(s); 5 are required on each side"))
        self.timed_walls("head", [0.1] * 2)                                    # runs of one probe pool
        self.assertEqual(self.evaluate()["levels"]["perf"][0], "ok")

    def test_samples_from_another_machine_are_not_compared(self):
        self.perf_criterion()
        with mock.patch.object(fixtures.run_capture, "host", return_value={"node": "elsewhere"}):
            self.timed("base")
        self.timed("head")
        self.cite("RUN-002", "Partial")
        self.assertIn("different machines", self.evaluate()["levels"]["perf"][1])

    def test_a_noisy_base_cannot_tell_a_small_budget_apart(self):
        self.perf_criterion({"wall_s": {"max_regression": 0.05}})
        self.timed_walls("base", [0.04, 0.04, 0.05, 0.06, 0.06])
        self.timed_walls("head", [0.05] * 5)
        self.cite("RUN-002", "Partial")
        result = self.evaluate()
        self.assertEqual(result["levels"]["perf"][0], "weak")
        self.assertAlmostEqual(result["perf"][0][0]["spread"], 0.4)
        self.assertIn("raise --repeat", result["levels"]["perf"][1])

    def test_edited_samples_do_not_count(self):
        self.perf_criterion()
        self.timed("base")
        self.timed("head")
        self.cite("RUN-002")
        with fixtures.vrecord.locked(self.out):
            record = fixtures.vrecord.load(self.out)
            for sample in record["runs"][1]["samples"]:
                sample["wall_s"] = 0.001
            fixtures.vrecord.save(self.out, record)
        status, note = self.evaluate()["levels"]["perf"]
        self.assertEqual(status, "weak")
        self.assertIn("disagree with the captured samples", note)

    def test_a_failing_repetition_makes_the_run_unusable(self):
        self.perf_criterion()
        code, text = self.timed("head", env={"PROBE_EXIT": "1"})
        self.assertEqual(code, 3, text)
        self.assertIn("UNUSABLE (RUN-001 exited 1 in a warm-up, before its timed repetitions)", text)
        run = fixtures.vrecord.load(self.out)["runs"][0]
        self.assertEqual(run["exit_code"], 1)
        self.assertEqual(run["samples"], [])                # the warm-up failed, nothing was timed

    def test_an_unusable_head_run_cannot_erase_a_known_limit_failure(self):
        self.perf_criterion({"rows": {"max_regression": 0.1, "limit": 50}})
        self.assertEqual(self.timed("base")[0], 0)
        self.assertEqual(self.timed("head")[0], 0)
        self.assertEqual(self.cite("RUN-002", "Failed")[0], 0)
        self.assertEqual(self.evaluate()["computed"], "Failed")
        # This later run has no usable samples or comparable host. Neither can
        # erase what the earlier, intact head samples already prove.
        with mock.patch.object(fixtures.run_capture, "host", return_value={"node": "elsewhere"}):
            code, text = self.timed("head", env={"PROBE_EXIT": "1"})
        self.assertEqual(code, 3, text)
        result = self.evaluate()
        self.assertEqual(result["computed"], "Failed")
        self.assertIn("past the limit 50", result["levels"]["perf"][1])
        self.assertEqual(result["perf"][0][0]["head_runs"], ["RUN-002"])
        code, text = self.merge({"criteria": [{"id": "AC-001", "checks": []}]})
        self.assertEqual(code, 1, text)
        self.assertIn("RUN-002 shows a failure and stays cited", text)
        self.assertEqual(self.cite("RUN-002")[0], 0)
        code, text = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertEqual(code, 1, text)
        self.assertIn("AC-001 declares Verified but its evidence shows a failure", text)

    def test_unusable_samples_cannot_dilute_a_known_relative_regression(self):
        self.probe.write_text(textwrap.dedent("""\
            import json, os, sys
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            status = Path("status.txt").read_text().strip()
            attempt = 0
            if os.environ.get("FAIL_LAST"):
                counter = Path("out/attempt")
                attempt = int(counter.read_text()) + 1 if counter.exists() else 1
                counter.write_text(str(attempt))
            rows = 0 if attempt else (100 if status == "pass" else 50)
            Path("out/metrics.json").write_text(json.dumps({"rows": rows}))
            sys.exit(int(attempt == 6))
        """))
        self.perf_criterion({"rows": {"max_regression": 0.1}})
        self.assertEqual(self.timed("base")[0], 0)
        self.assertEqual(self.timed("head")[0], 0)
        self.assertEqual(self.cite("RUN-002", "Failed")[0], 0)
        self.assertEqual(self.evaluate()["computed"], "Failed")
        # Including this invalid batch's six zeros would turn the pooled head
        # median from 100 into 0. None of its samples may count.
        code, text = self.timed("head", 6, {"FAIL_LAST": "1"}, "--warmup", "0")
        self.assertEqual(code, 3, text)
        self.assertIn("repetition 6 exited 1", text)
        result = self.evaluate()
        self.assertEqual(result["computed"], "Failed")
        self.assertIn("worse than the budget", result["levels"]["perf"][1])
        detail = result["perf"][0][0]
        self.assertEqual((detail["head"], detail["base"], detail["head_runs"]),
                         ([100] * 5, [50] * 5, ["RUN-002"]))
        code, text = self.merge({"criteria": [{"id": "AC-001", "checks": []}]})
        self.assertEqual(code, 1, text)
        self.assertIn("shows a failure and stays cited", text)

    def test_usable_runs_that_cannot_be_compared_cannot_erase_a_known_relative_regression(self):
        self.probe.write_text(textwrap.dedent("""\
            import json
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            rows = 100 if Path("status.txt").read_text().strip() == "pass" else 50
            Path("out/metrics.json").write_text(json.dumps({"rows": rows}))
        """))
        # `ratio` is 1 on both sides: it compares every run, while `rows` fails on one machine's.
        self.perf_criterion({"rows": {"max_regression": 0.1},
                             "ratio": {"max_regression": 0.1, "derive": "rows / rows"}})
        self.assertEqual(self.timed("base")[0], 0)                      # RUN-001: rows 50
        self.assertEqual(self.timed("head")[0], 0)                      # RUN-002: rows 100
        self.assertEqual(self.cite("RUN-002", "Failed")[0], 0)
        # Both later runs count, and both keep the pooled samples from being compared: one is
        # the same probe without --metrics, the other was timed on another machine.
        code, text = self.capture("perf", "head", "--repeat", "5", "--warmup", "1")   # RUN-003
        self.assertEqual(code, 0, text)
        with mock.patch.object(fixtures.run_capture, "host", return_value={"node": "elsewhere"}):
            self.assertEqual(self.timed("base")[0], 0)                  # RUN-004
        result = self.evaluate()
        self.assertEqual(result["computed"], "Failed", result["levels"])
        status, note = result["levels"]["perf"]
        self.assertEqual(status, "failed")
        self.assertIn("worse than the budget (in RUN-002, RUN-001, timed on one machine)", note)
        detail = result["perf"][0][0]
        self.assertEqual((detail["head"], detail["base"], detail["head_runs"], detail["base_runs"]),
                         ([100] * 5, [50] * 5, ["RUN-002"], ["RUN-001"]))
        self.assertEqual([(d["metric"], d["status"], d["head_runs"], d["base_runs"]) for d in result["perf"][0]][1],
                         ("ratio", "weak", ["RUN-002", "RUN-003"], ["RUN-001", "RUN-004"]))
        self.assertEqual(fixtures.quiet(fixtures.render.main, str(self.out), "--lang", "en")[0], 0)
        page = (self.out / "dashboard.html").read_text()
        # The perf heading lists every run a metric compared, not only the first metric's.
        self.assertIn('Before (base): <a href="#RUN-001">RUN-001</a> <a href="#RUN-004">RUN-004</a> · '
                      'After (head): <a href="#RUN-002">RUN-002</a> <a href="#RUN-003">RUN-003</a>', page)
        code, text = self.merge({"criteria": [{"id": "AC-001", "checks": [], "verdict": "Unverified"}]})
        self.assertEqual(code, 1, text)
        self.assertIn("RUN-002 shows a failure and stays cited", text)

    def test_a_run_missing_the_metric_in_some_samples_is_not_left_out_to_prove_a_regression(self):
        self.probe.write_text(textwrap.dedent("""\
            import json, os
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            rows = 100 if Path("status.txt").read_text().strip() == "pass" else 50
            if os.environ.get("FIRST_MISSING"):
                # Its first repetition writes no rows; the others match the base.
                counter = Path("out/attempt")
                attempt = int(counter.read_text()) + 1 if counter.exists() else 1
                counter.write_text(str(attempt))
                rows = None if attempt == 2 else 50
            Path("out/metrics.json").write_text(json.dumps({} if rows is None else {"rows": rows}))
        """))
        self.perf_criterion({"rows": {"max_regression": 0.1}})
        self.assertEqual(self.timed("base")[0], 0)                      # RUN-001: rows 50
        self.assertEqual(self.timed("head")[0], 0)                      # RUN-002: rows 100
        self.assertEqual(self.cite("RUN-002", "Failed")[0], 0)
        self.assertEqual(self.evaluate()["computed"], "Failed")
        code, text = self.timed("head", 5, {"FIRST_MISSING": "1"})      # RUN-003: none, then 50 ×4
        self.assertEqual(code, 0, text)
        # Leaving RUN-003 out would leave out four samples that show no regression.
        status, note = self.evaluate()["levels"]["perf"]
        self.assertEqual(status, "weak", note)
        self.assertIn("a sample has no value", note)

    def test_runs_that_cannot_be_compared_still_keep_a_level_within_budget_weak(self):
        self.perf_criterion({"rows": {"max_regression": 0.1}})
        self.assertEqual(self.timed("base")[0], 0)
        self.assertEqual(self.timed("head")[0], 0)                      # rows 100 on both sides
        self.assertEqual(self.cite("RUN-002")[0], 0)
        self.assertEqual(self.evaluate()["levels"]["perf"][0], "ok")
        self.assertEqual(self.capture("perf", "head", "--repeat", "5", "--warmup", "1")[0], 0)
        self.assertEqual(self.evaluate()["levels"]["perf"],
                         ("weak", "rows: a sample has no value (the command must write it every repetition, "
                                  "and a derived one must divide to a finite number)"))

    def test_an_unusable_head_run_still_prevents_a_passing_perf_verdict(self):
        self.perf_criterion({"rows": {"max_regression": 0.1, "limit": 150}})
        self.assertEqual(self.timed("base")[0], 0)
        self.assertEqual(self.timed("head")[0], 0)
        self.assertEqual(self.cite("RUN-002")[0], 0)
        self.assertEqual(self.evaluate()["computed"], "Verified")
        self.assertEqual(self.timed("head", env={"PROBE_EXIT": "1"})[0], 3)
        result = self.evaluate()
        self.assertEqual(result["levels"]["perf"][0], "weak")
        self.assertIn("RUN-003 exited 1 in a warm-up", result["levels"]["perf"][1])

    def test_a_known_limit_failure_does_not_need_comparable_base_samples(self):
        self.perf_criterion({"rows": {"max_regression": 0.1, "limit": 50}})
        self.assertEqual(self.timed("head", repeat=1)[0], 0)
        self.assertEqual(self.cite("RUN-001", "Failed")[0], 0)
        with self.subTest(base="absent"):
            self.assertEqual(self.evaluate()["computed"], "Failed")
        self.assertEqual(self.timed("base", repeat=1)[0], 0)
        with self.subTest(base="too few samples"):
            self.assertEqual(self.evaluate()["computed"], "Failed")
        with mock.patch.object(fixtures.run_capture, "host", return_value={"node": "elsewhere"}):
            self.assertEqual(self.timed("head")[0], 0)
        with self.subTest(head="different machine"):
            result = self.evaluate()
            self.assertEqual(result["computed"], "Failed")
            self.assertIn("past the limit 50", result["levels"]["perf"][1])
        code, text = self.merge({"criteria": [{"id": "AC-001", "checks": []}]})
        self.assertEqual(code, 1, text)
        self.assertIn("shows a failure and stays cited", text)

    def test_a_repetition_that_times_out_ends_the_run(self):
        self.perf_criterion()
        code, text = self.timed("head", 5, {"PROBE_DELAY_PASS": "5"}, "--timeout", "0.5")
        self.assertEqual(code, 3, text)
        run = fixtures.vrecord.load(self.out)["runs"][0]
        self.assertTrue(run["timed_out"])
        self.assertLess(run["duration_s"], 3)               # the warm-up was stopped, nothing more ran

    def test_a_timeout_no_wait_can_take_is_refused_before_the_probe_runs(self):
        code, text = self.timed("head", 1, None, "--timeout", "1e10")
        self.assertEqual(code, 1, text)
        self.assertIn("--timeout must be a number greater than zero and at most", text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(fixtures.vrecord.load(self.out)["runs"], [])
        self.assertFalse((self.repo / "out" / "metrics.json").exists())   # the probe never started

    def test_an_unusable_output_run_is_captured_again_not_started_over(self):
        # An output level has no checks for a bad head run to block: only its own files cannot be cited.
        code, text = self.capture("output", "head", "--output", "out/answer.json", "--timeout", "0.001")
        self.assertEqual(code, 3, text)
        self.assertIn("UNUSABLE (RUN-001 timed out", text)
        self.assertIn("this output run cannot be cited; fix the cause and capture it again", text)
        self.assertNotIn("start over", text)
        code, text = self.capture("output", "head", "--output", "out/answer.json")
        self.assertEqual(code, 0, text)

    def test_the_budget_comes_before_any_perf_run_and_never_changes(self):
        self.perf_criterion()
        code, text = self.merge({"criteria": [{"id": "AC-001", "budget": {"wall_s": {"max_regression": 0.9}}}]})
        self.assertEqual(code, 1)
        self.assertIn("budget is recorded and cannot change", text)
        self.timed("head")
        code, text = self.merge({"criteria": [{"id": "AC-002", "statement": "later", "levels": ["perf"],
                                               "budget": BUDGET}]})
        self.assertEqual(code, 1)
        self.assertIn("before the first perf run", text)

    def test_a_perf_criterion_without_a_budget_is_a_violation(self):
        self.merge({"criteria": [{"id": "AC-001", "statement": "fast", "levels": ["perf"], "verdict": "Unverified"}]})
        _, output = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertIn("AC-001 requires perf but declares no budget", output)

    def test_options_belong_to_their_level(self):
        for options, why in (((), "takes no --junit"), (("--output", "x"), "--output belongs")):
            level = "perf" if not options else "unit"
            extra = ("--junit", "out/junit.xml") if level == "perf" else ("--junit", "out/junit.xml", *options)
            code, text = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", level, "--label",
                                        "head", *extra, "--", "true")
            self.assertEqual(code, 1, text)
            self.assertIn(why, text)
        code, text = fixtures.quiet(fixtures.run_capture.main, str(self.out), "--level", "output", "--label", "head",
                                    "--repeat", "3", "--", "true")
        self.assertIn("belong to a perf run", text)

    # ---------------------------------------------------------------- output

    def output_criterion(self, observations):
        code, text = self.merge({"criteria": [{"id": "AC-001", "statement": "The API returns the total",
                                               "levels": ["output"],
                                               "expected": {"output": "total is 1200",
                                                            "before:output": "no total field"}}]})
        self.assertEqual(code, 0, text)
        return self.merge({"criteria": [{"id": "AC-001", "observations": observations, "verdict": "Verified"}]})

    def test_output_before_and_after_are_reviewed_from_probe_runs(self):
        code, text = self.capture("output", "head", "--output", "out/answer.json")
        self.assertEqual(code, 0, text)                    # RUN-001: ART-001 log, ART-002 answer.json
        self.assertIn("ART-002 output", text)
        self.assertEqual(self.capture("output", "base", "--output", "out/answer.json")[0], 0)   # ART-003, ART-004
        arts = {a["id"]: a for a in fixtures.vrecord.load(self.out)["artifacts"]}
        self.assertEqual(arts["ART-002"]["kind"], "output")
        self.assertIn('"total": 1200', (self.out / arts["ART-002"]["path"]).read_text())
        code, text = self.output_criterion([
            {"artifact": "ART-002", "level": "output", "expected": "total is 1200", "observed": "total is 1200",
             "matches": True},
            {"artifact": "ART-003", "level": "output", "state": "before", "expected": "no total field",
             "observed": "answered fail, no total", "matches": True}])
        self.assertEqual(code, 0, text)
        result = self.evaluate()
        self.assertEqual(result["levels"]["output"][0], "ok", result["levels"])
        _, output = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertNotIn("output evidence", output)

    def test_before_only_output_mismatch_is_failed_and_cannot_be_removed(self):
        self.assertEqual(self.capture("output", "base", "--output", "out/answer.json")[0], 0)
        observation = {"artifact": "ART-002", "level": "output", "state": "before",
                       "expected": "no total field", "observed": "no total field", "matches": True}
        self.assertEqual(self.output_criterion([observation])[0], 0)
        self.assertEqual(self.evaluate()["levels"]["output"][0], "missing")
        observation.update(observed="the old output violates its expectation", matches=False)
        self.assertEqual(self.merge({"criteria": [{"id": "AC-001", "observations": [observation],
            "verdict": "NotApplicable", "rationale": "Claimed out of scope"}],
            "decisions": ["AC-001 claimed out of scope"]})[0], 0)
        result = self.evaluate()
        self.assertEqual(result["computed"], "Failed")
        self.assertEqual(result["levels"]["output"][0], "failed")
        code, text = self.merge({"criteria": [{"id": "AC-001", "observations": []}]})
        self.assertEqual(code, 1, text)
        self.assertIn("shows a failure and stays cited", text)

    def test_output_needs_its_before_and_a_file_from_an_output_run(self):
        self.capture("output", "head", "--output", "out/answer.json")
        fixtures.Pipeline.run_suite(self, "unit", "head")                       # RUN-002: ART-003 log
        self.output_criterion([
            {"artifact": "ART-002", "level": "output", "expected": "total is 1200", "observed": "total is 1200",
             "matches": True},
            {"artifact": "ART-003", "level": "output", "state": "before", "expected": "no total field",
             "observed": "no total", "matches": True}])
        observations = self.evaluate()["observations"]
        self.assertEqual(observations[1][0], "weak")
        self.assertIn("not captured at the pinned base", observations[1][1])
        _, output = fixtures.quiet(fixtures.contract_check.main, str(self.out), "--no-render")
        self.assertIn("AC-001 has no reviewed before output evidence", output)
        self.assertNotIn("AC-001 has no reviewed output evidence", output)
        with fixtures.vrecord.locked(self.out):
            record = fixtures.vrecord.load(self.out)
            status = fixtures.vrecord._observation_status(
                {"artifact": "ART-003", "level": "output", "matches": True}, record,
                {a["id"]: a for a in record["artifacts"]}, {}, {r["id"]: r for r in record["runs"]}, {})
        self.assertIn("not a file or the console output of an output run", status[1])

    def test_dashboard_shows_numbers_and_text_side_by_side(self):
        self.capture("output", "head", "--output", "out/answer.json")      # RUN-001: ART-002
        self.capture("output", "base", "--output", "out/answer.json")      # RUN-002: ART-004
        self.output_criterion([
            {"artifact": "ART-002", "level": "output", "expected": "total is 1200", "observed": "total is 1200",
             "matches": True},
            {"artifact": "ART-004", "level": "output", "state": "before", "expected": "no total field",
             "observed": "no total", "matches": True}])
        self.merge({"criteria": [{"id": "AC-002", "statement": "The batch keeps its speed", "levels": ["perf"],
                                  "budget": BUDGET}]})
        self.timed("base")                                                  # RUN-003
        self.timed("head")                                                  # RUN-004
        self.merge({"criteria": [{"id": "AC-002", "checks": [{"run": "RUN-004", "level": "perf"}],
                                  "verdict": "Verified"}]})
        code, text = fixtures.quiet(fixtures.render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, text)
        page = (self.out / "dashboard.html").read_text()
        # The JSON answers, indented, with the changed lines marked on each side.
        self.assertIn('<span class="del">  &quot;items&quot;: 2</span>', page)
        self.assertIn('<span class="add">  &quot;total&quot;: 1200</span>', page)
        self.assertIn('<div class="cmp-col before"><span class="state before">Before</span><div class="obs before">'
                      '<figure><pre class="txt">', page)
        self.assertIn('<table class="perf">', page)
        self.assertIn("<code>rows_per_s</code>", page)
        self.assertIn('<svg class="dots"', page)
        self.assertIn('<span class="lvl">perf · wall_s', page)               # the overview pair
        self.assertIn('href="#RUN-003">RUN-003</a>', page)                   # base runs named
        # The client summary has the same numbers, without the runs that produced them.
        client = (self.out / "summary.html").read_text()
        self.assertIn('<h2 id="performance">Performance</h2>', client)
        self.assertIn('<td class="cid" data-label="ID"><a class="criterion-return" href="#summary-AC-002" '
                      'aria-label="Back to AC-002 results">AC-002</a></td>'
                      '<td data-label="Metric"><code>wall_s</code></td>', client)
        self.assertIn('id="summary-AC-002" tabindex="-1"', client)
        self.assertNotIn("RUN-00", client)
        self.assertNotIn("<th>Before (base)</th><th>After (head)</th>", page)  # no test table for perf alone
        self.assertEqual(page.count("<script"), 1)

    def test_an_output_nested_past_the_recursion_limit_is_shown_as_written(self):
        # The code under test writes the file; JSON too deep to parse is shown as its text.
        depth = 100000
        self.probe.write_text("from pathlib import Path\nPath('out').mkdir(exist_ok=True)\n"
                              f"Path('out/answer.json').write_text('[' * {depth} + '1200' + ']' * {depth})\n")
        self.capture("output", "head", "--output", "out/answer.json")       # RUN-001: ART-002
        self.capture("output", "base", "--output", "out/answer.json")       # RUN-002: ART-004
        code, text = self.output_criterion([
            {"artifact": "ART-002", "level": "output", "expected": "total is 1200", "observed": "total is 1200",
             "matches": True},
            {"artifact": "ART-004", "level": "output", "state": "before", "expected": "no total field",
             "observed": "no total", "matches": True}])
        self.assertEqual(code, 0, text)
        code, text = fixtures.quiet(fixtures.render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, text)
        self.assertIn("[[[[1200]]]]", (self.out / "dashboard.html").read_text())

    def test_an_ignored_sigchld_does_not_change_the_exit_code(self):
        # A parent that ignores SIGCHLD passes that on through exec; the kernel then reaps the command
        # itself and Popen would report exit 0 for a command that exited 7.
        self.probe.write_text("import sys\nprint('answered')\nsys.exit(7)\n")
        previous = fixtures.run_capture.signal.signal(fixtures.run_capture.signal.SIGCHLD,
                                                      fixtures.run_capture.signal.SIG_IGN)
        try:
            code, text = self.capture("output", "head")
            self.assertEqual(code, 0, text)
            self.probe.write_text(PROBE)
            code, text = self.timed("head")
            self.assertEqual(code, 0, text)
            self.assertIs(fixtures.run_capture.signal.getsignal(fixtures.run_capture.signal.SIGCHLD),
                          fixtures.run_capture.signal.SIG_IGN)
        finally:
            fixtures.run_capture.signal.signal(fixtures.run_capture.signal.SIGCHLD, previous)
        runs = fixtures.vrecord.load(self.out)["runs"]
        self.assertEqual(runs[0]["exit_code"], 7)
        self.assertEqual([s["exit_code"] for s in runs[1]["samples"]], [0] * 5)

    def test_a_file_named_as_output_and_collected_is_registered_once(self):
        self.probe.write_text("from pathlib import Path\nPath('out').mkdir(exist_ok=True)\n"
                              "Path('out/shot.png').write_bytes(b'\\x89PNG')\n")
        code, text = self.capture("output", "head", "--output", "out/shot.png", "--collect", "out")
        self.assertEqual(code, 0, text)
        self.assertEqual([(a["kind"], a.get("origin", "")[-12:]) for a in fixtures.vrecord.load(self.out)["artifacts"]],
                         [("log", ""), ("output", "out/shot.png")])

    def test_a_collected_file_name_cannot_carry_terminal_escapes(self):
        # The code under test names the files it writes; their names are printed after the run.
        self.probe.write_text("from pathlib import Path\nPath('out').mkdir(exist_ok=True)\n"
                              "Path('out/a\\x1b[1A\\x1b[2Kb.png').write_bytes(b'\\x89PNG')\n")
        code, text = self.capture("output", "head", "--collect", "out")
        self.assertEqual(code, 0, text)
        self.assertIn("ART-002 screenshot ", text)
        self.assertIn("out/a [1A [2Kb.png", text)
        self.assertNotIn("\x1b", text)

    def test_an_output_file_left_from_before_is_not_collected(self):
        (self.repo / "out").mkdir()
        (self.repo / "out/stale.json").write_text("{}")
        code, text = self.capture("output", "head", "--output", "out/stale.json")
        self.assertEqual(code, 0, text)
        self.assertIn("out/stale.json was not written by this run", text)
        self.assertEqual([a["kind"] for a in fixtures.vrecord.load(self.out)["artifacts"]], ["log"])

    def test_unreadable_output_keeps_the_log_and_other_collected_output(self):
        self.probe.write_text(textwrap.dedent("""\
            from pathlib import Path
            print("probe ran")
            Path("out").mkdir(exist_ok=True)
            Path("out/broken").symlink_to("broken")
            Path("out/answer.json").write_text('{"total": 1200}')
        """))
        code, text = self.capture("output", "head", "--output", "out/broken/answer.json",
                                  "--output", "out/answer.json")
        self.assertEqual(code, 0, text)
        record = fixtures.vrecord.load(self.out)
        self.assertEqual(len(record["runs"]), 1)
        run = record["runs"][0]
        self.assertEqual(run["exit_code"], 0)
        self.assertTrue(run["capture_problems"])
        self.assertIn("out/broken/answer.json", text)
        arts = {a["id"]: a for a in record["artifacts"]}
        self.assertIn("probe ran", (self.out / arts[run["log"]]["path"]).read_text())
        self.assertEqual(len(run["artifacts"]), 1)
        answer = arts[run["artifacts"][0]]
        self.assertEqual(answer["kind"], "output")
        self.assertEqual((self.out / answer["path"]).read_text(), '{"total": 1200}')
        self.assertEqual(fixtures.vrecord.artifact_problems(self.out, record), {})


class PerfArithmetic(unittest.TestCase):
    def test_finite_medians_and_quartiles_do_not_overflow_in_their_intermediate_sums(self):
        rule = {"max_regression": 0.05}
        for repeat in (5, 6):
            with self.subTest(repeat=repeat):
                status, note, detail = fixtures.vrecord.perf_metric("cost", rule, [1.1e308] * repeat,
                                                                   [1e308] * repeat)
                self.assertEqual(status, "failed", note)
                self.assertEqual(detail["head_median"], 1.1e308)
                self.assertEqual(detail["base_median"], 1e308)
                self.assertEqual(detail["spread"], 0)
                self.assertTrue(math.isfinite(detail["change"]))
                self.assertAlmostEqual(detail["change"], 0.1)
                self.assertEqual(fixtures.vrecord.perf_metric("cost", rule, [1e308] * repeat,
                                                              [1e308] * repeat)[0], "ok")

    def test_a_finite_spread_survives_an_overflowing_quartile_difference(self):
        base = [-1e308, -1e308, 1e307, 1e308, 1e308]
        status, note, detail = fixtures.vrecord.perf_metric("cost", {"max_regression": 30}, [1e307] * 5, base)
        self.assertEqual(status, "ok", note)
        self.assertEqual(detail["spread"], 20)

    def test_mixed_large_integers_and_floats_do_not_overflow_before_the_fallback(self):
        values = [10 ** 308, 1e308] * 3
        status, note, detail = fixtures.vrecord.perf_metric("cost", {"max_regression": 0.1}, values, values)
        self.assertEqual(status, "ok", note)
        self.assertTrue(all(math.isfinite(detail[key])
                            for key in ("head_median", "base_median", "change", "spread")))

    def test_an_out_of_range_relative_change_is_judged_without_nonfinite_details(self):
        status, note, detail = fixtures.vrecord.perf_metric("cost", {"max_regression": 0.05}, [1e308] * 5,
                                                           [1e-308] * 5)
        self.assertEqual(status, "failed", note)
        self.assertNotIn("change", detail)
        self.assertIn("exceeds the numeric range", note)
        self.assertTrue(all(math.isfinite(detail[key]) for key in ("head_median", "base_median", "spread")))

    def test_a_known_limit_failure_is_not_hidden_by_a_missing_metric(self):
        for rule, head, base in (({"max_regression": 0.1, "limit": 0}, [3] * 5, [None] * 5),
                                 ({"max_regression": 0.1, "limit": 0}, [3, None, 0, 0, 0], [0] * 5),
                                 ({"max_regression": 0.1, "limit": 100, "direction": "higher"},
                                  [5, None, 100, 100, 100], [None] * 5)):
            with self.subTest(rule=rule, head=head, base=base):
                status, note, _ = fixtures.vrecord.perf_metric("count", rule, head, base)
                self.assertEqual(status, "failed", note)
                self.assertIn("past the limit", note)
        self.assertEqual(fixtures.vrecord.perf_metric("count", {"max_regression": 0.1, "limit": 0},
                                                      [0, None, 0, 0, 0], [0] * 5)[0], "weak")

    def test_an_extreme_finite_budget_is_reported_without_overflow(self):
        for budget in (1e308, 10 ** 308):
            with self.subTest(budget=budget):
                status, note, _ = fixtures.vrecord.perf_metric("cost", {"max_regression": budget}, [1] * 5,
                                                               [1] * 5)
                self.assertEqual(status, "ok", note)
                self.assertIn("1e+308 × 100%", note)
                self.assertNotIn("inf", note)

    def test_extreme_signed_samples_stay_on_the_graphs_shared_scale(self):
        for magnitude in (1e308, 10 ** 308):
            with self.subTest(magnitude=magnitude):
                _, _, detail = fixtures.vrecord.perf_metric(
                    "cost", {"max_regression": 0.1}, [0] * 5,
                    [-magnitude, -magnitude, 0, magnitude, magnitude])
                graph = ElementTree.fromstring(fixtures.render.dot_strip(detail))
                positions = [float(dot.attrib["cx"]) for dot in graph.findall("circle")]
                self.assertEqual(positions, [8, 8, 110, 212, 212] + [110] * 5)
                self.assertTrue(all(math.isfinite(float(tick.attrib[attr]))
                                    for tick in graph.findall("line") for attr in ("x1", "x2")))

    def test_the_performance_overview_and_table_agree_on_finite_and_missing_changes(self):
        cases = [(1e306, 0.1, "+1e+307 × 100%"), (-1e306, 0.1, "-1e+307 × 100%"),
                 (1.125, 1.0, "+12.5%"), (0.875, 1.0, "-12.5%"), (1.0, 1.0, "+0.0%"),
                 (1.0, 0.0, None)]
        for value, base, shown in cases:
            with self.subTest(value=value, base=base):
                status, note, detail = fixtures.vrecord.perf_metric(
                    "cost", {"max_regression": 0.05}, [value] * 5, [base] * 5)
                detail.update(status=status, note=note)
                verdict = {"ok": "Verified", "weak": "Unverified", "failed": "Failed"}[status]
                record = {"criteria": [{"id": "AC-001", "statement": "The batch keeps its speed",
                                         "levels": ["perf"], "checks": [{"level": "perf"}]}]}
                evaluation = {"AC-001": {"effective": verdict, "computed": verdict, "checks": [(status, note)],
                                           "perf": [[detail]], "observations": [], "levels": {"perf": (status, note)}}}
                overview = fixtures.render.comparison(record, evaluation, {}, {}, fixtures.render.TEXT["en"])
                table = fixtures.render.perf_table([detail], fixtures.render.TEXT["en"])
                self.assertIn(f'<td class="num">{shown if shown is not None else "—"}</td>', table)
                self.assertIn(f'<span class="lvl">perf · cost{" " + shown if shown is not None else ""}</span>',
                              overview)
                self.assertNotIn("inf%", table + overview)

    def test_mixed_large_numbers_with_a_rounded_zero_span_still_render(self):
        # These numbers compare as distinct, but float subtraction rounds their gap to zero.
        values = [10 ** 308, 1e308] * 3
        _, _, detail = fixtures.vrecord.perf_metric("cost", {"max_regression": 0.1}, values, values)
        graph = ElementTree.fromstring(fixtures.render.dot_strip(detail))
        self.assertEqual([float(dot.attrib["cx"]) for dot in graph.findall("circle")], [8, 212] * 6)

    def test_a_derived_quotient_past_a_floats_range_is_no_value(self):
        # rows / t overflows to inf on both sides; inf / inf is NaN, which no budget comparison fails.
        rule = {"max_regression": 0.05, "derive": "rows / t"}
        samples = [{"metrics": {"rows": 1e308, "t": 1e-10}}] * 5
        self.assertEqual(fixtures.vrecord.metric_values(samples, "rate", rule), [None] * 5)
        values = fixtures.vrecord.metric_values(samples, "rate", rule)
        status, note, _ = fixtures.vrecord.perf_metric("rate", rule, values, values)
        self.assertEqual(status, "weak", note)
        self.assertIn("finite number", note)

    def test_a_limit_is_judged_before_a_zero_base_median(self):
        rule = {"max_regression": 0.1, "limit": 0}
        status, note, detail = fixtures.vrecord.perf_metric("errors", rule, [3] * 5, [0] * 5)
        self.assertEqual(status, "failed", note)
        self.assertNotIn("change", detail)                  # nothing to divide by: shown as "—"
        status, note, _ = fixtures.vrecord.perf_metric("errors", rule, [0] * 5, [0] * 5)
        self.assertEqual(status, "weak", note)              # within the limit, but no change to measure
        rule = {"max_regression": 0.1, "limit": 100, "direction": "higher"}
        self.assertEqual(fixtures.vrecord.perf_metric("rows_per_s", rule, [5] * 5, [0] * 5)[0], "failed")
        status, _, detail = fixtures.vrecord.perf_metric("wall_s", {"max_regression": 1.0, "limit": 1}, [2] * 5, [1] * 5)
        self.assertEqual((status, detail["change"]), ("failed", 1.0))   # the change is still shown

    def test_a_budget_under_a_whole_percent_is_shown_as_written(self):
        # Rounded to a whole percent, a 0.4% budget read "+0%" beside a change of +0.3%.
        rule = {"max_regression": 0.004}
        status, note, detail = fixtures.vrecord.perf_metric("wall_s", rule, [1.003] * 5, [1.0] * 5)
        self.assertEqual(status, "ok", note)
        self.assertIn("(+0.3%, budget +0.4%)", note)
        detail.update(status=status, note=note)
        self.assertIn('<td class="num">+0.4%</td>', fixtures.render.perf_table([detail], fixtures.render.TEXT["en"]))
        rule = {"max_regression": 0.025, "direction": "higher"}
        self.assertIn("budget -2.5%", fixtures.vrecord.perf_metric("rows", rule, [1.0] * 5, [1.0] * 5)[1])


if __name__ == "__main__":
    unittest.main()
