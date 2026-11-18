#!/usr/bin/env python3
"""Static design/architecture metrics of the skill scripts, fixed before any change (2026-11-05).

    python3 docs/quality-20261105/static_metrics.py      # from the repository root

Import graph (module-level and function-local imports), its strongly connected components,
cross-module imports of private (_-prefixed) names, broad exception handlers, docstring
coverage of public top-level definitions, and colour literals in the two pages' CSS outside
their token blocks (#fff/#000 excluded).
"""
import ast
import json
from pathlib import Path
import re
import sys

SCRIPTS = Path("skills/feature-verify/scripts")
sys.path.insert(0, str(SCRIPTS))


def graph():
    mods = {p.stem for p in SCRIPTS.glob("*.py")}
    edges, private = {}, []
    for p in sorted(SCRIPTS.glob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        deps = edges.setdefault(p.stem, set())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                deps.update(a.name for a in node.names if a.name in mods)
            elif isinstance(node, ast.ImportFrom) and node.module in mods:
                deps.add(node.module)
                private += [f"{p.stem} <- {node.module}.{a.name}" for a in node.names if a.name.startswith("_")]
        deps.discard(p.stem)
    return edges, private


def sccs(edges):
    index, low, stack, on, out, counter = {}, {}, [], set(), [], [0]

    def visit(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        on.add(v)
        for w in sorted(edges[v]):
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                out.append(sorted(comp))
    for v in sorted(edges):
        if v not in index:
            visit(v)
    return out


def handlers():
    bare = broad = 0
    for p in SCRIPTS.glob("*.py"):
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ExceptHandler):
                if node.type is None:
                    bare += 1
                elif isinstance(node.type, ast.Name) and node.type.id == "Exception":
                    broad += 1
    return {"bare_except": bare, "except_Exception": broad}


def docstrings():
    total = documented = 0
    for p in SCRIPTS.glob("*.py"):
        for node in ast.parse(p.read_text(encoding="utf-8")).body:
            if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and not node.name.startswith("_"):
                total += 1
                documented += bool(ast.get_docstring(node))
    return f"{documented}/{total}"


def colour_literals():
    import render
    import summary

    def literals(css):
        return [h for h in re.findall(r"#[0-9a-fA-F]{3,8}\b", css) if h.lower() not in ("#fff", "#000", "#ffffff", "#000000")]
    dashboard = render.CSS
    for block in (render.LIGHT, render.DARK):
        dashboard = dashboard.replace(block, "")
    client = summary.CSS[summary.CSS.index("}") + 1:]      # after its :root{...} token block
    return {"dashboard": len(literals(dashboard)), "summary": len(literals(client))}


edges, private = graph()
print(json.dumps({"modules": len(edges), "edges": sum(map(len, edges.values())), "scc": sccs(edges),
                  "private_cross_imports": private, "handlers": handlers(), "public_docstrings": docstrings(),
                  "colour_literals_outside_tokens": colour_literals()}, indent=1))
