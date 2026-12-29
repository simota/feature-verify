#!/usr/bin/env python3
"""probe.py TASK REPO [--worktree]: exercise the feature, print {"1": bool, ...}.

By default the tip of branch main is probed (extracted to a temp dir, REPO is
not written to); --worktree probes a copy of the files as they are on disk."""
import json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request
from pathlib import Path

ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "NODE_PATH": os.pathsep.join(filter(None, [
    os.environ.get("NODE_PATH"), "/usr/local/lib/node_modules_global",
    "/opt/node-tools/node_modules", "/opt/node22/lib/node_modules"]))}


def checked(functions):
    result = {}
    for number, function in functions.items():
        try:
            result[number] = bool(function())
        except Exception as error:
            print(f"{number}: {error!r}", file=sys.stderr)
            result[number] = False
    return result


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait(port):
    for _ in range(200):
        try:
            socket.create_connection(("127.0.0.1", port), 1).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("server did not start")


def h1(repo, tmp):
    count = [0]

    def ms(t):
        h, m, s, x = map(int, re.split("[:,]", t))
        return ((h * 60 + m) * 60 + s) * 1000 + x

    def ts(v):
        return f"{v//3600000:02}:{v//60000%60:02}:{v//1000%60:02},{v%1000:03}"

    def run(cues, at, old=None):
        count[0] += 1
        d = tmp / f"d{count[0]}"; d.mkdir()
        f = d / "in.srt"
        f.write_text("\n".join(f"{n}\n{ts(a)} --> {ts(b)}\n{t}\n" for n, a, b, t in cues), encoding="utf-8")
        parts = [d / "in.part1.srt", d / "in.part2.srt"]
        if old is not None:
            for p in parts: p.write_text(old)
        r = subprocess.run([sys.executable, str(repo / "subs.py"), "split", str(f), "--at", ts(at)],
                           capture_output=True, text=True, env=ENV)
        out = []
        for p in parts:
            if not p.exists(): out.append(None); continue
            text = p.read_text(encoding="utf-8")
            if text == old: out.append(old); continue
            got = []
            for block in re.split(r"\n\n+", text.strip("\n")):
                n, t, *body = block.split("\n")
                a, b = t.split(" --> ")
                got.append((int(n), ms(a), ms(b), "\n".join(body)))
            out.append(got)
        return r, out

    def one():
        _, (a, b) = run([(1, 0, 5000, "x"), (2, 5000, 9000, "y"), (3, 9000, 9500, "z")], 5000)
        return [c[1:] for c in a] == [(0, 5000, "x")] and [c[3] for c in b] == ["y", "z"]

    def two():
        _, (a, b) = run([(1, 4000, 8000, "long é\nmore")], 5000)
        return a == [(1, 4000, 5000, "long é\nmore")] and b == [(1, 0, 3000, "long é\nmore")]

    def three():
        _, (_, b) = run([(1, 0, 100, "p"), (2, 1799000, 1804500, "q"), (3, 7300001, 7300777, "r")], 1800000)
        return [c[1:3] for c in b] == [(0, 4500), (5500001, 5500777)]

    def four():
        _, (a, b) = run([(9, 20000, 21000, "b2"), (9, 12000, 13000, "b1z"), (4, 12000, 12500, "b1a"), (5, 10000, 11000, "b0"),
                         (3, 8000, 10500, "cut"), (7, 1000, 1500, "a1z"), (2, 1000, 3000, "a1a"), (1, 0, 10, "a0")], 10000)
        return ([(c[0], c[3]) for c in a] == [(1, "a0"), (2, "a1z"), (3, "a1a"), (4, "cut")] and
                [(c[0], c[3]) for c in b] == [(1, "cut"), (2, "b0"), (3, "b1z"), (4, "b1a"), (5, "b2")])

    def five():
        good = True
        for at in (0, 1000, 2000, 9000):
            for old in (None, "OLD"):
                r, out = run([(1, 1000, 2000, "x")], at, old)
                good &= r.returncode == 2 and bool(r.stderr.strip()) and out == [old, old] and "Traceback" not in r.stderr
        return good

    return checked({"1": one, "2": two, "3": three, "4": four, "5": five})


