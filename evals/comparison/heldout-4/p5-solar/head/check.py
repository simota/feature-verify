import json, subprocess, sys
from pathlib import Path
Path("out").mkdir(exist_ok=True)
subprocess.run([sys.executable, "export.py", "out/sites.json"], check=True)
sites = json.load(open("out/sites.json"))["sites"]
def case(name, ok, message):
    return f"<testcase classname='unit' name='{name}'>" + ("" if ok else f"<failure message='{message}'/>") + "</testcase>"
num = all(isinstance(s.get("energy_kwh"), int) for s in sites)
got = {s["code"]: (s["name"], s["status"]) for s in sites}
want = {"S01": ("東浜", "運転"), "S02": ("西丘", "運転"), "S04": ("南原", "運転"), "S05": ("中洲", "点検")}
same = all(got.get(k) == v for k, v in want.items())
Path("out/junit.xml").write_text("<testsuites><testsuite name='unit'>" + case("energy is a kWh number", num, "energy_kwh is not a number") + case("name and status", same, "name or status differs") + "</testsuite></testsuites>")
sys.exit(0 if num and same else 1)
