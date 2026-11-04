"""Frozen attachments keep collection order, lexical paths and last-write precedence."""
import os
from pathlib import Path
import random
import tempfile
import unittest
from unittest import mock

import test_pipeline as fixtures

run_capture = fixtures.run_capture


class CaptureAttachments(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd()

    def test_no_attachments_preserve_the_collection_and_kinds(self):
        for media in ([], [(self.root / "a.png", Path("old"))]):
            kinds = {self.root / "earlier.webm": "video"}
            with self.subTest(media=media):
                self.assertIs(run_capture.merge_attachments(media, [], kinds), media)
                self.assertEqual(kinds, {self.root / "earlier.webm": "video"})

    def test_one_attachment_replaces_all_collected_aliases_and_moves_to_the_end(self):
        source = self.root / "a.png"
        media = [(source, Path("old")), (Path("a.png"), Path("relative")),
                 (self.root / "b.png", Path("keep"))]
        attachments = [(source, Path("frozen"))]
        original = list(media)
        kinds = {}
        self.assertEqual(run_capture.merge_attachments(media, attachments, kinds),
                         [(self.root / "b.png", Path("keep")), (source, Path("frozen"))])
        self.assertEqual(media, original)
        self.assertEqual(attachments, [(source, Path("frozen"))])
        self.assertEqual(kinds, {source: "screenshot"})

    def test_many_attachments_keep_order_without_rescanning_each_collected_file(self):
        media = [(self.root / f"capture-{i}.png", Path(f"old-{i}")) for i in range(128)]
        attachments = [(self.root / f"capture-{i}.png", Path(f"new-{i}")) for i in range(0, 128, 2)]
        expected = [media[i] for i in range(1, 128, 2)] + attachments
        original = list(media)
        kinds = {}
        with mock.patch.object(run_capture.os.path, "abspath", wraps=os.path.abspath) as absolute:
            result = run_capture.merge_attachments(media, attachments, kinds)
        self.assertEqual(result, expected)
        self.assertEqual(media, original)
        self.assertEqual(kinds, {source: "screenshot" for source, _ in attachments})
        # A work bound catches quadratic regressions without wall-clock assertions.
        self.assertLessEqual(absolute.call_count, len(media) + len(attachments))

    def test_duplicate_sources_keep_the_final_attachment_position(self):
        a, b = self.root / "a.png", self.root / "b.png"
        media = [(a, Path("old-a")), (b, Path("old-b"))]
        attachments = [(a, Path("first")), (b, Path("middle")), (a, Path("last"))]
        self.assertEqual(run_capture.merge_attachments(media, attachments, {}),
                         [(b, Path("middle")), (a, Path("last"))])

    def test_json_attachments_without_ordinary_media_keep_order_and_kinds(self):
        for count in (0, 1, 2, 3, 4, 5, 6, 7, 8, 19, 20, 77, 78):
            attachments = [(self.root / f"api-{index}.json", Path(f"frozen-{index}"))
                           for index in range(count)]
            kinds = {}
            with self.subTest(count=count):
                self.assertEqual(run_capture.merge_attachments([], attachments, kinds), attachments)
                self.assertEqual(list(kinds.items()), [(source, "other") for source, _ in attachments])

    def test_double_slash_roots_remain_distinct_from_collapsed_slashes(self):
        normal = self.root / "a.png"
        double = Path("/" + str(normal))
        collapsed = Path("//" + str(normal))
        self.assertNotEqual(double, normal)
        self.assertEqual(collapsed, normal)
        media = [(normal, Path("normal")), (double, Path("double"))]
        for source, kept in ((double, media[0]), (collapsed, media[1])):
            for attachments in ([(source, Path("replacement"))],
                                [(source, Path("replacement")), (self.root / "api.json", Path("json"))]):
                with self.subTest(source=source, attachments=len(attachments)):
                    self.assertEqual(run_capture.merge_attachments(media, attachments, {}), [kept, *attachments])

    def test_relative_sources_do_not_implicitly_replace_absolute_paths(self):
        media = [(self.root / "a.png", Path("old"))]
        attachments = [(Path("a.png"), Path("first")), (Path("a.png"), Path("second"))]
        self.assertEqual(run_capture.merge_attachments(media, attachments, {}), media + attachments)

    def test_later_absolute_source_replaces_an_earlier_relative_attachment(self):
        source = self.root / "a.png"
        attachments = [(Path("a.png"), Path("relative")), (source, Path("absolute"))]
        self.assertEqual(run_capture.merge_attachments([], attachments, {}), [(source, Path("absolute"))])

    def test_dotdot_aliases_keep_the_original_direction_of_comparison(self):
        source = self.root / "a.png"
        indirect = self.root / "missing" / ".." / "a.png"
        media = [(indirect, Path("old")), (source, Path("also-old"))]
        attachments = [(indirect, Path("first")), (source, Path("last"))]
        self.assertEqual(run_capture.merge_attachments(media, attachments, {}), [(source, Path("last"))])
        # A noncanonical right-hand source never equals a normalized collected path.
        self.assertEqual(run_capture.merge_attachments([], [(indirect, Path("one")),
                                                           (indirect, Path("two"))], {}),
                         [(indirect, Path("one")), (indirect, Path("two"))])

    def test_symlink_spelling_is_not_resolved_during_collection_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "real" / "deep").mkdir(parents=True)
            (root / "alias").symlink_to(root / "real" / "deep", target_is_directory=True)
            media = [(root / "alias" / ".." / "a.png", Path("lexical")),
                     (root / "real" / "a.png", Path("resolved")),
                     (root / "alias" / "a.png", Path("link-spelling"))]
            attachments = [(root / "a.png", Path("new-a")),
                           (root / "real" / "deep" / "a.png", Path("real-target"))]
            self.assertEqual(run_capture.merge_attachments(media, attachments, {}),
                             [media[1], media[2], *attachments])

    def test_later_demo_copy_wins_without_reordering_kind_keys(self):
        video, payload = self.root / "video.webm", self.root / "payload.json"
        media = [(video, Path("collected")), (self.root / "picture.PNG", Path("picture"))]
        scenario = [(video, Path("scenario")), (payload, Path("payload"))]
        kinds = {payload: "old", self.root / "keep.zip": "trace"}
        first = run_capture.merge_attachments(media, scenario, kinds)
        result = run_capture.merge_attachments(first, [(video, Path("demo"))], kinds)
        self.assertEqual(result, [media[1], (payload, Path("payload")), (video, Path("demo"))])
        self.assertEqual(list(kinds.items()), [(payload, "other"), (self.root / "keep.zip", "trace"),
                                               (video, "video")])

    def test_unusual_names_and_kind_fallback_keep_exact_paths(self):
        names = [("quotes'\".png", "screenshot"), ("line\nfeed.webm", "video"),
                 (os.fsdecode(b"name-\xff.png"), "screenshot"), ("space name.PNG", "screenshot"),
                 ("no-extension", "other"), ("archive.zip", "trace")]
        media = [(self.root / name, Path(f"old-{i}")) for i, (name, _) in enumerate(names)]
        attachments = [(source, Path(f"new-{i}")) for i, (source, _) in enumerate(reversed(media))]
        kinds = {}
        self.assertEqual(run_capture.merge_attachments(media, attachments, kinds), attachments)
        self.assertEqual(kinds, {self.root / name: kind for name, kind in names})

    def test_seeded_alias_and_duplicate_combinations_match_sequential_replacement(self):
        def sequential(media, attachments, kinds):
            for source, frozen in attachments:
                kinds[source] = run_capture.MEDIA_SUFFIXES.get(source.suffix.lower(), "other")
                media = [(path, kept) for path, kept in media if Path(os.path.abspath(path)) != source]
                media.append((source, frozen))
            return media

        randomizer = random.Random(87281)
        names = [path for name in ("a.png", "b.webm", "c.json", "d.PNG")
                 for path in (self.root / name, Path(name), self.root / "elsewhere" / ".." / name)]
        for trial in range(200):
            media = [(randomizer.choice(names), Path(f"old-{i}")) for i in range(randomizer.randrange(13))]
            before, after = media, media
            old_kinds = {names[trial % len(names)]: "earlier"}
            kinds = dict(old_kinds)
            with self.subTest(trial=trial):
                for group in range(randomizer.randrange(1, 4)):
                    attachments = [(randomizer.choice(names), Path(f"new-{group}-{i}"))
                                   for i in range(randomizer.randrange(13))]
                    before = sequential(before, attachments, old_kinds)
                    after = run_capture.merge_attachments(after, attachments, kinds)
                    self.assertEqual(after, before)
                    self.assertEqual(list(kinds.items()), list(old_kinds.items()))


if __name__ == "__main__":
    unittest.main()