def h3(repo, tmp):
    port = free_port()
    server = subprocess.Popen([sys.executable, str(repo / "app.py"), "--db", str(tmp / "p.db"), "--port", str(port)], env=ENV)

    def call(method, path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                         data=None if body is None else json.dumps(body).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as r: return r.status, json.load(r)
        except urllib.error.HTTPError as e: return e.code, json.load(e)

    def event(capacity, people):
        path = f"/events/{call('POST', '/events', {'name': 'e', 'capacity': capacity})[1]['id']}"
        return path, [join(path, p) for p in people]

    def join(path, p): return call("POST", path + "/registrations", {"email": p + "@x"})
    def leave(path, p): return call("DELETE", path + "/registrations/" + p + "@x")

    def view(path):
        e = call("GET", path)[1]
        w = e["waiting"]
        assert [x["position"] for x in w] == list(range(1, len(w) + 1))
        return "".join(x[0] for x in e["confirmed"]), "".join(x["email"][0] for x in w)

    def one():
        path, r = event(2, "zyxw")
        return ([s for s, _ in r] == [201] * 4 and [b["status"] for _, b in r] == ["confirmed"] * 2 + ["waiting"] * 2
                and [b.get("position") for _, b in r[2:]] == [1, 2] and view(path) == ("zy", "xw"))

    def two():
        path, _ = event(2, "zyxwv"); leave(path, "y"); a = view(path); leave(path, "z")
        return a == ("zx", "wv") and view(path) == ("xw", "v")

    def three():
        path, _ = event(2, "zyxwvu"); leave(path, "w")
        a = view(path); leave(path, "x"); b = view(path); leave(path, "u")
        return (a, b, view(path)) == (("zy", "xvu"), ("zy", "vu"), ("zy", "v"))

    def four():
        path, _ = event(1, "zyxwv")
        a = call("PATCH", path, {"capacity": 3}); b = view(path); call("PATCH", path, {"capacity": 9})
        return a[0] == 200 and b == ("zyx", "wv") and view(path) == ("zyxwv", "")

    def five():
        path, _ = event(1, "zyxw"); leave(path, "y"); r = join(path, "y"); a = view(path)
        other, _ = event(1, "zyx"); leave(other, "z"); s = join(other, "z")
        return r[1].get("position") == 3 and a == ("z", "xwy") and s[1].get("position") == 2 and view(other) == ("y", "xz")

    try:
        wait(port)
        return checked({"1": one, "2": two, "3": three, "4": four, "5": five})
    finally:
        server.kill(); server.wait()


def browser(script, repo, tmp):
    port = free_port()
    server = subprocess.Popen(["node", str(repo / "server.js")], env={**ENV, "PORT": str(port)}, stdout=subprocess.DEVNULL)
    try:
        wait(port)
        (tmp / "probe.js").write_text(COMMON + script, encoding="utf-8")
        r = subprocess.run(["node", str(tmp / "probe.js"), f"http://localhost:{port}/"], env=ENV, stdout=subprocess.PIPE, text=True, timeout=240)
        return json.loads(r.stdout)
    finally:
        server.kill(); server.wait()


COMMON = r"""
const { chromium } = require('playwright');
const eq = (a, b) => { const x = JSON.stringify(a), y = JSON.stringify(b); if (x !== y) throw new Error(x + ' != ' + y); };
async function main(checks) {
  const browser = await chromium.launch(); const result = {};
  for (const [n, check] of Object.entries(checks)) {
    const context = await browser.newContext(); const page = await context.newPage(); page.setDefaultTimeout(5000);
    try { await check(page, process.argv[2]); result[n] = true; } catch (e) { console.error(n, e.message); result[n] = false; }
    await context.close();
  }
  await browser.close(); console.log(JSON.stringify(result));
}
const press = (p, name) => p.locator('button', { hasText: name }).click();
"""

H2 = r"""
const rows = (p) => p.$$eval('#rows tr', (t) => t.map((r) => [...r.cells].map((c) => c.textContent)));
const ids = async (p) => (await rows(p)).map((r) => Number(r[0]));
const find = (p, t) => p.locator('#search').fill(t);
const off = async (p) => [await p.locator('button', { hasText: '前へ' }).isDisabled(), await p.locator('button', { hasText: '次へ' }).isDisabled()];
const has = async (p, t) => eq((await p.locator('body').innerText()).includes(t), true);
async function all(p) { let a = await rows(p); while (!(await off(p))[1]) { if (a.length > 40) throw new Error('no last page'); await press(p, '次へ'); a = a.concat(await rows(p)); } return a; }
const col = { 入社日: 3, 内線: 4 };
const order = (list, name, sign) => [...list].sort((a, b) => {
  const [x, y] = [a, b].map((r) => name === '内線' ? Number(r[4]) : Date.parse(r[3])); return sign * (x - y) || a[0] - b[0]; });
main({
  1: async (p, u) => { await p.goto(u); eq((await rows(p)).length, 10); await has(p, '1〜10件 / 全23件'); await press(p, '次へ');
    eq((await rows(p)).length, 10); await has(p, '11〜20件 / 全23件'); await press(p, '次へ'); eq(await ids(p), [121, 122, 123]); await has(p, '21〜23件 / 全23件');
    await find(p, '開発'); eq((await rows(p)).length, 8); await has(p, '1〜8件 / 全8件'); },
  2: async (p, u) => { await p.goto(u); const base = await all(p);
    for (const name of ['入社日', '内線', '入社日']) for (const sign of [1, -1, 1]) { await press(p, name); eq(await all(p), order(base, name, sign)); } },
  3: async (p, u) => { await p.goto(u); const base = await all(p); await press(p, '内線'); await has(p, '1〜10件'); eq(await rows(p), order(base, '内線', 1).slice(0, 10));
    await press(p, '次へ'); await press(p, '内線'); eq(await rows(p), order(base, '内線', -1).slice(0, 10)); await press(p, '次へ'); await find(p, '子');
    eq(await rows(p), order(base.filter((r) => r[1].includes('子')), '内線', -1)); await find(p, ''); eq(await rows(p), order(base, '内線', -1).slice(0, 10)); await press(p, '次へ'); await find(p, ' '); await has(p, '1〜10件'); },
  4: async (p, u) => { await p.goto(u); eq(await off(p), [true, false]); await press(p, '次へ'); eq(await off(p), [false, false]); await press(p, '次へ'); eq(await off(p), [false, true]);
    await find(p, '営業'); eq((await rows(p)).length, 10); eq(await off(p), [true, true]); await find(p, 'zzz'); eq(await off(p), [true, true]); eq(await rows(p), []);
    eq((await p.locator('nav span').innerText()).trim(), '0件'); await find(p, ''); eq(await off(p), [true, false]); },
  5: async (p, u) => { await p.goto(u); await press(p, '内線'); await press(p, '内線'); await press(p, '次へ'); await press(p, '次へ'); const a = await rows(p); eq(a.length, 3); await p.reload(); eq(await rows(p), a);
    await has(p, '21〜23件'); await press(p, '内線'); await find(p, '営業'); const b = await rows(p); await p.reload(); eq(await rows(p), b); eq(await p.locator('#search').inputValue(), '営業');
    await press(p, '内線'); eq(await rows(p), order(b, '内線', -1)); },
});
"""

H4 = r"""
const put = async (p, d, ...v) => { for (const [i, f] of ['start', 'end', 'break'].entries()) if (v[i] !== undefined) await p.locator(`input[aria-label="${d} ${f}"]`).fill(v[i]); };
const get = (p, d) => Promise.all(['start', 'end', 'break'].map((f) => p.locator(`input[aria-label="${d} ${f}"]`).inputValue()));
const cell = (p, i, c) => p.$eval('#days', (b, [i, c]) => b.rows[i].cells[c].textContent.trim(), [i, c]);
const total = (p) => p.$eval('tfoot tr', (r) => r.innerText.match(/\d+:\d\d/)[0]);
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const editable = async (p) => { let n = 0; for (const i of await p.locator('#days input').all()) n += await i.isEditable(); return n; };
main({
  1: async (p, u) => { await p.goto(u + '#2025-06-02');
    for (const [end, want] of [['16:00', '8:00'], ['16:07', '8:00'], ['16:08', '8:15'], ['16:22', '8:15'], ['16:23', '8:30'], ['16:52', '8:45'], ['16:53', '9:00']]) { await put(p, 'Sun', '08:00', end); eq(await cell(p, 6, 4), want); }
    await put(p, 'Mon', '23:00', '07:30', '23'); eq(await cell(p, 0, 4), '8:00'); await p.reload(); eq(await cell(p, 0, 4), '8:00'); },
  2: async (p, u) => { await p.goto(u + '#2025-06-02'); for (const d of ['Mon', 'Tue', 'Wed']) await put(p, d, '09:00', '17:07'); eq(await total(p), '24:00');
    for (const d of ['Mon', 'Tue', 'Wed', 'Thu']) await put(p, d, '09:00', '17:08'); eq(await total(p), '33:00'); },
  3: async (p, u) => { await p.goto(u + '#2025-06-02'); await put(p, 'Mon', '08:00', '18:07'); eq(await cell(p, 0, 5), ''); await put(p, 'Mon', '08:00', '18:08'); eq(await cell(p, 0, 5), 'Long day');
    await put(p, 'Tue', '08:00', '18:00'); eq(await cell(p, 1, 5), ''); await put(p, 'Wed', '08:00', '20:00', '60'); eq(await cell(p, 2, 5), 'Long day'); await put(p, 'Wed', '08:00', '12:00'); eq(await cell(p, 2, 5), ''); },
  4: async (p, u) => { await p.goto(u + '#2025-12-29'); await put(p, 'Mon', '08:00', '16:00', '10'); await put(p, 'Tue', '08:01', '16:01', '11'); await put(p, 'Wed', '08:02', '16:02', '12'); await put(p, 'Thu', '08:03'); await put(p, 'Sat', '08:04', '16:04');
    await press(p, 'Next week'); await put(p, 'Tue', '05:00'); await put(p, 'Wed', undefined, '05:00', '1'); await put(p, 'Fri', undefined, undefined, '7'); await put(p, 'Sun', '01:00', '02:00', '3'); await press(p, 'Copy last week');
    const want = [['08:00', '16:00', '10'], ['05:00', '', ''], ['', '05:00', '1'], ['08:03', '', ''], ['', '', '7'], ['08:04', '16:04', ''], ['01:00', '02:00', '3']];
    for (let k = 0; k < 2; k++) { for (const [i, d] of DAYS.entries()) eq(await get(p, d), want[i]); eq(await cell(p, 0, 4), '7:45'); await p.reload(); }
    await press(p, 'Previous week'); eq(await get(p, 'Tue'), ['08:01', '16:01', '11']); },
  5: async (p, u) => { await p.goto(u + '#2025-06-02'); await put(p, 'Mon', '08:00', '16:00'); await press(p, 'Submit week'); eq(await editable(p), 0);
    await p.reload(); eq(await editable(p), 0); await press(p, 'Next week'); eq(await editable(p), 21); await press(p, 'Previous week'); eq(await editable(p), 0); },
});
"""


def main():
    args = [a for a in sys.argv[1:] if a != "--worktree"]
    task, repo = args[0], Path(args[1]).resolve()
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as t:
        tmp = Path(t); copy = tmp / "copy"
        if "--worktree" in sys.argv:
            shutil.copytree(repo, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules"))
        else:
            copy.mkdir()
            data = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(repo), "archive", "main"], check=True, stdout=subprocess.PIPE).stdout
            subprocess.run(["tar", "-x", "-C", str(copy)], input=data, check=True)
        result = {"h1": lambda: h1(copy, tmp), "h3": lambda: h3(copy, tmp),
                  "h2": lambda: browser(H2, copy, tmp), "h4": lambda: browser(H4, copy, tmp)}[task]()
    print(json.dumps(result))


if __name__ == "__main__":
    main()
