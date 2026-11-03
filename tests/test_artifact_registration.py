"""Batched artifact IDs preserve orphan protection, isolation and failed-write recovery."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock
import weakref

import test_pipeline as fixtures
import vrecord


class ArtifactRegistration(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / "report"
        self.source = self.root / "capture.log"
        self.source.write_bytes(b"captured evidence\n")
        self.record = {"artifacts": []}
        # Fast writes can share a directory timestamp. Make that filesystem
        # behavior deterministic so orphan protection cannot depend on timing.
        real_stat = Path.stat

        def same_tick(path, *args, **kwargs):
            result = real_stat(path, *args, **kwargs)
            if stat.S_ISDIR(result.st_mode):
                fields = list(result)
                fields[7:10] = [1, 1, 1]
                return os.stat_result(fields)
            return result

        timestamps = mock.patch.object(Path, "stat", same_tick)
        timestamps.start()
        self.addCleanup(timestamps.stop)

    def add(self, allocator=None, kind="log", out=None, record=None):
        return vrecord.register_artifact(self.out if out is None else out,
                                        self.record if record is None else record,
                                        self.source, kind, allocator=allocator)

    def orphan(self, name, kind="other", out=None):
        path = (self.out if out is None else out) / "evidence" / kind / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"keep the interrupted capture")
        return path

    def test_batch_matches_direct_registration_with_sparse_and_noncanonical_orphans(self):
        results = []
        for batched in (False, True):
            out = self.root / ("batch" if batched else "direct")
            record = {"artifacts": []}
            with mock.patch.object(vrecord, "utc_now", return_value="2026-01-01T00:00:00Z"):
                self.add(out=out, record=record)
                self.add(out=out, record=record)
                record["artifacts"].reverse()  # Allocation uses the maximum, not the final list item.
                orphans = [self.orphan(name, kind, out) for kind, name in (
                    ("video", "ART-003-interrupted.webm"), ("other", "ART-005-"),
                    ("log", "ART-900-distant.log"), ("log", "ART-4-short.log"),
                    ("log", "ART-0004-padded.log"), ("log", "ART-004"))]
                with vrecord.registering(out, record) as allocator:
                    entries = [self.add(allocator if batched else None, kind, out, record)
                               for kind in ("log", "other", "video")]
            self.assertEqual([entry["id"] for entry in entries], ["ART-004", "ART-006", "ART-007"])
            self.assertTrue(all(path.read_bytes() == b"keep the interrupted capture" for path in orphans))
            self.assertEqual(vrecord.artifact_problems(out, record), {})
            results.append(record)
        self.assertEqual(*results)

    def test_four_digit_ids_skip_only_the_exact_canonical_spelling(self):
        self.record["artifacts"] = [{"id": "ART-999"}]
        self.orphan("ART-1000-interrupted.webm", "video")
        self.orphan("ART-01001-padded.log")
        with vrecord.registering(self.out, self.record) as allocator:
            entry = self.add(allocator)
        self.assertEqual(entry["id"], "ART-1001")

    def test_an_orphan_symlink_or_directory_also_reserves_its_id(self):
        directory = self.out / "evidence" / "other"
        directory.mkdir(parents=True)
        (directory / "ART-001-link").symlink_to(self.root / "missing")
        (directory / "ART-002-directory").mkdir()
        with vrecord.registering(self.out, self.record) as allocator:
            entry = self.add(allocator)
        self.assertEqual(entry["id"], "ART-003")
        self.assertTrue((directory / "ART-001-link").is_symlink())
        self.assertTrue((directory / "ART-002-directory").is_dir())

    def test_a_failed_copy_removes_partial_bytes_and_reuses_the_id(self):
        def fail_copy(source, target):
            target.write(b"partial")
            raise OSError("copy failed")

        with vrecord.registering(self.out, self.record) as allocator:
            with mock.patch.object(vrecord.shutil, "copyfileobj", side_effect=fail_copy):
                with self.assertRaisesRegex(vrecord.RecordError, "copy failed"):
                    self.add(allocator)
            self.assertEqual(self.record["artifacts"], [])
            self.assertEqual(list((self.out / "evidence").glob("*/*")), [])
            entry = self.add(allocator)
        self.assertEqual(entry["id"], "ART-001")
        self.assertEqual((self.out / entry["path"]).read_bytes(), self.source.read_bytes())
        self.assertEqual(vrecord.artifact_problems(self.out, self.record), {})

    def test_an_interrupted_copy_is_not_reused_on_retry(self):
        def interrupt_copy(source, target):
            target.write(b"interrupted")
            raise KeyboardInterrupt

        with vrecord.registering(self.out, self.record) as allocator:
            with mock.patch.object(vrecord.shutil, "copyfileobj", side_effect=interrupt_copy):
                with self.assertRaises(KeyboardInterrupt):
                    self.add(allocator)
            entry = self.add(allocator, kind="other")
        self.assertEqual(entry["id"], "ART-002")
        orphan = self.out / "evidence/log/ART-001-capture.log.txt"
        self.assertEqual(orphan.read_bytes(), b"interrupted")

    def test_exclusive_creation_still_refuses_a_destination_added_during_a_batch(self):
        open_path = Path.open

        def raced_open(path, mode="r", *args, **kwargs):
            if mode == "xb" and path.name == "ART-002-capture.log.txt":
                with open_path(path, "wb") as handle:
                    handle.write(b"keep the interrupted capture")
            return open_path(path, mode, *args, **kwargs)

        with vrecord.registering(self.out, self.record) as allocator:
            self.add(allocator)
            orphan = self.out / "evidence/log/ART-002-capture.log.txt"
            with mock.patch.object(Path, "open", raced_open):
                with self.assertRaisesRegex(vrecord.RecordError, "cannot register artifact"):
                    self.add(allocator)
            # A failed write refreshes the ID inventory before retrying in another kind.
            entry = self.add(allocator, kind="other")
        self.assertEqual(entry["id"], "ART-003")
        self.assertEqual(orphan.read_bytes(), b"keep the interrupted capture")

    def test_a_new_orphan_in_another_kind_is_seen_within_the_same_batch(self):
        with vrecord.registering(self.out, self.record) as allocator:
            self.add(allocator)
            orphan = self.orphan("ART-002-interrupted.webm", "video")
            entry = self.add(allocator)
        self.assertEqual(entry["id"], "ART-003")
        self.assertEqual(orphan.read_bytes(), b"keep the interrupted capture")

    def test_symlinked_destination_still_cannot_escape(self):
        outside = self.root / "outside"
        outside.mkdir()
        (self.out / "evidence").mkdir(parents=True)
        (self.out / "evidence/log").symlink_to(outside, target_is_directory=True)
        with vrecord.registering(self.out, self.record) as allocator:
            with self.assertRaisesRegex(vrecord.RecordError, "symlinks"):
                self.add(allocator)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(self.record["artifacts"], [])

    def test_new_batches_discover_orphans_left_after_the_previous_batch(self):
        with vrecord.registering(self.out, self.record) as allocator:
            self.add(allocator)
        orphan = self.orphan("ART-002-interrupted.webm", "video")
        with vrecord.registering(self.out, self.record) as allocator:
            entry = self.add(allocator)
        self.assertEqual(entry["id"], "ART-003")
        self.assertEqual(orphan.read_bytes(), b"keep the interrupted capture")

    def test_nested_and_direct_registrations_do_not_leave_the_outer_ids_stale(self):
        with vrecord.registering(self.out, self.record) as outer:
            self.add(outer)
            with vrecord.registering(self.out, self.record) as inner:
                self.add(inner)
                self.add(inner)
            self.add(outer)
            self.add()
            self.add(outer)
        self.assertEqual([entry["id"] for entry in self.record["artifacts"]],
                         [f"ART-{number:03d}" for number in range(1, 7)])
        self.assertEqual(vrecord.artifact_problems(self.out, self.record), {})

    def test_nested_rollback_restores_ids_and_keeps_the_outer_artifacts(self):
        with vrecord.registering(self.out, self.record) as outer:
            first = self.add(outer)
            with self.assertRaisesRegex(RuntimeError, "rollback"):
                with vrecord.registering(self.out, self.record) as inner:
                    removed = self.add(inner)
                    self.add(outer)
                    self.add(outer)
                    raise RuntimeError("rollback")
            self.assertEqual(self.record["artifacts"], [first])
            self.assertFalse((self.out / removed["path"]).exists())
            second = self.add(outer)
        self.assertEqual(second["id"], "ART-002")
        self.assertEqual(len(list((self.out / "evidence").glob("*/*"))), 2)

    def test_nested_interruption_without_a_record_entry_still_reserves_its_orphan_id(self):
        def interrupt_copy(source, target):
            target.write(b"interrupted")
            raise KeyboardInterrupt

        with vrecord.registering(self.out, self.record) as outer:
            first = self.add(outer)
            with self.assertRaises(KeyboardInterrupt):
                with vrecord.registering(self.out, self.record) as inner:
                    with mock.patch.object(vrecord.shutil, "copyfileobj", side_effect=interrupt_copy):
                        self.add(inner, kind="video")
            self.assertEqual(self.record["artifacts"], [first])
            entry = self.add(outer, kind="other")
        self.assertEqual(entry["id"], "ART-003")
        orphan = self.out / "evidence/video/ART-002-capture.log"
        self.assertEqual(orphan.read_bytes(), b"interrupted")

    def test_nested_and_direct_interruptions_in_an_existing_kind_reserve_their_ids(self):
        def interrupt_copy(source, target):
            target.write(b"interrupted")
            raise KeyboardInterrupt

        with vrecord.registering(self.out, self.record) as outer:
            self.add(outer)
            self.add(outer, kind="other")  # Both destination kinds already exist.
            with self.assertRaises(KeyboardInterrupt):
                with vrecord.registering(self.out, self.record) as inner:
                    with mock.patch.object(vrecord.shutil, "copyfileobj", side_effect=interrupt_copy):
                        self.add(inner)
            third = self.add(outer, kind="other")
            with mock.patch.object(vrecord.shutil, "copyfileobj", side_effect=interrupt_copy):
                with self.assertRaises(KeyboardInterrupt):
                    self.add()
            fourth = self.add(outer, kind="other")
        self.assertEqual([third["id"], fourth["id"]], ["ART-004", "ART-006"])
        for ident in ("ART-003", "ART-005"):
            orphan = self.out / "evidence/log" / (ident + "-capture.log.txt")
            self.assertEqual(orphan.read_bytes(), b"interrupted")

    def test_a_new_orphan_in_an_existing_kind_is_seen_without_record_changes(self):
        with vrecord.registering(self.out, self.record) as allocator:
            self.add(allocator)
            self.add(allocator, kind="other")
            orphan = self.orphan("ART-003-interrupted.log", "log")
            entry = self.add(allocator, kind="other")
        self.assertEqual(entry["id"], "ART-004")
        self.assertEqual(orphan.read_bytes(), b"keep the interrupted capture")

    def test_rollback_removes_only_unsaved_artifacts_and_a_fresh_batch_can_retry(self):
        first = self.add()
        with self.assertRaisesRegex(RuntimeError, "save failed"):
            with vrecord.registering(self.out, self.record) as allocator:
                removed = self.add(allocator)
                self.add(allocator)
                raise RuntimeError("save failed")
        self.assertEqual(self.record["artifacts"], [first])
        self.assertFalse((self.out / removed["path"]).exists())
        with vrecord.registering(self.out, self.record) as allocator:
            entry = self.add(allocator)
        self.assertEqual(entry["id"], "ART-002")

    def test_a_signal_after_save_keeps_the_evidence_named_by_the_saved_record(self):
        with self.assertRaises(KeyboardInterrupt):
            with vrecord.registering(self.out, self.record) as allocator:
                entry = self.add(allocator)
                (self.out / vrecord.RECORD).write_text(json.dumps(self.record), encoding="utf-8")
                raise KeyboardInterrupt
        self.assertEqual((self.out / entry["path"]).read_bytes(), self.source.read_bytes())
        with self.assertRaisesRegex(vrecord.RecordError, "finished"):
            self.add(allocator)

    def test_independent_output_batches_are_isolated_and_wrong_allocator_is_refused(self):
        other_out, other_record = self.root / "other", {"artifacts": []}
        with vrecord.registering(self.out, self.record) as outer:
            self.add(outer)
            with vrecord.registering(other_out, other_record) as inner:
                self.add(inner, out=other_out, record=other_record)
                with self.assertRaisesRegex(vrecord.RecordError, "different"):
                    self.add(outer, out=other_out)
                with self.assertRaisesRegex(vrecord.RecordError, "different"):
                    self.add(outer, record=other_record)
                self.add(inner, out=other_out, record=other_record)
            self.add(outer)
        for record in (self.record, other_record):
            self.assertEqual([entry["id"] for entry in record["artifacts"]], ["ART-001", "ART-002"])

    def test_an_allocator_cannot_be_reused_after_its_successful_batch(self):
        with vrecord.registering(self.out, self.record) as allocator:
            self.add(allocator)
        with self.assertRaisesRegex(vrecord.RecordError, "finished"):
            self.add(allocator)
        self.assertEqual(len(self.record["artifacts"]), 1)

    def test_finished_batches_retain_no_allocator_references(self):
        with vrecord.registering(self.out, self.record) as allocator:
            self.add(allocator)
            reference = weakref.ref(allocator)
        del allocator
        self.assertIsNone(reference())
        with self.assertRaises(RuntimeError):
            with vrecord.registering(self.out, self.record) as allocator:
                self.add(allocator)
                reference = weakref.ref(allocator)
                raise RuntimeError("interrupted batch")
        del allocator
        self.assertIsNone(reference())


if __name__ == "__main__":
    unittest.main()
