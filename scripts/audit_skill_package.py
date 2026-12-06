#!/usr/bin/env python3
"""Inventory the installed skill's bytes, hashes and conditional references.

This measures files, not LLM exposure or tokenizer input. No third-party module
is required and running the inventory does not import or execute skill code.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import re


def inventory(root):
    root = Path(root).resolve()
    rows = []
    for path in sorted(root.rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts:
            continue
        raw = path.read_bytes()
        content = raw.decode('utf-8')
        relative = path.relative_to(root).as_posix()
        row = {'path': relative, 'bytes': len(raw), 'characters': len(content),
               'sha256': hashlib.sha256(raw).hexdigest(),
               'token_count': None, 'token_count_reason': 'no configured tokenizer',
               'actual_model_exposure': 'unmeasured'}
        if relative == 'SKILL.md':
            row['role'] = 'metadata and on-selection instructions'
            row['description'] = re.search(r'^description: (.+)$', content, re.M).group(1)
        elif relative.startswith('reference/'):
            row['role'] = 'conditional reference'
            match = re.search(r'\*\*Read when:\*\*(.*?)(?:\n\n|$)', content, re.S)
            row['read_when'] = ' '.join(match.group(1).split()) if match else None
        elif path.suffix == '.py':
            row['role'] = 'runtime asset; import is not model exposure'
            tree = ast.parse(content)
            row['cli_entrypoint'] = '__main__' in content
            row['imports'] = sorted({node.module for node in ast.walk(tree)
                                     if isinstance(node, ast.ImportFrom) and node.module}
                                    | {alias.name for node in ast.walk(tree)
                                       if isinstance(node, ast.Import) for alias in node.names})
        rows.append(row)
    manifest = '\n'.join(row['path'] + '\0' + row['sha256'] for row in rows).encode()
    return {'format': 'feature-verify-package-inventory/1', 'root': str(root),
            'manifest_sha256': hashlib.sha256(manifest).hexdigest(),
            'files': rows, 'file_count': len(rows), 'total_bytes': sum(r['bytes'] for r in rows),
            'model_input_tokens': None, 'duplicate_reads': None,
            'note': 'File sizes and Python imports do not measure actual LLM exposure.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('skill', type=Path)
    args = parser.parse_args()
    print(json.dumps(inventory(args.skill), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
