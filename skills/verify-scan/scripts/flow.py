"""Screen-transition diagrams from the steps a use-case test recorded, before (base) and after (head).

A scenario manifest may carry `steps`: each screen or system the test passed through, its screenshot
(UI/admin), the action that led on to the next step and the checkpoint it serves. This module turns the
steps of one attempt into a graph -- a node per distinct (system, screen), an edge per distinct
(from, to, action) with the step numbers that took it -- marks what the change added or removed against the
other state's graph, and draws it as inline SVG: one swimlane per system, columns in first-visit order,
cross-system connections dashed, every screen showing its captured screenshot. The steps table beside it
repeats every label in full. A diagram is presentation, never evidence: it reflects only the steps the
harness recorded, and its screenshots are hashed artifacts the test wrote.

A use-case plan may also declare `rules`: a screen the flow must never reach, optionally only after another
screen and unless a third one came in between. `check_rule` walks one recorded path and returns the first
counterexample -- the steps from the opening screen to the forbidden one -- which `svg` draws in red. Like
the diagram, a rule result is presentation: it covers the one recorded path, not every path the product
allows, and never sets a verdict.
"""
import html
import unicodedata

NODE_W, THUMB_H = 220, 124
NODE_H = THUMB_H + 66
LABEL_W = 150
COL_W = NODE_W + 130
LANE_H = NODE_H + 96
TOP = 40
CHANNEL = 22
TITLE_CELLS, EDGE_CELLS = 28, 26


def esc(value):
    return html.escape(str(value), quote=True)


def key(step):
    return step["system"], step["screen"]


def action_text(action):
    return f'{action["kind"]}: {action["label"]}' if action else ""


def graph(steps):
    """Distinct screens in first-visit order and distinct transitions, each with the steps that took it."""
    nodes, edges = {}, {}
    for index, step in enumerate(steps, 1):
        node = nodes.setdefault(key(step), {"key": key(step), "system": step["system"], "screen": step["screen"],
                                            "title": step["title"], "column": len(nodes), "visits": [],
                                            "screenshot": step.get("screenshot"), "checkpoints": [], "change": None})
        node["visits"].append(index)
        if step.get("checkpoint") and step["checkpoint"] not in node["checkpoints"]:
            node["checkpoints"].append(step["checkpoint"])
    for index, (step, following) in enumerate(zip(steps, steps[1:]), 1):
        action = step.get("action")
        edge_key = (key(step), key(following), action["kind"] if action else "", action["label"] if action else "")
        edge = edges.setdefault(edge_key, {"key": edge_key, "from": key(step), "to": key(following), "action": action,
                                           "connection": step["system"] != following["system"],
                                           "steps": [], "change": None})
        edge["steps"].append(index)
    return {"nodes": list(nodes.values()), "edges": list(edges.values())}


def ref(screen):
    return (screen["system"], screen["screen"]) if screen else None


def check_rule(steps, rule):
    """The first counterexample to RULE on this recorded path.

    The rule opens at step 1, or at each visit to `after` (keeping the latest one, for the shortest path);
    a visit to `unless` closes it again. Reaching `screen` while it is open is a violation, and `path` lists
    the step numbers from the opening step to that one. A rule with `after` whose `after` screen never
    appears was not exercised: the path says nothing about it.
    """
    target, after, unless = ref(rule["screen"]), ref(rule.get("after")), ref(rule.get("unless"))
    start, exercised = (None, False) if after else (1, True)
    for index, step in enumerate(steps, 1):
        here = key(step)
        if here == after:
            start, exercised = index, True
        elif here == unless:
            start = None
        elif here == target and start is not None:
            return {"violated": True, "exercised": True, "path": list(range(start, index + 1))}
    return {"violated": False, "exercised": exercised, "path": []}


def rule_status(before, after):
    """Compare a rule's base and head results: fixed, held, violated (new at head), still_violated or untested."""
    if after is None or not after["exercised"]:
        return "untested"
    if after["violated"]:
        return "still_violated" if before and before["violated"] else "violated"
    return "fixed" if before and before["violated"] else "held"


def compare(before, after):
    """Mark what only one state has: an added screen or transition after, a removed one before."""
    if not before or not after:
        return {}
    changes = {}
    for part in ("nodes", "edges"):
        old, new = {item["key"] for item in before[part]}, {item["key"] for item in after[part]}
        for item in before[part]:
            item["change"] = "removed" if item["key"] not in new else "same"
        for item in after[part]:
            item["change"] = "added" if item["key"] not in old else "same"
        changes[part] = {"added": [i for i in after[part] if i["change"] == "added"],
                         "removed": [i for i in before[part] if i["change"] == "removed"]}
    return changes


