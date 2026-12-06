"""Contract-level grading independent of production functions and exception classes."""
import hashlib
import json
import re


def rejection(observation, hint):
    errors = []
    code = observation["returncode"]
    stdout, stderr = observation["stdout"], observation["stderr"]
    diagnostic = stdout + "\n" + stderr
    if code <= 0:
        errors.append("malformed input did not produce a normal nonzero exit")
    if "Traceback (most recent call last)" in diagnostic:
        errors.append("unhandled Python exception reached the user")
    if not diagnostic.strip() or not re.search(hint, diagnostic, re.I):
        errors.append("rejection lacks a relevant explanation")
    if re.search(r"(?m)^merged \d+ fragment|would merge into|\"ok\"\s*:\s*true", stdout):
        errors.append("rejected input was reported as successful")
    if observation.get("timed_out"):
        errors.append("CLI did not terminate within its time limit")
    if observation.get("before") != observation.get("after"):
        errors.append("existing record or evidence changed during rejection")
    return errors


def acceptance(observation, unchanged=False, expected_record=None):
    errors = []
    if observation["returncode"] != 0 or observation.get("timed_out"):
        errors.append("valid input was refused or failed to complete")
    if "Traceback (most recent call last)" in observation["stdout"] + observation["stderr"]:
        errors.append("valid input raised an unhandled exception")
    if unchanged and observation.get("before") != observation.get("after"):
        errors.append("dry run changed an existing record or evidence")
    if expected_record is not None and observation.get("record") != expected_record:
        errors.append("successful merge did not commit the expected record")
    if observation.get("evidence_before") != observation.get("evidence_after"):
        errors.append("merge changed existing evidence")
    return errors


def capture_rejection(observation, command_executed):
    # Preflight may create empty destination directories while checking them.
    # Existing bytes and symlinks must remain, and the test must never execute.
    observed = dict(observation)
    for key in ("before", "after"):
        observed[key] = {name: value for name, value in observed[key].items() if value != ["directory"]}
    errors = rejection(observed, "evidence|symlink|register|directory|write|artifact|unreadable|refused")
    if command_executed:
        errors.append("test command ran despite a known evidence persistence obstruction")
    return errors


def gate(observation, expected, gate_ok, record_bytes):
    errors = []
    if observation.get("timed_out") or "Traceback (most recent call last)" in observation["stdout"] + observation["stderr"]:
        return ["valid record was not judged normally"]
    try:
        report = json.loads(observation["stdout"])
    except (ValueError, TypeError):
        return ["valid record did not produce the gate JSON object"]
    if not isinstance(report, dict):
        return ["gate output is not an object"]
    if report.get("format") != "feature-verify-gate/1":
        errors.append("gate output format changed")
    if report.get("record_sha256") != hashlib.sha256(record_bytes).hexdigest():
        errors.append("gate did not identify the bytes it judged")
    if type(report.get("ok")) is not bool or observation["returncode"] != (0 if report.get("ok") else 1):
        errors.append("gate exit code disagrees with its decision")
    if gate_ok is not None and report.get("ok") != gate_ok:
        errors.append("gate decision changed for valid evidence")
    actual = {}
    try:
        for criterion in report["criteria"]:
            actual[criterion["id"]] = [criterion["computed"], criterion["effective"],
                                       {name: level["status"] for name, level in criterion["levels"].items()}]
    except (KeyError, TypeError, AttributeError):
        errors.append("gate criterion results have an invalid shape")
    if actual != expected:
        errors.append("computed, effective, or level verdict changed")
    if observation.get("before") != observation.get("after"):
        errors.append("gate changed an existing record or evidence")
    return errors


def rendering(observation, pages, digest):
    errors = acceptance(observation)
    for name in ("dashboard.html", "summary.html", "test-specification.html", "test-procedure.html", "test-report.html"):
        value = pages.get(name, "")
        if not value:
            errors.append(f"renderer omitted {name}")
        elif f'content="sha256:{digest}"' not in value:
            errors.append(f"renderer did not stamp {name} with the judged record digest")
    if observation.get("before") != observation.get("after"):
        errors.append("renderer changed an existing record or evidence")
    return errors
