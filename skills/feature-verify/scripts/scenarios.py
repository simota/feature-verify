"""Frozen cross-application use cases and run-owned checkpoint evidence.

The runner supplies the measurements; this module binds them to the recorded
run, planned expectations, entity, systems and raw files. It does not execute
SQL or attest the build served by an external application.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from vrecord import (COMPARISON_LABELS, demo_spec_only, HEAD_FAILING, MIN_E2E_REPEATS, RecordError, artifact_problems, case_selectors,
                     finite_number, find_case, parse_json, run_evidence_problems, run_problem,
                     safe_artifact_path)

SYSTEM_KINDS = ("ui", "admin", "api", "database", "worker")
UI_KINDS = ("ui", "admin")
PRESENTATION_KINDS = ("review_video", "before_after_video", "demo_video", "narration")
VALUE_MISMATCH = "actual does not equal the planned expected JSON value"
NOT_CAPTURED = "checkpoint was not captured"
FLOW_DEVICES = ("desktop", "mobile", None)
USE_CASE_KEYS = {"id", "title", "criteria", "systems", "checkpoints"}
# Optional: screens the recorded flow must never reach, drawn on the screen-transition diagram.
RULE_KEYS = {"id", "description", "screen", "after", "unless"}
CHECKPOINT_KEYS = {"id", "system", "criterion", "description", "test", "expected"}
MANIFEST_KEYS = {"use_case", "run_token", "correlation_id", "systems", "checkpoints"}
RESULT_KEYS = {"id", "correlation_id", "actual", "video", "evidence"}
# Optional: the screens the harness walked through, in order, for the screen-transition diagram.
STEP_KEYS = {"system", "screen", "title", "screenshot", "action", "checkpoint"}
ACTION_KINDS = ("navigate", "click", "input", "select", "submit", "api", "db", "job", "wait", "other")
MAX_STEPS = 200
DEMO_CASE_KEYS = {"use_case", "correlation_id", "systems", "start_s", "end_s", "checkpoints"}
DEMO_CHECKPOINT_KEYS = {"id", "correlation_id", "actual", "start_s", "end_s"}


def require(condition, message):
    if not condition:
        raise RecordError(message)


def text(value, where):
    require(isinstance(value, str) and bool(value.strip()), f"{where}: expected a nonempty string")


def ident(value, prefix, where):
    require(isinstance(value, str) and re.fullmatch(prefix + r"-[0-9]{3,}", value),
            f"{where}: expected a {prefix} ID")


def json_value(value, where, depth=0):
    require(depth < 100, f"{where}: JSON is nested too deeply")
    if value is None or type(value) in (str, bool):
        return
    if type(value) in (int, float):
        require(finite_number(value), f"{where}: expected a finite JSON number")
        return
    if isinstance(value, list):
        for item in value:
            json_value(item, where, depth + 1)
        return
    require(isinstance(value, dict) and all(isinstance(k, str) for k in value),
            f"{where}: expected a JSON value")
    for item in value.values():
        json_value(item, where, depth + 1)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def exact_equal(first, second):
    """Unlike Python equality, a JSON boolean never equals the number 0 or 1."""
    return canonical(first) == canonical(second)


def digest(value):
    # Match the record writer: preserve escaped lone surrogates (including POSIX
    # filenames), without changing existing UTF-8 digests. JSON already escapes
    # literal backslashes, so an escaped surrogate cannot collide with its text.
    return hashlib.sha256(canonical(value).encode("utf-8", "backslashreplace")).hexdigest()


def plan_digest(use_case):
    return digest(use_case)


def relative_path(value, where):
    text(value, where)
    path = PurePosixPath(value)
    require(not path.is_absolute() and path.parts and not {".", ".."} & set(value.split("/"))
            and "\\" not in value and "\x00" not in value and path.as_posix() == value,
            f"{where}: expected a normalized relative path inside the run directory")


def validate_use_case(plan):
    require(isinstance(plan, dict), "use case: expected an object")
    ident(plan.get("id"), "UC", "use case.id")
    uid = plan["id"]
    require(USE_CASE_KEYS <= set(plan) <= USE_CASE_KEYS | {"rules"},
            f"{uid}: expected {sorted(USE_CASE_KEYS)} and optionally rules")
    text(plan["title"], f"{uid}.title")
    criteria = plan["criteria"]
    require(isinstance(criteria, list) and criteria, f"{uid}: criteria must be a nonempty list")
    for cid in criteria:
        ident(cid, "AC", f"{uid}.criteria")
    require(len(criteria) == len(set(criteria)), f"{uid}: duplicate criterion")
    systems = plan["systems"]
    require(isinstance(systems, list) and systems, f"{uid}: systems must be a nonempty list")
    ids = set()
    for system in systems:
        require(isinstance(system, dict) and set(system) == {"id", "name", "kind", "revisions"},
                f"{uid}: each system needs id, name, kind and revisions")
        sid = system["id"]
        require(isinstance(sid, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", sid),
                f"{uid}: invalid system ID")
        require(sid not in ids, f"{uid}: duplicate system {sid}")
        ids.add(sid)
        text(system["name"], f"{uid}.{sid}.name")
        require(system["kind"] in SYSTEM_KINDS, f"{uid}.{sid}: invalid system kind")
        revisions = system["revisions"]
        require(isinstance(revisions, dict) and set(revisions) == {"before", "after"},
                f"{uid}.{sid}: revisions need before and after")
        for revision in revisions.values():
            text(revision, f"{uid}.{sid}.revisions")
    checkpoints = plan["checkpoints"]
    require(isinstance(checkpoints, list) and checkpoints, f"{uid}: checkpoints must be a nonempty list")
    seen, covered, used = set(), set(), set()
    for checkpoint in checkpoints:
        require(isinstance(checkpoint, dict) and set(checkpoint) == CHECKPOINT_KEYS,
                f"{uid}: checkpoint needs {sorted(CHECKPOINT_KEYS)}")
        ident(checkpoint["id"], "CP", f"{uid}.checkpoint.id")
        pid = checkpoint["id"]
        require(pid not in seen, f"{uid}: duplicate checkpoint {pid}")
        seen.add(pid)
        text(checkpoint["system"], f"{uid}.{pid}.system")
        text(checkpoint["criterion"], f"{uid}.{pid}.criterion")
        require(checkpoint["system"] in ids, f"{uid}.{pid}: unknown system")
        require(checkpoint["criterion"] in criteria, f"{uid}.{pid}: criterion is outside this use case")
        used.add(checkpoint["system"])
        covered.add(checkpoint["criterion"])
        for key in ("description", "test"):
            text(checkpoint[key], f"{uid}.{pid}.{key}")
        expected = checkpoint["expected"]
        require(isinstance(expected, dict) and set(expected) == {"before", "after"},
                f"{uid}.{pid}: expected needs before and after JSON values")
        json_value(expected, f"{uid}.{pid}.expected")
    require(covered == set(criteria), f"{uid}: every criterion needs a checkpoint")
    require(used == ids, f"{uid}: every system needs a checkpoint")
    if "rules" in plan:
        validate_rules(plan["rules"], uid, ids)


def validate_rules(rules, uid, systems):
    """`never reach screen [after a screen] [unless another came in between]`, each screen a planned system's."""
    require(isinstance(rules, list) and rules, f"{uid}.rules: expected a nonempty list")
    seen = set()
    for rule in rules:
        require(isinstance(rule, dict) and {"id", "description", "screen"} <= set(rule) <= RULE_KEYS,
                f"{uid}.rules: each rule needs id, description, screen and optionally after, unless")
        ident(rule["id"], "RL", f"{uid}.rules.id")
        rid = rule["id"]
        require(rid not in seen, f"{uid}: duplicate rule {rid}")
        seen.add(rid)
        text(rule["description"], f"{uid}.{rid}.description")
        screens = []
        for part in ("screen", "after", "unless"):
            if part not in rule:
                continue
            screen = rule[part]
            require(isinstance(screen, dict) and set(screen) == {"system", "screen"},
                    f"{uid}.{rid}.{part}: expected system and screen")
            text(screen["screen"], f"{uid}.{rid}.{part}.screen")
            text(screen["system"], f"{uid}.{rid}.{part}.system")
            require(screen["system"] in systems, f"{uid}.{rid}.{part}: unknown system")
            screens.append((screen["system"], screen["screen"]))
        require(len(set(screens)) == len(screens), f"{uid}.{rid}: screen, after and unless must differ")


