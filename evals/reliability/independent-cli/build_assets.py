#!/usr/bin/env python3
"""Build independent, deterministic acceptance inputs from the public contract.

This file imports no production code. Run only before sealing the holdout.
"""
import base64
import copy
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
HEAD, BASE = "a" * 40, "b" * 40
ARCHIVED_REPO = "/archived/feature-verify-holdout-source"


def dumps(value):
    return json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False) + "\n"


def clone(value):
    return copy.deepcopy(value)


def put(value, path, replacement):
    result = clone(value)
    cursor = result
    for key in path[:-1]:
        cursor = cursor[key]
    cursor[path[-1]] = replacement
    return result


def record():
    return {"schema_version": 1,
            "meta": {"feature": "注文金額の計算", "repo": ARCHIVED_REPO, "head": HEAD,
                     "base": BASE, "lang": "en", "assessor": "",
                     "created": "2026-01-01T00:00:00Z",
                     "profile": {"rules": 1, "files": [["pricing.py", "logic"]], "requires": []}},
            "criteria": [], "runs": [], "artifacts": [],
            "limitations": [], "decisions": [], "next_steps": []}


def add_artifact(rec, files, aid, kind, payload, run=None, commit=None):
    path = f"evidence/{kind}/{aid}.txt"
    data = payload.encode("utf-8") if isinstance(payload, str) else payload
    files[path] = base64.b64encode(data).decode("ascii")
    art = {"id": aid, "kind": kind, "path": path,
           "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    if run is not None:
        art.update(run=run, commit=commit)
    rec["artifacts"].append(art)
    return art


def unit_fixture(head_status="passed"):
    rec, files = record(), {}
    rec["criteria"] = [{"id": "AC-001", "statement": "The adjusted total is correct",
                        "source": "Public acceptance contract", "levels": ["unit"],
                        "checks": [{"run": "RUN-001", "test": "pricing::total", "level": "unit", "proof": True}],
                        "verdict": "Verified"}]
    for n, (label, status) in enumerate((("head", head_status), ("base", "failed")), 1):
        rid, aid, jid = f"RUN-{n:03d}", f"ART-{n * 2 - 1:03d}", f"ART-{n * 2:03d}"
        commit = rec["meta"][label]
        failure = status == "failed"
        detail = '<failure message="old calculation"/>' if failure else ""
        xml = f'<testsuite tests="1"><testcase classname="pricing" name="total">{detail}</testcase></testsuite>\n'
        add_artifact(rec, files, aid, "log", "recorded test output\n", rid, commit)
        add_artifact(rec, files, jid, "junit", xml, rid, commit)
        case = {"name": "total", "classname": "pricing", "status": status}
        if failure:
            case["message"] = "old calculation"
        rec["runs"].append({"id": rid, "level": "unit", "label": label, "commit": commit,
                            "cwd": ARCHIVED_REPO, "command": ["python3", "verify_total.py"],
                            "dirty": False, "timed_out": False, "exit_code": int(failure),
                            "duration_s": 0.03, "started": "2026-01-01T00:00:00Z",
                            "log": aid, "junit_artifact": jid,
                            "junit": {"tests": 1, "passed": int(not failure), "failures": int(failure),
                                      "errors": 0, "skipped": 0, "cases": [case]}})
    return {"record": rec, "files": files}


def planning_fixture():
    rec, files = record(), {}
    rec["criteria"] = [{"id": "AC-001", "statement": "The calculated amount is shown clearly",
                        "source": "Public acceptance contract", "levels": ["unit", "visual", "output"],
                        "expected": {"visual": "The amount is displayed", "before:visual": "The old amount is displayed",
                                     "output": "The new amount is returned", "before:output": "The old amount is returned"},
                        "verdict": "Unverified", "rationale": "Evidence capture is pending"}]
    rec["limitations"] = ["AC-001: evidence capture is pending"]
    add_artifact(rec, files, "ART-090", "other", b"preserve these bytes\x00\xff\n")
    return {"record": rec, "files": files}


def use_case():
    return {"id": "UC-001", "title": "Check the total", "criteria": ["AC-001"],
            "systems": [{"id": "service", "name": "Calculation service", "kind": "api",
                         "revisions": {"before": "old", "after": "new"}}],
            "checkpoints": [{"id": "CP-001", "system": "service", "criterion": "AC-001",
                             "description": "Read the total", "test": "pricing::total",
                             "expected": {"before": {"amount": 9, "ready": False, "note": None},
                                          "after": {"amount": 10, "ready": True, "tags": ["金額", 0, None]}}}],
            "rules": [{"id": "RL-001", "description": "Never expose an internal screen",
                       "screen": {"system": "service", "screen": "internal"}}]}


def oracle_merge(rec, fragments):
    """A small specification oracle for the valid fragments used by this suite."""
    result = clone(rec)
    for fragment in fragments:
        result["meta"].update(fragment.get("meta", {}))
        for item in fragment.get("criteria", []):
            old = next((c for c in result["criteria"] if c["id"] == item["id"]), None)
            incoming = clone(item)
            if old is None:
                result["criteria"].append(incoming)
            else:
                if "expected" in incoming:
                    incoming["expected"] = {**old.get("expected", {}), **incoming["expected"]}
                old.update(incoming)
        for plan in fragment.get("use_cases", []):
            if plan not in result.get("use_cases", []):
                result.setdefault("use_cases", []).append(clone(plan))
        for key in ("limitations", "decisions", "next_steps"):
            for item in fragment.get(key, []):
                if item not in result[key]:
                    result[key].append(item)
    result["criteria"].sort(key=lambda c: c["id"])
    if "use_cases" in result:
        result["use_cases"].sort(key=lambda c: c["id"])
    return result


def build():
    ASSETS.mkdir(exist_ok=True)
    verified = unit_fixture()
    planning = planning_fixture()
    fixtures = {"verified": verified, "planning": planning}
    cases = []

    def add(kind, title, fixture="planning", **details):
        cid = f"H{len(cases) + 1:03d}"
        cases.append({"id": cid, "kind": kind, "title": title, "fixture": fixture, **details})

    def bad_merge(title, value=None, raw=None, before=None, hint="fragment|criterion|criteria|meta|expected|invalid|object|list|key|recorded|unreadable|JSON|levels|proof|matches|AC-[0-9]+"):
        fragments = ([dumps(before)] if before is not None else []) + [raw if raw is not None else dumps(value)]
        add("invalid_merge", title, fragments=fragments, hint=hint)

    bad_merge("JSON null at the fragment root", None)
    bad_merge("JSON array at the fragment root", [{"criteria": []}])
    bad_merge("Unknown top level key", {"acceptance": []})
    bad_merge("Capture owned runs cannot be supplied", {"runs": []})
    bad_merge("Wrong metadata object shape", {"meta": []})
    bad_merge("Non scalar language selector", {"meta": {"lang": {"en": True}}})
    bad_merge("Profile requirement with nested array", {"meta": {"profile": {"rules": 1, "files": [], "requires": [["video"]]}}}, hint="profile|requires|pinned|requirement")
    bad_merge("Criteria collection is an object", {"criteria": {"AC-002": {}}})
    bad_merge("Criterion list contains null", {"criteria": [None]})
    bad_merge("Level list contains an object", {"criteria": [{"id": "AC-002", "levels": [{"unit": True}]}]})
    bad_merge("Duplicated level", {"criteria": [{"id": "AC-002", "levels": ["unit", "unit"]}]})
    bad_merge("Non scalar declared verdict", {"criteria": [{"id": "AC-002", "verdict": ["Verified"]}]})
    bad_merge("Check list contains a string", {"criteria": [{"id": "AC-002", "checks": ["RUN-999"]}]})
    bad_merge("Check boolean uses integer", {"criteria": [{"id": "AC-002", "levels": ["unit"], "checks": [{"run": "RUN-999", "level": "unit", "test": "pricing::total", "proof": 1}]}]})
    bad_merge("Observation boolean uses text", {"criteria": [{"id": "AC-001", "observations": [{"artifact": "ART-999", "level": "visual", "expected": "The amount is displayed", "observed": "The amount is displayed", "matches": "true"}]}]})
    bad_merge("Expectation text uses a number", {"criteria": [{"id": "AC-002", "expected": {"visual": 7}}]})
    bad_merge("Perf budget number is null", {"criteria": [{"id": "AC-002", "levels": ["perf"], "budget": {"wall_s": {"max_regression": None}}}]})
    bad_merge("Derived metric expression has wrong type", {"criteria": [{"id": "AC-002", "levels": ["perf"], "budget": {"rate": {"max_regression": 0.1, "derive": ["a", "b"]}}}]})
    bad_merge("Theorem dictionary has wrong shape", {"criteria": [{"id": "AC-002", "theorems": ["total"]}]})
    bad_merge("Append only explanation list contains an object", {"limitations": [{"AC-001": "pending"}]})
    bad_merge("Duplicate criterion IDs", {"criteria": [{"id": "AC-002"}, {"id": "AC-002"}]})
    uc = use_case()
    bad_merge("Transition rule system is an array", {"use_cases": [put(uc, ["rules", 0, "screen", "system"], ["service"])]}, hint="rule|screen|system|RL-|UC-")
    bad_merge("System revision is numeric", {"use_cases": [put(uc, ["systems", 0, "revisions", "after"], 3)]}, hint="revision|UC-|system|string")
    deep = 0
    for _ in range(104):
        deep = [deep]
    bad_merge("Use case expected JSON nesting exceeds its limit", {"use_cases": [put(uc, ["checkpoints", 0, "expected", "after"], deep)]}, hint="JSON|deep|nested|expected|CP-")
    bad_merge("Immutable statement replacement", {"criteria": [{"id": "AC-001", "statement": "Replace the original statement"}]}, hint="statement|recorded|change")
    bad_merge("Observation planned in the same transaction", {"criteria": [{"id": "AC-002", "levels": ["visual"], "expected": {"visual": "The amount is visible"}, "observations": [{"artifact": "ART-999", "level": "visual", "expected": "The amount is visible", "observed": "Visible", "matches": True}]}]}, hint="PLAN|earlier|before|expected")
    bad_merge("Later fragment failure rolls back an earlier valid fragment", {"criteria": [17]}, before={"meta": {"feature": "Changed only if the transaction succeeds"}, "next_steps": ["An earlier fragment"]})
    bad_merge("Malformed JSON syntax", raw='{"criteria": [}\n')
    bad_merge("Duplicate JSON object key", raw='{"next_steps": [], "next_steps": ["must not be used"]}\n')
    bad_merge("Nonfinite numeric literal", raw='{"criteria": [{"id": "AC-002", "budget": {"wall_s": {"max_regression": NaN}}}]}\n')
    bad_merge("Out of range JSON integer", raw='{"meta": {"feature": ' + "9" * 400 + '}}\n')
    bad_merge("Invalid UTF8 in a fragment", raw=None, value={})
    cases[-1]["fragments_b64"] = [base64.b64encode(b'{"meta":{"feature":"\xff"}}').decode("ascii")]
    cases[-1].pop("fragments")
    bad_merge("Too many new criteria in one fragment", {"criteria": [{"id": f"AC-{n:03d}", "levels": ["unit"]} for n in range(2, 8)]}, hint="criteria|five|5|at most")

    def invalid_record(title, path=None, value=None, raw=None, rec=None, hint="record|schema|meta|criterion|criteria|run|artifact|expected|invalid|object|list|JSON|unreadable"):
        candidate = rec if rec is not None else put(verified["record"], path, value) if path else verified["record"]
        add("invalid_record", title, fixture="verified", raw=raw if raw is not None else dumps(candidate), hint=hint)

    invalid_record("Record root is an array", raw="[]\n")
    invalid_record("Boolean schema version", ["schema_version"], True)
    invalid_record("Metadata is a list", ["meta"], [])
    invalid_record("Profile requirements include an object", ["meta", "profile", "requires"], [{"video": True}], hint="profile|requires|requirement")
    invalid_record("Profile requirements are duplicated", ["meta", "profile", "requires"], ["video", "video"], hint="profile|requires|requirement")
    invalid_record("Profile rules boolean", ["meta", "profile", "rules"], True)
    invalid_record("Profile file pair surface is an array", ["meta", "profile", "files"], [["pricing.py", ["logic"]]])
    invalid_record("Previous verdict has invalid nested value", ["meta", "previous"], {"path": "/archived/old-output", "sha256": "c" * 64, "head": BASE, "verdicts": {"AC-001": {"verdict": "Failed"}}})
    invalid_record("Required record list is null", ["runs"], None)
    invalid_record("Repeated criterion identity", ["criteria"], verified["record"]["criteria"] * 2)
    invalid_record("Record criterion check level is a list", ["criteria", 0, "checks", 0, "level"], ["unit"])
    invalid_record("Non boolean run timeout flag", ["runs", 0, "timed_out"], 0)
    invalid_record("Command contains a nested argument", ["runs", 0, "command"], ["python3", {"script": "test.py"}])
    invalid_record("Run level is an object", ["runs", 0, "level"], {"unit": True})
    invalid_record("JUnit numeric count is boolean", ["runs", 0, "junit", "tests"], True)
    invalid_record("JUnit aggregate contradicts cases", ["runs", 0, "junit", "passed"], 0)
    invalid_record("JUnit status is a list", ["runs", 0, "junit", "cases", 0, "status"], ["passed"])
    invalid_record("JUnit attachments are an object", ["runs", 0, "junit", "cases", 0, "attachments"], {"one": "capture.png"})
    env = {"namespace": "vs_012345abcdef_0011223344556677", "checkout_id": "012345abcdef", "host": "127.0.0.1", "ports": {"WEB": 8080}, "runtime_dir": "/archived/runtime", "browser_profile_dir": "/archived/runtime/browser"}
    invalid_record("Environment port map is a list", ["runs", 0, "environment"], put(env, ["ports"], [["WEB", 8080]]))
    invalid_record("Environment port is boolean", ["runs", 0, "environment"], put(env, ["ports", "WEB"], True))
    demo = {"run_token": "fixed-token", "plans_sha256": "d" * 64}
    demo_record = clone(verified["record"])
    demo_record["runs"][0].update(demo=demo, demo_spec=["demo.py"], demo_spec_artifacts=None)
    invalid_record("Demo source artifact collection is null", rec=demo_record, hint="demo|artifact|list|RUN-")
    demo_record = clone(demo_record)
    demo_record["runs"][0]["demo_spec_artifacts"] = {"ART-099": "not an array"}
    invalid_record("Demo source artifact collection is a mapping", rec=demo_record, hint="demo|artifact|list|RUN-")
    invalid_record("Artifact kind is an object", ["artifacts", 0, "kind"], {"log": True})
    invalid_record("Artifact path escapes evidence", ["artifacts", 0, "path"], "evidence/log/../../escape.txt")
    invalid_record("Artifact byte count is negative", ["artifacts", 0, "bytes"], -1)
    dimensions = clone(verified["record"])
    dimensions["artifacts"][0].update(width=True, height=1)
    invalid_record("Artifact dimension is boolean", rec=dimensions)
    invalid_record("Optional artifact use case is null", ["artifacts", 0, "use_case"], None)
    invalid_record("Artifact frames contain an object", ["artifacts", 0, "frames"], [{"id": "ART-999"}])
    invalid_record("Use case rule system is a mapping", ["use_cases"], [put(uc, ["rules", 0, "screen", "system"], {"id": "service"})], hint="rule|screen|system|UC-|RL-")
    scenario = {"use_case": "UC-001", "run_token": "fixed-token", "plan_sha256": "d" * 64,
                "manifest_artifact": "ART-098", "source_artifact": "ART-099",
                "manifest": {"use_case": "UC-001", "run_token": "fixed-token", "correlation_id": "order-1",
                             "systems": {"service": "new"}, "checkpoints": [], "device": None}}
    invalid_record("Scenario device explicitly null", ["runs", 0, "scenario"], scenario, hint="device|desktop|mobile|manifest")
    invalid_record("Record contains duplicate JSON key", raw=dumps(verified["record"]).replace('"schema_version": 1,', '"schema_version": 1, "schema_version": 1,'))
    invalid_record("Record finite numeric domain overflow", raw=dumps(verified["record"]).replace('"duration_s": 0.03', '"duration_s": 1e999', 1))
    invalid_record("Record omits mandatory list", rec={key: value for key, value in verified["record"].items() if key != "decisions"})
    invalid_record("Run list element has wrong shape", ["runs", 0], "RUN-001")

    def good_merge(title, fragments, fixture="planning"):
        add("positive_merge", title, fixture=fixture, fragments=[dumps(f) for f in fragments],
            expected_record=oracle_merge(fixtures[fixture]["record"], fragments))

    good_merge("Empty fragment remains accepted", [{}])
    good_merge("Non ASCII metadata and explanations are preserved", [{"meta": {"feature": "合計が正しく表示される 🌸"}, "next_steps": ["実行結果を確認する"]}])
    good_merge("Partial criterion update preserves planned fields", [{"criteria": [{"id": "AC-001", "rationale": "The next run will supply evidence"}]}])
    good_merge("Levels can grow", [{"criteria": [{"id": "AC-001", "levels": ["unit", "visual", "output", "video"]}]}])
    good_merge("Append only sections retain order and remove duplicates", [{"limitations": ["AC-001: evidence capture is pending", "AC-001: a review is scheduled"], "next_steps": ["Review evidence", "Review evidence"]}])
    good_merge("Unknown run is an evidence gap rather than malformed JSON", [{"criteria": [{"id": "AC-001", "checks": [{"run": "RUN-999", "test": "pricing::future", "level": "unit", "proof": False}]}]}])
    good_merge("Unknown artifact may be cited after prior planning", [{"criteria": [{"id": "AC-001", "observations": [{"artifact": "ART-999", "level": "visual", "expected": "The amount is displayed", "observed": "The amount is displayed", "matches": True}]}]}])
    good_merge("A new expectation extends the existing map", [{"criteria": [{"id": "AC-001", "levels": ["unit", "visual", "output", "video"], "expected": {"video": "The total changes visibly"}}]}])
    good_merge("Valid budget zero and derived ratio preserve numeric values", [{"criteria": [{"id": "AC-002", "statement": "The request is fast enough", "levels": ["perf"], "budget": {"wall_s": {"max_regression": 0, "limit": 2.5}, "rate": {"max_regression": 0.1, "direction": "higher", "derive": "items / wall_s"}}, "verdict": "Unverified"}]}])
    good_merge("Use case plans accept nested JSON values and valid transition rules", [{"use_cases": [uc]}])
    good_merge("Multiple valid fragments commit together", [{"next_steps": ["First step"]}, {"meta": {"feature": "Price adjustment"}, "next_steps": ["Second step"]}])
    good_merge("Existing evidence survives a harmless explanation update", [{"decisions": ["The recorded unit evidence is retained"]}], fixture="verified")

    def compatible(title, fixture, expected, gate_ok=None):
        name = f"compatible-{len(cases)+1}"
        fixtures[name] = fixture
        add("compatible_record", title, fixture=name, expected=expected, gate_ok=gate_ok)

    compatible("Archived legacy unit evidence remains Verified", clone(verified), {"AC-001": ["Verified", "Verified", {"unit": "ok"}]}, True)
    modern = clone(verified)
    for run in modern["record"]["runs"]:
        run["junit_paths_version"] = 2
    compatible("Version two JUnit without file names remains supported", modern, {"AC-001": ["Verified", "Verified", {"unit": "ok"}]}, True)
    environment = clone(verified)
    environment["record"]["runs"][0]["environment"] = put(env, ["ports"], {"LOW": 1, "HIGH": 65535})
    compatible("Valid optional run environment retains the same verdict", environment, {"AC-001": ["Verified", "Verified", {"unit": "ok"}]}, True)
    failed = unit_fixture("failed")
    failed["record"]["criteria"][0]["verdict"] = "Failed"
    failed["record"]["limitations"] = ["AC-001: the current behavior fails"]
    compatible("Recorded head failure stays Failed", failed, {"AC-001": ["Failed", "Failed", {"unit": "failed"}]}, True)
    hidden = clone(failed)
    hidden["record"]["criteria"][0].update(verdict="NotApplicable", rationale="The client requested an exclusion")
    compatible("Declaring out of scope cannot erase a known failure", hidden, {"AC-001": ["Failed", "Failed", {"unit": "failed"}]}, False)
    cautious = clone(verified)
    cautious["record"]["criteria"][0].update(verdict="Partial", rationale="A manual decision retains caution")
    cautious["record"]["limitations"] = ["AC-001: a manual decision retains caution"]
    compatible("Cautious declared verdict is retained", cautious, {"AC-001": ["Verified", "Partial", {"unit": "ok"}]}, True)
    missing = clone(verified)
    missing["record"]["criteria"][0]["checks"][0]["run"] = "RUN-999"
    compatible("Unknown evidence reference remains a reportable gap", missing, {"AC-001": ["Unverified", "Unverified", {"unit": "missing"}]}, False)
    corrupt = clone(verified)
    corrupt["files"]["evidence/junit/ART-002.txt"] = base64.b64encode(b"tampered evidence\n").decode()
    compatible("Changed evidence cannot still be Verified", corrupt, {"AC-001": ["Unverified", "Unverified", {"unit": "weak"}]}, False)
    unicode_record = clone(verified)
    unicode_record["record"]["artifacts"][0].update(note="", origin="", source="", captured="")
    unicode_record["record"]["criteria"][0]["statement"] = "金額を確認できる <strong>表示</strong> & total"
    compatible("Optional empty artifact text and Unicode remain readable", unicode_record, {"AC-001": ["Verified", "Verified", {"unit": "ok"}]}, True)
    empty = {"record": record(), "files": {}}
    compatible("Empty planned record reports evidence gaps without a shape error", empty, {}, False)
    plan_only = clone(planning)
    plan_only["record"]["use_cases"] = [uc]
    compatible("A valid use case plan remains readable before capture", plan_only, {"AC-001": ["Unverified", "Unverified", {"unit": "missing", "visual": "missing", "output": "missing"}]}, False)
    pending = clone(verified)
    pending["record"]["runs"][0]["scenario"] = {"use_case": "UC-001", "run_token": "fixed-token", "plan_sha256": "d" * 64}
    compatible("Incomplete captured scenario binding has a valid record shape", pending, {"AC-001": ["Verified", "Verified", {"unit": "ok"}]}, True)

    marker = {"pid": "$RUNNER_PID", "level": "unit", "label": "head", "use_case": None,
              "command": "independent diagnostic marker", "started_epoch": "$NOW"}
    corrupt_markers = [
        ("Live marker omits required presentation fields", {"pid": "$RUNNER_PID"}),
        ("Live marker level is an unhashable array", put(marker, ["level"], ["unit"])),
        ("Live marker time has a nonnumeric type", put(marker, ["started_epoch"], "yesterday")),
        ("Marker PID is outside the process ID range", put(marker, ["pid"], 10 ** 400)),
        ("Live marker elapsed time overflows", put(marker, ["started_epoch"], -(10 ** 400))),
        ("Marker JSON root is null", None),
    ]
    for title, value in corrupt_markers:
        add("progress_isolation", title, fixture="verified", marker=value,
            expected={"AC-001": ["Verified", "Verified", {"unit": "ok"}]})
    add("progress_isolation", "Diagnostic directory is a regular file", fixture="verified", marker_file=True,
        expected={"AC-001": ["Verified", "Verified", {"unit": "ok"}]})
    add("progress_isolation", "Well formed live marker remains compatible", fixture="verified", marker=marker,
        expected={"AC-001": ["Verified", "Verified", {"unit": "ok"}]})
    for obstacle in ("evidence-root-symlink", "log-directory-symlink", "log-directory-file", "junit-directory-file"):
        add("capture_preflight", "Known evidence destination obstruction: " + obstacle, obstacle=obstacle)
    for title, value in (corrupt_markers[0], corrupt_markers[2], corrupt_markers[3]):
        add("capture_progress", "Capture survives optional diagnostic data: " + title, marker=value)

    (ASSETS / "fixtures.json").write_text(dumps(fixtures), encoding="utf-8")
    (ASSETS / "cases.json").write_text(dumps(cases), encoding="utf-8")
    (ASSETS / "source.json").write_text(dumps({"baseline_commit": "dd5ad35072296f1b76e3573f6ebcc9cc1d50e07e",
                                              "construction": "Public contract and immutable baseline files only; no candidate files or audit report read",
                                              "fixtures": "Independently synthesized JSON and evidence bytes",
                                              "case_count": len(cases)}), encoding="utf-8")
    print(json.dumps({"case_count": len(cases), "categories": {kind: sum(c["kind"] == kind for c in cases) for kind in sorted({c["kind"] for c in cases})}}))


if __name__ == "__main__":
    build()
