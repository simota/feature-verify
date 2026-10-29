"""Record readers reject malformed optional metadata before rendering it."""
import json
import unittest

import test_hardening as hardening
import test_pipeline as fixtures

import vrecord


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
