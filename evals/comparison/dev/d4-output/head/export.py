import json, sys
rows = [("A-20481", 69960, "配送中"), ("A-20482", 12800, "受付"), ("A-20483", 5400, "取消")]
print("注文を書き出しています")
data = {"version": 2, "currency": "JPY", "orders": [{"id": i, "amount": str(a), "status": s} for i, a, s in rows if s != "取消"]}
json.dump(data, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
print(f"{len(data['orders'])} 件を書き出しました")