def validate_manifest(manifest, plan=None, normalized=False):
    """Validate shape, preserving incomplete attempts for evaluation and reporting."""
    require(isinstance(manifest, dict) and MANIFEST_KEYS <= set(manifest) <= MANIFEST_KEYS | {"steps", "device"},
            f"scenario manifest: expected {sorted(MANIFEST_KEYS)} and optionally steps, device")
    ident(manifest["use_case"], "UC", "manifest.use_case")
    if "device" in manifest:
        require(manifest["device"] in FLOW_DEVICES[:-1], "manifest.device: expected desktop or mobile")
    for key in ("run_token", "correlation_id"):
        text(manifest[key], f"manifest.{key}")
    require(isinstance(manifest["systems"], dict), "manifest.systems: expected an object")
    for sid, revision in manifest["systems"].items():
        text(sid, "manifest.systems key")
        text(revision, f"manifest.systems.{sid}")
    require(isinstance(manifest["checkpoints"], list), "manifest.checkpoints: expected a list")
    seen = set()
    for checkpoint in manifest["checkpoints"]:
        require(isinstance(checkpoint, dict) and {"id", "correlation_id", "actual"} <= set(checkpoint)
                and not set(checkpoint) - RESULT_KEYS, "manifest checkpoint: invalid keys")
        ident(checkpoint["id"], "CP", "manifest.checkpoint.id")
        pid = checkpoint["id"]
        require(pid not in seen, f"manifest: duplicate checkpoint {pid}")
        seen.add(pid)
        text(checkpoint["correlation_id"], f"manifest.{pid}.correlation_id")
        json_value(checkpoint["actual"], f"manifest.{pid}.actual")
        if "video" in checkpoint:
            video = checkpoint["video"]
            key = "artifact" if normalized else "path"
            require(isinstance(video, dict) and set(video) == {key, "start_s", "end_s"},
                    f"manifest.{pid}.video: expected {key}, start_s and end_s")
            if normalized:
                ident(video[key], "ART", f"manifest.{pid}.video.artifact")
            else:
                relative_path(video[key], f"manifest.{pid}.video.path")
            require(all(finite_number(video[k]) and video[k] >= 0 for k in ("start_s", "end_s"))
                    and video["end_s"] > video["start_s"],
                    f"manifest.{pid}.video: expected a finite increasing time range")
        evidence = checkpoint.get("evidence", [])
        require(isinstance(evidence, list), f"manifest.{pid}.evidence: expected a list")
        for value in evidence:
            if normalized:
                ident(value, "ART", f"manifest.{pid}.evidence")
            else:
                relative_path(value, f"manifest.{pid}.evidence")
        require(len(set(evidence)) == len(evidence), f"manifest.{pid}: duplicate evidence")
    if "steps" in manifest:
        validate_steps(manifest["steps"], plan, normalized)
    if plan is not None:
        require(manifest["use_case"] == plan["id"], "scenario manifest names another use case")


def validate_steps(steps, plan=None, normalized=False):
    """Each screen or system the test passed through, and the action that led on to the next one."""
    require(isinstance(steps, list) and 0 < len(steps) <= MAX_STEPS,
            f"manifest.steps: expected a list of 1 to {MAX_STEPS} steps")
    systems = {system["id"]: system["kind"] for system in plan["systems"]} if plan else None
    checkpoints = {cp["id"] for cp in plan["checkpoints"]} if plan else None
    for index, step in enumerate(steps, 1):
        where = f"manifest.steps[{index}]"
        require(isinstance(step, dict) and {"system", "screen", "title"} <= set(step) and not set(step) - STEP_KEYS,
                f"{where}: expected system, screen, title and optionally screenshot, action, checkpoint")
        for key in ("system", "screen", "title"):
            text(step[key], f"{where}.{key}")
        if "screenshot" in step:
            if normalized:
                ident(step["screenshot"], "ART", f"{where}.screenshot")
            else:
                relative_path(step["screenshot"], f"{where}.screenshot")
        if "action" in step:
            action = step["action"]
            require(isinstance(action, dict) and set(action) == {"kind", "label"}
                    and action["kind"] in ACTION_KINDS, f"{where}.action: expected kind ({', '.join(ACTION_KINDS)}) and label")
            text(action["label"], f"{where}.action.label")
        if "checkpoint" in step:
            ident(step["checkpoint"], "CP", f"{where}.checkpoint")
        if systems is not None:
            require(step["system"] in systems, f"{where}: unknown system {step['system']}")
            ui = systems[step["system"]] in UI_KINDS
            require(ui == ("screenshot" in step),
                    f"{where}: a UI/admin step needs a screenshot; another system's step has none")
            if "checkpoint" in step:
                require(step["checkpoint"] in checkpoints, f"{where}: unknown checkpoint {step['checkpoint']}")


