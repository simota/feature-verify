#!/usr/bin/env python3
"""Fail when a Python file does not parse, naming every such file.

    python3 scripts/ci/check_parses.py FILE...

One process for all files: starting an interpreter for each costs more than parsing it.
"""
import ast
import sys
import traceback


def main(paths):
    failed = False
    for path in paths:
        try:
            with open(path) as source:
                ast.parse(source.read(), path)
        except (OSError, SyntaxError, ValueError):
            traceback.print_exc(limit=0)
            print(f"MISS {path} does not parse", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
