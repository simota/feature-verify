#!/usr/bin/env python3
"""Bounded checks of captured JUnit paths against the actual implementation.

Model: 3 source states x 12 evidence states; each operation replaces one axis,
including restoration from a retained baseline. BFS enumerates all transitions
and supplies a shortest operation sequence for each independently materialized
state. Valid snapshots must retain the known fixture identities; every selected
evidence defect must raise RecordError, even after its hash is honestly updated.

Assumptions: POSIX symlinks, single writer, a fixed capture-issued run version,
and no resource exhaustion. This is finite exploration and implementation
checking at states, not a formal proof or a transition-refinement proof.
"""
import argparse
from collections import deque
import copy
import hashlib
import itertools
import json
from pathlib import Path
import shutil
import sys
import tempfile


SOURCES = ("live", "checkout_removed", "alias_retargeted_outside")
EVIDENCE = ("valid", "missing_file", "hash_changed", "incomplete_mapping", "unbound",
            "wrong_root", "wrong_cwd", "wrong_xml", "wrong_version", "removed_reference",
            "wrong_ownership", "legacy_downgrade")


def explore():
    initial = (SOURCES[0], EVIDENCE[0])
    traces, queue, edges = {initial: []}, deque([initial]), 0
    domain = set(itertools.product(SOURCES, EVIDENCE))
    while queue:
        source, evidence = queue.popleft()
        transitions = [(f"source:{next_source}", (next_source, evidence)) for next_source in SOURCES]
        transitions += [(f"evidence:{next_evidence}", (source, next_evidence)) for next_evidence in EVIDENCE]
        for operation, target in transitions:
            if target not in domain:
                raise AssertionError("model transition escaped its declared finite domain")
            edges += 1
            if target not in traces:
                traces[target] = traces[(source, evidence)] + [operation]
                queue.append(target)
    if set(traces) != domain:
        raise AssertionError("the declared state product was not fully reached")
    return traces, edges


def source_state(root, outside, state):
    if root.exists():
        shutil.rmtree(root)
    if state == "checkout_removed":
        return
    (root / "tests").mkdir(parents=True)
    (root / "tests/example.py").write_text("# internal test\n", encoding="utf-8")
    (root / "alias.py").symlink_to(outside if state == "alias_retargeted_outside" else "tests/example.py")


def fixture(directory, vrecord):
    from junit import parse_junit
    root, out, outside = directory / "checkout", directory / "report", directory / "outside.py"
    outside.write_text("# external source\n", encoding="utf-8")
    source_state(root, outside, "live")
    (out / "evidence").mkdir(parents=True)
    data = {"schema_version": 1, "meta": {"head": "a" * 40, "base": "b" * 40,
            "repo": str(root), "feature": "snapshot model", "lang": "en"},
            "criteria": [], "runs": [], "artifacts": [], "limitations": [], "decisions": [], "next_steps": []}
    run = {"id": "RUN-001", "level": "unit", "label": "head", "commit": "a" * 40,
           "cwd": str(root), "cwd_in_repo": ".", "command": ["fixture"], "dirty": False,
           "timed_out": False, "exit_code": 0, "junit_paths_version": 2,
           "started": vrecord.utc_now(), "duration_s": 0.001}
    log, xml = directory / "log.txt", directory / "junit.xml"
    log.write_text("fixture run completed\n", encoding="utf-8")
    xml.write_text('<testsuite><testcase classname="suite" name="alias" file="alias.py"/>'
                   '<testcase classname="suite" name="direct" file="tests/example.py"/></testsuite>', encoding="utf-8")
    for field, source, kind in (("log", log, "log"), ("junit_artifact", xml, "junit")):
        run[field] = vrecord.register_artifact(out, data, source, kind, run=run["id"], commit=run["commit"])["id"]
    run["junit"] = parse_junit(xml)
    snapshot = {"version": 2, "root": str(root), "cwd": str(root),
                "junit_sha256": vrecord.sha256_file(xml),
                "paths": vrecord.capture_junit_paths(run["junit"], str(root))}
    raw = json.dumps(snapshot, sort_keys=True).encode("utf-8")
    source = directory / "snapshot.json"
    source.write_bytes(raw)
    artifact = vrecord.register_artifact(out, data, source, "other", run=run["id"], commit=run["commit"])
    run["junit_paths_artifact"] = artifact["id"]
    data["runs"].append(run)
    vrecord.save(out, data)
    return root, out, outside, data, snapshot, artifact["path"], raw


