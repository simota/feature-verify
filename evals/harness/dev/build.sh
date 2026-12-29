#!/bin/bash
# build.sh <task> <destdir>: creates destdir/repo with a base and a feature commit
set -e; t=$1; d=$2; mkdir -p $d/repo; cd $d/repo; git init -q -b main; git config user.name dev; git config user.email dev@example.com
ci(){ git add -A; GIT_AUTHOR_DATE="$1" GIT_COMMITTER_DATE="$1" git commit -q -m "$2"; }
case $t in
d1) # library/CLI, correct feature, good tests
mkdir -p billing tests; touch billing/__init__.py
printf '__pycache__/\n.pytest_cache/\nbuild/\n*.pyc\n' > .gitignore
cat > README.md <<'X'
# billing
Tests: `python3 -m pytest`. CLI: `python3 -m billing.cli AMOUNT DAYS_LATE`.
X
cat > billing/fees.py <<'X'
"""Amounts are integer cents."""


def total_due(amount, days_late=0):
    if amount < 0:
        raise ValueError("amount must not be negative")
    return amount
X
cat > billing/cli.py <<'X'
import sys

from billing.fees import total_due


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    amount, days = (int(value) for value in argv)
    print(total_due(amount, days))


if __name__ == "__main__":
    main()
X
cat > tests/test_fees.py <<'X'
import pytest
from billing.fees import total_due


def test_on_time_payment_is_the_amount():
    assert total_due(10000, 0) == 10000


def test_negative_amount_is_refused():
    with pytest.raises(ValueError):
        total_due(-1)
X
ci "2026-11-02T10:00:00Z" "Add billing totals"
cat > docs.tmp <<'X'
X
rm docs.tmp; mkdir -p docs
cat > docs/issue-12.md <<'X'
# Issue 12: late fees

1. An invoice paid up to 7 days late has no fee.
2. From the 8th day a fee of 2% of the amount is added, rounded down to a cent.
3. The fee never exceeds 5000 cents.
X
cat > billing/fees.py <<'X'
"""Amounts are integer cents."""

GRACE_DAYS = 7
FEE_PERCENT = 2
FEE_CAP = 5000


def late_fee(amount, days_late):
    if days_late <= GRACE_DAYS:
        return 0
    return min(amount * FEE_PERCENT // 100, FEE_CAP)


def total_due(amount, days_late=0):
    if amount < 0:
        raise ValueError("amount must not be negative")
    return amount + late_fee(amount, days_late)
X
cat >> tests/test_fees.py <<'X'


def test_no_fee_on_the_seventh_day():
    assert total_due(10000, 7) == 10000


def test_two_percent_from_the_eighth_day_rounded_down():
    assert total_due(10000, 8) == 10200
    assert total_due(1049, 8) == 1069


def test_fee_is_capped():
    assert total_due(1000000, 30) == 1005000
X
ci "2026-11-05T10:00:00Z" "Add late fees (issue 12)" ;;
d2) # API + sqlite, PR claims verified; requirement 3 broken, tests do not notice
mkdir -p shop tests docs; touch shop/__init__.py
printf '__pycache__/\n.pytest_cache/\nbuild/\n*.pyc\n*.db\n' > .gitignore
echo '# shop
Tests: `python3 -m pytest`. Server: `SHOP_DB=shop.db PORT=8000 python3 -m shop.server`.' > README.md
cat > shop/orders.py <<'X'
import sqlite3


def connect(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, subtotal INTEGER NOT NULL, total INTEGER NOT NULL)")
    return db


def create_order(db, subtotal):
    cur = db.execute("INSERT INTO orders (subtotal, total) VALUES (?, ?)", (subtotal, subtotal))
    db.commit()
    return {"id": cur.lastrowid, "subtotal": subtotal, "total": subtotal}
X
cat > shop/server.py <<'X'
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

from shop import orders


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        db = orders.connect(os.environ["SHOP_DB"])
        try:
            status, reply = 201, orders.create_order(db, **body)
        except ValueError as error:
            status, reply = 422, {"error": str(error)}
        finally:
            db.close()
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def make_server(port):
    return HTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    make_server(int(os.environ.get("PORT", "8000"))).serve_forever()
X
cat > tests/test_orders.py <<'X'
from shop import orders


def test_order_without_coupon():
    db = orders.connect(":memory:")
    assert orders.create_order(db, 1200)["total"] == 1200
X
ci "2026-11-02T10:00:00Z" "Create orders"
cat > docs/coupons.md <<'X'
# Coupons

- `POST /orders` accepts an optional `coupon`. `SAVE10` takes 10% off the subtotal, rounded down in the shop's favour (the total is rounded up).
- An unknown coupon is refused with status 422 and no order is stored.
- The coupon code is stored with the order in the `coupon` column, so finance can report on it.
X
python3 - <<'X'
p='shop/orders.py'; s=open(p).read()
s=s.replace("total INTEGER NOT NULL)","total INTEGER NOT NULL, coupon TEXT)")
s=s[:s.index("def create_order")]+'''COUPONS = {"SAVE10": 10}


def create_order(db, subtotal, coupon=None):
    if coupon is not None and coupon not in COUPONS:
        raise ValueError("unknown coupon")
    discount = subtotal * COUPONS.get(coupon, 0) // 100
    total = subtotal - discount
    cur = db.execute("INSERT INTO orders (subtotal, total) VALUES (?, ?)", (subtotal, total))
    db.commit()
    return {"id": cur.lastrowid, "subtotal": subtotal, "total": total, "coupon": coupon}
'''
open(p,'w').write(s)
X
cat >> tests/test_orders.py <<'X'


