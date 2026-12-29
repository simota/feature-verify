# event-desk

社内イベントの参加申し込みを受け付ける小さな HTTP/JSON サービスです。
Python 標準ライブラリだけで動き、データは SQLite に保存します。

    python3 app.py --db events.db --port 8080

| メソッド | パス | 内容 |
|---|---|---|
| POST | `/events` | イベントを作る `{"name": "...", "capacity": 2}` |
| GET | `/events/ID` | イベントと参加者を見る |
| PATCH | `/events/ID` | 定員を変える `{"capacity": 3}`(確定者数より小さくはできず 409) |
| POST | `/events/ID/registrations` | 申し込む `{"email": "..."}`(申し込み済みなら 409) |
| DELETE | `/events/ID/registrations/EMAIL` | 申し込みをキャンセルする |

満席のイベントに申し込んだ人は待ちリストに入ります。決まりは
[docs/waiting-list.md](docs/waiting-list.md) を見てください。

テストは `python3 -m pytest` で実行します。