def cells(char):
    return 0 if unicodedata.combining(char) else 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def lines(text, width, limit):
    """Wrap into at most LIMIT lines; a cut line ends in an ellipsis and the full text stays in <title>."""
    result, line, count = [], "", 0
    for char in str(text):
        size = cells(char)
        if count + size > width:
            result.append(line)
            line, count = "", 0
        line += char
        count += size
    result.append(line)
    if len(result) > limit:
        result = result[:limit]
        result[-1] = result[-1][:-1] + "…"
    return result


def tspans(x, y, text_lines, step=15):
    return "".join(f'<tspan x="{x}" y="{y + i * step}">{esc(line)}</tspan>' for i, line in enumerate(text_lines))


def svg(diagram, systems, screenshot_href, labels, prefix, link_screenshots=True, device=None, violations=()):
    """SYSTEMS: the plan's systems in order; SCREENSHOT_HREF(artifact ID) is a URL or None when not intact.

    VIOLATIONS: (rule ID, path of step numbers) pairs; their screens and transitions are drawn in red and the
    forbidden screen names the rules that reached it."""
    on_path = {number for _, path in violations for number in path}
    # Edge number i runs from step i to step i + 1.
    edge_path = {number for _, path in violations for number in path[:-1]}
    reached = {}
    for rule_id, path in violations:
        reached.setdefault(path[-1], []).append(rule_id)
    # A portrait capture needs enough height to remain legible. Preserve its aspect ratio and
    # keep the existing geometry for desktop and legacy captures; no evidence is resized or recropped.
    node_w, thumb_h = (180, 320) if device == "mobile" else (NODE_W, THUMB_H)
    node_h, col_w = thumb_h + 66, node_w + 130
    lane_h = node_h + 96
    title_cells = 22 if device == "mobile" else TITLE_CELLS
    lanes = [system for system in systems if any(n["system"] == system["id"] for n in diagram["nodes"])]
    columns = max((n["column"] for n in diagram["nodes"]), default=0) + 1
    place = {n["key"]: n["column"] for n in diagram["nodes"]}
    # A transition back to an earlier (or the same) screen runs along its own channel above every lane.
    back = [edge for edge in diagram["edges"] if place[edge["to"]] <= place[edge["from"]]]
    top = TOP + len(back) * CHANNEL
    lane_y = {system["id"]: top + index * lane_h for index, system in enumerate(lanes)}
    width, height = LABEL_W + columns * col_w, top + len(lanes) * lane_h
    place = {n["key"]: (LABEL_W + n["column"] * col_w, lane_y[n["system"]] + 24) for n in diagram["nodes"]}
    kinds = {system["id"]: system["kind"] for system in systems}
    parts = [f'<svg class="flow-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             f'width="{width}" height="{height}" role="img" aria-labelledby="{prefix}-t">'
             f'<title id="{prefix}-t">{esc(labels["title"])}</title><defs>']
    for name, colour in (("same", "--muted"), ("added", "--ok"), ("removed", "--failed")):
        parts.append(f'<marker id="{prefix}-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
                     f'markerHeight="8" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" style="fill:var({colour})"/></marker>')
    parts.append("</defs>")
    for index, system in enumerate(lanes):
        y = lane_y[system["id"]]
        parts.append(f'<rect class="flow-lane{" alt" if index % 2 else ""}" x="0" y="{y - 10}" width="{width}" height="{lane_h}"/>'
                     f'<text class="flow-lane-name" x="14" y="{y + 20}">'
                     + tspans(14, y + 20, [*lines(system["name"], 16, 3), f'({system["kind"]})']) + '</text>')
    for edge in diagram["edges"]:
        (fx, fy), (tx, ty) = place[edge["from"]], place[edge["to"]]
        change = edge["change"] or "same"
        steps = ", ".join(f"#{n}" for n in edge["steps"])
        label = action_text(edge["action"])
        full = f'{steps} {label}'.strip() + (f' ({labels["connection"]})' if edge["connection"] else "")
        if tx > fx:
            p0, p3 = (fx + node_w, fy + node_h / 2), (tx, ty + node_h / 2)
            p1, p2 = (p0[0] + 60, p0[1]), (p3[0] - 60, p3[1])
            path = f"M{p0[0]:.0f} {p0[1]:.0f}C{p1[0]:.0f} {p1[1]:.0f} {p2[0]:.0f} {p2[1]:.0f} {p3[0]:.0f} {p3[1]:.0f}"
            mid = ((p0[0] + 3 * p1[0] + 3 * p2[0] + p3[0]) / 8, (p0[1] + 3 * p1[1] + 3 * p2[1] + p3[1]) / 8)
            text = (f'<text x="{mid[0]:.0f}" y="{mid[1] - 6:.0f}" text-anchor="middle">'
                    + tspans(f"{mid[0]:.0f}", int(mid[1] - 6), [steps, *(lines(label, EDGE_CELLS, 2) if label else [])]))
        else:
            # Up from the source, along this edge's channel, and down into the earlier screen.
            channel = TOP - 8 + back.index(edge) * CHANNEL
            sx, dx = fx + node_w * 0.62, tx + node_w * 0.38
            path = f"M{sx:.0f} {fy}V{channel}H{dx:.0f}V{ty}"
            span = max(abs(sx - dx) - 24, 120)
            text = (f'<text x="{min(sx, dx) + 12:.0f}" y="{channel - 5}">'
                    + tspans(f"{min(sx, dx) + 12:.0f}", channel - 5, lines(f"{steps} {label}".strip(), int(span // 7), 1)))
        bad = bool(edge_path & set(edge["steps"]))
        parts.append(f'<g class="flow-edge {change}{" connection" if edge["connection"] else ""}{" violation" if bad else ""}">'
                     f'<title>{esc(full)}</title>'
                     f'<path d="{path}" marker-end="url(#{prefix}-{"removed" if bad else change})"/>{text}</text></g>')
    for node in diagram["nodes"]:
        x, y = place[node["key"]]
        change = node["change"] or "same"
        visits = ", ".join(f"#{n}" for n in node["visits"])
        rules = [rule_id for number in node["visits"] for rule_id in reached.get(number, [])]
        bad = " violation" if on_path & set(node["visits"]) else ""
        parts.append(f'<g class="flow-node {change}{bad}"><title>{esc(node["title"])} · {esc(node["screen"])} · {esc(visits)}'
                     f'{esc(" · " + labels["violation"] + ": " + ", ".join(rules)) if rules else ""}</title>'
                     f'<rect x="{x}" y="{y}" width="{node_w}" height="{node_h}" rx="8"/>')
        url = screenshot_href(node["screenshot"]) if node["screenshot"] else None
        if url:
            image = (f'<image href="{url}" x="{x + 6}" y="{y + 6}" width="{node_w - 12}" '
                     f'height="{thumb_h}" preserveAspectRatio="xMidYMin meet"/>')
            parts.append(f'<a href="{url}">{image}</a>' if link_screenshots else image)
        else:
            missing = labels["missing"] if node["screenshot"] else kinds.get(node["system"], "")
            parts.append(f'<rect class="flow-thumb" x="{x + 6}" y="{y + 6}" width="{node_w - 12}" height="{thumb_h}" rx="4"/>'
                         f'<text class="flow-kind" x="{x + node_w / 2:.0f}" y="{y + 6 + thumb_h / 2:.0f}" '
                         f'text-anchor="middle">{esc(missing)}</text>')
        parts.append(f'<text class="flow-title" x="{x + 10}" y="{y + thumb_h + 26}">'
                     + tspans(x + 10, y + thumb_h + 26, lines(node["title"], title_cells, 2), 16) + "</text>"
                     f'<text class="flow-meta" x="{x + 10}" y="{y + node_h - 8}">'
                     f'{esc(" · ".join(filter(None, [visits, ", ".join(node["checkpoints"])])))}</text>')
        if change != "same":
            parts.append(f'<text class="flow-badge" x="{x + 12}" y="{y + 22}">{esc(labels[change])}</text>')
        if rules:
            parts.append(f'<text class="flow-badge flow-rule" x="{x + node_w - 12}" y="{y + 22}" text-anchor="end">'
                         f'{esc(", ".join(rules))}</text>')
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)


def dataflow(steps):
    """Systems in first-visit order and every hand-over between two systems, with the action that made it."""
    nodes, edges = {}, {}
    for step in steps:
        nodes.setdefault(step["system"], {"key": step["system"], "column": len(nodes), "change": None})
    for index, (step, following) in enumerate(zip(steps, steps[1:]), 1):
        if step["system"] == following["system"]:
            continue
        action = step.get("action")
        edge_key = (step["system"], following["system"], action["kind"] if action else "", action["label"] if action else "")
        edges.setdefault(edge_key, {"key": edge_key, "from": step["system"], "to": following["system"],
                                    "action": action, "steps": [], "change": None})["steps"].append(index)
    return {"nodes": list(nodes.values()), "edges": list(edges.values())}


FLOW_W, FLOW_H, FLOW_GAP, ARC = 180, 64, 150, 34


def dataflow_svg(diagram, systems, labels, prefix):
    """Systems in a row; a hand-over to a later system arcs above it, one back to an earlier system below."""
    names = {system["id"]: system for system in systems}
    count = len(diagram["nodes"])
    edges = diagram["edges"]
    # Zero or one edge cannot need a comparison between distinct edge objects.
    if type(edges) in (list, tuple) and (len(edges) < 2 or all(type(edge) is dict for edge in edges)):
        forward, backward = [], []
        for edge in edges:
            group = forward if _col(diagram, edge["to"]) > _col(diagram, edge["from"]) else backward
            group.append(edge)
    else:
        # Preserve custom equality and the consumption of one-shot iterables.
        forward = [e for e in edges if _col(diagram, e["to"]) > _col(diagram, e["from"])]
        backward = [e for e in edges if e not in forward]
    top = 30 + ARC * len(forward)
    width = 40 + count * FLOW_W + (count - 1) * FLOW_GAP
    height = top + FLOW_H + 30 + ARC * len(backward)
    x = {n["key"]: 20 + n["column"] * (FLOW_W + FLOW_GAP) for n in diagram["nodes"]}
    parts = [f'<svg class="flow-svg dataflow" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             f'width="{width}" height="{height}" role="img" aria-labelledby="{prefix}-t">'
             f'<title id="{prefix}-t">{esc(labels["title"])}</title><defs>']
    for name, colour in (("same", "--muted"), ("added", "--ok"), ("removed", "--failed")):
        parts.append(f'<marker id="{prefix}-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
                     f'markerHeight="8" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" style="fill:var({colour})"/></marker>')
    parts.append("</defs>")
    for group, above in ((forward, True), (backward, False)):
        for rank, edge in enumerate(group):
            change = edge["change"] or "same"
            sx = x[edge["from"]] + FLOW_W * (0.65 if above else 0.35)
            dx = x[edge["to"]] + FLOW_W * (0.35 if above else 0.65)
            level = top - 14 - ARC * rank if above else top + FLOW_H + 14 + ARC * rank
            edge_y = top if above else top + FLOW_H
            text = f'{", ".join(f"#{n}" for n in edge["steps"])} {action_text(edge["action"])}'.strip()
            span = max(abs(sx - dx) - 16, 120)
            parts.append(f'<g class="flow-edge {change} connection"><title>{esc(text)}</title>'
                         f'<path d="M{sx:.0f} {edge_y}V{level}H{dx:.0f}V{edge_y}" marker-end="url(#{prefix}-{change})"/>'
                         f'<text x="{min(sx, dx) + 8:.0f}" y="{level - 5}">'
                         + tspans(f"{min(sx, dx) + 8:.0f}", level - 5, lines(text, int(span // 7), 1)) + "</text></g>")
    for node in diagram["nodes"]:
        system = names.get(node["key"], {"name": node["key"], "kind": ""})
        change = node["change"] or "same"
        nx = x[node["key"]]
        parts.append(f'<g class="flow-node {change}"><title>{esc(system["name"])} ({esc(system["kind"])})</title>'
                     f'<rect x="{nx}" y="{top}" width="{FLOW_W}" height="{FLOW_H}" rx="8"/>'
                     f'<text class="flow-title" x="{nx + 12}" y="{top + 26}">'
                     + tspans(nx + 12, top + 26, lines(system["name"], 22, 1)) + "</text>"
                     f'<text class="flow-meta" x="{nx + 12}" y="{top + 48}">{esc(system["kind"])}</text>'
                     + (f'<text class="flow-badge" x="{nx + FLOW_W - 10}" y="{top + 48}" text-anchor="end">'
                        f'{esc(labels[change])}</text>' if change != "same" else "") + "</g>")
    parts.append("</svg>")
    return "".join(parts)


def _col(diagram, system):
    return next(n["column"] for n in diagram["nodes"] if n["key"] == system)