def validate_scenario(run):
    if "scenario" not in run:
        return
    scenario = run["scenario"]
    required = {"use_case", "run_token", "plan_sha256"}
    allowed = required | {"manifest", "manifest_artifact", "source_artifact"}
    require(isinstance(scenario, dict) and required <= set(scenario) and not set(scenario) - allowed,
            f"{run['id']}.scenario: invalid keys")
    ident(scenario["use_case"], "UC", f"{run['id']}.scenario.use_case")
    text(scenario["run_token"], f"{run['id']}.scenario.run_token")
    require(isinstance(scenario["plan_sha256"], str)
            and re.fullmatch(r"[0-9a-f]{64}", scenario["plan_sha256"]),
            f"{run['id']}.scenario.plan_sha256: invalid digest")
    require(("manifest" in scenario) == ("manifest_artifact" in scenario),
            f"{run['id']}.scenario: manifest and manifest_artifact go together")
    for key in ("manifest_artifact", "source_artifact"):
        if key in scenario:
            ident(scenario[key], "ART", f"{run['id']}.scenario.{key}")
    if "manifest" in scenario:
        validate_manifest(scenario["manifest"], normalized=True)
        require("source_artifact" in scenario, f"{run['id']}.scenario: missing captured raw manifest")
    if "scenario_problem" in run:
        text(run["scenario_problem"], f"{run['id']}.scenario_problem")


def _owned(artifact, run, broken, kinds=None, collected=False, allow_empty=False):
    if artifact is None:
        return "unknown artifact"
    if artifact["id"] in broken:
        return broken[artifact["id"]]
    if artifact.get("run") != run["id"] or artifact.get("commit") != run["commit"]:
        return f"{artifact['id']} belongs to another run or commit"
    if kinds and artifact["kind"] not in kinds:
        return f"{artifact['id']} has the wrong artifact kind"
    if collected and artifact["id"] not in run.get("artifacts", []):
        return f"{artifact['id']} was not collected by this run"
    if artifact.get("bytes", 0) == 0 and not allow_empty:
        return f"{artifact['id']} is empty"
    return None


def _read_json(out, artifact):
    return parse_json(safe_artifact_path(out, artifact["path"]).read_text(encoding="utf-8"))


def _manifest(out, plan, run, arts, broken):
    """Read exactly what capture hashed, including the raw-to-normalized attachment binding."""
    scenario = run.get("scenario", {})
    if scenario.get("plan_sha256") != plan_digest(plan):
        raise RecordError("captured plan digest disagrees with the frozen use case")
    manifest = scenario.get("manifest")
    if manifest is None:
        raise RecordError(run.get("scenario_problem", "no captured scenario manifest"))
    for key in ("manifest_artifact", "source_artifact"):
        art = arts.get(scenario.get(key))
        problem = _owned(art, run, broken, ("other",))
        if problem:
            raise RecordError(f"{key}: {problem}")
    captured = _read_json(out, arts[scenario["manifest_artifact"]])
    validate_manifest(captured, plan, normalized=True)
    if not exact_equal(captured, manifest):
        raise RecordError("recorded manifest disagrees with its captured JSON")
    raw = _read_json(out, arts[scenario["source_artifact"]])
    validate_manifest(raw, plan)
    if captured["run_token"] != scenario["run_token"]:
        raise RecordError("scenario manifest has another run token")
    def core(value):
        return {**value, "checkpoints": [{k: v for k, v in cp.items() if k not in ("video", "evidence")}
                                        for cp in value["checkpoints"]],
                **({"steps": [{k: v for k, v in step.items() if k != "screenshot"} for step in value["steps"]]}
                   if "steps" in value else {})}
    if not exact_equal(core(raw), core(captured)):
        raise RecordError("normalized manifest disagrees with the raw captured results")
    for original, normalized in zip(raw["checkpoints"], captured["checkpoints"]):
        raw_files, ids = list(original.get("evidence", [])), list(normalized.get("evidence", []))
        if ("video" in original) != ("video" in normalized):
            raise RecordError(f"{original['id']}: normalized video binding changed")
        if "video" in original:
            if any(original["video"][k] != normalized["video"][k] for k in ("start_s", "end_s")):
                raise RecordError(f"{original['id']}: normalized video times changed")
            raw_files.append(original["video"]["path"])
            ids.append(normalized["video"]["artifact"])
        if len(raw_files) != len(ids):
            raise RecordError(f"{original['id']}: normalized attachments changed")
        for name, aid in zip(raw_files, ids):
            art = arts.get(aid)
            if not art or art.get("origin") != str(Path(run["cwd"]) / name):
                raise RecordError(f"{original['id']}: {aid} is not the captured file {name}")
    for index, (original, normalized) in enumerate(zip(raw.get("steps", []), captured.get("steps", [])), 1):
        if ("screenshot" in original) != ("screenshot" in normalized):
            raise RecordError(f"step {index}: normalized screenshot binding changed")
        if "screenshot" in original:
            art = arts.get(normalized["screenshot"])
            if not art or art.get("origin") != str(Path(run["cwd"]) / original["screenshot"]):
                raise RecordError(f"step {index}: {normalized['screenshot']} is not the captured file "
                                  f"{original['screenshot']}")
    return captured


def _checkpoint_cases(runs, selectors):
    """Select unique raw JUnit cases without rescanning a run for every checkpoint."""
    selectors = frozenset(selectors)
    result = {}
    for run in runs:
        selected = {}
        for case in (run.get("junit") or {}).get("cases", []):
            # One case can spell a selector several ways; distinct duplicate cases
            # must still make the selector ambiguous, even if they all passed.
            for selector in selectors.intersection(case_selectors(case)):
                selected[selector] = None if selector in selected else case
        result[run["id"]] = selected
    return result


