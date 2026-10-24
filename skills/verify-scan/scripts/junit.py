"""Parse captured JUnit bytes identically during capture and evidence evaluation."""
import xml.etree.ElementTree as ET

from vrecord import RecordError


FAILURE_TAGS = ("failure", "error", "rerunFailure", "rerunError", "flakyFailure", "flakyError")


def local_name(tag):
    return tag.rsplit("}", 1)[-1]


def parse_junit(path):
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError, ValueError, LookupError) as exc:  # LookupError: unknown encoding
        raise RecordError(f"{path}: not readable JUnit XML ({exc})") from exc
    if local_name(root.tag) not in ("testsuite", "testsuites"):
        raise RecordError(f"{path}: not readable JUnit XML (expected testsuite or testsuites)")
    cases = []
    for suite, case in testcases(root):
        if not case.get("name", "").strip():
            raise RecordError(f"{path}: not readable JUnit XML (testcase has no name)")
        tags = {local_name(child.tag) for child in case}
        # GoogleTest emits disabled cases without a skipped child: they never ran.
        skipped = ("skipped" in tags or case.get("status") == "notrun"
                   or case.get("result") in ("suppressed", "skipped"))
        # Surefire's flakyFailure/flakyError: failed, then passed on a rerun, so the build passed.
        status = ("failed" if tags & {"failure", "rerunFailure"}
                  else "error" if tags & {"error", "rerunError"}
                  else "flaky" if tags & {"flakyFailure", "flakyError"}
                  else "skipped" if skipped else "passed")
        entry = {"name": case.get("name"), "classname": case.get("classname", ""), "status": status}
        if status != "passed" and status != "skipped":
            # Why it failed, so a reader can tell an assertion from a missing symbol or a crash.
            detail = next((child for child in case if local_name(child.tag) in FAILURE_TAGS), None)
            message = (detail.get("message") or detail.get("type") or (detail.text or "")) if detail is not None else ""
            message = " ".join(message.split())[:200]
            if message:
                entry["message"] = message
        # A blank attribute names nothing; kept, it would fail validation after the run.
        if (case.get("file") or "").strip():
            entry["file"] = case.get("file")
        hostname = suite.get("hostname", "") if suite is not None else ""
        entry["_suite"] = hostname if hostname.strip() else ""
        cases.append(entry)
    # Playwright repeats each case once per project and names the project only in the enclosing
    # testsuite's hostname: it is the case's `project` where the case would otherwise be ambiguous,
    # and its `suite` otherwise, so a run of one project still tells chromium from firefox.
    seen = {}
    for entry in cases:
        key = (entry["classname"], entry["name"], entry.get("file", ""))
        seen[key] = seen.get(key, 0) + 1
    for entry in cases:
        suite = entry.pop("_suite")
        if suite and seen[(entry["classname"], entry["name"], entry.get("file", ""))] > 1:
            entry["project"] = suite
        elif suite:
            entry["suite"] = suite
    counts = {status: sum(case["status"] == status for case in cases)
              for status in ("passed", "failed", "error", "skipped", "flaky")}
    results = {"tests": len(cases), "passed": counts["passed"], "failures": counts["failed"],
               "errors": counts["error"], "skipped": counts["skipped"], "cases": cases}
    if counts["flaky"]:
        results["flaky"] = counts["flaky"]
    return results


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
