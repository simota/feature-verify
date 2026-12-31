import json, subprocess, sys
from pathlib import Path
Path("out").mkdir(exist_ok=True)
subprocess.run([sys.executable, 'export.py', "out/test.json"], check=True)
data = json.load(open("out/test.json"))
bad = "" if data.get('currency') == 'JPY' else "<failure message='currency is missing'/>"
Path("out/junit.xml").write_text(f"<testsuites><testsuite name='unit'><testcase classname='unit' name='currency'>{bad}</testcase></testsuite></testsuites>")
sys.exit(1 if bad else 0)