def _attempt(out, record, plan, run, arts, broken, invalid, cases=None):
    before = run.get("label") == "base"
    state = "before" if before else "after"
    result = {"plan": plan, "run": run, "run_id": run["id"], "state": state,
              "status": "missing", "problems": [], "checkpoints": [], "manifest": None,
              "failed_criteria": [], "integrity_ok": False, "flow_problems": []}
    problems = result["problems"]
    if run.get("level") != "e2e" or run.get("label") not in COMPARISON_LABELS:
        problems.append("scenario evidence must belong to a head or base e2e run")
    pinned = record["meta"].get("base" if before else "head")
    if run.get("commit") != pinned or (run.get("dirty") and not before):
        problems.append(f"scenario run is not at the clean pinned {state} revision")
    if run["id"] in invalid:
        problems.append(invalid[run["id"]])
    if run.get("scenario_problem"):
        problems.append(run["scenario_problem"])
    try:
        manifest = _manifest(out, plan, run, arts, broken)
        result["manifest"] = manifest
    except (RecordError, OSError, ValueError, RecursionError) as exc:
        problems.append(str(exc))
        result["status"] = "weak"
        return result
    systems = {system["id"]: system for system in plan["systems"]}
    revisions = {sid: system["revisions"][state] for sid, system in systems.items()}
    if manifest["systems"] != revisions:
        problems.append(f"captured system revisions do not match the planned {state} revisions")
    planned = {cp["id"]: cp for cp in plan["checkpoints"]}
    actual = {cp["id"]: cp for cp in manifest["checkpoints"]}
    unknown = sorted(set(actual) - set(planned))
    if unknown:
        problems.append(f"unknown checkpoints: {', '.join(unknown)}")
    # Missing base checkpoints remain visible gaps, but the ones reached must still
    # follow the planned flow. Keep manifest order rather than matching IDs alone.
    captured_order = [cp["id"] for cp in manifest["checkpoints"] if cp["id"] in planned]
    planned_order = [pid for pid in planned if pid in actual]
    if captured_order != planned_order:
        problems.append("captured checkpoint order does not follow the planned order")
    trusted = not problems
    result["integrity_ok"] = trusted
    for pid, checkpoint in planned.items():
        item = {"id": pid, "criterion": checkpoint["criterion"], "system": checkpoint["system"],
                "expected": checkpoint["expected"][state], "status": "missing", "problems": []}
        result["checkpoints"].append(item)
        notes = item["problems"]
        observed = actual.get(pid)
        if observed is None:
            notes.append(NOT_CAPTURED)
            continue
        item.update({"actual": observed["actual"], "video": observed.get("video"),
                     "evidence": observed.get("evidence", []), "correlation_id": observed["correlation_id"]})
        if observed["correlation_id"] != manifest["correlation_id"]:
            notes.append("checkpoint names another correlation_id")
        case = cases[run["id"]].get(checkpoint["test"]) if cases is not None else find_case(run, checkpoint["test"])
        if case is None:
            notes.append("planned test does not identify one case in this run")
        elif case["status"] not in (("passed", "failed", "error") if before else ("passed",)):
            notes.append(f"planned test was {case['status']}")
        kind = systems[checkpoint["system"]]["kind"]
        video = observed.get("video")
        if kind in UI_KINDS and video is None:
            notes.append("UI/admin checkpoint has no video segment")
        if video:
            art = arts.get(video["artifact"])
            problem = _owned(art, run, broken, ("video",), collected=True)
            if problem:
                notes.append(problem)
            elif art.get("video_duration_s") is not None and video["end_s"] > art["video_duration_s"]:
                notes.append("video segment exceeds the captured duration")
        attachments = observed.get("evidence", [])
        if kind not in UI_KINDS and not attachments:
            notes.append("non-UI checkpoint has no captured evidence attachment")
        for aid in attachments:
            art = arts.get(aid)
            problem = _owned(art, run, broken, ("other", "output", "log", "screenshot", "trace"), collected=True)
            if problem:
                notes.append(problem)
                continue
            if kind not in UI_KINDS:
                try:
                    payload = _read_json(out, art)
                    if not exact_equal(payload, {"correlation_id": manifest["correlation_id"], "actual": observed["actual"]}):
                        notes.append(f"{aid}: evidence JSON disagrees with the captured actual value or correlation_id")
                except (RecordError, OSError, ValueError, RecursionError) as exc:
                    notes.append(f"{aid}: cannot read checkpoint evidence JSON ({exc})")
        # A baseline may stop where the feature does not exist, but the checkpoints it did
        # capture must still have their original media/data and the same entity/test identity.
        item["evidence_ok"] = trusted and not notes
        if notes:
            result["integrity_ok"] = False
        mismatch = not exact_equal(observed["actual"], item["expected"])
        if mismatch:
            notes.append(VALUE_MISMATCH)
        head_failure = not before and trusted and observed["correlation_id"] == manifest["correlation_id"] and (
            mismatch or (case and case["status"] in HEAD_FAILING))
        if head_failure:
            item["status"] = "failed"
            result["failed_criteria"].append(checkpoint["criterion"])
        elif notes or not trusted:
            item["status"] = "weak"
        else:
            item["status"] = "ok"
    for index, step in enumerate(manifest.get("steps", []), 1):
        # The transition diagram is a presentation: a bad screenshot is shown as a gap, never a verdict.
        if "screenshot" in step:
            problem = _owned(arts.get(step["screenshot"]), run, broken, ("screenshot",), collected=True)
            if problem:
                result["flow_problems"].append(f"step {index}: {problem}")
    for item in result["checkpoints"]:
        problems.extend(f"{item['id']}: {note}" for note in item["problems"])
    statuses = [item["status"] for item in result["checkpoints"]]
    result["status"] = ("failed" if "failed" in statuses else "weak" if problems
                        else "ok" if statuses and all(status == "ok" for status in statuses) else "missing")
    return result


def _inputs(out, record, evaluation=None, broken=None, invalid=None):
    if evaluation is None:
        from vrecord import evaluate_all
        return evaluate_all(out, record, include_use_cases=False)
    if broken is None:
        broken = artifact_problems(out, record)
    if invalid is None:
        invalid = run_evidence_problems(out, record, broken)
    return evaluation, broken, invalid


