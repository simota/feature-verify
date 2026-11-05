"""Build a dashboard with problems: AC-001 as the demo, plus AC-002 unverified with a gap and AC-003 with no evidence."""
import sys, shutil, pathlib
sys.path.insert(0, "tests"); import test_pipeline as fx
lang, dest = sys.argv[1], pathlib.Path(sys.argv[2])
d = fx.Pipeline(); d.setUp()
if lang != "ja": d.merge({"meta": {"lang": lang}})
d.full_run(); d.merge_criterion()
code, out = d.merge({"criteria": [
  {"id": "AC-002", "statement": "A discount code that has expired is refused with a message naming the expiry date", "levels": ["unit", "e2e"], "rationale": "Not yet tested"},
  {"id": "AC-003", "statement": "The total is announced to screen readers", "levels": ["unit"]}]})
print(code, out[-400:])
fx.quiet(fx.render.main, str(d.out)); code, o = fx.quiet(fx.contract_check.main, str(d.out)); print("gate", code)
if dest.exists(): shutil.rmtree(dest)
shutil.copytree(d.out, dest)
