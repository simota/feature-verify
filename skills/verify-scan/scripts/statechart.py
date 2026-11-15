"""Statecharts of a use case's recorded steps, before (base) and after (head), in the manner of a model-checked chart.

Each distinct (system, screen) the steps passed through is a state, nested in a parent state per system;
the opening step comes from the start pseudo-state and the last step leads to the end one; each distinct
transition is an arrow labelled with the action the reader saw. The plan's never-reach `rules` (flow.py)
mark the states that break them: `breaks` when every recorded visit to the state broke a rule, `mayBreak`
when only some did, and `bugPath` on the states of the shortest recorded path to each break, which `paths`
lists step by step. `mermaid` writes the chart as Mermaid stateDiagram-v2 text for any Mermaid viewer (a `classDef` for the two
marks, none for `bugPath`), and
`svg` draws the same chart inline. Like the screen-transition diagram, a chart covers the recorded path
only, not every path the product allows, and never sets a verdict.
"""
import re

import flow
from flow import esc, key, lines, tspans

STATE_W, STATE_H = 170, 46
COL_W = STATE_W + 110
LEFT, TOP, CHANNEL = 70, 40, 22
LANE_H = STATE_H + 78
GROUPS = 6
MARK_STYLES = {"breaks": "fill:#ffecee,stroke:#e72e3b,stroke-width:2.5px,color:#cd2834",
               "mayBreak": "fill:#fff3e6,stroke:#e8730c,stroke-width:2.5px,color:#b85a06"}
SAFE = re.compile(r"[^\W_]|[ .,()/!?'+=\-]")
DIRECTION = re.compile(r"(direction)\s+(?=LR|RL|TB|BT)", re.IGNORECASE)
C4 = re.compile(r"C4(?=Container|Component|Dynamic|Deployment)")


def violations(steps, rule):
    """The path to every visit that reaches RULE's screen while the rule is open, under check_rule's semantics:
    each path runs from the step that last opened the rule to that visit."""
    target, after, unless = flow.ref(rule["screen"]), flow.ref(rule.get("after")), flow.ref(rule.get("unless"))
    start, found = (None if after else 1), []
    for index, step in enumerate(steps, 1):
        here = key(step)
        if here == after:
            start = index
        elif here == unless:
            start = None
        elif here == target and start is not None:
            found.append(list(range(start, index + 1)))
    return found


def chart(steps, rules=()):
    """States, arrows, marks and the shortest path to each rule the recorded STEPS break."""
    diagram = flow.graph(steps)
    broken_at, paths = {}, []
    for rule in rules:
        found = violations(steps, rule)
        for path in found:
            broken_at.setdefault(path[-1], []).append(rule["id"])
        if found:
            paths.append({"rule": rule, "path": min(found, key=len)})
    lead = {number for p in paths for number in p["path"][:-1]}
    for node in diagram["nodes"]:
        hits = [v for v in node["visits"] if v in broken_at]
        node["breaks"] = sorted({rid for v in hits for rid in broken_at[v]})
        node["mark"] = ("breaks" if len(hits) == len(node["visits"]) else "mayBreak") if hits else None
        node["lead"] = bool(lead & set(node["visits"])) and node["mark"] is None
    return {"nodes": diagram["nodes"], "edges": diagram["edges"], "start": key(steps[0]), "end": key(steps[-1]),
            "paths": paths}


def legend(diagram):
    """Each mark with the rules behind it, for the reader to see which state breaks which rule."""
    found = {}
    for node in diagram["nodes"]:
        if node["mark"]:
            found.setdefault(node["mark"], set()).update(node["breaks"])
    return {mark: sorted(rules) for mark, rules in found.items()}


def mm(text):
    """Mermaid text: anything outside a small safe set becomes an entity code, so no label can end a statement,
    `direction LR` (read as a direction statement wherever it appears) keeps its words apart, and the C4 type
    names (which switch the whole text to a C4 diagram) lose their digit."""
    out = "".join(c if SAFE.fullmatch(c) else " " if c.isspace() else f"#{ord(c)};" for c in str(text))
    return C4.sub("C#52;", DIRECTION.sub(r"\1#32;", out)) if out.strip() else "#32;"


def ids(diagram):
    return {node["key"]: f"s{index}" for index, node in enumerate(diagram["nodes"])}


def lanes(diagram, systems):
    return [system for system in systems if any(n["system"] == system["id"] for n in diagram["nodes"])]


def mermaid(diagram, systems, title=""):
    """The chart as Mermaid stateDiagram-v2: a composite state per system, marks as classes."""
    sid = ids(diagram)
    quoted = " ".join(str(title).split()).replace("\\", "\\\\").replace('"', '\\"')
    out = ["---", f'title: "{quoted}"', "---"] if title else []
    out += ["stateDiagram-v2", *(f"  classDef {mark} {style}" for mark, style in MARK_STYLES.items())]
    for index, system in enumerate(lanes(diagram, systems)):
        out.append(f'  state "{mm(system["name"])}" as g{index} {{')
        out.extend(f"    {sid[n['key']]}: {mm(n['title'])}" for n in diagram["nodes"] if n["system"] == system["id"])
        out.append("  }")
    out.append(f"  [*] --> {sid[diagram['start']]}")
    for edge in diagram["edges"]:
        label = edge["action"]["label"] if edge["action"] else ""
        out.append(f"  {sid[edge['from']]} --> {sid[edge['to']]}" + (f": {mm(label)}" if label else ""))
    out.append(f"  {sid[diagram['end']]} --> [*]")
    out.extend(f"  class {sid[n['key']]} {n['mark'] or 'bugPath'}" for n in diagram["nodes"] if n["mark"] or n["lead"])
    return "\n".join(out) + "\n"