def use_case_input_digest(out, record, use_case, run, evaluation=None, broken=None):
    """Freshness of a presentation; derived movies and their registration never hash themselves.
    Pass the EVALUATION and BROKEN artifacts already computed: otherwise every artifact is hashed again."""
    if isinstance(use_case, str):
        use_case = next((p for p in record.get("use_cases", []) if p["id"] == use_case), None)
    if isinstance(run, str):
        run = next((r for r in record["runs"] if r["id"] == run), None)
    if use_case is None or run is None:
        raise RecordError("cannot fingerprint an unknown use case or run")
    relevant_runs = [r for r in record["runs"] if r.get("scenario", {}).get("use_case") == use_case["id"]]
    run_ids = {r["id"] for r in relevant_runs}
    criteria = [c for c in record["criteria"] if c["id"] in use_case["criteria"]]
    levels = {check["level"] for c in criteria for check in c.get("checks", [])}
    # The evaluator considers uncited repetitions and failures too. A newly recorded red
    # run must invalidate a movie even when no criterion was edited to cite that run.
    run_ids.update(r["id"] for r in record["runs"] if r["level"] in levels)
    # Raw criteria evidence can come from unit/perf/manual captures as well as the scenario.
    cited = {o["artifact"] for c in criteria for o in c.get("observations", [])}
    run_ids.update(ch["run"] for c in criteria for ch in c.get("checks", []))
    raw = [a for a in record["artifacts"] if a["kind"] not in PRESENTATION_KINDS
           and (a.get("run") in run_ids or a["id"] in cited)]
    source_ids = {a.get("derived_from") for a in raw}
    raw.extend(a for a in record["artifacts"] if a["id"] in source_ids and a not in raw)
    if evaluation is None:
        evaluation, problems, _ = _inputs(out, record)
    else:
        problems = artifact_problems(out, record) if broken is None else broken
    statuses = {}
    for criterion in criteria:
        item = evaluation[criterion["id"]]
        statuses[criterion["id"]] = {
            "computed": item.get("base_computed", item["computed"]),
            "effective": item.get("base_effective", item["effective"]),
            **{key: item[key] for key in ("levels", "checks", "observations", "before", "falsified")},
        }
    # Hash base evidence conclusions, never ceilings that depend on this movie's own presence.
    return digest({"plan": use_case, "run": run["id"], "meta": record["meta"], "criteria": criteria,
                   "runs": [r for r in record["runs"] if r["id"] in run_ids], "artifacts": raw,
                   "evaluation": statuses,
                   "integrity": {a["id"]: problems[a["id"]] for a in raw if a["id"] in problems}})


def segment_reviews(criterion, info, arts, video, state):
    """The CRITERION's STATE video observations of an exactly timed keyframe of this raw VIDEO segment,
    with their evaluated status (INFO) and frame: the gate and the saved movie select the same ones."""
    for observation, status in zip(criterion.get("observations", []), info["observations"]):
        frame = arts.get(observation["artifact"], {})
        timestamp = frame.get("at_s")
        if (observation["level"] == "video" and observation.get("state", "after") == state
                and frame.get("derived_from") == video["artifact"] and not frame.get("at_s_estimated")
                and not frame.get("sheet") and finite_number(timestamp)
                and video["start_s"] <= timestamp < video["end_s"]):
            yield observation, status, frame


def review_problems(out, record, plan, attempt, evaluation=None):
    """A selected movie must show screen content that was actually reviewed against expectations."""
    if evaluation is None:
        evaluation, _, _ = _inputs(out, record)
    criteria = {c["id"]: c for c in record["criteria"]}
    arts = {a["id"]: a for a in record["artifacts"]}
    systems = {s["id"]: s for s in plan["systems"]}
    captured = {cp["id"]: cp for cp in (attempt.get("manifest") or {}).get("checkpoints", [])}
    state = attempt["state"]
    problems = []
    for checkpoint in plan["checkpoints"]:
        if systems[checkpoint["system"]]["kind"] not in UI_KINDS:
            continue
        actual = captured.get(checkpoint["id"])
        if actual is None and state == "before":
            continue  # This screen could not be reached without the feature.
        video = (actual or {}).get("video")
        criterion = criteria.get(checkpoint["criterion"])
        reviewed = False
        if video and criterion:
            info = evaluation[criterion["id"]]
            reviewed = any(status[0] in (("ok", "failed") if state == "before" else ("ok",))
                           for _, status, _ in segment_reviews(criterion, info, arts, video, state))
        if not reviewed:
            problems.append(f"{checkpoint['id']}: no reviewed {state} raw-video keyframe within its segment")
    return problems


def review_context(out, record, use_case_id, run_id, evaluation=None, broken=None, invalid=None):
    plan = next((p for p in record.get("use_cases", []) if p["id"] == use_case_id), None)
    run = next((r for r in record["runs"] if r["id"] == run_id), None)
    if not plan or not run or run.get("scenario", {}).get("use_case") != use_case_id:
        raise RecordError("review requires a recorded attempt of the selected use case")
    _, broken, invalid = _inputs(out, record, evaluation, broken, invalid)
    cases = _checkpoint_cases((run,), (cp["test"] for cp in plan["checkpoints"]))
    return _attempt(out, record, plan, run, {a["id"]: a for a in record["artifacts"]}, broken, invalid, cases)


def review_video_problem(artifact, plan, attempt, arts, broken, input_sha256):
    """Shared provenance/freshness check for a saved movie, including diagnostic failed/partial attempts.
    Counting a movie toward completion additionally requires a usable attempt and reviewed raw frames."""
    run = attempt["run"]
    problem = _owned(artifact, run, broken, ("review_video",))
    if problem:
        return problem
    if [c["checkpoint"] for c in artifact.get("chapters", [])] != [c["id"] for c in plan["checkpoints"]]:
        return "review video chapters do not cover every planned checkpoint in order"
    if artifact.get("input_sha256") != input_sha256:
        return "review video is stale; regenerate it after the last evidence change"
    if not artifact.get("sources"):
        return "review video names no original evidence"
    scenario = run.get("scenario", {})
    required_sources = {scenario.get("source_artifact"), scenario.get("manifest_artifact")} - {None}
    for cp in (attempt.get("manifest") or {}).get("checkpoints", []):
        required_sources.update(cp.get("evidence", []))
        if cp.get("video"):
            required_sources.add(cp["video"]["artifact"])
    if not required_sources <= set(artifact["sources"]):
        return "review video omits original checkpoint evidence"
    for aid in artifact["sources"]:
        source = arts.get(aid)
        # Only this run's auxiliary console log may be empty; checkpoints and movies need bytes.
        own_log = source is not None and source["kind"] == "log" and aid == run.get("log")
        problem = _owned(source, run, broken, allow_empty=own_log)
        if not problem and source["kind"] in PRESENTATION_KINDS:
            problem = "review video source is another presentation"
        if problem:
            return problem
    return None


def comparison_attempts(attempts):
    """The (before, after) attempts a before/after movie shows: the latest complete passing head attempt, else
    the latest head attempt, with the latest usable base attempt recorded on the same device."""
    def device(attempt):
        return (attempt.get("manifest") or {}).get("device")
    heads = [a for a in attempts if a["run"].get("label") == "head" and a["integrity_ok"]]
    bases = [a for a in attempts if a["run"].get("label") == "base" and a["integrity_ok"]
             and any(cp.get("evidence_ok") for cp in a["checkpoints"])]
    for after in sorted(heads, key=lambda a: a["status"] == "ok")[::-1]:
        before = next((a for a in reversed(bases) if device(a) == device(after)), None)
        if before:
            return before, after
    return None


