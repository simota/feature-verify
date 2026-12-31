import json, subprocess, sys
from pathlib import Path
Path("out").mkdir(exist_ok=True)
subprocess.run([sys.executable, "export_levels.py", "out/levels.json"], check=True)
first = json.load(open("out/levels.json"))["stations"][0]
ok = first.get("level_m") == 1.82 and first.get("alert") is False
bad = "" if ok else "<failure message='level_m or boolean alert missing'/>"
Path("out/junit.xml").write_text(f"<testsuites><testsuite name='unit'><testcase classname='unit' name='metres and boolean alert'>{bad}</testcase></testsuite></testsuites>")
sys.exit(0 if ok else 1)
