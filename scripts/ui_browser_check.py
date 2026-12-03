#!/usr/bin/env python3
"""Operate generated reports in real Chromium and retain comparison evidence.

Optional development check, separate from the standard-library product and
offline suite. Install playwright==1.62.0 and its Chromium browser, then run:

    python3 scripts/ui_browser_check.py --reports DIR

DIR is produced by ui_review_fixtures.py. No real accounts, credentials, remote
apps or production data are used. Assertions inspect outcomes after browser
actions; screenshots are retained for human visual review, not declared proof
of user satisfaction or universal accessibility conformance.
"""
import argparse
import functools
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import importlib.metadata
import json
from pathlib import Path
import re
import sys
import threading
import time
import traceback
from urllib.parse import urlparse


WIDTHS = (1440, 1001, 1000, 768, 721, 720, 390, 320)
PAGES = ("dashboard.html", "summary.html", "progress.html", "screen-transitions.html",
         "test-specification.html", "test-procedure.html", "test-report.html")
ORDER = ["AC-001", "AC-002", "AC-003", "AC-004", "AC-005"]


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class PopupContextPending(Exception):
    """The selected target has no default V8 execution context yet."""


def observe_until(read, accepts, message, timeout=8):
    """Poll browser observations without evaluating a string inside the page's CSP."""
    deadline = time.monotonic() + timeout
    value = read()
    while not accepts(value) and time.monotonic() < deadline:
        time.sleep(0.05)
        value = read()
    require(accepts(value), "%s; last observation: %r" % (message, value))
    return value


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