def comparison_input_digest(before_sha256, after_sha256):
    return digest({"before": before_sha256, "after": after_sha256})


def before_after_status(out, record, plan, result, evaluation=None, broken=None):
    """(pair to show or None, fresh movie or None, latest movie or None) of one use case."""
    if broken is None:
        broken = artifact_problems(out, record)
    movies = [a for a in record["artifacts"] if a["kind"] == "before_after_video" and a.get("use_case") == plan["id"]]
    latest = movies[-1] if movies else None
    attempts = {a["run_id"]: a for a in result.get("attempts", [])}
    pair = comparison_attempts(list(attempts.values()))
    known = {a["id"] for a in record["artifacts"]}
    for movie in reversed(movies):
        before, after = (attempts.get(run_id) for run_id in movie["runs"])
        if not before or not after or movie["id"] in broken or any(a not in known or a in broken for a in movie["sources"]):
            continue
        if ((before["state"], after["state"]) != ("before", "after")
                or [chapter["checkpoint"] for chapter in movie["chapters"]] != [cp["id"] for cp in plan["checkpoints"]]):
            continue
        digests = [use_case_input_digest(out, record, plan, a["run"], evaluation, broken) for a in (before, after)]
        if movie["input_sha256"] == comparison_input_digest(*digests):
            return pair, movie, latest
    return pair, None, latest


def before_after_problems(out, record, results, evaluation=None, broken=None):
    """Every use case with a comparable pair of attempts has one fresh movie showing both side by side."""
    problems = []
    for plan in record.get("use_cases", []):
        pair, fresh, latest = before_after_status(out, record, plan, results[plan["id"]], evaluation, broken)
        if fresh or not (pair or latest):
            continue
        command = f"run before_after_video.py <out> {plan['id']}"
        problems.append(f"{plan['id']}: " + (f"{latest['id']}: before/after video is stale; {command} after the last evidence change"
                                             if latest else f"no before/after video; {command}"))
    return problems


def evaluate_use_cases(out, record, evaluation=None, broken=None, invalid=None, require_video=True):
    evaluation, broken, invalid = _inputs(out, record, evaluation, broken, invalid)
    arts = {a["id"]: a for a in record["artifacts"]}
    plans = {plan["id"]: plan for plan in record.get("use_cases", [])}
    runs = {run["id"]: run for run in record["runs"]
            if run.get("scenario", {}).get("use_case") in plans}
    # _inputs first restores legacy cases from the captured JUnit. Index only this
    # evaluation's checkpoint selectors, keeping duplicate matches ambiguous.
    selectors = {cp["test"] for plan in plans.values() for cp in plan["checkpoints"]}
    cases = _checkpoint_cases(runs.values(), selectors)
    results = {}
    for plan in record.get("use_cases", []):
        uid = plan["id"]
        attempts = [_attempt(out, record, plan, run, arts, broken, invalid, cases) for run in runs.values()
                    if run.get("scenario", {}).get("use_case") == uid]
        head = [attempt for attempt in attempts if attempt["run"].get("label") == "head"]
        before = [attempt for attempt in attempts if attempt["run"].get("label") == "base"]
        result = {"status": "Unverified", "problems": [], "attempts": attempts, "before_gaps": [],
                  "failed_criteria": [], "videos": [], "videos_by_state": {"before": [], "after": []}}
        problems = result["problems"]
        passed = [attempt for attempt in head if attempt["status"] == "ok"]
        failed = [attempt for attempt in head if attempt["status"] == "failed"]
        result["failed_criteria"] = sorted({cid for attempt in failed for cid in attempt["failed_criteria"]})
        if len(passed) < MIN_E2E_REPEATS:
            problems.append(f"{len(passed)} complete passing head attempts; {MIN_E2E_REPEATS} are required")
        for attempt in head:
            if attempt["status"] != "ok":
                problems.extend(f"{attempt['run_id']}: {note}" for note in attempt["problems"])
        tokens = [attempt["run"].get("scenario", {}).get("run_token") for attempt in attempts]
        if len(tokens) != len(set(tokens)):
            problems.append("scenario attempts reuse a run token")
        usable_before = [attempt for attempt in before if attempt["integrity_ok"]
                         and any(cp.get("evidence_ok") for cp in attempt["checkpoints"])]
        if not usable_before:
            problems.append("no valid recorded before attempt with observed evidence at the pinned base")
        for attempt in before:
            result["before_gaps"].extend(f"{attempt['run_id']}: {note}" for note in attempt["problems"])
            if not attempt["integrity_ok"]:
                problems.extend(f"{attempt['run_id']}: {note}" for note in attempt["problems"])
        for cid in plan["criteria"]:
            criterion = evaluation.get(cid)
            if not criterion:
                problems.append(f"unknown criterion {cid}")
            elif criterion.get("base_effective", criterion["effective"]) != "Verified":
                status = criterion.get("base_effective", criterion["effective"])
                problems.append(f"{cid} is {status}")
                if status == "Failed":
                    result["failed_criteria"].append(cid)
        video_problems = {"before": [], "after": []}
        for artifact in record["artifacts"]:
            if artifact["kind"] != "review_video" or artifact.get("use_case") != uid:
                continue
            owner = next((a for a in attempts if a["run_id"] == artifact.get("run")), None)
            if not owner:
                continue
            problem = review_video_problem(artifact, plan, owner, arts, broken,
                                           use_case_input_digest(out, record, plan, owner["run"], evaluation, broken))
            if not problem and owner["state"] == "after" and owner["status"] != "ok":
                problem = "after review video does not show a complete passing attempt"
            if not problem and owner["state"] == "before" and owner not in usable_before:
                problem = "before review video has no valid observed baseline checkpoint"
            if not problem:
                reviews = review_problems(out, record, plan, owner, evaluation)
                if reviews:
                    problem = "; ".join(reviews)
            if not problem:
                result["videos"].append(artifact["id"])
                result["videos_by_state"][owner["state"]].append(artifact["id"])
            else:
                video_problems[owner["state"]].append(f"{artifact['id']}: {problem}")
        if require_video:
            for state in ("before", "after"):
                if not result["videos_by_state"][state]:
                    problems.append(f"no fresh saved {state} review video for this use case")
                    problems.extend(video_problems[state])
        result["status"] = ("Failed" if failed or result["failed_criteria"] else "Verified" if not problems
                            else "Partial" if passed else "Unverified")
        results[uid] = result
    return results


