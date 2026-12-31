"""河川の水位を外部向けの JSON に書き出す。"""
import json, sys

READINGS = [
    {"id": "K01", "river": "高瀬川", "station": "上橋", "cm": 182, "limit": 250},
    {"id": "K02", "river": "高瀬川", "station": "中州", "cm": 264, "limit": 250},
    {"id": "K03", "river": "高瀬川", "station": "河口", "cm": 0, "limit": 200},
    {"id": "N01", "river": "西野川", "station": "大曲", "cm": 97, "limit": 180},
    {"id": "N02", "river": "西野川", "station": "水門前", "cm": 143, "limit": 180},
]
rows = [{"id": r["id"], "river": r["river"], "station": r["station"], "level_m": round(r["cm"] / 100, 2), "alert": r["cm"] >= r["limit"]}
        for r in READINGS if r["cm"]]
json.dump({"observed_at": "2026-11-18T06:00:00+09:00", "stations": rows}, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
print(f"{len(rows)} 地点を書き出しました")
