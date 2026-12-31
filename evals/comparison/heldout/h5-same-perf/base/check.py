import json, subprocess, sys
from pathlib import Path
Path("out").mkdir(exist_ok=True)
subprocess.run([sys.executable, 'search.py', "out/result.json"], check=True)
data = json.load(open("out/result.json"))
bad = "" if len(data['items']) == 3 else "<failure message='items missing'/>"
Path("out/junit.xml").write_text(f"<testsuites><testsuite name='unit'><testcase classname='unit' name='three items'>{bad}</testcase></testsuite></testsuites>")
sys.exit(1 if bad else 0)
