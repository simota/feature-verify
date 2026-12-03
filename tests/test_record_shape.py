"""Record readers reject malformed optional metadata before rendering it."""
import copy
import json
import unittest

import test_hardening as hardening
import test_pipeline as fixtures

import vrecord


class RunEnvironmentShape(unittest.TestCase):
    setUp = hardening.EvidenceGate.setUp
    add_run = hardening.EvidenceGate.add_run

    def test_legacy_records_and_removed_runtime_paths_remain_readable(self):
        run = self.add_run()
        vrecord.save(self.out, self.data)
        self.assertNotIn("environment", vrecord.load(self.out)["runs"][0])
        run["environment"] = self.environment()
        vrecord.save(self.out, self.data)
        self.assertEqual(vrecord.load(self.out)["runs"][0]["environment"], run["environment"])
        code, message = fixtures.quiet(fixtures.render.main, str(self.out))
        self.assertEqual(code, 0, message)

    def environment(self):
        return {"namespace": "vs_123456abcdef_1234567890abcdef", "checkout_id": "123456abcdef",
                "host": "127.0.0.1", "ports": {"WEB": 40000, "API": 40001},
                "runtime_dir": "/removed/runtime", "browser_profile_dir": "/removed/runtime/profile"}

    def test_malformed_environment_is_a_controlled_input_error_in_all_readers(self):
        run = self.add_run()
        bad = [None, {}, {**self.environment(), "namespace": "another-run"},
               {**self.environment(), "ports": {"WEB": True}},
               {**self.environment(), "ports": {"WEB": 40000, "API": 40000}},
               {**self.environment(), "runtime_dir": "relative/path"}]
        for environment in bad:
            with self.subTest(environment=environment):
                run["environment"] = copy.deepcopy(environment)
                with self.assertRaisesRegex(vrecord.RecordError, "RUN-001.environment"):
                    vrecord.save(self.out, self.data)
                (self.out / vrecord.RECORD).write_text(json.dumps(self.data), encoding="utf-8")
                for reader in (fixtures.render.main, fixtures.contract_check.main):
                    code, message = fixtures.quiet(reader, str(self.out))
                    self.assertEqual(code, 2, message)
                    self.assertIn("RUN-001.environment", message)


class ArtifactUseCaseShape(unittest.TestCase):
    setUp = hardening.EvidenceGate.setUp
    add_run = hardening.EvidenceGate.add_run

    def test_invalid_use_case_on_non_review_artifact_is_a_controlled_input_error(self):
        self.add_run()
        artifact = self.data["artifacts"][0]
        self.assertEqual(artifact["kind"], "log")
        for value in (None, [], {}, 1, True, "", "AC-001", "UC-1"):
            with self.subTest(value=value):
                artifact["use_case"] = value
                with self.assertRaisesRegex(vrecord.RecordError, "artifact|ART-001.use_case"):
                    vrecord.save(self.out, self.data)
                # A supplied/edited record must fail the same way in every reader,
                # even when no use-case plans or review videos are present.
                (self.out / vrecord.RECORD).write_text(json.dumps(self.data), encoding="utf-8")
                with self.assertRaises(vrecord.RecordError) as raised:
                    vrecord.load(self.out)
                self.assertEqual(raised.exception.code, 2)
                for function in (fixtures.render.main, fixtures.contract_check.main):
                    code, message = fixtures.quiet(function, str(self.out))
                    self.assertEqual(code, 2, message)
                    self.assertIn("ART-001.use_case", message)

    def test_valid_optional_use_case_metadata_remains_readable(self):
        self.add_run()
        # Older records may associate raw evidence with a use case as metadata.
        # Keep that association readable without promoting it to a review video.
        self.data["artifacts"][0]["use_case"] = "UC-001"
        vrecord.save(self.out, self.data)
        loaded = vrecord.load(self.out)
        self.assertEqual(loaded["artifacts"][0]["use_case"], "UC-001")
        code, message = fixtures.quiet(fixtures.render.main, str(self.out))
        self.assertEqual(code, 0, message)
        self.assertEqual(loaded["artifacts"][0]["kind"], "log")


class JUnitIdentityVersionShape(unittest.TestCase):
    setUp = hardening.EvidenceGate.setUp
    add_run = hardening.EvidenceGate.add_run

    def test_version_marker_is_typed_and_requires_an_automated_junit_run(self):
        run = self.add_run()
        for value in (None, True, False, 0, 1, 2.0, 3, "2", [], {}):
            with self.subTest(version=value):
                run["junit_paths_version"] = value
                with self.assertRaisesRegex(vrecord.RecordError, "identities version"):
                    vrecord.save(self.out, self.data)
        run["junit_paths_version"] = 2
        vrecord.save(self.out, self.data)
        self.assertEqual(vrecord.load(self.out)["runs"][0]["junit_paths_version"], 2)
        run["level"] = "output"
        with self.assertRaisesRegex(vrecord.RecordError, "identities version"):
            vrecord.save(self.out, self.data)
        run["level"] = "unit"
        run.pop("junit")
        with self.assertRaisesRegex(vrecord.RecordError, "identities version"):
            vrecord.save(self.out, self.data)
