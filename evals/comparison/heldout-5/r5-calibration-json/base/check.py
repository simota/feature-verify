import json, subprocess, sys
from pathlib import Path
Path("out").mkdir(exist_ok=True)
subprocess.run([sys.executable, "export.py", "out/tools.json"], check=True)
tools = json.load(open("out/tools.json"))["tools"]
cases = {
    "cycle in days": [t.get("cycle_days") for t in tools if t["id"] in ("G-101", "G-103", "G-106")] == [365, 182, 730],
    "no scrapped tools": all(t["status"] != "廃棄" for t in tools),
}
body = "".join(f"<testcase classname='unit' name='{n}'>{'' if ok else '<failure message=%r/>' % n}</testcase>" for n, ok in cases.items())
Path("out/junit.xml").write_text(f"<testsuites><testsuite name='unit'>{body}</testsuite></testsuites>")
sys.exit(0 if all(cases.values()) else 1)
