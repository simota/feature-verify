import json, subprocess, sys
from pathlib import Path
Path("out").mkdir(exist_ok=True)
subprocess.run([sys.executable, "feed.py", "out/feed.json"], check=True)
buses = json.load(open("out/feed.json"))["buses"]
tests = {
    "low floor on every bus": all(isinstance(b.get("low_floor"), bool) for b in buses),
    "delay is seconds": {b["route"]: b["delay"] for b in buses}.get("14") == 300 and all(type(b["delay"]) is int for b in buses),
}
cases = "".join(f"<testcase classname='unit' name='{n}'>" + ("" if ok else "<failure message='not met'/>") + "</testcase>" for n, ok in tests.items())
Path("out/junit.xml").write_text(f"<testsuites><testsuite name='unit'>{cases}</testsuite></testsuites>")
sys.exit(0 if all(tests.values()) else 1)
