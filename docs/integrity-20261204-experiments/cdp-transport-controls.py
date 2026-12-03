#!/usr/bin/env python3
"""Replay six in-memory CDP adapter controls; this does not run a browser."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
import time


class Session:
    def __init__(self, reply):
        self.reply, self.handler, self.message, self.sent = reply, None, None, []

    def on(self, event, handler):
        assert event == "Target.receivedMessageFromTarget"
        self.handler = handler

    def remove_listener(self, event, handler):
        assert self.handler is handler
        self.handler = None

    def send(self, method, params=None):
        self.sent.append(method)
        if method == "Target.attachToTarget":
            assert params == {"targetId": "new", "flatten": False}
            return {"sessionId": "nested"}
        if method == "Target.sendMessageToTarget":
            assert self.handler is not None
            self.message = json.loads(params["message"])
            return {}  # The ACK deliberately contains no Runtime result.
        if method == "Target.getTargets":
            if self.message is not None:
                reply = {"id": self.message["id"], **self.reply}
                self.message = None
                self.handler({"sessionId": "nested", "message": json.dumps(reply)})
            return {"targetInfos": [{"targetId": "new", "type": "page", "browserContextId": "ctx"}]}
        raise AssertionError(method)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("Run without -O: these controls use assertions")
    repo = args.repo.resolve()
    subject = repo / "scripts/ui_browser_check.py"
    namespace = runpy.run_path(str(subject))
    review = namespace["Review"].__new__(namespace["Review"])
    pending = namespace["PopupContextPending"]
    cases = [
        ("nested-success", {"result": {"result": {"type": "number", "value": 42}}}, None),
        ("exact-context-pending", {"error": {"code": -32000, "message": "Cannot find default execution context"}}, pending),
        ("string-code-rejected", {"error": {"code": "-32000", "message": "Cannot find default execution context"}}, AssertionError),
        ("partial-message-rejected", {"error": {"code": -32000, "message": "Cannot find default execution context extra"}}, AssertionError),
        ("destroyed-context-rejected", {"error": {"code": -32000, "message": "Execution context was destroyed."}}, AssertionError),
        ("error-plus-result-rejected", {"error": {"code": -32000, "message": "Cannot find default execution context"}, "result": {}}, AssertionError),
    ]
    record = {
        "classification": "Six deterministic in-memory protocol-adapter controls; not a real-browser test",
        "claim": "The adapter separates the outer ACK from the nested Runtime result and narrowly classifies the exact missing-default-context error",
        "limitations": ["A fake CDP session dispatches one prepared response on the first getTargets call",
                        "No browser, renderer, network, or actual Playwright event dispatcher is executed",
                        "These cases do not test loaded/visible loops, DOM visibility, target discovery, cleanup, or timing races"],
        "required_cases": len(cases),
        "runtime_deadline_seconds_per_case": 1,
        "head_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip(),
        "source_reference": "Working-tree file hashes identify the executed code; HEAD does not imply a clean tree",
        "experiment_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "subject_source_sha256": hashlib.sha256(subject.read_bytes()).hexdigest(),
        "python_version": sys.version,
        "command": shlex.join([sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]]),
        "rerun": "python3 docs/integrity-20261204-experiments/cdp-transport-controls.py --repo /path/to/feature-verify --output cdp-transport-controls.json",
        "cases": [],
        "status": "failed",
    }
    try:
        for name, reply, expected in cases:
            session = Session(reply)
            trace = {"target": {"targetId": "new"}}
            case = {"name": name, "reply": reply,
                    "expected": expected.__name__ if expected else "nested Runtime value 42",
                    "status": "failed", "trace": trace, "sent_methods": session.sent}
            record["cases"].append(case)
            try:
                result = review._popup_runtime(session, "ctx", trace,
                                               {"expression": "42", "timeout": 2000}, time.monotonic() + 1)
            except Exception as error:
                case["observed"] = {"exception": type(error).__name__, "message": str(error)}
                assert expected is not None and type(error) is expected, (name, type(error), expected)
            else:
                case["observed"] = {"result": result}
                assert expected is None and result["result"]["value"] == 42, (name, result)
            assert session.handler is None
            assert trace["commands"][0]["event_pumps"] == 1
            case["status"] = "passed"
        record["status"] = "passed"
    except Exception as error:
        record["error"] = type(error).__name__ + ": " + str(error)
        raise
    finally:
        args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": record["status"], "passed": len(record["cases"]),
                      "classification": record["classification"], "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
