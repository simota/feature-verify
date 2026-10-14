"""Parse captured JUnit bytes identically during capture and evidence evaluation."""
import xml.etree.ElementTree as ET

from vrecord import RecordError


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
    for case in root.iter():
        if local_name(case.tag) != "testcase":
            continue
        if not case.get("name", "").strip():
            raise RecordError(f"{path}: not readable JUnit XML (testcase has no name)")
        tags = {local_name(child.tag) for child in case}
        status = ("failed" if tags & {"failure", "flakyFailure", "rerunFailure"}
                  else "error" if tags & {"error", "flakyError", "rerunError"}
                  else "skipped" if "skipped" in tags else "passed")
        entry = {"name": case.get("name"), "classname": case.get("classname", ""), "status": status}
        if case.get("file"):
            entry["file"] = case.get("file")
        cases.append(entry)
    counts = {status: sum(case["status"] == status for case in cases)
              for status in ("passed", "failed", "error", "skipped")}
    return {"tests": len(cases), "passed": counts["passed"], "failures": counts["failed"],
            "errors": counts["error"], "skipped": counts["skipped"], "cases": cases}