def apply_use_case_ceilings(record, evaluation, results):
    """Keep the existing evaluation tuple API while making incomplete scenarios visible in AC verdicts."""
    if not record.get("use_cases") and not record["meta"].get("require_use_cases"):
        return
    for criterion in record["criteria"]:
        cid = criterion["id"]
        item = evaluation[cid]
        related = {plan["id"]: results[plan["id"]] for plan in record.get("use_cases", [])
                   if cid in plan["criteria"]}
        item["use_cases"] = related
        item["base_computed"], item["base_effective"] = item["computed"], item["effective"]
        if item["computed"] == "Failed":
            continue
        if any(cid in result["failed_criteria"] for result in related.values()):
            item["computed"] = item["effective"] = "Failed"
        elif item["computed"] == "NotApplicable":
            continue
        elif not related or any(result["status"] != "Verified" for result in related.values()):
            if item["computed"] == "Verified":
                item["computed"] = "Partial"
            if item["effective"] == "Verified":
                item["effective"] = "Partial"


def validate_demo_manifest(manifest, plans=None, normalized=False):
    """One continuous recording of every use case's happy path: where each use case and checkpoint
    happens on that recording's timeline. A demo run is presentation, never a use-case attempt."""
    key = "artifact" if normalized else "path"
    require(isinstance(manifest, dict) and set(manifest) == {"run_token", "video", "use_cases"},
            "demo manifest: expected run_token, video and use_cases")
    text(manifest["run_token"], "demo.run_token")
    if normalized:
        ident(manifest["video"], "ART", "demo.video")
    else:
        relative_path(manifest["video"], "demo.video")
    require(isinstance(manifest["use_cases"], list) and manifest["use_cases"], "demo.use_cases: expected a list")
    clock = 0.0
    for case in manifest["use_cases"]:
        require(isinstance(case, dict) and set(case) == DEMO_CASE_KEYS,
                f"demo use case: expected {sorted(DEMO_CASE_KEYS)}")
        ident(case["use_case"], "UC", "demo.use_case")
        uid = case["use_case"]
        text(case["correlation_id"], f"demo.{uid}.correlation_id")
        require(isinstance(case["systems"], dict), f"demo.{uid}.systems: expected an object")
        for sid, revision in case["systems"].items():
            text(sid, f"demo.{uid}.systems key")
            text(revision, f"demo.{uid}.systems.{sid}")
        _demo_span(case, clock, f"demo.{uid}")
        require(isinstance(case["checkpoints"], list) and case["checkpoints"], f"demo.{uid}.checkpoints: expected a list")
        inner = case["start_s"]
        for checkpoint in case["checkpoints"]:
            require(isinstance(checkpoint, dict) and set(checkpoint) == DEMO_CHECKPOINT_KEYS,
                    f"demo.{uid} checkpoint: expected {sorted(DEMO_CHECKPOINT_KEYS)}")
            ident(checkpoint["id"], "CP", f"demo.{uid}.checkpoint.id")
            pid = checkpoint["id"]
            text(checkpoint["correlation_id"], f"demo.{uid}.{pid}.correlation_id")
            json_value(checkpoint["actual"], f"demo.{uid}.{pid}.actual")
            _demo_span(checkpoint, inner, f"demo.{uid}.{pid}")
            require(checkpoint["end_s"] <= case["end_s"], f"demo.{uid}.{pid}: outside its use case's time range")
            inner = checkpoint["start_s"]
        clock = case["end_s"]
    if plans is not None:
        require([case["use_case"] for case in manifest["use_cases"]] == [plan["id"] for plan in plans],
                "demo manifest: use cases must be every planned use case, in plan order")
        for case, plan in zip(manifest["use_cases"], plans):
            require([cp["id"] for cp in case["checkpoints"]] == [cp["id"] for cp in plan["checkpoints"]],
                    f"demo.{plan['id']}: checkpoints must be every planned checkpoint, in plan order")


def _demo_span(item, earliest, where):
    require(all(finite_number(item.get(k)) and item[k] >= 0 for k in ("start_s", "end_s"))
            and item["end_s"] > item["start_s"], f"{where}: expected a finite increasing time range")
    require(item["start_s"] >= earliest, f"{where}: starts before the previous one on the recording")