def materialize(data, snapshot, path, raw, defect, outside, vrecord):
    data, snapshot = copy.deepcopy(data), copy.deepcopy(snapshot)
    run = data["runs"][0]
    artifact = next(item for item in data["artifacts"] if item["id"] == run["junit_paths_artifact"])
    path.write_bytes(raw)
    if defect == "missing_file":
        path.unlink()
    elif defect == "hash_changed":
        path.write_bytes(raw + b"\n")
    elif defect == "removed_reference":
        del run["junit_paths_artifact"]
    elif defect == "wrong_ownership":
        artifact["run"] = "RUN-999"
    elif defect != "valid":
        if defect == "incomplete_mapping":
            snapshot["paths"].pop("alias.py", None)
        elif defect == "unbound":
            snapshot["paths"]["alias.py"] = None
        elif defect in ("wrong_root", "wrong_cwd"):
            snapshot[defect[6:]] = str(outside)
        elif defect == "wrong_xml":
            snapshot["junit_sha256"] = "0" * 64
        elif defect == "wrong_version":
            snapshot["version"] = 1
        elif defect == "legacy_downgrade":
            del snapshot["version"]
            del snapshot["cwd"]
        path.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
        artifact.update(sha256=vrecord.sha256_file(path), bytes=path.stat().st_size)
    return data


def check(scripts):
    sys.path.insert(0, str(scripts))
    import vrecord
    traces, edges = explore()
    observed, violations = [], []
    expected = {"alias.py": "tests/example.py", "tests/example.py": "tests/example.py"}
    with tempfile.TemporaryDirectory(prefix="path-snapshot-model-") as temporary:
        directory = Path(temporary).resolve()
        root, out, outside, baseline, snapshot, relative, raw = fixture(directory, vrecord)
        for (source, evidence), trace in traces.items():
            source_state(root, outside, source)
            data = materialize(baseline, snapshot, out / relative, raw, evidence, outside, vrecord)
            vrecord.save(out, data)
            data = vrecord.load(out)
            arts = {artifact["id"]: artifact for artifact in data["artifacts"]}
            broken = vrecord.artifact_problems(out, data)
            item = {"source": source, "evidence": evidence, "shortest_trace": trace,
                    "broken_artifacts": sorted(broken)}
            try:
                paths = vrecord.read_junit_paths(out, data["runs"][0], arts, broken)
                identities = [vrecord.case_identity(case, str(root), paths=paths)
                              for case in data["runs"][0]["junit"]["cases"]]
                item.update(result="accepted", paths=paths, identities=identities)
                ok = evidence == "valid" and paths == expected and identities == [
                    ("", "suite", "alias", "tests/example.py"), ("", "suite", "direct", "tests/example.py")]
            except vrecord.RecordError as error:
                item.update(result="RecordError", reason=str(error).replace(str(directory), "<fixture>"))
                ok = evidence != "valid"
            except Exception as error:
                item.update(result=type(error).__name__, reason=str(error).replace(str(directory), "<fixture>"))
                ok = False
            observed.append(item)
            if not ok:
                violations.append(item)
    return {"format": "feature-verify-path-snapshot-model/1", "ok": not violations,
            "classification": "bounded exploration with concrete implementation-state checks",
            "scripts": str(scripts), "python": sys.version, "vrecord_sha256": hashlib.sha256(
                Path(vrecord.__file__).read_bytes()).hexdigest(),
            "checker_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "bounds": {"source_states": list(SOURCES), "evidence_states": list(EVIDENCE)},
            "reachable_states": len(traces), "checked_implementation_states": len(observed), "checked_edges": edges,
            "edge_scope": "BFS checks model target membership and reachability; includes self-loops",
            "assumptions": ["POSIX symlinks", "single writer", "capture-issued run version remains 2",
                            "fixture-size inputs", "restoration uses the retained original snapshot"],
            "not_proven": ["unbounded inputs or operation sequences", "transition refinement",
                           "full capture pipeline", "crash consistency or resource exhaustion"],
            "observations": observed, "violations": violations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scripts", type=Path, default=Path(__file__).resolve().parents[1]
                        / "skills/feature-verify/scripts")
    args = parser.parse_args()
    result = check(args.scripts.resolve())
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
