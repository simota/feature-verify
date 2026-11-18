#!/usr/bin/env python3
"""Fail when a document cites a repository file that does not exist.

    python3 scripts/ci/check_doc_refs.py

Checks backticked `reference/...` and `scripts/...` paths (resolved against the
skill; `scripts/ci/...` against the repository), backticked repository paths
such as `skills/feature-verify/...`, `docs/...` and `tests/...`, and relative
Markdown links, in every Markdown document. Fenced commands in the skill's own
documents run from the installed skill directory, so they may not use a
repository-root path or write under /tmp/.
"""
from pathlib import Path
import re
import sys

REPO = Path(__file__).resolve().parents[2]
SKILL = REPO / "skills" / "feature-verify"
DOCS = sorted({*REPO.glob("*.md"), *REPO.glob("docs/*.md"), *REPO.glob("evals/*.md"), *SKILL.glob("*.md"), *SKILL.glob("reference/*.md")})
SKILL_REF = re.compile(r"`((?:reference|scripts)/[A-Za-z][A-Za-z0-9._/-]*)`")
REPO_REF = re.compile(r"`((?:skills/feature-verify|docs|evals|tests|scripts/ci)/[A-Za-z0-9._/-]*[A-Za-z0-9_-])`")
LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")


def problems():
    for doc in DOCS:
        text = doc.read_text(encoding="utf-8")
        rel = doc.relative_to(REPO)
        for ref in sorted(set(SKILL_REF.findall(text))):
            base = REPO if ref.startswith("scripts/ci/") else SKILL
            if not (base / ref.rstrip("/")).exists():
                yield f"{rel} cites {ref}, which does not exist"
        for ref in sorted(set(REPO_REF.findall(text))):
            if not (REPO / ref).exists():
                yield f"{rel} cites {ref}, which does not exist"
        for link in LINK.findall(text):
            if "://" not in link and not link.startswith("mailto:") and not (doc.parent / link).exists():
                yield f"{rel} links {link}, which does not exist"
        if SKILL in doc.parents or doc.parent == SKILL:
            fence = False
            for number, line in enumerate(text.splitlines(), 1):
                if line.startswith("```"):
                    fence = not fence
                elif fence and ("skills/feature-verify/" in line or "/tmp/" in line):
                    yield f"{rel}:{number} uses a repository-root or /tmp/ path in a skill command"


def main():
    found = list(problems())
    for line in found:
        print(f"MISS {line}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