def svg(diagram, systems, labels, prefix):
    """Parent states in rows, states in first-visit columns, back transitions along channels above."""
    rows = lanes(diagram, systems)
    group = {system["id"]: index % GROUPS for index, system in enumerate(rows)}
    column = {n["key"]: n["column"] for n in diagram["nodes"]}
    back = [e for e in diagram["edges"] if column[e["to"]] <= column[e["from"]]]
    top = TOP + len(back) * CHANNEL
    row_y = {system["id"]: top + index * LANE_H for index, system in enumerate(rows)}
    columns = max(column.values(), default=0) + 1
    width, height = LEFT + columns * COL_W, top + len(rows) * LANE_H
    place = {n["key"]: (LEFT + n["column"] * COL_W, row_y[n["system"]] + 34) for n in diagram["nodes"]}
    parts = [f'<svg class="flow-svg statechart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             f'width="{width}" height="{height}" role="img" aria-labelledby="{prefix}-t">'
             f'<title id="{prefix}-t">{esc(labels["title"])}</title><defs>'
             f'<marker id="{prefix}-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
             f'orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" style="fill:var(--muted)"/></marker></defs>']
    for system in rows:
        xs = [place[n["key"]][0] for n in diagram["nodes"] if n["system"] == system["id"]]
        y = row_y[system["id"]]
        parts.append(f'<g class="sc-parent g{group[system["id"]]}"><rect x="{min(xs) - 16}" y="{y + 6}" '
                     f'width="{max(xs) - min(xs) + STATE_W + 32}" height="{STATE_H + 60}" rx="14"/>'
                     f'<text x="{min(xs) - 4}" y="{y + 24}">{esc(lines(system["name"], 30, 1)[0])}</text></g>')
    for edge in diagram["edges"]:
        (fx, fy), (tx, ty) = place[edge["from"]], place[edge["to"]]
        label = edge["action"]["label"] if edge["action"] else ""
        steps = ", ".join(f"#{n}" for n in edge["steps"])
        if tx > fx:
            p0, p3 = (fx + STATE_W, fy + STATE_H / 2), (tx, ty + STATE_H / 2)
            p1, p2 = (p0[0] + 50, p0[1]), (p3[0] - 50, p3[1])
            path = f"M{p0[0]:.0f} {p0[1]:.0f}C{p1[0]:.0f} {p1[1]:.0f} {p2[0]:.0f} {p2[1]:.0f} {p3[0]:.0f} {p3[1]:.0f}"
            mx, my = (p0[0] + p3[0]) / 2, (p0[1] + p3[1]) / 2 - 6
            text = (f'<text x="{mx:.0f}" y="{my:.0f}" text-anchor="middle">'
                    + tspans(f"{mx:.0f}", int(my), lines(label, 20, 2) if label else []) + "</text>")
        else:
            channel = TOP - 8 + back.index(edge) * CHANNEL
            sx, dx = fx + STATE_W * 0.62, tx + STATE_W * 0.38
            path = f"M{sx:.0f} {fy}V{channel}H{dx:.0f}V{ty}"
            span = max(abs(sx - dx) - 24, 120)
            text = (f'<text x="{min(sx, dx) + 12:.0f}" y="{channel - 5}">'
                    + tspans(f"{min(sx, dx) + 12:.0f}", channel - 5, lines(label, int(span // 7), 1) if label else [])
                    + "</text>")
        parts.append(f'<g class="sc-arrow"><title>{esc(" ".join(filter(None, [steps, label])))}</title>'
                     f'<path d="{path}" marker-end="url(#{prefix}-arrow)"/>{text}</g>')
    sx, sy = place[diagram["start"]]
    parts.append(f'<g class="sc-arrow"><circle class="sc-start" cx="{sx - 44}" cy="{sy + STATE_H / 2:.0f}" r="8"/>'
                 f'<path d="M{sx - 36} {sy + STATE_H / 2:.0f}H{sx}" marker-end="url(#{prefix}-arrow)"/></g>')
    ex, ey = place[diagram["end"]]
    cx, cy = ex + STATE_W / 2, ey + STATE_H + 18
    parts.append(f'<g class="sc-arrow"><path d="M{cx:.0f} {ey + STATE_H}V{cy - 9:.0f}" marker-end="url(#{prefix}-arrow)"/>'
                 f'<circle class="sc-end" cx="{cx:.0f}" cy="{cy:.0f}" r="8"/><circle class="sc-start" cx="{cx:.0f}" '
                 f'cy="{cy:.0f}" r="4.5"/></g>')
    for node in diagram["nodes"]:
        x, y = place[node["key"]]
        classes = " ".join(filter(None, ["sc-state", f'g{group[node["system"]]}', node["mark"], node["lead"] and "bugPath"]))
        title = lines(node["title"], 22, 2)
        baseline = 28 if len(title) == 1 else 19
        broken = f' · {labels["breaks"]}: {", ".join(node["breaks"])}' if node["breaks"] else ""
        parts.append(f'<g class="{classes}"><title>{esc(node["title"])} · {esc(node["screen"])}{esc(broken)}</title>'
                     f'<rect x="{x}" y="{y}" width="{STATE_W}" height="{STATE_H}" rx="12"/>'
                     f'<text x="{x + STATE_W / 2:.0f}" y="{y + baseline}" text-anchor="middle">'
                     + tspans(f"{x + STATE_W / 2:.0f}", y + baseline, title, 15) + "</text>"
                     + (f'<text class="sc-rule" x="{x + STATE_W - 8}" y="{y - 6}" text-anchor="end">'
                        f'{esc(", ".join(node["breaks"]))}</text>' if node["breaks"] else "") + "</g>")
    parts.append("</svg>")
    return "".join(parts)
