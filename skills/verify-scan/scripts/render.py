#!/usr/bin/env python3
"""Render OUT/verification.json as OUT/dashboard.html.

    python3 render.py OUT [--lang ja|en]

The dashboard shows the computed verdict per acceptance criterion (never the
declared one alone), the status and reason of each required level, the
screenshots and keyframes each observation cites next to what was expected and
observed, the videos as players, and every recorded run with its log. Media
are referenced relative to OUT, so the directory opens offline as a unit.

The page carries <meta name="verify-scan-source" content="sha256:..."> with the
digest of the record it was rendered from; contract_check.py compares it.

Exit codes: 0 rendered, 2 unreadable record.
"""
import argparse
import hashlib
import html
from pathlib import Path
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    LEVELS, RECORD, RecordError, atomic_write, evaluate, load, locked, run_evidence_problems,
)

TEXT = {
    "ja": {"title": "機能検証レポート", "feature": "対象機能", "head": "検証コミット", "base": "比較ベース",
           "assessor": "検証者", "criteria": "受け入れ基準", "declared": "申告", "computed": "証拠からの判定",
           "runs": "実行記録", "level": "レベル", "label": "種別", "exit": "終了コード", "tests": "結果",
           "duration": "所要秒", "log": "ログ", "limitations": "制約・未検証", "decisions": "人の判断が必要",
           "next_steps": "次の手順", "expected": "期待", "observed": "観察", "evidence": "証拠",
           "none": "なし", "summary": "判定の内訳", "commit": "コミット", "problem": "証拠にならない理由"},
    "en": {"title": "Feature verification report", "feature": "Feature", "head": "Verified commit",
           "base": "Base", "assessor": "Assessor", "criteria": "Acceptance criteria", "declared": "Declared",
           "computed": "Computed from evidence", "runs": "Runs", "level": "Level", "label": "Label",
           "exit": "Exit", "tests": "Results", "duration": "Seconds", "log": "Log",
           "limitations": "Limitations and unverified", "decisions": "Decisions for a human",
           "next_steps": "Next steps", "expected": "Expected", "observed": "Observed", "evidence": "Evidence",
           "none": "None", "summary": "Verdicts", "commit": "Commit", "problem": "Why it does not count"},
}

CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--muted:#6b6a64;--line:#dedbd2;--card:#fff;
--ok:#1f7a4d;--weak:#9a6400;--failed:#b3261e;--missing:#6b6a64}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#161614;--fg:#ecebe6;
--muted:#a3a29b;--line:#34332f;--card:#1f1f1c;--ok:#5cc28f;--weak:#e0a84a;--failed:#f2827a;--missing:#a3a29b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.6 system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}
main{max-width:1100px;margin:0 auto;padding:24px 16px 64px}h1{font-size:1.6rem;margin:0 0 4px}
h2{font-size:1.15rem;margin:36px 0 12px;border-bottom:1px solid var(--line);padding-bottom:4px}
.meta{color:var(--muted);font-size:.9rem}.meta code{color:var(--fg)}
.tally{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0}.tally span{border:1px solid var(--line);
border-radius:999px;padding:2px 12px;background:var(--card)}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}
.chip{display:inline-block;font-weight:600;font-size:.8rem;border-radius:4px;padding:0 6px;border:1px solid}
.ok{color:var(--ok)}.weak,.Partial,.Unverified{color:var(--weak)}.failed,.Failed{color:var(--failed)}
.missing,.NotApplicable{color:var(--missing)}.Verified{color:var(--ok)}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 16px;margin:12px 0}
.note{color:var(--muted);font-size:.85rem}.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:12px}
figure{margin:0}figure img,figure video{width:100%;border:1px solid var(--line);border-radius:4px;background:#000}
figcaption{font-size:.8rem;color:var(--muted)}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def chip(status):
    return f'<span class="chip {esc(status)}">{esc(status)}</span>'


def media(art):
    from validation import artifact_path
    src = esc(quote(artifact_path(art["path"]).as_posix(), safe="/"))
    caption = f'{esc(art["id"])} · {esc(art["kind"])} · sha256:{esc(art["sha256"][:12])}'
    if art.get("origin"):
        # Runners reuse file names per test (test-finished-1.png); the directory names the test.
        caption += f'<br><span title="{esc(art["origin"])}">{esc("/".join(Path(art["origin"]).parts[-2:]))}</span>'
    if art["kind"] == "video":
        body = f'<video controls preload="metadata" src="{src}"></video>'
    else:
        body = f'<a href="{src}"><img loading="lazy" src="{src}" alt="{esc(art["id"])}"></a>'
    return f"<figure>{body}<figcaption>{caption}</figcaption></figure>"


def render(out, lang=None):
    with locked(out):
        render_locked(Path(out), lang)


def render_locked(out, lang):
    record = load(out)
    lang = lang or record["meta"].get("lang", "ja")
    t = TEXT[lang]
    evaluation, broken = evaluate(out, record)
    invalid = run_evidence_problems(out, record, broken)
    arts = {a["id"]: a for a in record["artifacts"]}
    meta = record["meta"]
    digest = hashlib.sha256((out / RECORD).read_bytes()).hexdigest()
    tally = {}
    for result in evaluation.values():
        tally[result["computed"]] = tally.get(result["computed"], 0) + 1

    parts = [f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
             'img-src \'self\' data:; media-src \'self\'; style-src \'unsafe-inline\'; base-uri \'none\'">',
             f'<meta name="verify-scan-source" content="sha256:{digest}">',
             f"<title>{esc(t['title'])}</title><style>{CSS}</style></head><body><main>",
             f"<h1>{esc(t['title'])}</h1>",
             f'<p class="meta">{esc(t["feature"])}: <strong>{esc(meta.get("feature", ""))}</strong><br>'
             f'{esc(t["head"])}: <code>{esc(meta["head"][:12])}</code>'
             + (f' · {esc(t["base"])}: <code>{esc(meta["base"][:12])}</code>' if meta.get("base") else "")
             + (f' · {esc(t["assessor"])}: {esc(meta["assessor"])}' if meta.get("assessor") else "") + "</p>",
             '<div class="tally">' + "".join(f'<span class="{esc(k)}">{esc(k)} {v}</span>'
                                              for k, v in sorted(tally.items())) + "</div>",
             f"<h2>{esc(t['criteria'])}</h2><div class=\"wrap\"><table><thead><tr><th>ID</th>"
             f"<th>{esc(t['computed'])}</th><th>{esc(t['declared'])}</th>"
             + "".join(f"<th>{lvl}</th>" for lvl in LEVELS) + "</tr></thead><tbody>"]
    for c in record["criteria"]:
        result = evaluation[c["id"]]
        cells = "".join(
            f'<td>{chip(result["levels"][lvl][0])}</td>' if lvl in result["levels"] else "<td>–</td>"
            for lvl in LEVELS)
        parts.append(f'<tr><td><a href="#{esc(c["id"])}">{esc(c["id"])}</a></td>'
                     f'<td>{chip(result["computed"])}</td><td>{esc(c.get("verdict", "—"))}</td>{cells}</tr>')
    parts.append("</tbody></table></div>")

    for c in record["criteria"]:
        result = evaluation[c["id"]]
        parts.append(f'<section class="card" id="{esc(c["id"])}"><h3>{esc(c["id"])} {chip(result["computed"])}</h3>'
                     f'<p>{esc(c.get("statement", ""))}</p>'
                     + (f'<p class="note">{esc(c["source"])}</p>' if c.get("source") else "")
                     + "<ul>" + "".join(f'<li><strong>{esc(lvl)}</strong> {chip(s)} <span class="note">{esc(n)}</span></li>'
                                        for lvl, (s, n) in result["levels"].items()) + "</ul>")
        if c.get("rationale"):
            parts.append(f'<p class="note">{esc(c["rationale"])}</p>')
        figures = []
        for obs in c.get("observations", []):
            art = arts.get(obs["artifact"])
            parts.append(f'<p><strong>{esc(obs["artifact"])}</strong> ({esc(obs["level"])}) — '
                         f'{esc(t["expected"])}: {esc(obs["expected"])} / {esc(t["observed"])}: {esc(obs["observed"])}</p>')
            if art and art["id"] not in broken:
                source = arts.get(art.get("derived_from"))
                if source and source["kind"] == "video" and source["id"] not in broken:
                    figures.append(media(source))
                if art["kind"] in {"screenshot", "keyframe", "video"}:
                    figures.append(media(art))
        if figures:
            parts.append('<div class="gallery">' + "".join(dict.fromkeys(figures)) + "</div>")
        parts.append("</section>")

    parts.append(f"<h2>{esc(t['runs'])}</h2><div class=\"wrap\"><table><thead><tr><th>ID</th><th>{esc(t['level'])}</th>"
                 f"<th>{esc(t['label'])}</th><th>{esc(t['commit'])}</th><th>{esc(t['exit'])}</th><th>{esc(t['tests'])}</th>"
                 f"<th>{esc(t['duration'])}</th><th>{esc(t['log'])}</th><th>{esc(t['problem'])}</th>"
                 "</tr></thead><tbody>")
    for run in record["runs"]:
        j = run.get("junit")
        results = (f'{j["passed"]}/{j["tests"]} passed, {j["failures"] + j["errors"]} failing, {j["skipped"]} skipped'
                   if j else esc(run.get("junit_problem", "—")))
        log = arts.get(run.get("log"))
        log_cell = f'<a href="{esc(quote(log["path"], safe="/"))}">{esc(log["id"])}</a>' if log and log["id"] not in broken else "—"
        parts.append(f'<tr><td>{esc(run["id"])}</td><td>{esc(run["level"])}</td><td>{esc(run["label"])}</td>'
                     f'<td><code>{esc(run["commit"][:12])}</code>{" (dirty)" if run.get("dirty") else ""}'
                     + "".join(f'<br><span class="note">overlay {esc(Path(o).name)} '
                               f'sha256:{esc(str((run.get("overlay_sha256") or {}).get(o, ""))[:12])}</span>'
                               for o in run.get("overlay", [])) + "</td>"
                     f'<td>{esc(run.get("exit_code"))}</td><td>{results}</td><td>{esc(run.get("duration_s"))}</td>'
                     f'<td>{log_cell}</td><td class="note">{esc(invalid.get(run["id"], ""))}</td></tr>')
    parts.append("</tbody></table></div>")
    for section in ("limitations", "decisions", "next_steps"):
        items = record.get(section, [])
        parts.append(f"<h2>{esc(t[section])}</h2>"
                     + ("<ul>" + "".join(f"<li>{esc(i)}</li>" for i in items) + "</ul>" if items
                        else f'<p class="note">{esc(t["none"])}</p>'))
    parts.append("</main></body></html>\n")
    atomic_write(out / "dashboard.html", "".join(parts))
    print(f"rendered {out / 'dashboard.html'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--lang", choices=("ja", "en"))
    args = parser.parse_args(argv)
    try:
        render(args.out, args.lang)
    except RecordError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
