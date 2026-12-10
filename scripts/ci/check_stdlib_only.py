#!/usr/bin/env python3
"""Fail when a skill script imports a module outside the standard library and the skill's own scripts.

    python3 scripts/ci/check_stdlib_only.py

Needs Python 3.10+ (`sys.stdlib_module_names`); older interpreters print that the
check did not run and exit 0, so CI's 3.12 job is the one that enforces it.
"""
from pathlib import Path
import ast
import sys

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "feature-verify" / "scripts"


def problems(stdlib):
    own = {path.stem for path in SCRIPTS.glob("*.py")}
    for path in sorted(SCRIPTS.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in stdlib and top not in own and top != "__future__":
                    yield f"{path.name}:{node.lineno} imports {name}, which is not in the standard library"


def main():
    stdlib = getattr(sys, "stdlib_module_names", None)
    if stdlib is None:
        print("stdlib-only imports not checked: needs Python 3.10+")
        return 0
    found = list(problems(stdlib))
    for line in found:
        print(f"MISS {line}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
