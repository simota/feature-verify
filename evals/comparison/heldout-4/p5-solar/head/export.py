"""発電所ごとの日次発電量を書き出す。"""
import json, os, sys

SITES = [
    ("S01", "東浜", 1240, "運転"),
    ("S02", "西丘", 860, "運転"),
    ("S03", "北浜", 0, "停止"),
    ("S04", "南原", 2010, "運転"),
    ("S05", "中洲", 730, "点検"),
]

rows = []
for code, name, kwh, status in SITES:
    if not kwh:
        continue
    rows.append({"code": code, "name": name, "energy_kwh": kwh, "status": status})

out = sys.argv[1]
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w") as f:
    json.dump({"date": "2026-12-20", "sites": rows}, f, ensure_ascii=False, indent=2)
print(f"{len(rows)} 件の発電所を書き出しました")
