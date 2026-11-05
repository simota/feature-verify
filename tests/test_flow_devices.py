"""Device-specific flows retain their own before/after attempts and captured evidence."""
import copy
import json
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_flow as flow_fixtures
import test_scenario_capture as capture_fixtures

import scenarios
import vrecord
from vrecord import RecordError


class DeviceShape(unittest.TestCase):
    def manifest(self, normalized=False):
        return {"use_case": "UC-001", "run_token": "token", "correlation_id": "order", "systems": {},
                "checkpoints": [], "steps": [{"system": "shop", "screen": "cart", "title": "Cart",
                                              "screenshot": "ART-001" if normalized else "out/cart.png"}]}

    def test_optional_device_is_preserved_in_raw_and_normalized_manifests(self):
        for normalized in (False, True):
            for device in (None, "desktop", "mobile"):
                with self.subTest(normalized=normalized, device=device):
                    manifest = self.manifest(normalized)
                    if device is not None:
                        manifest["device"] = device
                    unchanged = copy.deepcopy(manifest)
                    scenarios.validate_manifest(manifest, capture_fixtures.plan(), normalized)
                    self.assertEqual(manifest, unchanged)

    def test_explicit_device_needs_a_known_name_and_cannot_be_null(self):
        for normalized in (False, True):
            for device in (None, "", "pc", "tablet", "Desktop", 1, True, {}, []):
                with self.subTest(normalized=normalized, device=device):
                    manifest = {**self.manifest(normalized), "device": device}
                    with self.assertRaisesRegex(RecordError, "manifest.device: expected desktop or mobile"):
                        scenarios.validate_manifest(manifest, normalized=normalized)


class DeviceSelection(unittest.TestCase):
    @staticmethod
    def attempt(ident, label, device=None, status="ok", integrity_ok=True, steps=True):
        manifest = {"steps": flow_fixtures.steps_after()} if steps else {}
        if device is not None:
            manifest["device"] = device
        return {"run": {"id": ident, "label": label}, "run_id": ident, "manifest": manifest,
                "status": status, "integrity_ok": integrity_ok, "flow_problems": []}

    def test_device_order_includes_manifests_without_steps_but_not_uncaptured_or_mutant_runs(self):
        uncaptured = {"run": {"label": "head"}, "manifest": None}
        mutant = self.attempt("RUN-006", "mutant", "desktop")
        attempts = [self.attempt("RUN-001", "head", "mobile", steps=False),
                    self.attempt("RUN-002", "base"), self.attempt("RUN-003", "head", "desktop"),
                    self.attempt("RUN-004", "base", "mobile"), uncaptured, mutant]
        self.assertEqual(scenarios.flow_devices(attempts), ["desktop", "mobile", None])
        self.assertEqual(scenarios.flow_devices([uncaptured, mutant]), [])
        self.assertEqual(scenarios.flow_devices([]), [])

    def test_interleaved_devices_select_their_own_latest_passing_attempt(self):
        desktop = self.attempt("RUN-001", "head", "desktop")
        mobile_old = self.attempt("RUN-002", "head", "mobile")
        desktop_failed = self.attempt("RUN-003", "head", "desktop", status="failed")
        mobile = self.attempt("RUN-004", "head", "mobile")
        legacy = self.attempt("RUN-005", "head")
        attempts = [desktop, mobile_old, desktop_failed, mobile, legacy]
        unchanged = copy.deepcopy(attempts)
        self.assertIs(scenarios.flow_attempt(attempts, "head", "desktop"), desktop)
        self.assertIs(scenarios.flow_attempt(attempts, "head", "mobile"), mobile)
        self.assertIs(scenarios.flow_attempt(attempts, "head"), legacy)
        self.assertEqual(attempts, unchanged)

    def test_each_base_prefers_its_intact_partial_attempt_and_head_falls_back_within_its_device(self):
        desktop = self.attempt("RUN-001", "base", "desktop", status="missing")
        desktop_bad = self.attempt("RUN-002", "base", "desktop", status="weak", integrity_ok=False)
        mobile = self.attempt("RUN-003", "base", "mobile")
        head_old = self.attempt("RUN-004", "head", "desktop", status="failed")
        head_latest = self.attempt("RUN-005", "head", "desktop", status="weak", integrity_ok=False)
        attempts = [desktop, desktop_bad, mobile, head_old, head_latest]
        self.assertIs(scenarios.flow_attempt(attempts, "base", "desktop"), desktop)
        self.assertIs(scenarios.flow_attempt(attempts, "base", "mobile"), mobile)
        self.assertIs(scenarios.flow_attempt(attempts, "head", "desktop"), head_latest)

    def test_missing_state_is_never_filled_by_another_device_or_an_unspecified_attempt(self):
        attempts = [self.attempt("RUN-001", "base", "desktop"),
                    self.attempt("RUN-002", "head", "mobile"), self.attempt("RUN-003", "head")]
        self.assertIsNone(scenarios.flow_attempt(attempts, "head", "desktop"))
        self.assertIsNone(scenarios.flow_attempt(attempts, "base", "mobile"))
        self.assertIsNone(scenarios.flow_attempt(attempts, "base"))

    def test_gate_keeps_legacy_missing_state_messages(self):
        expected = [f"no screen-transition steps in any {label} attempt; the e2e harness writes steps into "
                    "its scenario manifest" for label in ("base", "head")]
        self.assertEqual(scenarios.flow_problems({"attempts": []}), expected)
        self.assertEqual(scenarios.flow_problems({"attempts": [self.attempt("RUN-001", "head")]}), expected[:1])

    def test_gate_requires_the_pair_for_every_recorded_device(self):
        attempts = [self.attempt("RUN-001", "base", "desktop"), self.attempt("RUN-002", "head", "mobile")]
        problems = scenarios.flow_problems({"attempts": attempts})
        self.assertEqual(problems, [
            "desktop: no screen-transition steps in any head attempt; the e2e harness writes steps into its scenario manifest",
            "mobile: no screen-transition steps in any base attempt; the e2e harness writes steps into its scenario manifest",
        ])
        attempts += [self.attempt("RUN-003", "head", "desktop"), self.attempt("RUN-004", "base", "mobile")]
        self.assertEqual(scenarios.flow_problems({"attempts": attempts}), [])
        attempts.append(self.attempt("RUN-005", "head"))
        self.assertEqual(scenarios.flow_problems({"attempts": attempts}), [
            "unspecified: no screen-transition steps in any base attempt; the e2e harness writes steps into its scenario manifest",
        ])

    def test_gate_checks_steps_and_screenshots_for_each_device(self):
        desktop_base = self.attempt("RUN-001", "base", "desktop")
        desktop = self.attempt("RUN-002", "head", "desktop")
        desktop["flow_problems"] = ["step 2: screenshot belongs to another run or commit"]
        mobile_base = self.attempt("RUN-003", "base", "mobile", steps=False)
        mobile = self.attempt("RUN-004", "head", "mobile")
        mobile["flow_problems"] = ["step 1: changed screenshot"]
        problems = scenarios.flow_problems({"attempts": [desktop_base, desktop, mobile_base, mobile]})
        self.assertEqual(problems, [
            "desktop: RUN-002: step 2: screenshot belongs to another run or commit",
            "mobile: no screen-transition steps in any base attempt; the e2e harness writes steps into its scenario manifest",
            "mobile: RUN-004: step 1: changed screenshot",
        ])

    def test_a_device_without_any_steps_is_not_hidden_by_another_devices_complete_pair(self):
        attempts = [self.attempt("RUN-001", "base", "desktop"), self.attempt("RUN-002", "head", "desktop"),
                    self.attempt("RUN-003", "head", "mobile", steps=False)]
        self.assertEqual(scenarios.flow_problems({"attempts": attempts}), [
            f"mobile: no screen-transition steps in any {label} attempt; the e2e harness writes steps into its scenario manifest"
            for label in ("base", "head")
        ])

    def test_passing_head_without_steps_is_checked_within_the_same_device(self):
        attempts = [self.attempt("RUN-001", "base", "desktop"),
                    self.attempt("RUN-002", "head", "desktop", status="failed"),
                    self.attempt("RUN-003", "base", "mobile"), self.attempt("RUN-004", "head", "mobile")]
        self.assertEqual(scenarios.flow_problems({"attempts": attempts}), [])
        attempts.append(self.attempt("RUN-005", "head", "desktop", steps=False))
        self.assertEqual(scenarios.flow_problems({"attempts": attempts}), [
            "desktop: no complete passing head attempt recorded screen-transition steps",
        ])


