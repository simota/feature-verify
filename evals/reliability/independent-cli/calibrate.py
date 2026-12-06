#!/usr/bin/env python3
"""Calibrate the scorer against predetermined right and wrong observations."""
import copy
import hashlib
import json
from pathlib import Path

import grading

ROOT = Path(__file__).resolve().parent


def main():
    outcomes = []
    def check(label, got, expect_accept):
        outcomes.append({"label": label, "expected_accept": expect_accept, "accepted": not got,
                         "calibration_passed": (not got) == expect_accept, "errors": got})
    obs = {"returncode": 2, "stdout": "", "stderr": "refused: meta.profile.requires must be a list of strings\n",
           "before": {"record": "original", "evidence": "kept"}, "after": {"record": "original", "evidence": "kept"},
           "evidence_before": "kept", "evidence_after": "kept", "record": {"next_steps": ["committed"]}}
    check("good explanatory rejection", grading.rejection(obs, "profile|requires"), True)
    for explanation in ("refused: AC-002: levels must be unique members of the allowed levels",
                        "refused: AC-002: proof must be true/false",
                        "refused: AC-001: matches must be true/false"):
        check("good rejection uses a schema field rather than a generic error word",
              grading.rejection({**obs, "stderr": explanation}, "levels|proof|matches|AC-[0-9]+"), True)
    for label, changes in [
            ("wrong success code", {"returncode": 0}),
            ("wrong killed process", {"returncode": -9}),
            ("wrong unhandled exception", {"stderr": "Traceback (most recent call last):\nTypeError: profile\n"}),
            ("wrong silence", {"stderr": ""}),
            ("wrong unrelated explanation", {"stderr": "no results"}),
            ("wrong misleading success", {"stdout": "merged 1 fragment(s) into output\n"}),
            ("wrong mutation", {"after": {"record": "changed", "evidence": "kept"}}),
            ("wrong evidence loss", {"after": {"record": "original"}}),
            ("wrong timeout", {"timed_out": True})]:
        check(label, grading.rejection({**obs, **changes}, "profile|requires"), False)
    accepted = {**obs, "returncode": 0, "stderr": "", "stdout": "merged 1 fragment(s) into output\n"}
    check("good valid merge", grading.acceptance(accepted, expected_record={"next_steps": ["committed"]}), True)
    check("good no-op preview", grading.acceptance(accepted, unchanged=True), True)
    check("wrong valid input rejected", grading.acceptance({**accepted, "returncode": 1}), False)
    check("wrong write in preview", grading.acceptance({**accepted, "after": {"record": "changed"}}, unchanged=True), False)
    check("wrong success with no commit", grading.acceptance({**accepted, "record": {}}, expected_record={"next_steps": ["committed"]}), False)
    check("wrong evidence overwritten", grading.acceptance({**accepted, "evidence_after": "changed"}), False)
    raw = b'{"schema_version":1}\n'
    report = {"format": "feature-verify-gate/1", "ok": True, "record_sha256": hashlib.sha256(raw).hexdigest(),
              "criteria": [{"id": "AC-001", "computed": "Verified", "effective": "Partial",
                            "levels": {"unit": {"status": "ok"}}}]}
    expected = {"AC-001": ["Verified", "Partial", {"unit": "ok"}]}
    observed = {**accepted, "stdout": json.dumps(report)}
    check("good valid evidence gate", grading.gate(observed, expected, True, raw), True)
    for label, update in [("wrong erased cautious verdict", {"criteria": [{"id": "AC-001", "computed": "Verified", "effective": "Verified", "levels": {"unit": {"status": "ok"}}}]}),
                          ("wrong record digest", {"record_sha256": "0" * 64}),
                          ("wrong gate decision", {"ok": False}),
                          ("wrong omitted criterion", {"criteria": []}),
                          ("wrong format", {"format": "different/1"})]:
        check(label, grading.gate({**observed, "stdout": json.dumps({**report, **update})}, expected, True, raw), False)
    check("wrong gate malformed JSON", grading.gate({**observed, "stdout": "failure"}, expected, True, raw), False)
    digest = hashlib.sha256(raw).hexdigest()
    pages = {name: f'<html><meta name="feature-verify-source" content="sha256:{digest}"></html>'
             for name in ("dashboard.html", "summary.html", "test-specification.html", "test-procedure.html", "test-report.html")}
    check("good rendering", grading.rendering(accepted, pages, digest), True)
    check("wrong omitted render outputs", grading.rendering(accepted, {}, digest), False)
    check("wrong stale rendered source", grading.rendering(accepted, pages, "0" * 64), False)
    check("wrong render failure", grading.rendering({**accepted, "returncode": 2}, pages, digest), False)
    refusal = {**obs, "stderr": "refused: evidence directory cannot be written"}
    check("good capture refused before execution", grading.capture_rejection(refusal, False), True)
    check("wrong late capture refusal after execution", grading.capture_rejection(refusal, True), False)
    report = {"total": len(outcomes), "passed": sum(item["calibration_passed"] for item in outcomes),
              "observations": outcomes}
    (ROOT / "calibration.json").write_text(json.dumps(report, ensure_ascii=True, indent=2) + "\n")
    print(json.dumps({"total": report["total"], "passed": report["passed"]}))
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
