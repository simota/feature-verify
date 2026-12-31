"""Shape validation shared by fragment writers and all record readers.

Evidence references are checked by the evaluator, not by this module: a missing
artifact is a reportable evidence gap rather than an unreadable JSON document.
"""
from pathlib import PurePosixPath
import re

from vrecord import (ARTIFACT_KINDS, AUTOMATED_LEVELS, CHECK_LEVELS, COMMIT_KEYS, CRITERION_ID, EFFECTS, LEVELS, OBSERVED_LEVELS,
                     PERF_LEVEL, PERF_METRICS, RUN_LABELS, RUN_LEVELS, STATES, VERDICTS, RecordError,
                     expectation_key, finite_number, observation_key)

CRITERION_KEYS = {"id", "statement", "source", "levels", "checks", "observations", "expected",
                  "verdict", "rationale", "budget", "theorems", "change"}
CHANGE_KEYS = {"before", "after", "impact", "effect", "kept", "absent"}
BUDGET_KEYS = {"max_regression", "limit", "direction", "derive"}
METRIC_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
CHECK_KEYS = {"run", "test", "level", "proof"}
OBSERVATION_KEYS = {"artifact", "level", "state", "expected", "observed", "matches", "reviewer"}
EXPECTATION_KEYS = {expectation_key(level, state) for level in OBSERVED_LEVELS for state in STATES}
LIST_SECTIONS = ("limitations", "decisions", "next_steps")
OPTIONAL_CASE_TEXT = ("file", "project", "suite", "message")


def require(condition, message):
    if not condition:
        raise RecordError(message)


# The checks below run once per record field on every load, evaluation and save: the message
# is formatted only when the check fails.
def text(value, where, empty=False):
    if not isinstance(value, str) or not (empty or value.strip()):
        raise RecordError(f"{where}: expected a string")


def object_value(value, where):
    if not isinstance(value, dict):
        raise RecordError(f"{where}: expected an object")


def list_value(value, where):
    if not isinstance(value, list):
        raise RecordError(f"{where}: expected a list")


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


def number(value, where, minimum=None):
    require(finite_number(value) and (minimum is None or value >= minimum),
            f"{where}: expected a finite number" + (f" of at least {minimum}" if minimum is not None else ""))


def validate_budget(budget, cid):
    """What a perf level must stay within, per metric: a measured one (lower is better), a number the
    command writes, or one derived from two of those as `A / B`."""
    object_value(budget, f"{cid}.budget")
    require(budget, f"{cid}.budget: name at least one metric")
    for name, rule in budget.items():
        where = f"{cid}.budget.{name}"
        require(METRIC_NAME.fullmatch(name) is not None, f"{where}: a metric name is lowercase letters, digits and _")
        object_value(rule, where)
        require("max_regression" in rule and not set(rule) - BUDGET_KEYS,
                f"{where}: expected max_regression and optionally limit, direction, derive")
        number(rule["max_regression"], f"{where}.max_regression", 0)
        if "limit" in rule:
            number(rule["limit"], f"{where}.limit")
        require(rule.get("direction", "lower") in ("lower", "higher"), f"{where}.direction: lower or higher")
        if name in PERF_METRICS:
            require(rule.get("direction", "lower") == "lower" and "derive" not in rule,
                    f"{where}: a measured metric is lower-is-better and not derived")
        if "derive" in rule:
            text(rule["derive"], f"{where}.derive")
            parts = [part.strip() for part in rule["derive"].split("/")]
            require(len(parts) == 2 and all(METRIC_NAME.fullmatch(part) for part in parts),
                    f"{where}.derive: expected two metric names as `A / B`")


