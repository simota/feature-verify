"""Portable screen-transition reports retain evidence and print without dashboard dependencies."""
import base64
import copy
import hashlib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

import test_pipeline as fixtures
import test_flow as flow_fixtures
import test_scenario_capture as scenario_fixtures

import contract_check
import flow
import render
import vrecord


class Document(HTMLParser):
    """Inspect the generated document's links, resources and visible text independently of its layout."""
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, page):
        super().__init__(convert_charrefs=True)
        self.nodes = []
        self.stack = []
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        node = {"tag": tag, "attrs": dict(attrs), "text": [], "parent": self.stack[-1] if self.stack else None}
        self.nodes.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.stack and self.stack[-1]["tag"] == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        for node in self.stack:
            node["text"].append(data)

    def tagged(self, tag):
        return [node for node in self.nodes if node["tag"] == tag]

    def with_class(self, name):
        return [node for node in self.nodes if name in node["attrs"].get("class", "").split()]

    def descendants(self, parent):
        def inside(node):
            ancestor = node["parent"]
            while ancestor is not None:
                if ancestor is parent:
                    return True
                ancestor = ancestor["parent"]
            return False
        return [node for node in self.nodes if inside(node)]


class ImageFixture:
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.out = self.tmp / "report"
        self.out.mkdir()

    def image(self, ident="ART-001", data=fixtures.PNG, relative=None, kind="screenshot"):
        relative = relative or f"evidence/screenshot/{ident}.png"
        path = self.out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return {"id": ident, "kind": kind, "path": relative, "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(), "width": 1, "height": 1}


class FlowImages(ImageFixture, unittest.TestCase):
    def test_valid_screenshot_becomes_an_inline_copy_of_its_captured_bytes(self):
        artifact = self.image()
        resolver = render.flow_image_data(self.out, {artifact["id"]: artifact}, {})
        uri = resolver(artifact["id"])
        self.assertTrue(uri.startswith("data:image/png;base64,"))
        self.assertEqual(base64.b64decode(uri.split(",", 1)[1], validate=True), fixtures.PNG)
        self.assertEqual(resolver(artifact["id"]), uri)
        self.assertIsNone(resolver("ART-999"))

    def test_broken_non_image_and_incorrect_integrity_metadata_are_not_embedded(self):
        original = self.image()
        for label, updates, broken in (
                ("broken", {}, {original["id"]: "changed evidence"}),
                ("non-image", {"kind": "log"}, {}),
                ("size", {"bytes": len(fixtures.PNG) + 1}, {}),
                ("digest", {"sha256": "0" * 64}, {})):
            with self.subTest(case=label):
                artifact = {**original, **updates}
                resolver = render.flow_image_data(self.out, {artifact["id"]: artifact}, broken)
                self.assertIsNone(resolver(artifact["id"]))

    def test_active_or_unrecognized_image_content_is_not_embedded(self):
        for data in (b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>',
                     b'<html><script>alert(1)</script></html>', b"unrecognized bytes"):
            with self.subTest(data=data):
                artifact = self.image(data=data)
                resolver = render.flow_image_data(self.out, {artifact["id"]: artifact}, {})
                self.assertIsNone(resolver(artifact["id"]))

    def test_missing_paths_symlinks_and_traversal_do_not_read_outside_evidence(self):
        artifact = self.image()
        outside = self.tmp / "private.png"
        outside.write_bytes(fixtures.PNG)
        path = self.out / artifact["path"]
        path.unlink()
        self.assertIsNone(render.flow_image_data(self.out, {artifact["id"]: artifact}, {})(artifact["id"]))
        path.symlink_to(outside)
        self.assertIsNone(render.flow_image_data(self.out, {artifact["id"]: artifact}, {})(artifact["id"]))
        path.unlink()
        path.mkdir()
        self.assertIsNone(render.flow_image_data(self.out, {artifact["id"]: artifact}, {})(artifact["id"]))
        for relative in ("../private.png", str(outside)):
            with self.subTest(path=relative):
                invalid = {**artifact, "path": relative}
                self.assertIsNone(render.flow_image_data(self.out, {invalid["id"]: invalid}, {})(invalid["id"]))

    def test_a_later_export_rechecks_same_size_and_mtime_image_changes(self):
        artifact = self.image()
        arts = {artifact["id"]: artifact}
        self.assertIsNotNone(render.flow_image_data(self.out, arts, {})(artifact["id"]))
        path = self.out / artifact["path"]
        before = path.stat()
        self.assertEqual(len(fixtures.PNG), len(fixtures.PNG_BEFORE))
        path.write_bytes(fixtures.PNG_BEFORE)
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertIsNone(render.flow_image_data(self.out, arts, {})(artifact["id"]))

    def test_per_image_limit_skips_large_files_and_bounds_reads_of_incorrect_metadata(self):
        artifact = self.image()
        limit = len(fixtures.PNG) - 1
        omitted = set()
        with mock.patch.object(render, "MAX_FLOW_IMAGE_BYTES", limit):
            resolver = render.flow_image_data(self.out, {artifact["id"]: artifact}, {}, omitted)
            with mock.patch.object(Path, "open", side_effect=AssertionError("known oversized images must not be read")):
                self.assertIsNone(resolver(artifact["id"]))
            self.assertEqual(omitted, {artifact["id"]})

            # If the file grew after evaluation, a false small size must not cause an unbounded read.
            class BoundedReader(io.BytesIO):
                def read(self, size=-1):
                    if not 0 <= size <= limit + 1:
                        raise AssertionError("the export must not read beyond the image limit plus one byte")
                    return super().read(size)

            misreported = {**artifact, "bytes": limit}
            omitted = set()
            resolver = render.flow_image_data(self.out, {artifact["id"]: misreported}, {}, omitted)
            with mock.patch.object(Path, "open", return_value=BoundedReader(fixtures.PNG)):
                self.assertIsNone(resolver(artifact["id"]))

    def test_total_budget_counts_cached_images_each_time_they_are_embedded(self):
        first, second = self.image(), self.image("ART-002")
        arts = {artifact["id"]: artifact for artifact in (first, second)}
        uri = "data:image/png;base64," + base64.b64encode(fixtures.PNG).decode()
        omitted = set()
        with mock.patch.object(render, "MAX_FLOW_EMBED_BYTES", len(uri) * 2 - 1):
            resolver = render.flow_image_data(self.out, arts, {}, omitted)
            self.assertEqual(resolver(first["id"]), uri)
            with mock.patch.object(Path, "open", side_effect=AssertionError("images beyond the remaining budget must not be read")):
                self.assertIsNone(resolver(first["id"]), "cached bytes still occupy space in each exported SVG")
                self.assertIsNone(resolver(second["id"]), "the remaining budget cannot fit another image")
            self.assertEqual(omitted, {first["id"], second["id"]})


class StandaloneTransitions(ImageFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.arts = {a["id"]: a for a in [self.image(f"ART-{number:03d}") for number in range(1, 4)]}
        self.plan = scenario_fixtures.plan()
        self.record = {"meta": {"feature": "Cross-application order", "head": "a" * 40, "base": "b" * 40,
                                "created": "2026-01-01T00:00:00Z"},
                       "use_cases": [self.plan], "artifacts": list(self.arts.values()), "criteria": [], "runs": []}
        before = [{"system": "shop", "screen": "cart", "title": "Cart", "screenshot": "ART-001",
                   "action": {"kind": "click", "label": "Checkout"}, "checkpoint": "CP-001"},
                  {"system": "shop", "screen": "error", "title": "Checkout unavailable", "screenshot": "ART-002"}]
        self.attempts = [self.attempt("base", "RUN-001", before),
                         self.attempt("head", "RUN-002", flow_fixtures.steps_after())]
        self.results = {self.plan["id"]: {"status": "ok", "attempts": self.attempts,
                                          "problems": [], "before_gaps": []}}
        self.digest = "c" * 64

    @staticmethod
    def attempt(label, ident, steps):
        return {"run": {"id": ident, "label": label, "commit": ("b" if label == "base" else "a") * 40},
                "run_id": ident, "manifest": {"steps": steps}, "status": "ok", "integrity_ok": True,
                "flow_problems": [], "problems": []}

    def page(self, lang="en", broken=None):
        return render.export_flow_report(self.out, self.record, self.results, self.arts, broken or {},
                                         render.TEXT[lang], self.digest, lang)

    def assert_portable(self, page):
        doc = Document(page)
        identifiers = [node["attrs"]["id"] for node in doc.nodes if "id" in node["attrs"]]
        self.assertEqual(len(identifiers), len(set(identifiers)), "exported graph IDs must remain unique")
        for node in doc.nodes:
            self.assertFalse(any(name.startswith("on") for name in node["attrs"]), node)
            for name in ("href", "xlink:href", "src"):
                value = node["attrs"].get(name)
                if value is None:
                    continue
                if value.startswith("#"):
                    self.assertIn(value[1:], identifiers, "the portable report must not retain broken run links")
                else:
                    self.assertTrue(value.startswith("data:image/"), "external resource or link: " + value)
        self.assertTrue(all("open" in node["attrs"] for node in doc.tagged("details")))
        self.assertEqual(len(doc.tagged("script")), 1)
        script = "".join(doc.tagged("script")[0]["text"])
        self.assertEqual(script, render.FLOW_REPORT_SCRIPT)
        policy = next(node["attrs"]["content"] for node in doc.tagged("meta")
                      if node["attrs"].get("http-equiv", "").lower() == "content-security-policy")
        directives = {tokens[0]: tokens[1:] for part in policy.split(";") if (tokens := part.split())}
        allowed_script = "'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'"
        self.assertEqual(directives["script-src"], [allowed_script])
        self.assertEqual(directives["default-src"], ["'none'"])
        stamp = next(node["attrs"]["content"] for node in doc.tagged("meta")
                     if node["attrs"].get("name") == "feature-verify-source")
        self.assertEqual(stamp, "sha256:" + self.digest)
        for svg in re.findall(r"<svg\b.*?</svg>", page, flags=re.DOTALL):
            ET.fromstring(svg)  # self-contained SVG markup must remain well-formed after embedding image data
        return doc

    def test_both_languages_include_before_after_differences_all_steps_and_embedded_images(self):
        unchanged = copy.deepcopy((self.record, self.results, self.arts))
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                page = self.page(lang)
                doc = self.assert_portable(page)
                self.assertEqual(doc.tagged("html")[0]["attrs"].get("lang"), lang)
                self.assertEqual(len(doc.with_class("flow-svg")), 6)  # screen transitions, statecharts, data flow
                self.assertEqual(len(doc.with_class("flow-steps")), 2)
                self.assertEqual(len(doc.tagged("image")), 4)  # base cart/error, head cart/confirm
                for node in doc.tagged("image"):
                    self.assertEqual(base64.b64decode(node["attrs"]["href"].split(",", 1)[1]), fixtures.PNG)
                text = "".join(doc.tagged("body")[0]["text"])
                for value in (self.record["meta"]["feature"], self.record["meta"]["head"], self.record["meta"]["base"],
                              self.plan["title"], render.TEXT[lang]["before"], render.TEXT[lang]["after"],
                              render.TEXT[lang]["flow_unspecified"],
                              render.TEXT[lang]["flow_changes"], render.TEXT[lang]["dataflow"], "Checkout unavailable"):
                    self.assertIn(value, text)
                tables = "".join("".join(node["text"]) for node in doc.with_class("flow-steps"))
                for value in ("#1", "#4", "CP-001", "click: Checkout", "db: insert", "navigate: back"):
                    self.assertIn(value, tables)
        self.assertEqual((self.record, self.results, self.arts), unchanged,
                         "presentation exports must not mutate verification evidence or verdicts")

    def test_untrusted_long_labels_remain_complete_text_without_changing_the_fixed_script(self):
        title = '長い画面名 & "注文" ' * 12 + '</script><img src=x onerror="alert(1)">'
        action = "確認を続ける " * 25 + "</style><script>alert(2)</script>"
        self.record["meta"]["feature"] = title
        self.plan["title"] = title
        self.attempts[1]["manifest"]["steps"][1]["title"] = title
        self.attempts[1]["manifest"]["steps"][1]["action"]["label"] = action
        doc = self.assert_portable(self.page())
        self.assertEqual(doc.tagged("img"), [])
        tables = "".join("".join(node["text"]) for node in doc.with_class("flow-steps"))
        self.assertIn(title, tables)
        self.assertIn(action, tables)

    def test_all_use_cases_and_missing_states_remain_visible_with_their_warnings(self):
        second = copy.deepcopy(self.plan)
        second.update(id="UC-002", title="Unrecorded journey")
        self.record["use_cases"].append(second)
        self.results[second["id"]] = {"status": "missing", "attempts": [], "problems": ["No attempt <yet>"],
                                      "before_gaps": ["Base checkpoint <missing>"]}
        self.results[self.plan["id"]]["attempts"] = [self.attempts[1]]
        self.attempts[1]["flow_problems"] = ["Screenshot <missing> in step 2"]
        doc = self.assert_portable(self.page(broken={"ART-002": "changed"}))
        text = "".join(doc.tagged("body")[0]["text"])
        for value in ("UC-001", "UC-002", "Unrecorded journey", "No attempt <yet>", "Base checkpoint <missing>",
                      "Screenshot <missing> in step 2", render.TEXT["en"]["flow_no_state"],
                      render.TEXT["en"]["flow_none"], render.TEXT["en"]["flow_image_unavailable"]):
            self.assertIn(value, text)
        self.assertEqual(len(doc.tagged("image")), 1)

    def test_image_budget_warning_preserves_every_diagram_and_complete_step_table(self):
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                complete = Document(self.page(lang))
                original_tables = ["".join(node["text"]) for node in complete.with_class("flow-steps")]
                self.assertNotIn(render.TEXT[lang]["flow_export_limited"], "".join(complete.tagged("body")[0]["text"]))
                with mock.patch.object(render, "MAX_FLOW_EMBED_BYTES", 0):
                    limited = self.assert_portable(self.page(lang))
                self.assertEqual(limited.tagged("image"), [])
                self.assertEqual(len(limited.with_class("flow-svg")), 6)
                self.assertEqual(["".join(node["text"]) for node in limited.with_class("flow-steps")], original_tables)
                text = "".join(limited.tagged("body")[0]["text"])
                self.assertIn(render.TEXT[lang]["flow_export_limited"], text)
                self.assertIn(render.TEXT[lang]["flow_image_unavailable"], text)

    def test_svg_image_links_can_be_omitted_without_removing_the_screenshots(self):
        labels = {"title": "Screen transitions", "connection": "Connection", "missing": "Missing",
                  "added": "Added", "removed": "Removed"}
        graph = flow.graph(flow_fixtures.steps_after())
        lookup = lambda aid: "evidence/" + aid + ".png"
        dashboard = Document(flow.svg(graph, self.plan["systems"], lookup, labels, "dashboard"))
        exported = Document(flow.svg(graph, self.plan["systems"], lookup, labels, "exported", link_screenshots=False))
        self.assertEqual(len(dashboard.tagged("a")), 2)
        self.assertEqual(exported.tagged("a"), [])
        self.assertEqual([node["attrs"] for node in dashboard.tagged("image")],
                         [node["attrs"] for node in exported.tagged("image")])

    def device_attempts(self):
        """Interleave two unchanged journeys that share screen IDs but have different captures and paths."""
        self.arts["ART-002"] = self.image("ART-002", data=fixtures.PNG_BEFORE)
        self.record["artifacts"] = list(self.arts.values())
        desktop = [{"system": "shop", "screen": "cart", "title": "Desktop cart", "screenshot": "ART-001",
                    "action": {"kind": "click", "label": "Desktop checkout"}},
                   {"system": "shop", "screen": "checkout", "title": "Desktop checkout", "screenshot": "ART-001",
                    "action": {"kind": "db", "label": "Desktop save"}},
                   {"system": "db", "screen": "orders", "title": "Desktop order"}]
        mobile = [{"system": "shop", "screen": "menu", "title": "Mobile menu", "screenshot": "ART-002",
                   "action": {"kind": "click", "label": "Mobile cart"}},
                  {"system": "shop", "screen": "cart", "title": "Mobile cart", "screenshot": "ART-002",
                   "action": {"kind": "navigate", "label": "Mobile order"}},
                  {"system": "admin", "screen": "order", "title": "Mobile order", "screenshot": "ART-002"}]
        self.attempts[:] = []
        for device, label, ident, steps in (("desktop", "base", "RUN-010", desktop),
                                           ("mobile", "head", "RUN-020", mobile),
                                           ("mobile", "base", "RUN-021", mobile),
                                           ("desktop", "head", "RUN-011", desktop)):
            attempt = self.attempt(label, ident, copy.deepcopy(steps))
            attempt["manifest"]["device"] = device
            self.attempts.append(attempt)

    def test_device_reports_keep_each_journey_images_and_comparisons_separate(self):
        self.device_attempts()
        unchanged = copy.deepcopy((self.record, self.results, self.arts))
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                doc = self.assert_portable(self.page(lang))
                panels = {node["attrs"]["data-flow-device-panel"]: node for node in doc.nodes
                          if "data-flow-device-panel" in node["attrs"]}
                self.assertEqual(list(panels), ["desktop", "mobile"])
                buttons = {node["attrs"]["data-flow-device"]: node for node in doc.tagged("button")
                           if "data-flow-device" in node["attrs"]}
                self.assertEqual(set(buttons), set(panels))
                for device, prefix, other, run_ids, data in (
                        ("desktop", "Desktop", "Mobile", ("RUN-010", "RUN-011"), fixtures.PNG),
                        ("mobile", "Mobile", "Desktop", ("RUN-020", "RUN-021"), fixtures.PNG_BEFORE)):
                    panel, button = panels[device], buttons[device]
                    self.assertNotIn("hidden", panel["attrs"], "all recorded devices must be readable without JavaScript")
                    self.assertEqual(button["attrs"].get("type"), "button")
                    self.assertEqual(button["attrs"].get("aria-controls"), panel["attrs"]["id"])
                    self.assertEqual(button["attrs"].get("aria-pressed"), "true" if device == "desktop" else "false")
                    self.assertTrue("".join(button["text"]).strip())
                    text = "".join(panel["text"])
                    for ident in run_ids:
                        self.assertIn(ident, text)
                    for ident in ("RUN-010", "RUN-011", "RUN-020", "RUN-021"):
                        if ident not in run_ids:
                            self.assertNotIn(ident, text)
                    self.assertIn(prefix + " cart", text)
                    self.assertNotIn(other + " cart", text)
                    descendants = doc.descendants(panel)
                    diagrams = [node for node in descendants if node["tag"] == "svg"]
                    self.assertEqual(len(diagrams), 6, "each device needs before/after screen, statechart and data-flow diagrams")
                    self.assertFalse(any("flow-changes" in node["attrs"].get("class", "").split()
                                         for node in descendants), "different devices must not create false change lists")
                    dataflows = [node for node in diagrams if "dataflow" in node["attrs"].get("class", "").split()]
                    self.assertEqual(len(dataflows), 2)
                    for diagram in dataflows:
                        self.assertIn(prefix + (" save" if device == "desktop" else " order"), "".join(diagram["text"]))
                        self.assertNotIn(other, "".join(diagram["text"]))
                    images = [node for node in descendants if node["tag"] == "image"]
                    self.assertEqual(len(images), 4 if device == "desktop" else 6)
                    for node in images:
                        self.assertEqual(base64.b64decode(node["attrs"]["href"].split(",", 1)[1]), data)
                        width, height = float(node["attrs"]["width"]), float(node["attrs"]["height"])
                        self.assertGreater(width if device == "desktop" else height,
                                           height if device == "desktop" else width)
        self.assertEqual((self.record, self.results, self.arts), unchanged,
                         "switchable presentation must not rewrite the recorded evidence")

    def test_each_recorded_transition_diagram_has_its_own_save_control(self):
        self.device_attempts()
        self.attempts[:] = [attempt for attempt in self.attempts if attempt["run_id"] != "RUN-021"]
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                doc = self.assert_portable(self.page(lang))
                buttons = [node for node in doc.tagged("button") if "data-flow-save" in node["attrs"]]
                self.assertEqual({node["attrs"]["data-flow-save"] for node in buttons},
                                 {f"screen-transition-{self.plan['id']}-{name}.svg"
                                  for name in ("desktop-before", "desktop-after", "mobile-after")},
                                 "a state without a recorded attempt has nothing to save")
                for button in buttons:
                    self.assertEqual("".join(button["text"]), render.TEXT[lang]["flow_save"])
                    self.assertIn("js-only", button["parent"]["attrs"]["class"].split())
                    figure = button["parent"]["parent"]
                    self.assertEqual(figure["tag"], "figure")
                    drawings = [node for node in doc.descendants(figure) if node["tag"] == "svg"]
                    self.assertEqual(len(drawings), 1)
                    self.assertEqual(figure["attrs"]["id"].replace("flow-figure-", "screen-transition-") + ".svg",
                                     button["attrs"]["data-flow-save"])
                self.assertFalse(any(node["attrs"].get("data-flow-save", "").count("dataflow") for node in doc.nodes))

    def test_mobile_missing_before_is_not_filled_from_desktop_or_legacy(self):
        legacy = copy.deepcopy(self.attempts[0])
        self.device_attempts()
        self.attempts[:] = [attempt for attempt in self.attempts if attempt["run_id"] != "RUN-021"]
        self.attempts.append(legacy)
        doc = self.assert_portable(self.page())
        mobile = next(node for node in doc.nodes if node["attrs"].get("data-flow-device-panel") == "mobile")
        text = "".join(mobile["text"])
        self.assertIn(render.TEXT["en"]["flow_no_state"], text)
        self.assertIn("RUN-020", text)
        for ident in ("RUN-001", "RUN-010", "RUN-011", "RUN-021"):
            self.assertNotIn(ident, text)
        descendants = doc.descendants(mobile)
        self.assertEqual(sum(node["tag"] == "svg" for node in descendants), 3)
        self.assertFalse(any("flow-changes" in node["attrs"].get("class", "").split() for node in descendants))

    def test_unspecified_records_remain_their_own_pattern_when_devices_are_mixed(self):
        legacy = copy.deepcopy(self.attempts)
        self.device_attempts()
        self.attempts.extend(legacy)
        doc = self.assert_portable(self.page())
        panels = {node["attrs"]["data-flow-device-panel"]: node for node in doc.nodes
                  if "data-flow-device-panel" in node["attrs"]}
        self.assertEqual(list(panels), ["desktop", "mobile", "unspecified"])
        text = "".join(panels["unspecified"]["text"])
        self.assertIn("RUN-001", text)
        self.assertIn("RUN-002", text)
        self.assertIn("Checkout unavailable", text)
        for device in ("desktop", "mobile"):
            text = "".join(panels[device]["text"])
            self.assertNotIn("RUN-001", text)
            self.assertNotIn("RUN-002", text)
            self.assertNotIn("Checkout unavailable", text)

    def test_changed_mobile_screenshot_is_not_substituted_with_a_desktop_capture(self):
        self.device_attempts()
        (self.out / self.arts["ART-002"]["path"]).write_bytes(fixtures.PNG)
        doc = self.assert_portable(self.page())
        panels = {node["attrs"]["data-flow-device-panel"]: node for node in doc.nodes
                  if "data-flow-device-panel" in node["attrs"]}
        self.assertEqual(sum(node["tag"] == "image" for node in doc.descendants(panels["desktop"])), 4)
        self.assertEqual(sum(node["tag"] == "image" for node in doc.descendants(panels["mobile"])), 0)
        self.assertIn(render.TEXT["en"]["flow_image_unavailable"], "".join(panels["mobile"]["text"]))
        self.assertIn("Mobile cart", "".join(panels["mobile"]["text"]))


class FlowExportIntegration(unittest.TestCase):
    setUp = flow_fixtures.FlowCapture.setUp
    capture = flow_fixtures.FlowCapture.capture
    before = flow_fixtures.FlowCapture.before

    def render(self, lang="en"):
        code, message = fixtures.quiet(render.main, str(self.out), "--lang", lang)
        self.assertEqual(code, 0, message)
        return (self.out / "screen-transitions.html").read_text(encoding="utf-8")

    def flow_output_problems(self, render_pages=True):
        return [message for message in contract_check.violations(self.out, (), render_pages)
                if "screen-transitions.html" in message]

    def test_render_writes_the_download_and_print_target_without_changing_the_record(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertEqual(self.before()[0], 0)
        original = (self.out / vrecord.RECORD).read_bytes()
        for lang in ("ja", "en"):
            with self.subTest(lang=lang):
                page = self.render(lang)
                dashboard = Document((self.out / "dashboard.html").read_text(encoding="utf-8"))
                downloads = [node for node in dashboard.tagged("a")
                             if node["attrs"].get("download") == "screen-transitions.html"]
                self.assertEqual(len(downloads), 1)
                self.assertEqual(downloads[0]["attrs"].get("href"), "screen-transitions.html")
                printing = [node for node in dashboard.tagged("a")
                            if node["attrs"].get("href") == "screen-transitions.html#print"]
                self.assertEqual(len(printing), 1)
                self.assertEqual(printing[0]["attrs"].get("target"), "_blank")
                self.assertIn("noopener", printing[0]["attrs"].get("rel", "").split())
                saving = [node for node in dashboard.tagged("a")
                          if "".join(node["text"]) == render.TEXT[lang]["flow_save_open"]]
                self.assertEqual(len(saving), 2)
                report = Document(page)
                for node in saving:
                    self.assertEqual(node["attrs"].get("target"), "_blank")
                    path, fragment = node["attrs"]["href"].split("#")
                    self.assertEqual(path, "screen-transitions.html")
                    figure = next(item for item in report.tagged("figure") if item["attrs"].get("id") == fragment)
                    self.assertTrue(any("data-flow-save" in item["attrs"] for item in report.descendants(figure)))
                self.assertIn("data:image/png;base64,", page)
                self.assertIn("sha256:" + hashlib.sha256(original).hexdigest(), page)
                self.assertEqual((self.out / vrecord.RECORD).read_bytes(), original)
                self.assertEqual(self.flow_output_problems(), [])

    def test_flow_export_is_optional_for_old_reports_and_stamped_when_present(self):
        self.render()
        path = self.out / "screen-transitions.html"
        original = path.read_text(encoding="utf-8")
        digest = hashlib.sha256((self.out / vrecord.RECORD).read_bytes()).hexdigest()
        path.write_text(original.replace("sha256:" + digest, "sha256:" + "0" * 64), encoding="utf-8")
        problems = self.flow_output_problems()
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("was not rendered from the current verification.json", problems[0])
        self.assertEqual(self.flow_output_problems(render_pages=False), [])
        path.unlink()
        self.assertEqual(self.flow_output_problems(), [], "older report folders need not contain the optional export")

    def test_gate_rejects_symlinked_or_non_file_exports(self):
        self.render()
        path = self.out / "screen-transitions.html"
        outside = self.tmp / "elsewhere.html"
        path.rename(outside)
        path.symlink_to(outside)
        problems = self.flow_output_problems()
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("wrong file type or is a symlink", problems[0])
        path.unlink()
        path.mkdir()
        problems = self.flow_output_problems()
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("wrong file type or is a symlink", problems[0])

    def test_render_replaces_a_previous_export_when_there_are_no_use_cases(self):
        self.assertEqual(self.capture()[0], 0)
        self.assertIn("UC-001", self.render())
        record = vrecord.load(self.out)
        record["use_cases"] = []
        vrecord.save(self.out, record)
        page = self.render()
        self.assertNotIn("UC-001", page, "an obsolete journey must not remain in a newly generated export")
        self.assertEqual(Document(page).with_class("flow-svg"), [])
        self.assertIn("sha256:" + hashlib.sha256((self.out / vrecord.RECORD).read_bytes()).hexdigest(), page)
        self.assertEqual(self.flow_output_problems(), [])


PRINT_DOM = r'''
const assert=require("assert"),vm=require("vm"),fs=require("fs");
const script=JSON.parse(fs.readFileSync(0,"utf8"));
const events={},documentEvents={},buttonEvents={};
function listen(target,name,fn){(target[name]||(target[name]=[])).push(fn);}
function fire(name){(events[name]||[]).forEach(fn=>fn({type:name}));}
const details=[{open:false},{open:true},{open:false}];
function states(){return details.map(el=>el.open);}
const button={getAttribute(name){return name==="data-act"?"print":null;},
  addEventListener(name,fn){listen(buttonEvents,name,fn);},
  closest(selector){return selector==="[data-act]"||selector==='[data-act="print"]'||selector==="[data-act=print]"?this:null;}};
const document={readyState:"loading",documentElement:{classList:{add(){}}},
  querySelector(selector){return selector.includes("print")?button:null;},
  querySelectorAll(selector){return selector==="details"?details:[];},
  addEventListener(name,fn){listen(documentEvents,name,fn);},
  getElementById(){return null;}};
const location={hash:"",href:"file:///report/screen-transitions.html"};
let calls=0,whenPrinting=null;
const window={location,addEventListener(name,fn){listen(events,name,fn);},
  print(){calls++;fire("beforeprint");if(whenPrinting)whenPrinting();fire("afterprint");}};
const timers=[];
function flush(){while(timers.length)timers.shift()();}
function start(){vm.runInNewContext(script,{document,window,location,
  setTimeout(fn){timers.push(fn);return timers.length;},requestAnimationFrame(fn){timers.push(fn);},console});}
function click(){const event={target:button,button:0,preventDefault(){}};
  (buttonEvents.click||[]).forEach(fn=>fn(event));(documentEvents.click||[]).forEach(fn=>fn(event));flush();}
'''


@unittest.skipUnless(shutil.which("node"), "node not installed; generated print markup is tested without it")
class FlowReportPrint(unittest.TestCase):
    def run_script(self, assertions):
        result = subprocess.run([shutil.which("node"), "-e", PRINT_DOM + assertions],
                                input=json.dumps(render.FLOW_REPORT_SCRIPT), text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_button_prints_all_steps_and_restores_the_readers_disclosures(self):
        self.run_script(r'''
start();fire("load");flush();assert.strictEqual(calls,0,"ordinary viewing must not open a print dialog");
const original=states();
whenPrinting=()=>assert.deepStrictEqual(states(),[true,true,true],"printing must include every step table");
click();assert.strictEqual(calls,1);assert.deepStrictEqual(states(),original);
''')

    def test_print_fragment_waits_until_loaded_and_prints_the_portable_page(self):
        self.run_script(r'''
location.hash="#print";const original=states();start();flush();
assert.strictEqual(calls,0,"the print shortcut must wait for embedded images to load");
whenPrinting=()=>assert.deepStrictEqual(states(),[true,true,true]);
document.readyState="complete";fire("load");flush();
assert.strictEqual(calls,1);assert.deepStrictEqual(states(),original);
''')

    def test_browser_print_events_restore_original_state_even_when_repeated(self):
        self.run_script(r'''
start();const original=states();fire("afterprint");
fire("beforeprint");fire("beforeprint");assert.deepStrictEqual(states(),[true,true,true]);
fire("afterprint");fire("afterprint");assert.deepStrictEqual(states(),original);
details[0].open=true;details[1].open=false;const changed=states();
fire("beforeprint");assert.deepStrictEqual(states(),[true,true,true]);
fire("afterprint");assert.deepStrictEqual(states(),changed);
''')


SAVE_DOM = r'''
const assert=require("assert"),vm=require("vm"),script=JSON.parse(require("fs").readFileSync(0,"utf8"));
class El{constructor(name){this.name=name;this.attrs={};this.kids=[];this.textContent="";}
  setAttribute(k,v){this.attrs[k]=String(v);}getAttribute(k){return k in this.attrs?this.attrs[k]:null;}
  get nextSibling(){const s=this.up.kids;return s[s.indexOf(this)+1]||null;}
  insertBefore(el,ref){this.kids.splice(this.kids.indexOf(ref),0,el);el.up=this;}
  querySelector(name){return this.kids.find(k=>k.name===name)||null;}
  cloneNode(){const c=new El(this.name);c.attrs={...this.attrs};c.textContent=this.textContent;
    c.kids=this.kids.map(k=>{const n=k.cloneNode();n.up=c;return n;});return c;}}
function drawing(w,h,title){const s=new El("svg");s.setAttribute("viewBox",`0 0 ${w} ${h}`);s.setAttribute("width",w);s.setAttribute("height",h);
  for(const[n,text]of[["title",title],["defs",""],["rect",""]]){const k=new El(n);k.textContent=text;k.up=s;s.kids.push(k);}return s;}
function save(source,name){
  const handlers=[],downloads=[],revoked=[];let blob=null;
  const button={getAttribute:k=>k==="data-flow-save"?name:null,addEventListener:(_,fn)=>handlers.push(fn),
    closest:()=>({querySelector:()=>source})};
  const document={documentElement:{classList:{add(){}}},querySelector:()=>null,addEventListener(){},getElementById:()=>null,
    querySelectorAll:s=>s==="[data-flow-save]"?[button]:[],createElementNS:(_,n)=>new El(n),
    body:{appendChild:l=>{l.remove=()=>{};}},createElement:()=>({click(){downloads.push({href:this.href,download:this.download});}})};
  const window={addEventListener(){}},location={hash:""};
  vm.runInNewContext(script,{document,window,location,setTimeout:fn=>revoked.push(fn),
    URL:{createObjectURL:b=>{blob=b;return "blob:x";},revokeObjectURL(){}},
    Blob:function(parts,opts){this.parts=parts;this.type=opts.type;},
    XMLSerializer:function(){this.serializeToString=node=>node;}});
  assert.strictEqual(handlers.length,1);handlers[0]();
  return {copy:blob.parts[0],type:blob.type,downloads};}
'''


@unittest.skipUnless(shutil.which("node"), "node not installed; the save control's markup is tested without it")
class FlowDiagramSave(unittest.TestCase):
    def run_script(self, assertions):
        result = subprocess.run([shutil.which("node"), "-e", SAVE_DOM + assertions],
                                input=json.dumps(render.FLOW_REPORT_SCRIPT), text=True,
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_saved_diagram_shows_the_whole_drawing_with_its_own_styles_and_heading(self):
        self.run_script(r'''
const source=drawing(1000,500,"Flow · UC-001 · after");const before=JSON.stringify(source.attrs);
const {copy,type,downloads}=save(source,"screen-transition-UC-001-after.svg");
assert.strictEqual(JSON.stringify(source.attrs),before,"the page's own diagram must not change");
assert.strictEqual(source.kids.length,3);
assert.strictEqual(type,"image/svg+xml;charset=utf-8");
assert.deepStrictEqual(downloads,[{href:"blob:x",download:"screen-transition-UC-001-after.svg"}]);
assert.strictEqual(copy.attrs.viewBox,"0 -36 1000 536","the original area plus the heading band stays inside the view");
assert.strictEqual(copy.attrs.width,"1000");assert.strictEqual(copy.attrs.height,"536");
assert.deepStrictEqual(copy.kids.map(k=>k.name),["title","defs","style","rect","text","rect"]);
const style=copy.kids[2].textContent;
for(const rule of[".flow-node rect",".flow-edge path","--surface:#fff","--sans:","width:100vw;height:100vh"])assert(style.includes(rule),rule);
assert(!style.includes(".flow-scroll"),"page layout rules do not belong in a saved diagram");
assert.strictEqual(copy.kids[4].textContent,"Flow · UC-001 · after");
''')

    def test_a_long_heading_widens_the_saved_diagram_instead_of_being_cut(self):
        self.run_script(r'''
const title="画".repeat(60);const {copy}=save(drawing(460,500,title),"a.svg");
assert.strictEqual(copy.attrs.width,String(60*14+28));
assert.strictEqual(copy.attrs.viewBox,`0 -36 ${60*14+28} 536`);
assert.strictEqual(copy.kids[3].attrs.width,String(60*14+28));
''')


if __name__ == "__main__":
    unittest.main()
