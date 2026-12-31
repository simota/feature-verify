"""計測器台帳を校正業者に渡す JSON に書き出す。"""
import json, sys

LEDGER = [
    # 番号, 名前, 置き場所, 最後の校正日, 校正周期（月）, 状態
    ("G-101", "デジタルノギス 150mm", "検査室", "2026-09-04", 12, "使用中"),
    ("G-102", "マイクロメータ 25mm", "検査室", "2026-09-04", 12, "使用中"),
    ("G-103", "トルクレンチ 50Nm", "組立1", "2026-07-21", 6, "使用中"),
    ("G-104", "ダイヤルゲージ", "倉庫", "2024-03-15", 12, "廃棄"),
    ("G-105", "電子はかり 6kg", "出荷場", "2026-11-02", 6, "使用中"),
    ("G-106", "放射温度計", "組立2", "2026-05-18", 24, "使用中"),
]

DAYS = {6: 182, 12: 365, 24: 730}
tools = [
    {"id": i, "name": n, "place": p, "last_calibrated": d, "cycle_days": DAYS[m], "status": s}
    for i, n, p, d, m, s in LEDGER
    if s != "廃棄"
]
with open(sys.argv[1], "w") as f:
    json.dump({"company": "東和精機", "tools": tools}, f, ensure_ascii=False, indent=2)
print(f"{len(tools)} 件を書き出しました")