def validate_change(change, cid):
    """What the criterion's change means to a reader: the state before and after, whom it affects and how."""
    object_value(change, f"{cid}.change")
    require(CHANGE_KEYS - {"kept", "absent"} <= set(change) <= CHANGE_KEYS,
            f"{cid}.change: expected before, after, impact and effect, and optionally kept and absent")
    for key in ("before", "after", "impact"):
        text(change[key], f"{cid}.change.{key}")
    if "kept" in change:
        text(change["kept"], f"{cid}.change.kept")
    require(change["effect"] in EFFECTS, f"{cid}.change.effect: one of {', '.join(EFFECTS)}")
    require(change.get("absent", "before") in STATES, f"{cid}.change.absent: the state in which it does not exist, before or after")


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
    if "theorems" in criterion:
        theorems = criterion["theorems"]
        object_value(theorems, f"{cid}.theorems")
        require(theorems, f"{cid}.theorems: name at least one theorem")
        for name, statement in theorems.items():
            require(name.strip() != "", f"{cid}.theorems: a theorem name is not empty")
            text(statement, f"{cid}.theorems.{name}")
        if not partial:
            require("unit" in levels, f"{cid}: theorems belong to a criterion that lists unit in levels")
    if "change" in criterion:
        validate_change(criterion["change"], cid)
    if "budget" in criterion:
        validate_budget(criterion["budget"], cid)
        if not partial:
            require(PERF_LEVEL in levels, f"{cid}: a budget belongs to a criterion that lists perf in levels")
    for section, allowed, required, choices in (
            ("checks", CHECK_KEYS, {"run", "level"}, CHECK_LEVELS),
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
            if section == "checks" and item["level"] == PERF_LEVEL:
                # A perf check cites a run's timed repetitions as a whole, never a test case.
                identifier(item["run"], "RUN", f"{cid}.check.run")
                require(not {"test", "proof"} & set(item), f"{cid}: a perf check names a run only")
            elif section == "checks":
                identifier(item["run"], "RUN", f"{cid}.check.run")
                require("test" in item, f"{cid}.checks: invalid keys; required ['level', 'run', 'test']")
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
    if "require_use_cases" in meta:
        require(type(meta["require_use_cases"]) is bool, "meta.require_use_cases: expected true/false")
    if "previous" in meta:
        validate_previous(meta["previous"])
    if "profile" in meta:
        validate_profile(meta["profile"])
        if not partial:
            require("base" in meta, "meta.profile: requires a pinned base commit")


def validate_profile(profile):
    """meta.profile, written by record.py init --profile auto: the changed files and what they require."""
    from diff_profile import REQUIREMENTS, SURFACES
    object_value(profile, "meta.profile")
    require(set(profile) == {"rules", "files", "requires"}, "meta.profile: expected rules, files and requires")
    require(type(profile["rules"]) is int, "meta.profile.rules: expected an integer")
    require(isinstance(profile["files"], list) and all(
        isinstance(entry, list) and len(entry) == 2 and isinstance(entry[0], str) and entry[0]
        and entry[1] in SURFACES for entry in profile["files"]), "meta.profile.files: expected [path, surface] pairs")
    for name, _ in profile["files"]:
        path = PurePosixPath(name)
        require(path.parts and not path.is_absolute() and ".." not in path.parts
                and "\x00" not in name and path.as_posix() == name,
                "meta.profile.files: expected normalized paths inside the repository")
    string_list(profile["requires"], "meta.profile.requires")
    require(len(set(profile["requires"])) == len(profile["requires"])
            and set(profile["requires"]) <= set(REQUIREMENTS), "meta.profile.requires: expected requirement names")


def validate_previous(previous):
    """meta.previous, written by record.py init --previous: the replaced output directory, pinned."""
    from vrecord import VERDICTS
    object_value(previous, "meta.previous")
    require(set(previous) <= {"path", "sha256", "head", "created", "verdicts"}, "meta.previous: unexpected key")
    text(previous.get("path"), "meta.previous.path")
    require(isinstance(previous.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", previous["sha256"]),
            "meta.previous.sha256: expected a SHA-256")
    require(isinstance(previous.get("head"), str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", previous["head"]),
            "meta.previous.head: expected a full commit SHA")
    if "created" in previous:
        text(previous["created"], "meta.previous.created")
    verdicts = previous.get("verdicts")
    object_value(verdicts, "meta.previous.verdicts")
    for cid, verdict in verdicts.items():
        require(re.fullmatch(r"AC-\d{3,}", cid) and verdict in VERDICTS, f"meta.previous.verdicts.{cid}: expected a verdict")


def validate_junit(junit):
    object_value(junit, "junit")
    for key in ("tests", "passed", "failures", "errors", "skipped"):
        require(type(junit.get(key)) is int and junit[key] >= 0, f"junit.{key}: expected a nonnegative integer")
    cases = junit.get("cases")
    list_value(cases, "junit.cases")
    if "flaky" in junit:
        require(type(junit["flaky"]) is int and junit["flaky"] > 0, "junit.flaky: expected a positive integer")
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0, "flaky": 0}
    # One pass per case of every run, three times per command: the checks of object_value and text,
    # inline and in the same order, with the same messages.
    for case in cases:
        if not isinstance(case, dict):
            raise RecordError("junit case: expected an object")
        name = case.get("name")
        if not isinstance(name, str) or not name.strip():
            raise RecordError("junit case.name: expected a string")
        if not isinstance(case.get("classname", ""), str):
            raise RecordError("junit case.classname: expected a string")
        for key in OPTIONAL_CASE_TEXT:
            if key in case:
                value = case[key]
                if not isinstance(value, str) or not value.strip():
                    raise RecordError(f"junit case.{key}: expected a string")
        if "attachments" in case:
            named = case["attachments"]
            if (not isinstance(named, list) or not named
                    or not all(isinstance(path, str) and path.strip() for path in named)):
                raise RecordError("junit case.attachments: expected a nonempty list of paths")
        status = case.get("status")
        if not isinstance(status, str) or status not in counts:
            raise RecordError("junit case: invalid status")
        counts[status] += 1
    require(junit["tests"] == len(cases) and junit["passed"] == counts["passed"]
            and junit["failures"] == counts["failed"] and junit["errors"] == counts["error"]
            and junit["skipped"] == counts["skipped"] and junit.get("flaky", 0) == counts["flaky"],
            "junit: counts disagree with cases")


def validate_samples(run):
    where = f"{run['id']}.samples"
    require(run["level"] == PERF_LEVEL, f"{where}: only a perf run has timed samples")
    list_value(run["samples"], where)
    for sample in run["samples"]:
        object_value(sample, where)
        require(type(sample.get("exit_code")) is int, f"{where}: invalid exit_code")
        for key in PERF_METRICS:
            number(sample.get(key), f"{where}.{key}", 0)
        if "recorder_rss_bytes" in sample:
            number(sample["recorder_rss_bytes"], f"{where}.recorder_rss_bytes", 0)
        object_value(sample.get("metrics", {}), f"{where}.metrics")
        for name, value in sample.get("metrics", {}).items():
            require(METRIC_NAME.fullmatch(name) is not None, f"{where}.metrics: invalid name {name!r}")
            number(value, f"{where}.metrics.{name}")
    object_value(run.get("host"), f"{run['id']}.host")
    require(type(run.get("warmup", 0)) is int and run.get("warmup", 0) >= 0, f"{run['id']}: invalid warmup")


def unique_items(items, prefix, where):
    list_value(items, where)
    seen = set()
    for item in items:
        object_value(item, where)
        identifier(item.get("id"), prefix, where)
        require(item["id"] not in seen, f"{where}: duplicate ID {item['id']}")
        seen.add(item["id"])


def validate_run_environment(environment, run_id):
    """Optional diagnostic metadata; old records need no runtime environment."""
    where = f"{run_id}.environment"
    object_value(environment, where)
    require(set(environment) == {"namespace", "checkout_id", "host", "ports", "runtime_dir",
                                 "browser_profile_dir"}, f"{where}: invalid environment fields")
    checkout_id = environment["checkout_id"]
    text(checkout_id, f"{where}.checkout_id")
    require(re.fullmatch(r"[0-9a-f]{12}", checkout_id) is not None, f"{where}: invalid checkout_id")
    text(environment["namespace"], f"{where}.namespace")
    require(re.fullmatch(r"vs_" + checkout_id + r"_[0-9a-f]{16}", environment["namespace"]) is not None,
            f"{where}: invalid namespace")
    require(environment["host"] == "127.0.0.1", f"{where}: expected loopback host")
    for key in ("runtime_dir", "browser_profile_dir"):
        text(environment[key], f"{where}.{key}")
        require(PurePosixPath(environment[key]).is_absolute() and "\x00" not in environment[key],
                f"{where}.{key}: expected an absolute path")
    ports = environment["ports"]
    object_value(ports, f"{where}.ports")
    for name, port in ports.items():
        require(isinstance(name, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,31}", name) is not None,
                f"{where}.ports: invalid service name")
        require(type(port) is int and 1 <= port <= 65535, f"{where}.ports: invalid port")
    require(len(set(ports.values())) == len(ports), f"{where}.ports: ports must be distinct")


def validate_record(record):
    from scenarios import validate_demo, validate_scenario, validate_use_case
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
    if "use_cases" in record:
        unique_items(record["use_cases"], "UC", "use_cases")
        for use_case in record["use_cases"]:
            validate_use_case(use_case)
    for run in record["runs"]:
        if "environment" in run:
            validate_run_environment(run["environment"], run["id"])
        validate_scenario(run)
        validate_demo(run)
        require(run.get("level") in RUN_LEVELS and run.get("label") in RUN_LABELS,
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
        for key in ("log", "junit_artifact", "junit_paths_artifact", "overlay_artifact", "mutation", "samples_artifact",
                    "proofs_artifact"):
            if key in run:
                identifier(run[key], "ART", f"{run['id']}.{key}")
        if "junit_paths_artifact" in run:
            require(run["level"] in AUTOMATED_LEVELS, f"{run['id']}: JUnit file identities belong to unit/e2e runs")
        if "junit_paths_version" in run:
            require(type(run["junit_paths_version"]) is int and run["junit_paths_version"] == 2
                    and run["level"] in AUTOMATED_LEVELS and "junit" in run,
                    f"{run['id']}: JUnit file identities version must be 2 on a unit/e2e run with JUnit")
        if "proofs" in run or "proofs_artifact" in run:
            require(run["level"] == "unit" and "proofs" in run and "proofs_artifact" in run,
                    f"{run['id']}: a proof report belongs to a unit run, with its captured file")
            object_value(run["proofs"], f"{run['id']}.proofs")
            text(run["proofs"].get("checker"), f"{run['id']}.proofs.checker")
            list_value(run["proofs"].get("theorems"), f"{run['id']}.proofs.theorems")
        for key in ("junit_problem", "checkout_problem", "dirty_reason"):
            if key in run:
                text(run[key], f"{run['id']}.{key}")
        if "duration_s" in run:
            value = run["duration_s"]
            require(finite_number(value) and value >= 0,
                    f"{run['id']}: invalid duration_s")
        if "junit" in run:
            validate_junit(run["junit"])
        if "samples" in run:
            validate_samples(run)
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
        if "demo_spec_artifacts" in run:
            list_value(run["demo_spec_artifacts"], f"{run['id']}.demo_spec_artifacts")
            for aid in run["demo_spec_artifacts"]:
                identifier(aid, "ART", f"{run['id']}.demo_spec_artifacts")
        if "demo_spec" in run:
            string_list(run["demo_spec"], f"{run['id']}.demo_spec")
            require("demo" in run and run["demo_spec"]
                    and len(run.get("demo_spec_artifacts", [])) == len(run["demo_spec"]),
                    f"{run['id']}: demo files belong to a demo run, each with its captured copy")
        if "demo_spec_sha256" in run:
            object_value(run["demo_spec_sha256"], f"{run['id']}.demo_spec_sha256")
            for value in run["demo_spec_sha256"].values():
                text(value, f"{run['id']}.demo_spec_sha256")
        video_keys = [key for key in ("video_spec", "video_spec_sha256", "video_spec_artifacts") if key in run]
        if video_keys:
            require(len(video_keys) == 3 and "scenario" in run,
                    f"{run['id']}: video spec files belong to a use-case run, each with its hash and captured copy")
            string_list(run["video_spec"], f"{run['id']}.video_spec")
            object_value(run["video_spec_sha256"], f"{run['id']}.video_spec_sha256")
            list_value(run["video_spec_artifacts"], f"{run['id']}.video_spec_artifacts")
            for value in run["video_spec_sha256"].values():
                text(value, f"{run['id']}.video_spec_sha256")
            for aid in run["video_spec_artifacts"]:
                identifier(aid, "ART", f"{run['id']}.video_spec_artifacts")
            require(run["video_spec"] and set(run["video_spec"]) == set(run["video_spec_sha256"])
                    and len(run["video_spec"]) == len(run["video_spec_sha256"]) == len(run["video_spec_artifacts"]),
                    f"{run['id']}: video spec files, hashes and copies must match one to one")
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
        for key, prefix in (("run", "RUN"), ("derived_from", "ART"), ("describes", "ART"), ("use_case", "UC")):
            if key in artifact:
                identifier(artifact[key], prefix, f"{artifact['id']}.{key}")
        if "manual" in artifact:
            require(type(artifact["manual"]) is bool, f"{artifact['id']}: invalid manual flag")
        for key in ("origin", "source", "note", "captured", "tts", "voice"):
            if key in artifact:
                text(artifact[key], f"{artifact['id']}.{key}", empty=True)
        if "commit" in artifact:
            text(artifact["commit"], f"{artifact['id']}.commit")
        if "cues_sha256" in artifact:
            require(isinstance(artifact["cues_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", artifact["cues_sha256"]),
                    f"{artifact['id']}: invalid cues_sha256")
        # Both or neither: a reader of one reads the other.
        require(("width" in artifact) == ("height" in artifact), f"{artifact['id']}: width and height go together")
        for key in ("width", "height"):
            if key in artifact:
                require(type(artifact[key]) is int and artifact[key] > 0, f"{artifact['id']}: invalid {key}")
        if "video_duration_s" in artifact:
            value = artifact["video_duration_s"]
            require(finite_number(value) and value >= 0,
                    f"{artifact['id']}: invalid video_duration_s")
        if "at_s" in artifact:
            value = artifact["at_s"]
            require(finite_number(value) and value >= 0,
                    f"{artifact['id']}: invalid at_s")
        for key in ("sheet", "at_s_estimated"):
            if key in artifact:
                require(type(artifact[key]) is bool, f"{artifact['id']}: invalid {key} flag")
        if "frames" in artifact:
            list_value(artifact["frames"], f"{artifact['id']}.frames")
            for frame in artifact["frames"]:
                identifier(frame, "ART", f"{artifact['id']}.frames")
        if artifact["kind"] == "demo_video":
            require(isinstance(artifact.get("input_sha256"), str)
                    and re.fullmatch(r"[0-9a-f]{64}", artifact["input_sha256"]),
                    f"{artifact['id']}: invalid input_sha256")
            if "captions" in artifact:
                identifier(artifact["captions"], "ART", f"{artifact['id']}.captions")
            for key, prefix in (("runs", "RUN"), ("sources", "ART")):
                list_value(artifact.get(key), f"{artifact['id']}.{key}")
                for value in artifact[key]:
                    identifier(value, prefix, f"{artifact['id']}.{key}")
                require(len(artifact[key]) == len(set(artifact[key])), f"{artifact['id']}: duplicate demo-video {key}")
            duration = artifact.get("video_duration_s")
            require(finite_number(duration) and duration > 0, f"{artifact['id']}: demo video needs a positive duration")
            list_value(artifact.get("chapters"), f"{artifact['id']}.chapters")
            end, seen = 0.0, set()
            for chapter in artifact["chapters"]:
                require(isinstance(chapter, dict) and set(chapter) == {"use_case", "start_s", "end_s"},
                        f"{artifact['id']}: invalid demo-video chapter")
                identifier(chapter["use_case"], "UC", f"{artifact['id']}.chapters.use_case")
                start, finish = chapter["start_s"], chapter["end_s"]
                require(finite_number(start) and finite_number(finish) and end <= start < finish <= duration,
                        f"{artifact['id']}: chapters must be ordered nonoverlapping ranges inside the video")
                require(chapter["use_case"] not in seen, f"{artifact['id']}: duplicate chapter")
                seen.add(chapter["use_case"])
                end = finish
        if artifact["kind"] in ("review_video", "before_after_video"):
            identifier(artifact.get("use_case"), "UC", f"{artifact['id']}.use_case")
            if artifact["kind"] == "review_video":
                identifier(artifact.get("run"), "RUN", f"{artifact['id']}.run")
            else:
                list_value(artifact.get("runs"), f"{artifact['id']}.runs")
                for value in artifact["runs"]:
                    identifier(value, "RUN", f"{artifact['id']}.runs")
                require(len(artifact["runs"]) == 2, f"{artifact['id']}: a before/after video shows one base and one head run")
            require(isinstance(artifact.get("input_sha256"), str)
                    and re.fullmatch(r"[0-9a-f]{64}", artifact["input_sha256"]),
                    f"{artifact['id']}: invalid input_sha256")
            list_value(artifact.get("sources"), f"{artifact['id']}.sources")
            for source in artifact["sources"]:
                identifier(source, "ART", f"{artifact['id']}.sources")
            require(len(artifact["sources"]) == len(set(artifact["sources"])),
                    f"{artifact['id']}: duplicate review-video sources")
            duration = artifact.get("video_duration_s")
            require(finite_number(duration) and duration > 0, f"{artifact['id']}: review video needs a positive duration")
            list_value(artifact.get("chapters"), f"{artifact['id']}.chapters")
            end, seen = 0.0, set()
            for chapter in artifact["chapters"]:
                require(isinstance(chapter, dict) and set(chapter) == {"checkpoint", "start_s", "end_s"},
                        f"{artifact['id']}: invalid review-video chapter")
                identifier(chapter["checkpoint"], "CP", f"{artifact['id']}.chapters.checkpoint")
                start, finish = chapter["start_s"], chapter["end_s"]
                require(finite_number(start) and finite_number(finish) and end <= start < finish <= duration,
                        f"{artifact['id']}: chapters must be ordered nonoverlapping ranges inside the video")
                require(chapter["checkpoint"] not in seen, f"{artifact['id']}: duplicate chapter")
                seen.add(chapter["checkpoint"])
                end = finish