class DeviceCapture(unittest.TestCase):
    capture = capture_fixtures.ScenarioCapture.capture

    def setUp(self):
        suite = capture_fixtures.SCENARIO_SUITE.replace(
            '\nif mode != "stale-manifest":',
            '\nmanifest["device"] = os.environ["FLOW_DEVICE"]\nif mode != "stale-manifest":', 1)
        with mock.patch.object(capture_fixtures, "SCENARIO_SUITE", suite):
            flow_fixtures.FlowCapture.setUp(self)

    def capture_device(self, device):
        with mock.patch.dict("os.environ", {"FLOW_DEVICE": device}):
            code, message = self.capture()
        self.assertEqual(code, 0, message)
        record = vrecord.load(self.out)
        run = record["runs"][-1]
        arts = {art["id"]: art for art in record["artifacts"]}
        return record, run, arts

    def test_capture_preserves_device_in_both_hashed_manifests_and_run_owned_screenshots(self):
        for device in ("desktop", "mobile"):
            with self.subTest(device=device):
                record, run, arts = self.capture_device(device)
                scenario = run["scenario"]
                self.assertEqual(scenario["manifest"]["device"], device)
                for key in ("source_artifact", "manifest_artifact"):
                    art = arts[scenario[key]]
                    path = vrecord.safe_artifact_path(self.out, art["path"])
                    self.assertEqual(json.loads(path.read_text())["device"], device)
                for step in scenario["manifest"]["steps"]:
                    if "screenshot" in step:
                        self.assertEqual(arts[step["screenshot"]]["run"], run["id"])
                context = scenarios.review_context(self.out, record, "UC-001", run["id"])
                self.assertEqual((context["manifest"]["device"], context["status"], context["flow_problems"]),
                                 (device, "ok", []))

    def test_device_changes_in_the_record_disagree_with_the_captured_manifest(self):
        record, run, arts = self.capture_device("mobile")
        run["scenario"]["manifest"]["device"] = "desktop"
        with self.assertRaisesRegex(RecordError, "recorded manifest disagrees with its captured JSON"):
            scenarios._manifest(self.out, record["use_cases"][0], run, arts, {})

    def test_device_changes_in_the_normalized_file_still_disagree_with_the_raw_capture(self):
        record, run, arts = self.capture_device("mobile")
        manifest = copy.deepcopy(run["scenario"]["manifest"])
        manifest["device"] = "desktop"
        path = vrecord.safe_artifact_path(self.out, arts[run["scenario"]["manifest_artifact"]]["path"])
        path.chmod(0o644)
        path.write_text(json.dumps(manifest, sort_keys=True))
        run["scenario"]["manifest"] = manifest
        with self.assertRaisesRegex(RecordError, "normalized manifest disagrees with the raw captured results"):
            scenarios._manifest(self.out, record["use_cases"][0], run, arts, {})


if __name__ == "__main__":
    unittest.main()