class Review:
    def __init__(self, root, browser, origin, expect):
        self.root, self.browser, self.origin, self.expect = root, browser, origin, expect
        self.evidence = root / "browser-evidence"
        self.evidence.mkdir(exist_ok=True)
        self.checks, self.pictures, self.console, self.layout = [], [], [], []
        self.manifest = json.loads((root / "fixture-manifest.json").read_text(encoding="utf-8"))

    def url(self, case="mixed-ja", page="dashboard.html", version="after", fragment=""):
        return "%s/%s/%s/%s%s" % (self.origin, version, case, page, fragment)

    def run(self, ident, action, width=1440, theme="light", javascript=True, init=None, touch=False):
        started = time.monotonic()
        context = self.browser.new_context(viewport={"width": width, "height": 900},
                                           color_scheme=theme, reduced_motion="reduce",
                                           java_script_enabled=javascript, has_touch=touch)
        if init:
            context.add_init_script(init)
        page = context.new_page()
        page.set_default_timeout(8000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda message: self.console.append({"check": ident, "type": message.type,
                                                                "text": message.text}) if message.type in ("error", "warning") else None)
        result = {"id": ident, "width": width, "theme": theme, "javascript": javascript,
                  "input_method": "touch and keyboard" if touch else "mouse and keyboard"}
        try:
            detail = action(page, context)
            require(not errors, "Uncaught page errors: " + repr(errors))
            result.update(status="passed", detail=detail)
        except Exception as error:
            result.update(status="failed", error=str(error), traceback=traceback.format_exc(), page_errors=errors)
            try:
                path = self.evidence / (ident + "-failure.png")
                page.screenshot(path=str(path), full_page=False)
                result["screenshot"] = str(path.relative_to(self.root))
                result["url"] = page.url
            except Exception as screenshot_error:
                result["screenshot_error"] = str(screenshot_error)
        finally:
            result["seconds"] = round(time.monotonic() - started, 3)
            self.checks.append(result)
            context.close()
            self.save()
            print("%s %s" % (result["status"].upper(), ident), flush=True)

    def save(self):
        result = {"browser": "Chromium", "browser_version": self.browser.version,
                  "playwright_version": importlib.metadata.version("playwright"),
                  "base_commit": self.manifest["base_commit"], "head_commit": self.manifest["head_commit"],
                  "synthetic_inputs": True, "source_worktree_dirty": self.manifest["source_worktree_dirty"],
                  "limitations": ["No human user study or usage analytics", "No screen-reader speech review",
                                  "Chromium only; screenshots require human visual review"],
                  "checks": self.checks, "screenshots": self.pictures, "layout": self.layout,
                  "console": self.console,
                  "passed": sum(x["status"] == "passed" for x in self.checks),
                  "failed": sum(x["status"] == "failed" for x in self.checks)}
        (self.root / "browser-observations.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def visible_ids(self, page, evidence=False):
        selector = "tr[data-kind]:not(.is-filtered)" if evidence else "tr[data-cid]:not(.is-filtered)"
        attribute = "id" if evidence else "data-cid"
        return page.locator(selector).evaluate_all("(rows, attr) => rows.map(row => row.getAttribute(attr))", attribute)

    def focus_id(self, page):
        return page.evaluate("document.activeElement && document.activeElement.id")

    def structure(self, page):
        return page.evaluate("""() => {
          const ids=[...document.querySelectorAll('[id]')].map(e=>e.id);
          const links=[...document.querySelectorAll('a[href^="#"]')];
          return {duplicates:ids.filter((id,i)=>ids.indexOf(id)!==i),
            missing:links.map(a=>a.getAttribute('href')).filter(h=>h!=='#'&&h!=='#close')
              .filter(h=>{try{return !document.getElementById(decodeURIComponent(h.slice(1)));}catch(e){return true;}}),
            main:document.querySelectorAll('main').length,
            width:innerWidth,scrollWidth:document.documentElement.scrollWidth,
            overflow:[...document.querySelectorAll('body *')].filter(e=>{
              const r=e.getBoundingClientRect();return r.width>0&&r.right>innerWidth+2&&
                !e.closest('.wrap,.table-wrap,.flow-scroll,.strip,.side');
            }).slice(0,8).map(e=>({tag:e.tagName,id:e.id,class:e.className}))};
        }""")

    def screenshot(self, page, case, filename, version, width, theme, fragment=""):
        page.goto(self.url(case, filename, version, fragment), wait_until="load")
        page.evaluate("document.fonts.ready")
        anchor = fragment.replace("#", "") or "top"
        path = self.evidence / ("%s-%s-%s-%s-%s-%d.png" % (version, case, filename[:-5], anchor, theme, width))
        page.screenshot(path=str(path), full_page=False)
        self.pictures.append({"path": str(path.relative_to(self.root)), "version": version,
                              "case": case, "page": filename, "fragment": fragment, "width": width,
                              "height": 900, "theme": theme, "device_scale_factor": 1,
                              "record_sha256": self.manifest["cases"][case]["record_sha256"],
                              "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})

    def comparisons(self, page, _context, width, theme):
        shots = [("mixed-ja", filename, "") for filename in PAGES]
        shots += [("mixed-ja", "dashboard.html", anchor) for anchor in ("#criteria", "#evidence", "#runs")]
        shots += [(case, "dashboard.html", "") for case in
                  ("complete-ja", "empty-ja", "missing-evidence-ja", "all-out-of-scope-ja", "mixed-en", "long-many-ja")]
        shots += [("long-many-ja", "dashboard.html", "#criteria"), ("long-many-ja", "test-report.html", "#runs"),
                  ("flows-ja", "screen-transitions.html", "")]
        for case, filename, fragment in shots:
            for version in ("before", "after"):
                self.screenshot(page, case, filename, version, width, theme, fragment)
        return {"paired_views": len(shots), "data": "identical record digests and evidence bytes"}

    def layouts(self, page, _context, width, theme):
        checks = [("mixed-ja", filename) for filename in PAGES]
        checks += [("long-many-ja", filename) for filename in ("dashboard.html", "summary.html", "test-report.html")]
        checks += [("flows-ja", "screen-transitions.html"), ("mixed-en", "dashboard.html")]
        failures = []
        for case, filename in checks:
            page.goto(self.url(case, filename), wait_until="load")
            info = self.structure(page)
            self.layout.append({"case": case, "page": filename, "theme": theme, **info})
            if info["duplicates"] or info["missing"] or info["main"] != 1 or info["scrollWidth"] > width + 2:
                failures.append({"case": case, "page": filename, **info})
        require(not failures, json.dumps(failures, ensure_ascii=False))
        return {"documents": len(checks), "page_overflow": False, "duplicate_ids": False, "missing_anchors": False}

    def search(self, page, _context):
        page.goto(self.url())
        page.keyboard.press("Tab")
        self.expect(page.locator(".skip-link")).to_be_focused()
        page.keyboard.press("Enter")
        self.expect(page.locator("#report-main")).to_be_focused()
        page.locator("#criteria-search").fill("  ac-004  ")
        require(self.visible_ids(page) == ["AC-004"], "Search must trim and ignore case")
        page.locator("#criteria-search").fill("nothing matches this fixture")
        require(self.visible_ids(page) == [], "No-match rows must disappear")
        require(bool(page.locator('[data-empty="criteria"]').inner_text().strip()), "No-match explanation is absent")
        page.locator('[data-act="reset-criteria"]').click()
        require(self.visible_ids(page) == ORDER, "Reset must restore all records")
        self.expect(page.locator("#criteria-search")).to_be_focused()
        page.locator('[data-vf="issues"]').click()
        require(set(self.visible_ids(page)) == {"AC-002", "AC-003", "AC-004"}, "Issues must exclude verified and out-of-scope")
        page.locator("#criteria-search").fill("ac-004")
        require(self.visible_ids(page) == ["AC-004"], "Search and verdict must combine")
        return {"search": "1/5, 0/5, reset 5/5", "issues": 3, "focus": self.focus_id(page)}

    def sorting(self, page, _context, mobile=False):
        page.goto(self.url())
        picker = page.locator('[data-sort-table="criteria"]')
        if mobile:
            picker.select_option("1:asc")
        else:
            page.locator('[data-table="criteria"] th .sort').nth(1).press("Enter")
        require(self.visible_ids(page) == ["AC-003", "AC-004", "AC-002", "AC-001", "AC-005"], "Verdict ascending order is incorrect")
        self.expect(picker).to_have_value("1:asc")
        if mobile:
            picker.select_option("1:desc")
        else:
            page.locator('[data-table="criteria"] th .sort').nth(1).press("Enter")
        require(self.visible_ids(page) == ["AC-005", "AC-001", "AC-002", "AC-004", "AC-003"], "Verdict descending order is incorrect")
        if mobile:
            picker.select_option("")
        else:
            page.locator('[data-table="criteria"] th .sort').nth(1).press("Enter")
        require(self.visible_ids(page) == ORDER, "Third activation must restore record order")
        self.expect(picker).to_have_value("")
        original = self.visible_ids(page, True)
        original_sizes = page.locator('[data-table="evidence"] tbody tr').evaluate_all(
            "rows=>rows.map(r=>({id:r.id,size:Number(r.cells[4].getAttribute('data-sort'))}))")
        page.locator('[data-sort-table="evidence"]').select_option("4:asc")
        expected = [entry["id"] for entry in sorted(original_sizes, key=lambda entry: entry["size"])]
        require(self.visible_ids(page, True) == expected, "Artifact bytes must sort numerically with stable ties")
        page.locator('[data-sort-table="evidence"]').select_option("")
        require(self.visible_ids(page, True) == original, "Evidence record order was lost")
        page.goto(self.url("long-many-ja"))
        page.locator('[data-sort-table="criteria"]').select_option("1:asc")
        pending = page.locator('tr[data-cid][data-verdict="Unverified"]').evaluate_all("rows=>rows.map(r=>r.dataset.cid)")
        require(pending == ["AC-004"] + ["AC-%03d" % n for n in range(6, 51)], "Equal verdicts must retain record order")
        return {"criteria_cycle": "ascending, descending, recorded", "numeric_evidence": True, "stable_ties": len(pending)}

    def evidence_filters(self, page, _context):
        page.goto(self.url())
        page.locator("#criteria-search").fill("ac-004")
        page.locator('[data-sort-table="criteria"]').select_option("1:desc")
        page.locator('[data-ef="kind"]').select_option("screenshot")
        require(len(self.visible_ids(page, True)) == 4, "Expected four captured screenshots")
        page.locator('[data-ef="uncited"]').check()
        require(len(self.visible_ids(page, True)) == 2, "Uncited screenshot filter is wrong")
        page.locator('[data-ef="broken"]').check()
        require(not self.visible_ids(page, True), "Combining filters must show zero results")
        require(bool(page.locator('[data-empty="evidence"]').inner_text().strip()), "Missing evidence empty explanation")
        page.locator('[data-act="reset-evidence"]').click()
        require(len(self.visible_ids(page, True)) == 16, "Evidence reset must restore all artifacts")
        self.expect(page.locator("#evidence-search")).to_be_focused()
        require(self.visible_ids(page) == ["AC-004"], "Evidence reset changed independent criteria filter")
        self.expect(page.locator('[data-sort-table="criteria"]')).to_have_value("1:desc")
        page.locator('[data-sort-table="evidence"]').select_option("4:asc")
        page.locator('[data-act="reset-criteria"]').click()
        self.expect(page.locator('[data-sort-table="evidence"]')).to_have_value("4:asc")
        return {"screenshot": 4, "uncited": 2, "combined_empty": True, "independent_reset": True}

    def restoration(self, page, _context):
        page.goto(self.url())
        page.locator('[data-vf="issues"]').click()
        page.locator("#criteria-search").fill("ac-004")
        page.locator('[data-sort-table="criteria"]').select_option("1:desc")
        page.locator('[data-ef="kind"]').select_option("screenshot")
        page.locator('[data-sort-table="evidence"]').select_option("4:asc")
        page.reload()
        self.expect(page.locator("#criteria-search")).to_have_value("ac-004")
        self.expect(page.locator('[data-vf="issues"]')).to_have_attribute("aria-pressed", "true")
        self.expect(page.locator('[data-sort-table="criteria"]')).to_have_value("1:desc")
        self.expect(page.locator('[data-ef="kind"]')).to_have_value("screenshot")
        self.expect(page.locator('[data-sort-table="evidence"]')).to_have_value("4:asc")
        require(self.visible_ids(page) == ["AC-004"], "Reload restored controls but not results")
        page.locator('.doc-shelf a[href="test-report.html"]').click()
        self.expect(page.locator('.report-nav a[aria-current="page"]')).to_have_attribute("href", "test-report.html")
        page.go_back()
        self.expect(page.locator("#criteria-search")).to_have_value("ac-004")
        require(self.visible_ids(page) == ["AC-004"], "Back navigation lost view state")
        page.goto(self.url("mixed-en"))
        self.expect(page.locator("#criteria-search")).to_have_value("")
        require(self.visible_ids(page) == ORDER, "State leaked to another report path")
        return {"reload": True, "back": True, "path_isolation": True}

    def malformed_storage(self, page, _context):
        page.goto(self.url())
        page.locator("#criteria-search").fill("ac-004")
        key = page.evaluate("Object.keys(sessionStorage).find(k=>k.startsWith('feature-verify-view:'))")
        require(bool(key), "The saved view key was not created")
        for value in ("{broken", json.dumps({"version": 1, "criteria": {"query": [], "verdict": "invented", "sort": "99:asc"},
                                             "evidence": {"kind": "invented", "query": {}, "uncited": "true", "broken": 1, "sort": "0:wrong"}})):
            page.evaluate("([key,value])=>sessionStorage.setItem(key,value)", [key, value])
            page.reload()
            require(self.visible_ids(page) == ORDER, "Malformed state prevented recovery")
            self.expect(page.locator("#criteria-search")).to_have_value("")
            self.expect(page.locator('[data-ef="kind"]')).to_have_value("")
            self.expect(page.locator('[data-ef="uncited"]')).not_to_be_checked()
        return {"invalid_json": "recovered", "invalid_types_and_options": "recovered"}

    def storage_denied(self, page, _context):
        page.goto(self.url())
        page.locator("#criteria-search").fill("ac-004")
        require(self.visible_ids(page) == ["AC-004"], "Storage denial disabled filtering")
        page.locator('[data-sort-table="criteria"]').select_option("1:asc")
        page.locator('[data-act="reset-criteria"]').click()
        require(self.visible_ids(page) == ORDER, "Storage denial disabled reset")
        return {"filter_sort_reset": True, "storage": "deliberately denied"}

    def deep_links(self, page, _context):
        page.goto(self.url())
        page.locator("#criteria-search").fill("ac-001")
        page.locator('#attention a[href="#AC-003"]').first.click()
        self.expect(page.locator("#AC-003")).to_be_focused()
        self.expect(page.locator("#AC-003")).to_be_visible()
        require(len(self.visible_ids(page)) == 5, "Deep link did not reveal a filtered criterion")
        page.goto(self.url(fragment="#runs"))
        log = page.locator(".runs details summary").first
        log.press("Enter")
        require(page.locator(".runs details").first.get_attribute("open") is not None, "Run details did not open")
        return {"hidden_criterion_revealed": True, "keyboard_run_details": True}

    def lightbox(self, page, _context, touch=False):
        page.goto(self.url(fragment="#AC-001"))
        opener = page.locator('#AC-001 a[href="#lb-ART-006"]').first
        opener.scroll_into_view_if_needed()
        before = page.evaluate("({url:location.href,x:scrollX,y:scrollY})")
        if touch:
            opener.tap()
        else:
            opener.press("Enter")
        self.expect(page.locator("#lb-ART-006")).to_be_visible()
        page.screenshot(path=str(self.evidence / ("lightbox-open-%s.png" % ("mobile" if touch else "desktop"))))
        require(page.evaluate("document.querySelector('.shell').inert"), "Lightbox background is not inert")
        page.keyboard.press("Tab")
        require(page.evaluate("() => {const box=document.activeElement.closest('.lb'); return !!box && box.getClientRects().length>0;}"),
                "Focus escaped the visible lightbox")
        page.keyboard.press("Shift+Tab")
        require(page.evaluate("() => {const box=document.activeElement.closest('.lb'); return !!box && box.getClientRects().length>0;}"),
                "Reverse focus escaped the visible lightbox")
        page.keyboard.press("ArrowRight")
        require(urlparse(page.url).fragment != "lb-ART-006", "Image navigation did not advance")
        page.keyboard.press("Escape")
        self.expect(opener).to_be_focused()
        self.expect(page.locator("html")).not_to_have_class(re.compile("modal-open"))
        require(page.url == before["url"], "Closing the image did not restore its original URL")
        require(abs(page.evaluate("scrollY") - before["y"]) <= 4, "Closing the image lost reading position")
        page.go_forward()
        self.expect(page.locator(".lb:visible")).to_be_visible()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Escape")
        self.expect(opener).to_be_focused()
        require(page.url == before["url"], "Closing a Forward-revisited image lost the original URL")
        require(abs(page.evaluate("scrollY") - before["y"]) <= 4, "Forward image close lost reading position")
        opener.click()
        page.go_back()
        self.expect(opener).to_be_focused()
        require(not page.evaluate("document.querySelector('.shell').inert"), "Back left the report inert")
        page.goto(self.url(fragment="#lb-ART-006"))
        page.keyboard.press("Escape")
        self.expect(page.locator("#report-main")).to_be_focused()
        require(not page.evaluate("document.querySelector('.shell').inert"), "Direct image URL could not close")
        return {"trap": True, "escape": True, "history": True, "forward_then_next_then_close": True,
                "url_and_scroll_restored": True, "touch": touch}

    def mobile_navigation(self, page, _context):
        page.goto(self.url("long-many-ja"))
        jump = page.locator("[data-jump]")
        jump.focus()
        jump.press("ArrowDown")
        jump.press("ArrowDown")
        self.expect(jump).to_be_focused()
        jump.select_option("AC-050")
        self.expect(jump).to_be_focused()
        jump.press("Tab")
        self.expect(page.locator('[data-act="jump"]')).to_be_focused()
        page.keyboard.press("Enter")
        self.expect(page.locator("#AC-050")).to_be_focused()
        self.expect(page.locator("#AC-050")).to_be_visible()
        jump.focus()
        jump.select_option("evidence")
        self.expect(jump).to_be_focused()
        page.locator('[data-act="jump"]').click()
        self.expect(page.locator("#evidence")).to_be_focused()
        for table in ("criteria", "evidence"):
            require(page.locator('[data-table="%s"] td:not([data-label])' % table).count() == 0,
                    "Mobile card loses column labels: " + table)
        return {"last_criterion": "AC-050", "all_sections_accessible": True, "cell_labels": True}

    def documents(self, page, _context):
        destinations = {"test-specification.html": "items", "test-procedure.html": "runs", "test-report.html": "conclusion"}
        for filename, fragment in destinations.items():
            page.goto(self.url(page=filename))
            page.keyboard.press("Tab")
            self.expect(page.locator(".skip")).to_be_focused()
            page.keyboard.press("Enter")
            self.expect(page.locator("#document-content")).to_be_focused()
            page.locator(".cover-actions a.primary").press("Enter")
            self.expect(page.locator("#" + fragment)).to_be_focused()
            require(urlparse(page.url).fragment == fragment, "Document primary action missed its section")
            self.expect(page.locator('.report-nav a[aria-current="page"]')).to_have_attribute("href", filename)
            require(page.locator(".wrap[tabindex='0'][role='region'][aria-label]").count() > 0,
                    "Document tables lack keyboard regions")
            page.locator('.report-nav a[href="dashboard.html"]').click()
            self.expect(page.locator("#overview")).to_be_visible()
        page.goto(self.url(page="summary.html"))
        link = page.locator('#summary-AC-001 a[href="#summary-comparison-AC-001-visual"]')
        link.press("Enter")
        self.expect(page.locator("#summary-comparison-AC-001-visual")).to_be_focused()
        page.locator('#summary-comparison-AC-001-visual .criterion-return').press("Enter")
        self.expect(page.locator("#summary-AC-001")).to_be_focused()
        require(not page.locator('a[href]:not([href^="#"])').count(), "Client summary leaked an external/internal file link")
        return {"document_primary_routes": destinations, "return_to_dashboard": True, "summary_evidence_round_trip": True}

    def no_javascript(self, page, _context):
        page.goto(self.url())
        require(page.locator(".js-only:visible").count() == 0, "Inactive JavaScript controls remain visible")
        require(page.locator("tr[data-cid]").count() == 5, "No-JS mode lost criteria")
        page.locator(".reading-guide summary").click()
        require(page.locator(".reading-guide").get_attribute("open") is not None, "Native disclosure stopped working")
        page.screenshot(path=str(self.evidence / "no-javascript-mobile.png"))
        page.goto(self.url(page="progress.html"))
        require(page.locator("noscript").inner_text().strip(), "Progress no-JS fallback is missing")
        page.locator('noscript a[href="progress.html"]').click()
        self.expect(page.locator("#progress-main")).to_be_visible()
        return {"all_criteria": 5, "native_details": True, "manual_progress_refresh": True}

    def printing(self, page, _context):
        page.goto(self.url())
        page.locator("#criteria-search").fill("ac-004")
        page.locator(".reading-guide summary").click()
        before = page.locator("details").evaluate_all("nodes=>nodes.map(n=>n.open)")
        page.pdf(path=str(self.evidence / "mixed-ja-dashboard-print.pdf"), format="A4", print_background=True)
        require(page.locator("details").evaluate_all("nodes=>nodes.map(n=>n.open)") == before,
                "Printing changed the reader's disclosure state")
        require(self.visible_ids(page) == ["AC-004"], "Printing destroyed the search state")
        page.emulate_media(media="print")
        require(page.locator("tr[data-cid]:visible").count() == 5, "Printing omitted filtered criteria")
        page.emulate_media(media="screen")
        page.goto(self.url(page="test-report.html"))
        page.pdf(path=str(self.evidence / "mixed-ja-test-report-print.pdf"), format="A4", print_background=True)
        page.emulate_media(media="print")
        require(page.locator(".stamp").is_visible(), "Printing lost approval fields")
        require(page.locator("#history").is_visible(), "Printing lost revision history")
        require(not page.locator(".report-nav").is_visible(), "Screen navigation still occupies print")
        return {"pdfs": 2, "all_filtered_rows_printed": True, "disclosures_restored": True, "approval_history_preserved": True}

    def copy_feedback(self, page, context, denied=False):
        if not denied:
            context.grant_permissions(["clipboard-read", "clipboard-write"])
        page.goto(self.url())
        page.locator('[data-act="expand"]').click()
        button = page.locator("[data-copy]").first
        expected = button.get_attribute("data-fail" if denied else "data-done")
        value = button.get_attribute("data-copy")
        button.click()
        self.expect(button).to_have_text(expected)
        self.expect(page.locator("[data-live]")).to_have_text(expected)
        if not denied:
            require(page.evaluate("navigator.clipboard.readText()") == value, "Clipboard content differs from the displayed value")
        return {"clipboard": "explicit rejection recovered" if denied else "copied exact value", "live_feedback": True}

    def state_pages(self, page, _context):
        details = {}
        for case in ("empty-ja", "all-out-of-scope-ja", "missing-evidence-ja", "mixed-en"):
            page.goto(self.url(case))
            rows = page.locator("tr[data-cid]").count()
            require(rows == self.manifest["cases"][case]["criteria"], "The record's criteria were removed")
            if case == "missing-evidence-ja":
                row = page.locator("#ART-006")
                self.expect(row).to_have_attribute("data-broken", "1")
                require(row.locator("img").count() == 0, "Missing evidence is presented as a normal preview")
                page.locator('[data-ef="broken"]').check()
                require(self.visible_ids(page, True) == ["ART-006"], "Missing evidence filter does not expose the broken file")
            if case in ("empty-ja", "all-out-of-scope-ja"):
                require("good" not in page.locator("#overview").get_attribute("class").split(),
                        "Empty or excluded-only data was presented as verified")
            details[case] = {"criteria": rows, "heading": page.locator("h1").inner_text()}
        return details

    def progress_controls(self, page, _context):
        page.goto(self.url(page="progress.html"))
        toggle = page.locator("#progress-toggle")
        self.expect(toggle).to_be_enabled()
        toggle.click()
        self.expect(toggle).to_have_attribute("aria-pressed", "false")
        page.reload()
        self.expect(toggle).to_have_attribute("aria-pressed", "false")
        page.locator("#progress-refresh").click()
        self.expect(page.locator("#progress-refresh")).to_be_enabled()
        self.expect(page.locator("#progress-updates")).to_have_attribute("data-error", "false")
        self.expect(toggle).to_have_attribute("aria-pressed", "false")
        self.expect(page.locator("#progress-status")).to_have_text(
            page.locator("#progress-updates").get_attribute("data-update-paused"))
        page.route("**/progress.html", lambda route: route.abort("failed"))
        page.locator("#progress-refresh").click()
        self.expect(page.locator("#progress-updates")).to_have_attribute("data-error", "true")
        require(page.locator("#progress-content").is_visible(), "A network failure erased progress content")
        page.screenshot(path=str(self.evidence / "progress-network-failure.png"))
        page.unroute("**/progress.html")
        page.locator("#progress-refresh").click()
        self.expect(page.locator("#progress-refresh")).to_be_enabled()
        self.expect(page.locator("#progress-updates")).to_have_attribute("data-error", "false")
        self.expect(page.locator("#progress-status")).to_have_text(
            page.locator("#progress-updates").get_attribute("data-update-paused"))
        self.expect(toggle).to_have_attribute("aria-pressed", "false")
        page.locator('#progress-results a[href="dashboard.html"]').click()
        self.expect(page.locator("#overview")).to_be_visible()
        return {"paused_reload": True, "manual_update_preserves_pause": True, "failure_retry": True, "result_navigation": True}

    def progress_focus(self, page, _context):
        page.clock.install()
        page.goto(self.url(page="progress.html"))
        original = page.locator("#progress-content").get_attribute("data-updated")
        markup = (self.root / "after/mixed-ja/progress.html").read_text(encoding="utf-8")
        updated = "%.6f" % (float(original) + 20)
        replacement = markup.replace('data-updated="' + original + '"', 'data-updated="' + updated + '"')
        page.route("**/progress.html", lambda route: route.fulfill(status=200, content_type="text/html", body=replacement))
        link = page.locator('#progress-results a[href="dashboard.html"]')
        link.focus()
        page.clock.fast_forward(5100)
        deferred = page.locator("#progress-updates").get_attribute("data-update-deferred")
        self.expect(page.locator("#progress-status")).to_have_text(deferred)
        self.expect(link).to_be_focused()
        self.expect(page.locator("#progress-content")).to_have_attribute("data-updated", original)
        page.locator("#progress-refresh").focus()
        page.clock.fast_forward(1)
        self.expect(page.locator("#progress-content")).to_have_attribute("data-updated", updated)
        # A mismatched context must be rejected while keeping the current report.
        page.unroute("**/progress.html")
        bad = re.sub(r'data-context="[^"]+"', 'data-context="different"', replacement)
        page.route("**/progress.html", lambda route: route.fulfill(status=200, content_type="text/html", body=bad))
        page.locator("#progress-refresh").click()
        self.expect(page.locator("#progress-updates")).to_have_attribute("data-error", "true")
        self.expect(page.locator("#progress-content")).to_have_attribute("data-updated", updated)
        return {"focused_content_deferred": True, "applied_after_focus_left": True, "context_mismatch_rejected": True}

    def progress_file(self, page, _context, denied=False, version="after"):
        page.clock.install()
        navigations = []
        page.on("framenavigated", lambda frame: navigations.append(frame.url) if frame == page.main_frame else None)
        page.goto((self.root / version / "mixed-ja/progress.html").as_uri())
        toggle, refresh = page.locator("#progress-toggle"), page.locator("#progress-refresh")
        self.expect(toggle).to_have_attribute("aria-pressed", "false")
        count = len(navigations)
        page.clock.fast_forward(6000)
        require(len(navigations) == count, "A local file reloaded before explicit activation")
        if denied:
            self.expect(toggle).to_be_disabled()
            self.expect(page.locator("#progress-status")).to_have_text(
                page.locator("#progress-updates").get_attribute("data-update-storage"))
            with page.expect_navigation(wait_until="load"):
                refresh.click()
            self.expect(refresh).to_be_enabled()
            self.expect(toggle).to_be_disabled()
            self.expect(page.locator("#progress-content")).to_be_visible()
            return {"protocol": "file", "storage": "deliberately denied", "automatic_reload": "disabled",
                    "manual_reload": "completed with content retained"}
        self.expect(toggle).to_be_enabled()
        toggle.click()
        self.expect(toggle).to_have_attribute("aria-pressed", "true")
        page.locator('#progress-results a[href="dashboard.html"]').focus()
        count = len(navigations)
        page.clock.fast_forward(5100)
        require(len(navigations) == count, "Automatic file reload interrupted an active link")
        self.expect(page.locator("#progress-status")).to_have_text(
            page.locator("#progress-updates").get_attribute("data-update-waiting"))
        page.locator("#progress-results").scroll_into_view_if_needed()
        # Keep the reading position while activating the persistent toolbar by
        # keyboard. Its status text can change height on reload, so preserve the
        # content's viewport position rather than a document scroll coordinate.
        refresh.evaluate("button=>button.focus({preventScroll:true})")
        self.expect(refresh).to_be_focused()
        def position():
            return page.evaluate("""() => ({scrollX, scrollY,
              reading_top:document.querySelector('#progress-results').getBoundingClientRect().top,
              toolbar_height:document.querySelector('#progress-updates').getBoundingClientRect().height,
              anchors:[...document.querySelectorAll('#progress-content section[id]')]
                .map(section=>({id:section.id,top:section.getBoundingClientRect().top}))})""")
        before = position()
        count = len(navigations)
        with page.expect_navigation(wait_until="load"):
            page.keyboard.press("Enter")
        self.expect(refresh).to_be_focused()
        self.expect(toggle).to_have_attribute("aria-pressed", "true")
        after = observe_until(position, lambda value: abs(value["reading_top"] - before["reading_top"]) <= 4,
                              "Manual file refresh lost the reading content's viewport position", timeout=2)
        require(len(navigations) == count + 1, "Manual file refresh caused an extra navigation")
        toggle.click()
        self.expect(toggle).to_have_attribute("aria-pressed", "false")
        page.reload()
        self.expect(toggle).to_have_attribute("aria-pressed", "false")
        return {"protocol": "file", "initially_paused": True, "explicit_start": True,
                "active_link_deferred_reload": True, "manual_reload_focus_scroll": True, "pause_persisted": True,
                "reading_position": {"target": "#progress-results", "before": before, "after": after}}

    def theme_motion(self, page, _context):
        page.goto(self.url())
        button = page.locator('[data-act="theme"]')
        states = []
        backgrounds = []
        for theme in ("light", "dark"):
            button.press("Enter")
            self.expect(page.locator("html")).to_have_attribute("data-theme", theme)
            self.expect(button).to_have_text(button.get_attribute("data-label-" + theme))
            states.append(theme)
            backgrounds.append(page.evaluate("getComputedStyle(document.body).backgroundColor"))
        require(backgrounds[0] != backgrounds[1], "The theme action changed a label without changing the rendered theme")
        page.reload()
        self.expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        button.press("Enter")
        require(page.locator("html").get_attribute("data-theme") is None, "Auto theme did not follow the operating system")
        require(page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches"), "Reduced-motion condition was not active")
        page.locator('.side a[href="#evidence"]').click()
        self.expect(page.locator("#evidence")).to_be_focused()
        require(page.evaluate("document.getAnimations().filter(a=>a.playState==='running').length") == 0,
                "Reduced-motion navigation still runs an animation")
        return {"cycle": states + ["auto"], "dark_persists_after_reload": True,
                "reduced_motion_navigation": "completed without a running animation"}

    def responsive_keyboard(self, page, context):
        page.goto(self.url("long-many-ja"))
        headers = '[data-table] th .sort'
        for width, tabindex in ((720, -1), (721, 0), (320, -1)):
            page.set_viewport_size({"width": width, "height": 900})
            page.wait_for_function("([selector, index])=>[...document.querySelectorAll(selector)].every(b=>b.tabIndex===index)",
                                   arg=[headers, tabindex])
            picker = page.locator('[data-sort-table="criteria"]')
            picker.focus()
            picker.press("Tab")
            if tabindex == -1:
                require(not page.evaluate("!!document.activeElement.closest('thead')"), "A hidden sort header remained in the tab order")
        # 1440x900 device pixels at 2x yield 720x450 CSS pixels. This exercises
        # the 200%-equivalent reflow space, not the browser's toolbar zoom UI.
        session = context.new_cdp_session(page)
        session.send("Emulation.setDeviceMetricsOverride", {"width": 720, "height": 450,
                     "deviceScaleFactor": 2, "mobile": False})
        page.locator("#criteria-search").fill("AC-050")
        require(self.visible_ids(page) == ["AC-050"], "Magnified reflow prevented criteria search")
        page.locator('[data-sort-table="criteria"]').select_option("1:asc")
        page.locator('[data-act="reset-criteria"]').click()
        require(len(self.visible_ids(page)) == 50, "Magnified reset lost long-table rows")
        require(self.structure(page)["scrollWidth"] <= 722, "Magnified dashboard overflows the CSS viewport")
        page.goto(self.url("long-many-ja", "test-report.html", fragment="#runs"))
        require(self.structure(page)["scrollWidth"] <= 722, "The long execution log overflows after reflow")
        require(page.locator("#runs").is_visible(), "The execution log disappeared after reflow")
        page.screenshot(path=str(self.evidence / "reflow-200-equivalent-long-report.png"))
        return {"header_tab_order": [720, 721, 320], "css_viewport": [720, 450], "device_scale_factor": 2,
                "magnification": "200%-equivalent reflow; native browser zoom not operated", "long_criteria": 50,
                "long_runs": self.manifest["cases"]["long-many-ja"]["runs"]}

    def _popup_targets(self, browser_session, context_id):
        response = browser_session.send("Target.getTargets")
        targets = response.get("targetInfos") if isinstance(response, dict) else None
        require(isinstance(targets, list) and all(isinstance(item, dict) and
                isinstance(item.get("targetId"), str) and item["targetId"] and
                isinstance(item.get("type"), str) for item in targets), "Invalid CDP target list: %r" % response)
        require(len({item["targetId"] for item in targets}) == len(targets), "Duplicate CDP target IDs")
        return [item for item in targets if item.get("browserContextId") == context_id]

    def _new_popup_targets(self, targets, previous):
        return [item for item in targets if item["targetId"] not in previous and
                item["type"] == "page" and item.get("subtype", "") == ""]

    def _find_popup_target(self, browser_session, context_id, trace, deadline):
        previous = {item["targetId"] for item in trace["targets_before"]}
        trace["target_deadline"] = deadline
        polls = trace.setdefault("target_polls", [])
        while True:
            require(time.monotonic() < deadline, "No new popup target within 30 seconds")
            targets = self._popup_targets(browser_session, context_id)
            new = self._new_popup_targets(targets, previous)
            polls.append({"observed_at": time.monotonic(), "targets": targets, "new_normal_pages": new})
            require(time.monotonic() <= deadline, "Popup target discovered after its deadline")
            require(len(new) <= 1, "Modified link created multiple new page targets")
            if new:
                trace["target"] = new[0]
                return
            time.sleep(min(0.05, max(0, deadline - time.monotonic())))

    def _popup_runtime(self, browser_session, context_id, trace, params, deadline):
        require(time.monotonic() < deadline, "Popup transport deadline expired")
        if "session_id" not in trace:
            attached = browser_session.send("Target.attachToTarget", {"targetId": trace["target"]["targetId"], "flatten": False})
            require(isinstance(attached.get("sessionId"), str) and attached["sessionId"], "Missing popup CDP session")
            trace["session_id"] = attached["sessionId"]
        self._popup_command_id = getattr(self, "_popup_command_id", 0) + 1
        command_id, session_id = self._popup_command_id, trace["session_id"]
        received = {}
        command = {"id": command_id, "session_id": session_id, "deadline": deadline, "event_pumps": 0}
        trace.setdefault("commands", []).append(command)

        def receive(event):
            if not isinstance(event, dict):
                received.update(error="Non-object CDP event", invalid_event=event)
                return
            if event.get("sessionId") != session_id:
                return
            try:
                message = json.loads(event["message"])
                require(isinstance(message, dict), "Non-object nested CDP message")
                if "id" not in message:
                    require(isinstance(message.get("method"), str) and message["method"], "Invalid CDP notification")
                    return  # Protocol notification, not a command response.
                require(type(message["id"]) is int and message["id"] == command_id, "Unexpected or late CDP response ID")
                require("reply" not in received, "Duplicate nested CDP response")
                received.update(reply=message, received_at=time.monotonic())
            except Exception as error:
                received.update(error=str(error), invalid_event=event)

        browser_session.on("Target.receivedMessageFromTarget", receive)
        try:
            remaining = deadline - time.monotonic()
            require(remaining > 0, "Popup attach exceeded its deadline")
            params = {**params, "timeout": min(params["timeout"], remaining * 1000)}
            command["timeout_ms"] = params["timeout"]
            # The outer ACK is not the Runtime result. Match the nested reply.
            command["ack"] = browser_session.send("Target.sendMessageToTarget", {
                "sessionId": session_id, "message": json.dumps({"id": command_id, "method": "Runtime.evaluate", "params": params})})
            while True:
                require(time.monotonic() <= deadline, "Popup Runtime response exceeded its deadline")
                require("error" not in received, "Invalid nested CDP response: %r" % received)
                if "reply" in received:
                    require(received["received_at"] <= deadline, "Late nested CDP response")
                    reply = received["reply"]
                    error = reply.get("error")
                    # V8 15.1.206.8-pgo ensureContext returns this before JS
                    # execution when the default context does not exist yet.
                    if (isinstance(error, dict) and "result" not in reply and
                            type(error.get("code")) is int and error["code"] == -32000 and
                            error.get("message") == "Cannot find default execution context"):
                        raise PopupContextPending(error)
                    require("error" not in reply and isinstance(reply.get("result"), dict), "CDP Runtime error: %r" % reply)
                    return reply["result"]
                # A public sync API call dispatches pending protocol events;
                # sleeping alone does not advance Playwright's sync event loop.
                self._popup_targets(browser_session, context_id)
                command["event_pumps"] += 1
                require(time.monotonic() <= deadline, "Popup event pump exceeded its deadline")
                if "reply" not in received and "error" not in received:
                    time.sleep(min(0.01, max(0, deadline - time.monotonic())))
        except Exception as error:
            command["error"] = str(error)
            raise
        finally:
            browser_session.remove_listener("Target.receivedMessageFromTarget", receive)
            command.update(received)

    def _close_popup_target(self, browser_session, context_id, trace):
        errors = trace.setdefault("cleanup_errors", [])
        target = trace.get("target")
        if not target:
            trace["remaining_targets"] = self._popup_targets(browser_session, context_id)
            return
        previous = {item["targetId"] for item in trace["targets_before"]}
        require(target["targetId"] not in previous and target.get("browserContextId") == context_id,
                "Refusing to close a target not owned by this operation")
        try:
            targets = self._popup_targets(browser_session, context_id)
            trace["targets_before_close"] = targets
            require([item["targetId"] for item in self._new_popup_targets(targets, previous)] == [target["targetId"]],
                    "New popup target was not unique before close")
        except Exception as error:
            errors.append(str(error))
        if "session_id" in trace:
            try:
                trace["detach"] = browser_session.send("Target.detachFromTarget", {"sessionId": trace["session_id"]})
            except Exception as error:
                errors.append("detach: " + str(error))
        try:
            trace["close"] = browser_session.send("Target.closeTarget", {"targetId": target["targetId"]})
            require(trace["close"].get("success") is True, "CDP did not accept popup closure")
        except Exception as error:
            errors.append("close: " + str(error))
        try:
            deadline = time.monotonic() + 5
            while True:
                require(time.monotonic() < deadline, "New popup targets remain after close")
                targets = self._popup_targets(browser_session, context_id)
                trace["remaining_targets"] = targets
                require(time.monotonic() <= deadline, "Popup cleanup observation exceeded its deadline")
                if (all(item["targetId"] != target["targetId"] for item in targets) and
                        not self._new_popup_targets(targets, previous)):
                    trace["closed"] = True
                    break
                time.sleep(min(0.05, max(0, deadline - time.monotonic())))
        except Exception as error:
            errors.append(str(error))
        require(not errors, "Popup cleanup failed: " + repr(errors))

    def _popup_observation(self, runtime, expected_url, deadline):
        remaining = deadline - time.monotonic()
        require(remaining > 0, "Popup observation deadline expired")
        response = runtime({"expression": """(() => {
          const targets=document.querySelectorAll('#lb-ART-006'),e=targets[0];
          const rect=e&&e.getBoundingClientRect();
          return {url:location.href,ready_state:document.readyState,target_count:targets.length,
            connected:!!e&&e.isConnected,native_visible:!!e&&e.checkVisibility(),
            visibility:e?getComputedStyle(e).visibility:null,
            rect:rect?{x:rect.x,y:rect.y,width:rect.width,height:rect.height}:null};
        })()""", "returnByValue": True, "timeout": min(2000, remaining * 1000),
                            "allowUnsafeEvalBlockedByCSP": False}, deadline)
        require(time.monotonic() <= deadline, "Popup observation completed after its deadline: %r" % response)
        require(isinstance(response, dict) and "exceptionDetails" not in response,
                "Invalid CDP observation: %r" % response)
        result = response.get("result")
        state = result.get("value") if isinstance(result, dict) else None
        fields = {"url": str, "ready_state": str, "target_count": int, "connected": bool, "native_visible": bool}
        require(isinstance(result, dict) and result.get("type") == "object" and isinstance(state, dict) and
                all(type(state.get(key)) is kind for key, kind in fields.items()),
                "Missing or invalid CDP observation fields: %r" % response)
        rect = state.get("rect")
        require(state["ready_state"] in ("loading", "interactive", "complete") and
                ((state["target_count"] == 0 and rect is None and state.get("visibility") is None) or
                 (state["target_count"] > 0 and isinstance(state.get("visibility"), str) and isinstance(rect, dict) and
                  all(type(rect.get(key)) in (int, float) and abs(rect[key]) < float("inf")
                      for key in ("x", "y", "width", "height")))),
                "Invalid CDP document or geometry: %r" % response)
        state["expected_url"] = expected_url
        state["ready"] = state["url"] == expected_url and state["ready_state"] == "complete"
        state["visible"] = (state["target_count"] == 1 and state["connected"] and state["native_visible"] and
                            state["visibility"] == "visible" and rect["width"] > 0 and rect["height"] > 0)
        return state

    def _popup_oracle_controls(self, context, browser_session, context_id):
        cases = (("visible", "", 1, True), ("opacity-zero", "opacity:0", 1, True),
                 ("display-none", "display:none", 1, False), ("visibility-hidden", "visibility:hidden", 1, False),
                 ("zero-width", "width:0", 1, False), ("zero-height", "height:0", 1, False),
                 ("missing", "", 0, False), ("duplicate", "", 2, False))
        log = self.evidence / "popup-oracle-controls.json"
        record = {"scope": "separate synthetic page; product DOM unchanged", "required_cases": len(cases),
                  "browser_context_id": context_id, "cases": []}
        try:
            record["targets_before"] = self._popup_targets(browser_session, context_id)
            deadline = time.monotonic() + 30
            control = context.new_page()
            self._find_popup_target(browser_session, context_id, record, deadline)
            runtime = lambda params, limit: self._popup_runtime(browser_session, context_id, record, params, limit)
            for name, style, count, expected in cases:
                box = '<div id="lb-ART-006" style="width:20px;height:20px;%s"></div>' % style
                control.set_content("<!doctype html><html><body>" + box * count + "</body></html>", timeout=8000)
                state = self._popup_observation(runtime, "about:blank", time.monotonic() + 2)
                state["playwright_url"] = control.url
                record["cases"].append({"name": name, "expected_visible": expected, "observation": state})
                require(state["ready"] and state["visible"] == expected, "Popup oracle control failed: " + name)
                if name == "visible":
                    wrong = self._popup_observation(runtime, "about:blank#wrong-target", time.monotonic() + 2)
                    record["wrong_url"] = wrong
                    require(wrong["visible"] and not wrong["ready"], "Popup oracle accepted the wrong destination URL")
            record["evidence"] = str(log.relative_to(self.root))
            return record
        except Exception as error:
            record["error"] = str(error)
            raise
        finally:
            failed = sys.exc_info()[0] is not None
            try:
                self._close_popup_target(browser_session, context_id, record)
            except Exception as error:
                record["cleanup_error"] = str(error)
                if not failed:
                    raise
            finally:
                log.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def modified_links(self, page, context):
        log = self.evidence / "modified-link-transport.json"
        record = {"required_samples": 5, "execution": "consecutive operations in the same page and context",
                  "oracle_controls_first": True, "cleanup_errors": [], "detached_sessions": [],
                  "transport_events": str(log.relative_to(self.root)),
                  "transport_limit": "Playwright 1.62.0 has no public timeout for outer CDP sends; late replies fail the deadline check"}
        source_session = browser_session = None
        try:
            source_session = context.new_cdp_session(page)
            source = source_session.send("Target.getTargetInfo")["targetInfo"]
            record["source_target"] = source
            context_id = source.get("browserContextId")
            require(isinstance(context_id, str) and context_id and source.get("type") == "page" and
                    source.get("subtype", "") == "", "Cannot identify the original page's browser context")
            browser_session = self.browser.new_browser_cdp_session()
            record["oracle_controls"] = self._popup_oracle_controls(context, browser_session, context_id)
            record["samples"] = []
            for sample in range(1, 6):
                record["samples"].append(self._modified_links_once(page, context, sample, browser_session, context_id))
            return record
        except Exception as error:
            record["error"] = str(error)
            raise
        finally:
            failed = sys.exc_info()[0] is not None
            for name, session in (("browser", browser_session), ("source", source_session)):
                if session is not None:
                    try:
                        session.detach()
                        record["detached_sessions"].append(name)
                    except Exception as error:
                        record["cleanup_errors"].append(name + ": " + str(error))
            try:
                log.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except Exception:
                if not failed:
                    raise
            if not failed:
                require(not record["cleanup_errors"], "Popup session cleanup failed: " + repr(record["cleanup_errors"]))

    def _modified_links_once(self, page, context, sample, browser_session, context_id):
        page.goto(self.url())
        page.locator("#criteria-search").fill("AC-001")
        original = page.url
        started, popups, playwright_pages = time.monotonic(), [], []
        expected_url = self.url(fragment="#criteria")
        log = self.evidence / ("modified-link-events-%02d.json" % sample)

        def watch(popup):
            trace = {"expected_url_when_reported": expected_url, "created_url": popup.url, "events": []}
            playwright_pages.append((popup, trace))
            def event(kind, **values):
                trace["events"].append({"event": kind, "seconds": round(time.monotonic() - started, 6), **values})
            popup.on("framenavigated", lambda frame: event("navigation", url=frame.url)
                     if frame == popup.main_frame else None)
            popup.on("domcontentloaded", lambda *_args: event("domcontentloaded", url=popup.url))
            popup.on("load", lambda *_args: event("load", url=popup.url))
            popup.on("console", lambda message: event("console", type=message.type, text=message.text)
                     if message.type in ("error", "warning") else None)
            popup.on("pageerror", lambda error: event("pageerror", error=str(error)))
            popup.on("requestfailed", lambda request: event("requestfailed", url=request.url,
                     resource_type=request.resource_type, failure=request.failure))
            popup.on("response", lambda response: event("document_response", url=response.url, status=response.status)
                     if response.request.is_navigation_request() else None)

        def open_popup(link, target_url, image=False):
            trace = {"expected_url": target_url, "observations": []}
            popups.append(trace)
            try:
                trace["targets_before"] = self._popup_targets(browser_session, context_id)
                deadline = time.monotonic() + 30
                trace["click_commands"] = 1
                link.click(modifiers=["Control"])
                self._find_popup_target(browser_session, context_id, trace, deadline)
                runtime = lambda params, limit: self._popup_runtime(browser_session, context_id, trace, params, limit)
                deadline = time.monotonic() + 8
                for phase in (("loaded", "visible") if image else ("loaded",)):
                    if phase == "visible":
                        deadline = time.monotonic() + 5
                    while True:
                        try:
                            state = self._popup_observation(runtime, target_url, deadline)
                        except PopupContextPending as error:
                            require(phase == "loaded" and time.monotonic() <= deadline,
                                    "Default execution context unavailable outside the load deadline")
                            trace["observations"].append({"phase": phase, "ready": False,
                                                         "seconds": round(time.monotonic() - started, 6),
                                                         "protocol_error": error.args[0],
                                                         "target_id": trace["target"]["targetId"]})
                            time.sleep(min(0.05, max(0, deadline - time.monotonic())))
                            continue
                        state.update(phase=phase, seconds=round(time.monotonic() - started, 6),
                                     playwright_urls=[item.url for item, _trace in playwright_pages if not item.is_closed()])
                        trace["observations"].append(state)
                        if phase == "visible" and state["ready"]:
                            require(state["target_count"] <= 1, "Modified image target is not unique")
                        if state["ready"] and (phase == "loaded" or state["visible"]):
                            trace[phase] = state
                            break
                        time.sleep(min(0.05, max(0, deadline - time.monotonic())))
                return state
            except Exception as error:
                trace["observation_error"] = str(error)
                raise
            finally:
                failed = sys.exc_info()[0] is not None
                try:
                    self._close_popup_target(browser_session, context_id, trace)
                except Exception as error:
                    trace["cleanup_error"] = str(error)
                    if not failed:
                        raise

        context.on("page", watch)
        try:
            # Page events and cached frame URLs can both lag the real tab.
            # Identify each Ctrl-click's target through the browser protocol.
            state = open_popup(page.locator('.tally a[data-vf="Failed"]'), expected_url)
            require(urlparse(state["url"]).fragment == "criteria", "Modified criterion link did not open its native target")
            require(page.url == original and self.visible_ids(page) == ["AC-001"], "Modified link changed the original report")
            expected_url = self.url(fragment="#lb-ART-006")
            open_popup(page.locator('#AC-001 a[href="#lb-ART-006"]').first, expected_url, image=True)
            require(not page.locator(".lb:visible").count(), "Modified image link opened a modal in the original tab")
            self.expect(page.locator("#criteria-search")).to_have_value("AC-001")
            return {"sample": sample, "control_click_criterion": "new tab", "control_click_image": "new tab", "original_view_retained": True,
                    "popup_events": str(log.relative_to(self.root))}
        finally:
            context.remove_listener("page", watch)
            for popup, trace in playwright_pages:
                trace.update(final_url=popup.url, closed=popup.is_closed())
            log.write_text(json.dumps({"sample": sample, "required_samples": 5,
                                       "browser_context_id": context_id,
                                       "original_url": original, "final_original_url": page.url,
                                       "popups": popups, "playwright_page_events": [trace for _, trace in playwright_pages]},
                                      ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")

    def baseline_observations(self, page, _context):
        """Observe old behavior without treating a historical defect as a gate."""
        from playwright.sync_api import TimeoutError as BrowserTimeoutError
        detail = {"classification": "observations only; baseline behavior is not an acceptance gate"}
        page.goto(self.url(version="before"))
        query = page.locator('[data-search="criteria"]')
        if query.count():
            query.fill("AC-004")
            detail["search"] = {"query": query.input_value(), "visible": self.visible_ids(page)}
            page.reload()
            detail["after_reload"] = {"query": query.input_value(), "visible": self.visible_ids(page)}
            query.fill("")
        sort = page.locator("table.sortable").first.locator("th .sort")
        detail["sort_cycle"] = []
        if sort.count() > 1:
            for _ in range(3):
                sort.nth(1).press("Enter")
                detail["sort_cycle"].append(self.visible_ids(page))
        page.goto(self.url(version="before", fragment="#AC-001"))
        opener = page.locator('#AC-001 a[href="#lb-ART-006"]').first
        if opener.count():
            opener.scroll_into_view_if_needed()
            start = page.evaluate("({url:location.href,scroll:scrollY})")
            opener.press("Enter")
            detail["lightbox_visible"] = page.locator("#lb-ART-006").is_visible()
            page.keyboard.press("Escape")
            end = page.evaluate("({url:location.href,scroll:scrollY,focus:document.activeElement.getAttribute('href')})")
            detail["lightbox_close"] = {"before": start, "after": end, "opener_focused": opener.evaluate("e=>document.activeElement===e")}
        page.set_viewport_size({"width": 390, "height": 900})
        page.goto(self.url("long-many-ja", version="before"))
        detail["mobile_navigation"] = {"individual_links": page.locator(".side a.cl").count(),
                                       "visible_individual_links": page.locator(".side a.cl:visible").count(),
                                       "native_jump_select": page.locator("select[data-jump]:visible").count(),
                                       "layout": self.structure(page)}
        page.goto(self.url(page="progress.html", version="before"))
        detail["progress"] = {"pause_buttons": page.locator("#progress-toggle:visible").count(),
                              "manual_buttons": page.locator("#progress-refresh:visible").count(),
                              "meta_refresh": page.locator('meta[http-equiv="refresh"]').get_attribute("content")
                              if page.locator('meta[http-equiv="refresh"]').count() else None}
        try:
            page.wait_for_event("framenavigated", timeout=6500)
            detail["progress"]["navigation_within_6_5_seconds"] = True
        except BrowserTimeoutError:
            detail["progress"]["navigation_within_6_5_seconds"] = False
        # Re-evaluate both historical fixtures with the same corrected oracle
        # and fresh contexts. Keep a historical failure visible without making
        # it a gate for the current renderer.
        for name, width, action in (
                ("file_reading_contract", 390, lambda p, c: self.progress_file(p, c, version="before")),
                ("video_contract", 1440, lambda p, c: self.media(p, c, version="before"))):
            context = self.browser.new_context(viewport={"width": width, "height": 900},
                                               color_scheme="light", reduced_motion="reduce")
            candidate = context.new_page()
            candidate.set_default_timeout(8000)
            errors = []
            candidate.on("pageerror", lambda error: errors.append(str(error)))
            try:
                observed = action(candidate, context)
                require(not errors, "Uncaught page errors: " + repr(errors))
                detail[name] = {"status": "passed", "detail": observed}
            except Exception as error:
                detail[name] = {"status": "failed", "error": str(error), "page_errors": errors}
            finally:
                context.close()
        return detail

    def flows(self, page, _context):
        page.goto(self.url("flows-ja", "screen-transitions.html"))
        page.locator('[data-flow-device="mobile"]').click()
        self.expect(page.locator('[data-flow-device-panel="mobile"]')).to_be_visible()
        self.expect(page.locator('[data-flow-device-panel="desktop"]')).not_to_be_visible()
        button = page.locator('[data-flow-device-panel="mobile"] [data-flow-save]').first
        with page.expect_download() as event:
            button.click()
        download = event.value
        path = self.evidence / download.suggested_filename
        download.save_as(str(path))
        text = path.read_text(encoding="utf-8")
        require("<svg" in text and "data:image/png;base64," in text, "Saved diagram lost its image or SVG contents")
        page.locator('[data-flow-device="desktop"]').press("Enter")
        self.expect(page.locator('[data-flow-device-panel="desktop"]')).to_be_visible()
        source = page.locator("pre.sc-source:visible").first
        require(source.evaluate("e=>e.scrollWidth>e.clientWidth"), "Wide diagram source was lost or wrapped away")
        source.focus()
        self.expect(source).to_be_focused()
        page.keyboard.press("ArrowRight")
        source_scroll = observe_until(lambda: source.evaluate("e=>e.scrollLeft"), lambda value: value > 0,
                                      "Keyboard input did not scroll the diagram source")
        require(page.evaluate("scrollX") == 0, "Diagram source scrolling moved the page sideways")
        page.goto(self.url("flows-ja"))
        with page.expect_download() as event:
            page.locator('a[download="screen-transitions.html"]').click()
        event.value.save_as(str(self.evidence / "screen-transitions.html"))
        return {"device_switches": ["mobile", "desktop"], "svg_download": path.name, "html_download": True,
                "source_keyboard_scroll": source_scroll, "page_horizontal_scroll": 0}

    def media(self, page, _context, version="after"):
        page.goto(self.url("complete-ja", version=version, fragment="#AC-001"))
        page.locator('[data-act="expand"]').click()
        video = page.locator("video").first
        video.scroll_into_view_if_needed()
        self.expect(video).to_be_visible()
        # Native media controls support keyboard play/pause and seeking. Focus
        # the player, then operate it; observe its real decoder and currentTime.
        video.focus()
        page.keyboard.press("Space")
        played = observe_until(lambda: video.evaluate("v=>v.currentTime"), lambda value: value > 0.1,
                               "The video did not advance after keyboard play")
        page.keyboard.press("Space")
        observe_until(lambda: video.evaluate("v=>v.paused"), lambda value: value is True,
                      "The video did not pause after keyboard input")
        duration = video.evaluate("v=>v.duration")
        require(duration > 2, "Synthetic recorded media did not decode as a real video")
        return {"decoded_duration": duration, "played_current_time": played, "keyboard_play_pause": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    args = parser.parse_args()
    root = args.reports.resolve()
    from playwright.sync_api import expect, sync_playwright
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = "http://127.0.0.1:%d" % server.server_port
    review = None
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            review = Review(root, browser, origin, expect)
            review.save()
            for width in WIDTHS:
                for theme in ("light", "dark"):
                    review.run("layout-%d-%s" % (width, theme),
                               lambda p, c, w=width, t=theme: review.layouts(p, c, w, t), width, theme)
            for width in (1440, 390):
                for theme in ("light", "dark"):
                    review.run("comparisons-%d-%s" % (width, theme),
                               lambda p, c, w=width, t=theme: review.comparisons(p, c, w, t), width, theme)
            review.run("comparisons-720-light", lambda p, c: review.comparisons(p, c, 720, "light"), width=720)
            review.run("before-interaction-observations", review.baseline_observations)
            review.run("D01-D03-search-keyboard-filter", review.search)
            review.run("D04-D05-sort-desktop", review.sorting)
            review.run("D04-D05-sort-mobile", lambda p, c: review.sorting(p, c, True), width=390)
            review.run("D06-D10-evidence-independent-reset", review.evidence_filters, width=390)
            review.run("D07-D08-reload-back-restoration", review.restoration)
            review.run("D07-malformed-storage", review.malformed_storage)
            review.run("D07-denied-storage", review.storage_denied,
                       init="Object.defineProperty(window,'sessionStorage',{get(){throw new DOMException('Denied','SecurityError')}});")
            review.run("D09-deep-links", review.deep_links)
            review.run("D11-D12-lightbox-keyboard-history", review.lightbox)
            review.run("D11-lightbox-touch", lambda p, c: review.lightbox(p, c, True), width=390, touch=True)
            review.run("D13-D14-mobile-navigation-data", review.mobile_navigation, width=320)
            review.run("documents-and-summary-round-trip", review.documents, width=390)
            review.run("D15-browser-print", review.printing)
            review.run("D16-clipboard-success", review.copy_feedback)
            review.run("D16-clipboard-rejection", lambda p, c: review.copy_feedback(p, c, True),
                       init="Object.defineProperty(navigator,'clipboard',{value:{writeText(){return Promise.reject(new Error('Permission denied'));}}});")
            review.run("D17-honest-empty-missing-excluded", review.state_pages)
            review.run("D18-no-javascript", review.no_javascript, width=390, javascript=False)
            review.run("progress-pause-error-retry-results", review.progress_controls)
            review.run("progress-focus-and-context", review.progress_focus)
            review.run("progress-file-reload-controls", review.progress_file, width=390)
            review.run("progress-file-storage-denied", lambda p, c: review.progress_file(p, c, True), width=390,
                       init="Object.defineProperty(window,'sessionStorage',{get(){throw new DOMException('Denied','SecurityError')}});")
            review.run("D19-theme-and-reduced-motion", review.theme_motion)
            review.run("D13-responsive-tab-order-reflow", review.responsive_keyboard)
            review.run("D20-modified-links", review.modified_links)
            review.run("flow-device-downloads", review.flows, width=390)
            review.run("recorded-video-playback", review.media)
            failed = sum(check["status"] == "failed" for check in review.checks)
            browser.close()
            print("Browser checks: %d passed, %d failed; evidence: %s" %
                  (len(review.checks) - failed, failed, root / "browser-observations.json"))
            return 1 if failed else 0
    except Exception:
        (root / "browser-startup-error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
    finally:
        if review:
            review.save()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    sys.exit(main())
