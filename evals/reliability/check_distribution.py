#!/usr/bin/env python3
"""Check the documented symlink distribution in a disposable directory.

This checks filesystem/CLI resolution, not model discovery or selection.
Run from any directory with --repository and a new --output outside the repo.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def manifest(root):
    rows = []
    for path in sorted(root.rglob('*')):
        if path.is_file() and '__pycache__' not in path.parts:
            rows.append((path.relative_to(root).as_posix(),
                         hashlib.sha256(path.read_bytes()).hexdigest()))
    raw = '\n'.join(name + '\0' + digest for name, digest in rows).encode()
    return {'sha256': hashlib.sha256(raw).hexdigest(), 'files': len(rows), 'entries': rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    repo, out = args.repository.resolve(), args.output.resolve()
    if out == repo or repo in out.parents:
        parser.error('--output must be outside the repository')
    out.mkdir(parents=True, exist_ok=False)
    directory = out / 'disposable skills'
    directory.mkdir()
    source = repo / 'skills/feature-verify'
    link = directory / 'feature-verify'
    report = {'scope': 'disposable symlink and CLI resolution only', 'commands': [],
              'python': sys.version, 'source': str(source), 'link': str(link)}

    def run(command):
        result = subprocess.run(command, cwd=repo, text=True, capture_output=True,
                                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}, timeout=30)
        report['commands'].append({'argv': command, 'exit_code': result.returncode,
                                   'stdout': result.stdout, 'stderr': result.stderr})
        if result.returncode:
            raise RuntimeError('distribution command failed: ' + repr(command))

    try:
        for target in ('link', 'link', 'status'):
            run(['make', target, 'SKILLS_DIR=' + str(directory)])
        if not link.is_symlink() or os.readlink(link) != str(source):
            raise RuntimeError('the documented link does not resolve to this checkout')
        report['source_manifest'] = manifest(source)
        report['linked_manifest'] = manifest(link)
        if report['source_manifest'] != report['linked_manifest']:
            raise RuntimeError('source and installed manifests differ')
        for script in ('record.py', 'run_capture.py', 'contract_check.py'):
            run([sys.executable, str(link / 'scripts' / script), '--help'])
        for path in sorted((source / 'scripts').glob('*.py')):
            ast.parse(path.read_text(encoding='utf-8'), str(path), feature_version=(3, 9))
        report['python_3_9_syntax'] = True
        report['model_loading'] = 'unmeasured; this is not an authenticated host session'
        report['passed'] = True
    except Exception as error:
        report['passed'] = False
        report['error'] = type(error).__name__ + ': ' + str(error)
        raise
    finally:
        try:
            run(['make', 'unlink', 'SKILLS_DIR=' + str(directory)])
            report['link_removed'] = not link.exists() and not link.is_symlink()
            if not report['link_removed']:
                report['passed'] = False
                raise RuntimeError('the disposable link was not removed')
            directory.rmdir()
        finally:
            (out / 'distribution-check.json').write_text(
                json.dumps(report, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'passed': report['passed'], 'manifest': report['source_manifest']['sha256'],
                      'output': str(out / 'distribution-check.json')}))


if __name__ == '__main__':
    main()
