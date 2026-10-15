"""Shape validation shared by fragment writers and all record readers.

Evidence references are checked by the evaluator, not by this module: a missing
artifact is a reportable evidence gap rather than an unreadable JSON document.
"""
import math
from pathlib import PurePosixPath
import re

from vrecord import (ARTIFACT_KINDS, AUTOMATED_LEVELS, COMMIT_KEYS, CRITERION_ID, LEVELS,
                     OBSERVED_LEVELS, RUN_LABELS, STATES, VERDICTS, RecordError, expectation_key, observation_key)

CRITERION_KEYS = {"id", "statement", "source", "levels", "checks", "observations", "expected",
                  "verdict", "rationale"}
CHECK_KEYS = {"run", "test", "level", "proof"}
OBSERVATION_KEYS = {"artifact", "level", "state", "expected", "observed", "matches", "reviewer"}
EXPECTATION_KEYS = {expectation_key(level, state) for level in OBSERVED_LEVELS for state in STATES}
LIST_SECTIONS = ("limitations", "decisions", "next_steps")


def require(condition, message):
    if not condition:
        raise RecordError(message)


def text(value, where, empty=False):
    require(isinstance(value, str) and (empty or bool(value.strip())), f"{where}: expected a string")


def object_value(value, where):
    require(isinstance(value, dict), f"{where}: expected an object")


def list_value(value, where):
    require(isinstance(value, list), f"{where}: expected a list")


def identifier(value, prefix, where):
    text(value, where)
    require(re.fullmatch(prefix + r"-[0-9]{3,}", value) is not None, f"{where}: invalid {prefix} ID")


def string_list(value, where):
    list_value(value, where)
    for item in value:
        text(item, where)


def artifact_path(value):
    text(value, "artifact.path")
    path = PurePosixPath(value)
    require(not path.is_absolute() and len(path.parts) >= 3 and path.parts[0] == "evidence"
            and ".." not in path.parts and "\\" not in value and "\x00" not in value
            and path.as_posix() == value,
            "artifact.path: expected a relative path inside evidence/")
    return path


def validate_criterion(criterion, partial=False):
    object_value(criterion, "criterion")
    cid = criterion.get("id")
    require(isinstance(cid, str) and CRITERION_ID.fullmatch(cid) is not None,
            "criterion id must look like AC-001")
    require(not set(criterion) - CRITERION_KEYS, f"{cid}: unknown criterion keys")
    for key in ("statement", "source", "rationale"):
        if key in criterion:
            text(criterion[key], f"{cid}.{key}")
    levels = criterion.get("levels", [])
    string_list(levels, f"{cid}.levels")
    require(all(level in LEVELS for level in levels) and len(levels) == len(set(levels)),
            f"{cid}: levels must be unique members of {LEVELS}")
    if "verdict" in criterion:
        require(criterion["verdict"] in VERDICTS, f"{cid}: invalid verdict")
    expected = criterion.get("expected", {})
    object_value(expected, f"{cid}.expected")
    require(not set(expected) - EXPECTATION_KEYS, f"{cid}: invalid expectation level (one of {sorted(EXPECTATION_KEYS)})")
    for value in expected.values():
        text(value, f"{cid}.expected")
    for section, allowed, required, choices in (
            ("checks", CHECK_KEYS, {"run", "test", "level"}, AUTOMATED_LEVELS),
            ("observations", OBSERVATION_KEYS,
             {"artifact", "level", "expected", "observed", "matches"}, OBSERVED_LEVELS)):
        items = criterion.get(section, [])
        list_value(items, f"{cid}.{section}")
        for item in items:
            object_value(item, f"{cid}.{section} item")
            require(required <= set(item) and not set(item) - allowed,
                    f"{cid}.{section}: invalid keys; required {sorted(required)}")
            require(item["level"] in choices, f"{cid}.{section}: invalid level")
            if not partial:
                require(item["level"] in levels, f"{cid}: evidence level must be listed in levels")
            if section == "checks":
                identifier(item["run"], "RUN", f"{cid}.check.run")
                text(item["test"], f"{cid}.check.test")
                require("proof" not in item or type(item["proof"]) is bool,
                        f"{cid}: proof must be true/false")
            else:
                identifier(item["artifact"], "ART", f"{cid}.observation.artifact")
                for key in ("expected", "observed", "reviewer"):
                    if key in item:
                        text(item[key], f"{cid}.observation.{key}")
                require(type(item["matches"]) is bool, f"{cid}: matches must be true/false")
                require(item.get("state", "after") in STATES, f"{cid}: observation state must be one of {STATES}")
                if not partial:
                    require(expected.get(observation_key(item)) == item["expected"],
                            f"{cid}: observation must repeat the recorded expected text")


def validate_meta(meta, partial=False):
    object_value(meta, "meta")
    if not partial:
        require({"head", "repo", "feature"} <= set(meta), "meta: missing head, repo or feature")
    for key in COMMIT_KEYS:
        if key in meta:
            require(isinstance(meta[key], str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", meta[key]),
                    f"meta.{key}: expected a full commit SHA")
    for key in ("repo", "feature", "created", "assessor"):
        if key in meta:
            text(meta[key], f"meta.{key}", empty=key == "assessor")
    require(meta.get("lang", "ja") in ("ja", "en"), "meta.lang: expected ja or en")


def validate_junit(junit):
    object_value(junit, "junit")
    for key in ("tests", "passed", "failures", "errors", "skipped"):
        require(type(junit.get(key)) is int and junit[key] >= 0, f"junit.{key}: expected a nonnegative integer")
    cases = junit.get("cases")
    list_value(cases, "junit.cases")
    if "flaky" in junit:
        require(type(junit["flaky"]) is int and junit["flaky"] > 0, "junit.flaky: expected a positive integer")
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0, "flaky": 0}
    for case in cases:
        object_value(case, "junit case")
        text(case.get("name"), "junit case.name")
        text(case.get("classname", ""), "junit case.classname", empty=True)
        for key in ("file", "project", "suite", "message"):
            if key in case:
                text(case[key], f"junit case.{key}")
        require(isinstance(case.get("status"), str) and case["status"] in counts, "junit case: invalid status")
        counts[case["status"]] += 1
    require(junit["tests"] == len(cases) and junit["passed"] == counts["passed"]
            and junit["failures"] == counts["failed"] and junit["errors"] == counts["error"]
            and junit["skipped"] == counts["skipped"] and junit.get("flaky", 0) == counts["flaky"],
            "junit: counts disagree with cases")


