#!/usr/bin/env python3
"""Replay the sealed 106-case suite with writable paths on another computer.

The scorer and input bytes remain unchanged. Both conditions use the same
overridden state/temp directories, recorded in the binding. Exit 0 means that
the comparison completed, not that either subject passed or was adopted.
"""
import argparse
import importlib
import json
from pathlib import Path
import shutil
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', type=Path, default=Path(__file__).parent / 'independent-cli')
    parser.add_argument('--subject-a', required=True, type=Path, help='checkout root of anonymous subject A')
    parser.add_argument('--subject-b', required=True, type=Path, help='checkout root of anonymous subject B')
    parser.add_argument('--output', required=True, type=Path, help='new external experiment directory')
    parser.add_argument('--state', type=Path, help='shared port registry; default OUTPUT/state')
    parser.add_argument('--tmp', type=Path, help='writable temporary root; default OUTPUT/tmp')
    args = parser.parse_args()
    source, out = args.suite.resolve(), args.output.resolve()
    for protected in (source, args.subject_a.resolve(), args.subject_b.resolve()):
        if protected == out or protected in out.parents:
            parser.error('--output must be outside the suite and both subject checkouts')
    out.mkdir(parents=True, exist_ok=False)
    copied = out / 'suite'
    copied.mkdir()
    required = {'ASSETS.sha256', 'SEAL.json', 'run_blinded.py',
                'BLINDED_SCHEDULE.json', 'BLINDED_SCHEDULE.sha256'}
    for line in (source / 'ASSETS.sha256').read_text().splitlines():
        required.add(line.split('  ', 1)[1])
    for name in sorted(required):
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise RuntimeError('unsafe path in the sealed manifest')
        destination = copied / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, destination)
    sys.path.insert(0, str(copied))
    run_suite = importlib.import_module('run_suite')
    run_blinded = importlib.import_module('run_blinded')
    run_blinded.verify_seal()
    state = (args.state or out / 'state').resolve()
    temp = (args.tmp or out / 'tmp').resolve()
    state.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    original_env = dict(run_suite.DEFAULT_ENV)
    run_suite.DEFAULT_ENV.update(TMPDIR=str(temp), FEATURE_VERIFY_STATE_DIR=str(state))
    (out / 'portable-replay.json').write_text(json.dumps({
        'original_environment': original_env, 'execution_environment': run_suite.DEFAULT_ENV,
        'input_and_scorer_files_modified': False, 'scope': 'CLI workflows; no model inference',
        'source_suite': str(source), 'copied_suite': str(copied)}, indent=2) + '\n')
    sys.argv = ['run_blinded.py', '--subject-a', str(args.subject_a.resolve()),
                '--subject-b', str(args.subject_b.resolve()), '--label', 'replay']
    return run_blinded.main()


if __name__ == '__main__':
    raise SystemExit(main())
