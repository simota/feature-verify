"""Parse captured JUnit bytes identically during capture and evidence evaluation."""
import re
import xml.etree.ElementTree as ET

from vrecord import RecordError


NONPASSING_TAGS_BY_STATUS = {
    "failed": frozenset(("failure", "rerunFailure")),
    "error": frozenset(("error", "rerunError")),
    "flaky": frozenset(("flakyFailure", "flakyError")),
}
LEGACY_FAILURE_TAGS = frozenset().union(*NONPASSING_TAGS_BY_STATUS.values())
NO_TAGS = frozenset()
OUTPUT_TAGS = frozenset(("system-out", "system-err"))
# Playwright's JUnit reporter and Jenkins' JUnit Attachments plugin name each file a test attached
# on its own line of the case's output: `[[ATTACHMENT|test-results/cart-total/test-finished-1.png]]`.
ATTACHMENT = re.compile(r"\[\[ATTACHMENT\|([^\]\r\n]+)\]\]")
MAX_ATTACHMENTS = 64


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def parse_junit(path, *, legacy_failure_detail=False):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError, ValueError, LookupError) as exc:  # LookupError: unknown encoding
        raise RecordError(f"{path}: not readable JUnit XML ({exc})") from exc
    if local_name(root.tag) not in ("testsuite", "testsuites"):
        raise RecordError(f"{path}: not readable JUnit XML (expected testsuite or testsuites)")
    # One pass per case of every captured run, on every evaluation: read each attribute once and
    # count while parsing. Entries keep their key order (the record stores them as parsed).
    cases, seen = [], {}
    counts = dict.fromkeys(("passed", "failed", "error", "skipped", "flaky"), 0)
    for suite, case in testcases(root):
        get = case.get
        name = get("name", "")
        if not name.strip():
            raise RecordError(f"{path}: not readable JUnit XML (testcase has no name)")
        # Most passing cases have no children: skip building an empty set for them.
        tags = {local_name(child.tag) for child in case} if len(case) else NO_TAGS
        # GoogleTest emits disabled cases without a skipped child: they never ran.
        skipped = ("skipped" in tags or get("status") == "notrun"
                   or get("result") in ("suppressed", "skipped"))
        # Surefire's flakyFailure/flakyError: failed, then passed on a rerun, so the build passed.
        status = "skipped" if skipped else "passed"
        if tags:
            status = next((outcome for outcome, matching in NONPASSING_TAGS_BY_STATUS.items()
                           if tags & matching), status)
        classname = get("classname", "")
        entry = {"name": name, "classname": classname, "status": status}
        if status in NONPASSING_TAGS_BY_STATUS:
            # Match the verdict's tag, not a different outcome earlier in the XML.
            detail_tags = (LEGACY_FAILURE_TAGS if legacy_failure_detail
                           else NONPASSING_TAGS_BY_STATUS[status])
            detail = next(child for child in case if local_name(child.tag) in detail_tags)
            message = detail.get("message") or detail.get("type") or (detail.text or "")
            message = " ".join(message.split())[:200]
            if message:
                entry["message"] = message
        # A blank attribute names nothing; kept, it would fail validation after the run.
        if tags & OUTPUT_TAGS:
            named = attachments(case)
            if named:
                entry["attachments"] = named
        file = get("file")
        if file and file.strip():
            entry["file"] = file
        else:
            file = ""
        hostname = suite.get("hostname", "") if suite is not None else ""
        entry["_suite"] = hostname if hostname.strip() else ""
        key = (classname, name, file)
        seen[key] = seen.get(key, 0) + 1
        counts[status] += 1
        cases.append(entry)
    # Playwright repeats each case once per project and names the project only in the enclosing
    # testsuite's hostname: it is the case's `project` where the case would otherwise be ambiguous,
    # and its `suite` otherwise, so a run of one project still tells chromium from firefox.
    for entry in cases:
        suite = entry.pop("_suite")
        if suite and seen[(entry["classname"], entry["name"], entry.get("file", ""))] > 1:
            entry["project"] = suite
        elif suite:
            entry["suite"] = suite
    results = {"tests": len(cases), "passed": counts["passed"], "failures": counts["failed"],
               "errors": counts["error"], "skipped": counts["skipped"], "cases": cases}
    if counts["flaky"]:
        results["flaky"] = counts["flaky"]
    return results


def attachments(case):
    """The distinct paths a case's own output names as attachments, in order. Only names: whether
    one is a file this run collected is decided against the run's artifacts (vrecord.produced_by)."""
    named = []
    for child in case:
        if local_name(child.tag) in OUTPUT_TAGS and child.text:
            for match in ATTACHMENT.finditer(child.text):
                path = match.group(1).strip()
                if path and path not in named:
                    named.append(path)
                    if len(named) == MAX_ATTACHMENTS:
                        return named
    return named


def testcases(root):
    """Each testcase with its nearest enclosing testsuite, in document order (iterative: deep
    nesting must not exhaust the recursion limit)."""
    stack = [(root, None)]
    while stack:
        element, suite = stack.pop()
        if local_name(element.tag) == "testcase":
            yield suite, element
            continue
        suite = element if local_name(element.tag) == "testsuite" else suite
        stack.extend((child, suite) for child in reversed(list(element)))
