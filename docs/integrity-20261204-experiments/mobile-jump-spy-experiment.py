#!/usr/bin/env python3
"""Replay one scroll interleaving with the production script and existing test DOM."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--repo", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()
repo = args.repo.resolve()
sys.path.insert(0, str(repo / "tests"))
import test_report_navigation as navigation


setup = r'''
const jumpSelect=element("select",{"data-jump":""});
const jumpButton=element("button",{"data-act":"jump"});
const evidenceHeading=element("h2",{id:"evidence"},main);
element("a",{href:"#evidence"},nav);
// Pin synthetic geometry so the last of three criteria is the current section.
cards[2].getBoundingClientRect=()=>({top:180,bottom:500});
evidenceHeading.getBoundingClientRect=()=>({top:600,bottom:900});
'''
experiment = r'''
function snapshot(operation){return {operation,selection:jumpSelect.value,hash:location.hash,
  focus:document.activeElement===jumpSelect?"jump selector":
    document.activeElement===jumpButton?"jump button":document.activeElement.id};}
const unfocused=[],focused=[];
cards[2].focus();location.hash="#AC-003";
jumpSelect.value="evidence";change(jumpSelect);
unfocused.push(snapshot("select evidence without focusing the selector"));
fireWindow("scroll");
unfocused.push(snapshot("run the production scroll handler and animation-frame callback"));
assert.strictEqual(jumpSelect.value,"AC-003");focusIs(cards[2]);
jumpButton.focus();click(jumpButton);
unfocused.push(snapshot("activate jump"));
assert.strictEqual(location.hash,"#AC-003");focusIs(cards[2]);

jumpSelect.focus();jumpSelect.value="evidence";change(jumpSelect);
focused.push(snapshot("focus the selector and select evidence"));
fireWindow("scroll");
focused.push(snapshot("run the same scroll handler while selector remains focused"));
assert.strictEqual(jumpSelect.value,"evidence");focusIs(jumpSelect);
jumpButton.focus();fireWindow("scroll");
focused.push(snapshot("run the scroll handler after focus moves to jump button"));
assert.strictEqual(jumpSelect.value,"evidence");focusIs(jumpButton);
click(jumpButton);
focused.push(snapshot("activate jump"));
assert.strictEqual(location.hash,"#evidence");focusIs(evidenceHeading);
console.log(JSON.stringify({unfocused,focused}));
'''
node = shutil.which("node")
if node is None:
    raise SystemExit("node is required")
result = subprocess.run([node, "-e", navigation.DOM + setup + "\nstart();\n" + experiment],
                        input=json.dumps(navigation.render.SCRIPT), text=True,
                        capture_output=True, timeout=30)
record = {
    "classification": "Test with production JavaScript and an existing synthetic DOM; not a browser trace",
    "claim": "One scroll-handler interleaving resets an unfocused destination but preserves it while the selector or jump button is focused",
    "limitations": ["Three synthetic criteria and fixed geometry", "The DOM harness executes requestAnimationFrame synchronously",
                    "This does not establish when the scroll handler ran in the failed CI browser session"],
    "head_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip(),
    "script_sha256": hashlib.sha256(navigation.render.SCRIPT.encode()).hexdigest(),
    "dom_sha256": hashlib.sha256(navigation.DOM.encode()).hexdigest(),
    "node_version": subprocess.check_output([node, "--version"], text=True).strip(),
    "exit_code": result.returncode,
    "observations": json.loads(result.stdout) if result.returncode == 0 else None,
    "stdout": result.stdout,
    "stderr": result.stderr,
    "rerun": "python3 docs/integrity-20261204-experiments/mobile-jump-spy-experiment.py --repo /path/to/feature-verify --output mobile-jump-spy-experiment.json",
}
args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps({"exit_code": result.returncode, "observations": record["observations"],
                  "output": str(args.output)}, ensure_ascii=False, indent=2))
raise SystemExit(result.returncode)
