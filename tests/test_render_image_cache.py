"""Repeated image presentations share bounded work without sharing HTML or evidence verdicts."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import test_media
import test_pipeline as fixtures

import imagediff
import render
import vrecord


def retained_bytes(value):
    """Count the actual retained object graph once, independently of the cache's accounting."""
    pending, seen, size = [value], set(), 0
    while pending:
        item = pending.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        size += sys.getsizeof(item)
        if isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, (tuple, list)):
            pending.extend(item)
    return size


class ImagePresentations(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name)
        self.addCleanup(imagediff._cache.clear)

    def image(self, ident, pixels, out=None):
        out = out or self.out
        relative = f"evidence/screenshot/{ident}.png"
        path = out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(test_media.png([bytes(pixels)]))
        return {"id": ident, "kind": "screenshot", "path": relative,
                "width": len(pixels) // 4, "height": 1, "bytes": path.stat().st_size}

    def pair(self):
        return (self.image("ART-001", (10, 20, 30, 255)),
                self.image("ART-002", (40, 50, 60, 255)))

    def fragment(self, before, after, cache=None, out=None, pair_id="example", lang="en"):
        return render.pixel_diff(out or self.out, pair_id, before, after, render.TEXT[lang],
                                 render.fit(before, after), cache)

    def draw(self, pairs, levels=("visual",), lang="en"):
        record, evaluation, arts = {"criteria": []}, {}, {}
        for number, (before, after) in enumerate(pairs, 1):
            ident = f"AC-{number:03d}"
            observations = [{"artifact": art["id"], "level": level, "state": state,
                             "expected": "picture", "observed": "picture", "matches": True}
                            for level in levels for state, art in (("before", before), ("after", after))]
            record["criteria"].append({"id": ident, "statement": "Observe the picture", "levels": list(levels),
                                       "observations": observations})
            evaluation[ident] = {"computed": "Verified", "effective": "Verified", "checks": [], "perf": [],
                                 "levels": {level: ("ok", "reviewed") for level in levels},
                                 "observations": [("ok", "reviewed")] * len(observations)}
            arts.update((art["id"], art) for art in (before, after))
        return render.comparison(record, evaluation, arts, {}, render.TEXT[lang], out=self.out)

    def test_repeated_pairs_share_pixels_but_keep_their_own_html(self):
        before, after = self.pair()
        # Distinct artifact IDs may name the same paths; captions still belong to each citation.
        alias = ({**before, "id": "ART-003"}, {**after, "id": "ART-004"})
        pairs = [(before, after), alias, (before, after)]
        for lang in ("en", "ja"):
            with self.subTest(lang=lang):
                with mock.patch.object(render, "IMAGE_DIFF_CACHE_BYTES", 0):
                    expected = self.draw(pairs, ("visual", "video"), lang)
                with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare, \
                        mock.patch.object(imagediff, "composite", wraps=imagediff.composite) as composite, \
                        mock.patch.object(render.base64, "b64encode", wraps=render.base64.b64encode) as encode:
                    page = self.draw(pairs, ("visual", "video"), lang)
                self.assertEqual(page, expected)
                self.assertEqual((compare.call_count, composite.call_count, encode.call_count), (1, 1, 1))
                for number in range(1, 4):
                    for level in ("visual", "video"):
                        self.assertEqual(page.count(f'id="lb-diff-AC-{number:03d}-{level}"'), 1)
                self.assertIn("ART-001 → ART-002", page)
                self.assertIn("ART-003 → ART-004", page)

    def test_reverse_order_keeps_before_and_after_sizes(self):
        before, _ = self.pair()
        after = self.image("ART-003", (40, 50, 60, 255) * 2)
        with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare:
            page = self.draw([(before, after), (after, before), (before, after)])
        self.assertEqual(compare.call_count, 2)
        self.assertEqual(page.count("Sizes differ, so pixels are not compared (1×1 → 2×1)"), 2)
        self.assertEqual(page.count("Sizes differ, so pixels are not compared (2×1 → 1×1)"), 1)

    def test_identical_unsupported_and_omitted_composites_keep_their_messages(self):
        before, after = self.pair()
        unsupported = {**after, "id": "ART-003", "path": "evidence/screenshot/other.jpg"}
        (self.out / unsupported["path"]).write_bytes(b"not a PNG")
        for label, pair, limit, message in (
                ("identical", (before, before), imagediff.COMPOSITE_LIMIT, "same pixels"),
                ("unsupported", (before, unsupported), imagediff.COMPOSITE_LIMIT, "No diff: not a PNG"),
                ("large", (before, after), 0, "too large to embed its diff")):
            with self.subTest(kind=label), mock.patch.object(imagediff, "COMPOSITE_LIMIT", limit):
                with mock.patch.object(render, "IMAGE_DIFF_CACHE_BYTES", 0):
                    expected = self.draw([pair, pair])
                with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare, \
                        mock.patch.object(imagediff, "composite", wraps=imagediff.composite) as composite:
                    page = self.draw([pair, pair])
                self.assertEqual(page, expected)
                self.assertEqual(compare.call_count, 1)
                self.assertEqual(composite.call_count, int(label == "large"))
                self.assertIn(message, page)

    def test_cache_does_not_bypass_symlink_or_parent_path_checks(self):
        before, after = self.pair()
        cache = render._ImageDiffCache()
        self.fragment(before, after, cache)
        source = self.out / after["path"]
        replacement = self.out / "replacement.png"
        source.rename(replacement)
        source.symlink_to(replacement)
        with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare:
            with self.assertRaises(vrecord.RecordError):
                self.fragment(before, after, cache)
            with self.assertRaises(vrecord.RecordError):
                self.fragment(before, {**after, "path": "../replacement.png"}, cache)
        compare.assert_not_called()

    def test_cache_keys_include_the_output_directory(self):
        before, after = self.pair()
        other = self.out / "other-report"
        other_before = self.image(before["id"], (10, 20, 30, 255), other)
        other_after = self.image(after["id"], (10, 20, 30, 255), other)
        cache = render._ImageDiffCache()
        first = self.fragment(before, after, cache)
        second = self.fragment(other_before, other_after, cache, out=other)
        self.assertIn("100.00%", first["note"])
        self.assertIn("same pixels", second["note"])

    def test_eviction_and_oversized_entries_recompute_without_changing_html(self):
        before, after = self.pair()
        third = self.image("ART-003", (70, 80, 90, 255))
        sizing = render._ImageDiffCache()
        expected = self.fragment(before, after, sizing)
        cache = render._ImageDiffCache(sizing.bytes + sys.getsizeof(sizing.entries) + 64)
        with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare:
            for pair in ((before, after), (before, third), (before, after)):
                result = self.fragment(*pair, cache)
                self.assertLessEqual(retained_bytes(cache.entries), cache.limit)
            self.assertEqual(compare.call_count, 3)
        self.assertEqual(result, expected)
        tiny = render._ImageDiffCache(128)
        with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare:
            self.assertEqual(self.fragment(before, after, tiny), expected)
            self.assertEqual(self.fragment(before, after, tiny), expected)
        self.assertEqual(compare.call_count, 2)
        self.assertFalse(tiny.entries)
        self.assertEqual(tiny.bytes, 0)

    def test_metadata_also_uses_the_cache_budget(self):
        before, after = self.pair()
        cache = render._ImageDiffCache(4096)
        result = {"status": "unsupported", "reason": "unreadable " + "x" * 8192}
        with mock.patch.object(imagediff, "compare", return_value=result) as compare:
            first = self.fragment(before, after, cache)
            self.assertEqual(self.fragment(before, after, cache), first)
        self.assertEqual(compare.call_count, 2)
        self.assertFalse(cache.entries)

    def test_each_comparison_starts_with_a_new_cache(self):
        pair = self.pair()
        with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare:
            first = self.draw([pair, pair])
            self.assertEqual(self.draw([pair, pair]), first)
        self.assertEqual(compare.call_count, 2)


class RenderIntegrity(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp
    merge = fixtures.Pipeline.merge
    merge_criterion = fixtures.Pipeline.merge_criterion
    criterion = fixtures.Pipeline.criterion
    run_suite = fixtures.Pipeline.run_suite
    base_worktree = fixtures.Pipeline.base_worktree
    full_run = fixtures.Pipeline.full_run
    capture_video = fixtures.Pipeline.capture_video

    def test_next_render_rechecks_equal_size_equal_mtime_tampering(self):
        self.full_run()
        self.assertEqual(self.merge_criterion()[0], 0)
        record = vrecord.load(self.out)
        duplicate = copy.deepcopy(record["criteria"][0])
        duplicate["id"] = "AC-002"
        record["criteria"].append(duplicate)
        vrecord.save(self.out, record)
        with mock.patch.object(imagediff, "compare", wraps=imagediff.compare) as compare:
            code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        self.assertEqual(compare.call_count, 2)  # One visual and one video pair, shared by both criteria.
        picture = next(art for art in record["artifacts"] if art["id"] == "ART-006")
        path = self.out / picture["path"]
        stat = path.stat()
        self.assertEqual(len(fixtures.PNG_BEFORE), stat.st_size)
        path.write_bytes(fixtures.PNG_BEFORE)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", "en")
        self.assertEqual(code, 0, message)
        page = (self.out / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn("no longer matches its captured SHA-256", page)
        self.assertNotIn('id="lb-diff-AC-001-visual"', page)
        self.assertNotIn('id="lb-diff-AC-002-visual"', page)
        evaluation, broken = vrecord.evaluate(self.out, vrecord.load(self.out))
        self.assertIn("ART-006", broken)
        self.assertTrue(all(item["levels"]["visual"][0] == "weak" for item in evaluation.values()))
        code, message = fixtures.quiet(fixtures.contract_check.main, str(self.out))
        self.assertEqual(code, 1, message)
        self.assertIn("no longer matches its captured SHA-256", message)


if __name__ == "__main__":
    unittest.main()