def unique_items(items, prefix, where):
    list_value(items, where)
    seen = set()
    for item in items:
        object_value(item, where)
        identifier(item.get("id"), prefix, where)
        require(item["id"] not in seen, f"{where}: duplicate ID {item['id']}")
        seen.add(item["id"])


def validate_record(record):
    object_value(record, "record")
    require(type(record.get("schema_version")) is int and record["schema_version"] == 1,
            "schema_version must be 1")
    validate_meta(record.get("meta"))
    for section in LIST_SECTIONS:
        string_list(record.get(section), section)
    for section, prefix in (("criteria", "AC"), ("runs", "RUN"), ("artifacts", "ART")):
        unique_items(record.get(section), prefix, section)
    for criterion in record["criteria"]:
        validate_criterion(criterion)
    for run in record["runs"]:
        require(run.get("level") in AUTOMATED_LEVELS and run.get("label") in RUN_LABELS,
                f"{run['id']}: invalid run level or label")
        text(run.get("commit"), f"{run['id']}.commit")
        text(run.get("cwd"), f"{run['id']}.cwd")
        if "cwd_in_repo" in run:
            text(run["cwd_in_repo"], f"{run['id']}.cwd_in_repo")
        list_value(run.get("command"), f"{run['id']}.command")
        require(all(isinstance(arg, str) for arg in run["command"]), f"{run['id']}.command: expected strings")
        require(type(run.get("dirty")) is bool and type(run.get("timed_out")) is bool,
                f"{run['id']}: dirty and timed_out must be true/false")
        require(run.get("exit_code") is None or type(run["exit_code"]) is int,
                f"{run['id']}: invalid exit_code")
        for key in ("log", "junit_artifact", "overlay_artifact", "mutation"):
            if key in run:
                identifier(run[key], "ART", f"{run['id']}.{key}")
        for key in ("junit_problem", "checkout_problem", "dirty_reason"):
            if key in run:
                text(run[key], f"{run['id']}.{key}")
        if "duration_s" in run:
            value = run["duration_s"]
            require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
                    f"{run['id']}: invalid duration_s")
        if "junit" in run:
            validate_junit(run["junit"])
        if "artifacts" in run:
            string_list(run["artifacts"], f"{run['id']}.artifacts")
        if "capture_problems" in run:
            string_list(run["capture_problems"], f"{run['id']}.capture_problems")
        if "overlay" in run:
            string_list(run["overlay"], f"{run['id']}.overlay")
        if "overlay_sha256" in run:
            object_value(run["overlay_sha256"], f"{run['id']}.overlay_sha256")
            for value in run["overlay_sha256"].values():
                text(value, f"{run['id']}.overlay_sha256")
    paths = set()
    for artifact in record["artifacts"]:
        require(artifact.get("kind") in ARTIFACT_KINDS, f"{artifact['id']}: invalid artifact kind")
        artifact_path(artifact.get("path"))
        require(artifact["path"] not in paths, f"{artifact['id']}: duplicate artifact path")
        paths.add(artifact["path"])
        require(isinstance(artifact.get("sha256"), str)
                and re.fullmatch(r"[0-9a-f]{64}", artifact["sha256"]), f"{artifact['id']}: invalid SHA-256")
        require(type(artifact.get("bytes")) is int and artifact["bytes"] >= 0,
                f"{artifact['id']}: invalid byte count")
        for key in ("run", "derived_from"):
            if key in artifact:
                identifier(artifact[key], "RUN" if key == "run" else "ART", f"{artifact['id']}.{key}")
        if "manual" in artifact:
            require(type(artifact["manual"]) is bool, f"{artifact['id']}: invalid manual flag")
        for key in ("origin", "source", "note", "captured"):
            if key in artifact:
                text(artifact[key], f"{artifact['id']}.{key}", empty=True)
        if "commit" in artifact:
            text(artifact["commit"], f"{artifact['id']}.commit")
        for key in ("width", "height"):
            if key in artifact:
                require(type(artifact[key]) is int and artifact[key] > 0, f"{artifact['id']}: invalid {key}")
        if "video_duration_s" in artifact:
            value = artifact["video_duration_s"]
            require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
                    f"{artifact['id']}: invalid video_duration_s")
        if "at_s" in artifact:
            value = artifact["at_s"]
            require(type(value) in (int, float) and math.isfinite(value) and value >= 0,
                    f"{artifact['id']}: invalid at_s")
        for key in ("sheet", "at_s_estimated"):
            if key in artifact:
                require(type(artifact[key]) is bool, f"{artifact['id']}: invalid {key} flag")
        if "frames" in artifact:
            list_value(artifact["frames"], f"{artifact['id']}.frames")
            for frame in artifact["frames"]:
                identifier(frame, "ART", f"{artifact['id']}.frames")
