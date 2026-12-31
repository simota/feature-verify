import json, sys
# 系統, 行き先, 次の発車, 遅れ（分）, 低床車, 運行状況
BUSES = [
    ("11", "市民病院", "09:05", 0, True, "運行"),
    ("14", "港南台", "09:08", 5, True, "運行"),
    ("20", "大学前", "09:12", 2, False, "運行"),
    ("27", "流通団地", None, 0, False, "運休"),
    ("31", "空港", "09:20", 12, True, "運行"),
]
stops = []
for route, dest, next_time, delay, low_floor, status in BUSES:
    if next_time is None:
        continue
    stops.append({"route": route, "destination": dest, "next": next_time, "delay": delay * 60, "low_floor": low_floor, "status": status})
json.dump({"stop": "中央駅前", "updated": "2026-11-18T09:00:00+09:00", "buses": stops}, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
