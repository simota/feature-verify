"""Synthetic acceptance workload. This is fixture code, never a subject import."""
import json
from pathlib import Path
import sys

mode, marker = sys.argv[1:3]
with Path(marker).open("a", encoding="utf-8") as stream:
    stream.write(json.dumps({"mode": mode}, ensure_ascii=False) + "\n")
out = Path("out")
out.mkdir(exist_ok=True)
status = Path("app/value.py").read_text(encoding="utf-8").strip()
failed = mode == "fail" or (mode == "auto" and status == "VALUE = 0")
if mode != "missing":
    failure = '<failure message="fixture assertion failed">expected a new value</failure>' if failed else ""
    (out / "junit.xml").write_text(
        '<testsuites><testsuite name="acceptance"><testcase classname="fixture_suite" name="assert_saved_payload">'
        + failure + '</testcase></testsuite></testsuites>', encoding="utf-8")
(out / "value.json").write_text(json.dumps({"value": 0 if failed else 1}), encoding="utf-8")
(out / "second.json").write_text(json.dumps({"note": "保存された結果"}), encoding="utf-8")
(out / "metrics.json").write_text('{"rows": 1}', encoding="utf-8")
(out / "media").mkdir(exist_ok=True)
(out / "media" / "screen.png").write_bytes(bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6390abb0f90f00035c01d2752aab940000000049454e44ae426082"))
(out / "media" / "recording.webm").write_bytes(b"\x1a\x45\xdf\xa3fixture-video")
print("fixture result", "failed" if failed else "passed", "保存済み")
sys.exit(1 if failed else 0)