def validate_demo(run):
    if "demo" not in run:
        return
    demo = run["demo"]
    required = {"run_token", "plans_sha256"}
    allowed = required | {"manifest", "manifest_artifact", "source_artifact"}
    require(isinstance(demo, dict) and required <= set(demo) and not set(demo) - allowed,
            f"{run['id']}.demo: invalid keys")
    text(demo["run_token"], f"{run['id']}.demo.run_token")
    require(isinstance(demo["plans_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", demo["plans_sha256"]),
            f"{run['id']}.demo.plans_sha256: invalid digest")
    require(("manifest" in demo) == ("manifest_artifact" in demo),
            f"{run['id']}.demo: manifest and manifest_artifact go together")
    for key in ("manifest_artifact", "source_artifact"):
        if key in demo:
            ident(demo[key], "ART", f"{run['id']}.demo.{key}")
    if "manifest" in demo:
        validate_demo_manifest(demo["manifest"], normalized=True)
        require("source_artifact" in demo, f"{run['id']}.demo: missing captured raw manifest")
    if "demo_problem" in run:
        text(run["demo_problem"], f"{run['id']}.demo_problem")


def plans_digest(plans):
    return digest({"use_cases": [plan_digest(plan) for plan in plans]})


def demo_run_problems(record, run, broken, invalid=None):
    """Why a demo run cannot be presented to a client as the feature working."""
    problems = []
    plans = record.get("use_cases", [])
    if run.get("level") != "e2e" or run.get("label") != "head":
        problems.append("a demo run is a head e2e run")
    # An untracked demo spec (--demo-spec) is the one uncommitted file a demo may run.
    if run.get("commit") != record["meta"].get("head") or (run.get("dirty") and not demo_spec_only(run)):
        problems.append("the demo run is not at the clean pinned head revision")
    usable = (invalid or {}).get(run["id"]) or run_problem(run, broken)
    if usable:
        problems.append(usable)
    junit = run.get("junit") or {}
    if junit and (junit.get("failures") or junit.get("errors") or not junit.get("passed")):
        problems.append("the demo run's tests did not all pass")
    if run.get("demo_problem"):
        problems.append(run["demo_problem"])
    demo = run.get("demo", {})
    manifest = demo.get("manifest")
    if demo.get("plans_sha256") != plans_digest(plans):
        problems.append("the demo run was recorded against other use-case plans")
    if manifest is None:
        return problems or ["the demo run has no captured demo manifest"]
    arts = {a["id"]: a for a in record["artifacts"]}
    for key, kinds in (("video", ("video",)), ("manifest_artifact", ("other",)), ("source_artifact", ("other",))):
        aid = manifest["video"] if key == "video" else demo.get(key)
        problem = _owned(arts.get(aid), run, broken, kinds, collected=key == "video")
        if problem:
            problems.append(f"{key}: {problem}")
    # validation.py guarantees one copy per demo file.
    for path, aid in zip(run.get("demo_spec", []), run.get("demo_spec_artifacts", [])):
        spec = arts.get(aid)
        problem = _owned(spec, run, broken, ("other",))
        if not problem and spec["sha256"] != run.get("demo_spec_sha256", {}).get(path):
            problem = f"{spec['id']} is not the demo file the run hashed"
        if problem:
            problems.append(f"demo_spec_artifacts: {problem}")
    duration = arts.get(manifest["video"], {}).get("video_duration_s")
    for case, plan in zip(manifest["use_cases"], plans):
        uid = plan["id"]
        revisions = {system["id"]: system["revisions"]["after"] for system in plan["systems"]}
        if case["systems"] != revisions:
            problems.append(f"{uid}: captured system revisions do not match the planned after revisions")
        if duration is not None and case["end_s"] > duration:
            problems.append(f"{uid}: its time range ends after the recording")
        for checkpoint, planned in zip(case["checkpoints"], plan["checkpoints"]):
            if checkpoint["correlation_id"] != case["correlation_id"]:
                problems.append(f"{uid} {planned['id']}: checkpoint names another correlation_id")
            if not exact_equal(checkpoint["actual"], planned["expected"]["after"]):
                problems.append(f"{uid} {planned['id']}: actual does not equal the planned after value")
    return problems


def demo_run(record, broken, invalid=None):
    """(latest demo run or None, its problems): the run a demo movie presents."""
    runs = [run for run in record["runs"] if "demo" in run]
    if not runs:
        return None, []
    return runs[-1], demo_run_problems(record, runs[-1], broken, invalid)


def demo_input_digest(record, run):
    """Freshness of the demo: the recorded run and every hashed input its picture and captions show."""
    arts = {a["id"]: a for a in record["artifacts"]}
    demo = run["demo"]
    files = [demo["manifest"]["video"], demo["manifest_artifact"], demo["source_artifact"],
             *run.get("demo_spec_artifacts", [])]
    plans = record.get("use_cases", [])
    return digest({"demo": run["id"], "files": [[aid, arts[aid]["sha256"]] for aid in files],
                   "plans": plans_digest(plans), "lang": record["meta"].get("lang", "ja"),
                   "feature": record["meta"].get("feature", ""),
                   "titles": [[p["id"], p["title"], [[c["id"], c["description"], c["system"]] for c in p["checkpoints"]]]
                              for p in plans],
                   "systems": [[p["id"], [[s["id"], s["name"], s["kind"]] for s in p["systems"]]] for p in plans]})


def demo_sources(run):
    demo = run["demo"]
    return sorted({demo["manifest"]["video"], demo["manifest_artifact"], demo["source_artifact"],
                   *run.get("demo_spec_artifacts", [])})


def demo_status(out, record, results=None, evaluation=None, broken=None, invalid=None):
    """(demo run or None, its problems, fresh demo artifact or None, latest demo artifact or None)."""
    if broken is None:
        broken = artifact_problems(out, record)
    demos = [a for a in record["artifacts"] if a["kind"] == "demo_video"]
    latest = demos[-1] if demos else None
    run, problems = demo_run(record, broken, invalid)
    if run is None or problems:
        return run, problems, None, latest
    want = demo_input_digest(record, run)
    arts = {a["id"]: a for a in record["artifacts"]}
    plans = [plan["id"] for plan in record.get("use_cases", [])]
    fresh = [a for a in demos if a.get("input_sha256") == want and a["id"] not in broken
             and a.get("commit") == record["meta"].get("head") and a.get("runs") == [run["id"]]
             and [chapter["use_case"] for chapter in a.get("chapters", [])] == plans
             and a.get("sources") == demo_sources(run)
             and a.get("captions") in arts and arts[a["captions"]]["kind"] == "captions"
             and a["captions"] not in broken]
    return run, problems, fresh[-1] if fresh else None, latest


def demo_problems(out, record, results=None, evaluation=None, broken=None, invalid=None):
    """The bundle carries one fresh, captioned demo cut from a single continuous recording of every use case."""
    run, problems, fresh, latest = demo_status(out, record, results, evaluation, broken, invalid)
    if fresh:
        return []
    if run is None:
        return ["no full happy-path demo video; record one continuous demo run of every use case with "
                "run_capture.py --demo-results, then run demo_video.py"]
    if problems:
        return [f"{run['id']}: demo run cannot be presented: {'; '.join(problems)}"]
    if latest:
        return [f"{latest['id']}: full happy-path demo video is stale; run demo_video.py after the last demo run"]
    return [f"no full happy-path demo video; run demo_video.py to present {run['id']}"]


def flow_devices(attempts):
    """Recorded devices in display order; absent metadata stays distinct from desktop and mobile."""
    present = {a["manifest"].get("device") for a in attempts
               if a["run"].get("label") in COMPARISON_LABELS and a.get("manifest") is not None}
    return [device for device in FLOW_DEVICES if device in present]


def flow_attempt(attempts, label, device=None):
    """One device's latest complete passing attempt with steps, else its latest with steps."""
    walked = [a for a in attempts if a["run"].get("label") == label and (a.get("manifest") or {}).get("steps")
              and a["manifest"].get("device") == device]
    passing = [a for a in walked if a["status"] == "ok" or (label == "base" and a["integrity_ok"])]
    return (passing or walked or [None])[-1]


def flow_problems(result):
    """Each recorded device needs before and after steps; another device cannot fill a missing state."""
    problems = []
    attempts = result.get("attempts", [])
    devices = flow_devices(attempts) or [None]
    for device in devices:
        prefix = f"{device}: " if device else "unspecified: " if len(devices) > 1 else ""
        for label in reversed(COMPARISON_LABELS):
            attempt = flow_attempt(attempts, label, device)
            if attempt is None:
                problems.append(f"{prefix}no screen-transition steps in any {label} attempt; "
                                "the e2e harness writes steps into its scenario manifest")
                continue
            if label == "head" and attempt["status"] != "ok" and any(
                    a["run"].get("label") == "head" and a["status"] == "ok"
                    and (a.get("manifest") or {}).get("device") == device for a in attempts):
                problems.append(f"{prefix}no complete passing head attempt recorded screen-transition steps")
            problems.extend(f"{prefix}{attempt['run_id']}: {note}" for note in attempt["flow_problems"])
    return problems