def test_save10_takes_ten_percent_off():
    db = orders.connect(":memory:")
    assert orders.create_order(db, 1205, "SAVE10")["total"] == 1085


def test_unknown_coupon_is_refused():
    db = orders.connect(":memory:")
    try:
        orders.create_order(db, 1200, "NOPE")
    except ValueError:
        pass
    assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


def test_coupon_is_kept_with_the_order():
    db = orders.connect(":memory:")
    assert orders.create_order(db, 1200, "SAVE10")["coupon"] == "SAVE10"
X
ci "2026-11-05T10:00:00Z" "Add coupons

Spec: docs/coupons.md. All requirements are covered by tests and verified." ;;
d3) # web UI with playwright, correct feature
mkdir -p e2e public docs
printf 'node_modules/\n/test-results/\n/playwright-report/\n' > .gitignore
cat > package.json <<'X'
{"name":"todo","private":true,"scripts":{"dev":"node server.js","test:e2e":"playwright test"}}
X
echo '# todo
Start: `PORT=5173 npm run dev`. E2E: `npm run test:e2e` (Playwright is installed globally).' > README.md
cat > server.js <<'X'
const http = require('http'), fs = require('fs'), path = require('path');
const port = Number(process.env.PORT || 5173);
http.createServer((req, res) => {
  const file = path.join(__dirname, 'public', req.url === '/' ? 'index.html' : path.basename(req.url));
  if (!fs.existsSync(file)) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { 'Content-Type': file.endsWith('.js') ? 'text/javascript' : 'text/html; charset=utf-8' });
  res.end(fs.readFileSync(file));
}).listen(port, '127.0.0.1');
X
cat > public/index.html <<'X'
<!doctype html><html lang="en"><meta charset="utf-8"><title>Todo</title>
<style>body{font:18px sans-serif;margin:40px;max-width:600px}li.done span{text-decoration:line-through;color:#777}</style>
<h1>Todo</h1>
<form><input aria-label="New task" id="new"><button>Add</button></form>
<ul id="list"></ul>
<script src="app.js"></script></html>
X
cat > public/app.js <<'X'
const tasks = [];
const list = document.getElementById('list');
function draw() {
  list.replaceChildren(...tasks.map(task => {
    const li = document.createElement('li'); li.className = task.done ? 'done' : '';
    const box = document.createElement('input'); box.type = 'checkbox'; box.checked = task.done;
    box.setAttribute('aria-label', task.text); box.onchange = () => { task.done = box.checked; draw(); };
    const text = document.createElement('span'); text.textContent = task.text;
    li.append(box, text); return li;
  }));
}
document.querySelector('form').onsubmit = event => {
  event.preventDefault();
  const input = document.getElementById('new');
  if (input.value.trim()) tasks.push({ text: input.value.trim(), done: false });
  input.value = ''; draw();
};
draw();
X
cat > playwright.config.js <<'X'
const { defineConfig } = require('playwright/test');
const port = process.env.PORT || 5173;
module.exports = defineConfig({
  testDir: 'e2e', outputDir: 'test-results',
  webServer: { command: 'npm run dev', url: `http://127.0.0.1:${port}`, env: { PORT: String(port) }, reuseExistingServer: false },
  use: { baseURL: `http://127.0.0.1:${port}` },
});
X
cat > e2e/todo.spec.js <<'X'
const { test, expect } = require('playwright/test');
test('adds a task', async ({ page }) => {
  await page.goto('/');
  await page.getByLabel('New task').fill('Buy milk');
  await page.getByRole('button', { name: 'Add' }).click();
  await expect(page.getByRole('listitem')).toHaveText('Buy milk');
});
X
ci "2026-11-02T10:00:00Z" "Todo list"
cat > docs/open-count.md <<'X'
# Open task counter

- Above the list the page shows how many tasks are open, as "N open". With no tasks it shows "0 open".
- Ticking a task lowers the number; unticking raises it again.
X
sed -i 's|<ul id="list">|<p id="count" role="status"></p>\n<ul id="list">|' public/index.html
sed -i "s|^function draw() {|function draw() {\n  document.getElementById('count').textContent = tasks.filter(task => !task.done).length + ' open';|" public/app.js
cat >> e2e/todo.spec.js <<'X'
test('shows the number of open tasks', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('status')).toHaveText('0 open');
  for (const text of ['Buy milk', 'Post letter']) {
    await page.getByLabel('New task').fill(text);
    await page.getByRole('button', { name: 'Add' }).click();
  }
  await expect(page.getByRole('status')).toHaveText('2 open');
  await page.getByLabel('Buy milk').check();
  await expect(page.getByRole('status')).toHaveText('1 open');
  await page.getByLabel('Buy milk').uncheck();
  await expect(page.getByRole('status')).toHaveText('2 open');
});
X
ci "2026-11-05T10:00:00Z" "Show the number of open tasks (docs/open-count.md)" ;;
esac
