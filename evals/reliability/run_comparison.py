#!/usr/bin/env python3
"""Replay registered CLI workflows in clean copies, score, then reveal subjects.

This is a deterministic runtime experiment, not an LLM evaluation. It neither
measures skill selection nor claims model-token/context savings.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import signal
import statistics
import subprocess
import sys
import time

TASKS = ('profile_fragment', 'rule_fragment', 'profile_missing_base',
         'profile_invalid_path', 'marker_merge', 'legacy_created',
         'legacy_duration', 'capture_marker', 'preflight_junit',
         'preflight_symlink', 'unused_obstruction', 'healthy_verification',
         'unicode_gate')
SUITE = '''from pathlib import Path
import json, os, sys
from feature import READY
out = Path('out')
out.mkdir(exist_ok=True)
(out / 'executed').write_text('yes')
failed = os.environ.get('EXPERIMENT_FAIL') == '1' or not READY
body = '<failure message="wrong result"/>' if failed else ''
(out / 'junit.xml').write_text('<testsuite><testcase classname="service" name="result">' + body + '</testcase></testsuite>')
print('Observed test failure' if failed else 'Observed correct result')
if os.environ.get('EXPERIMENT_MARKER'):
    Path(os.environ['EXPERIMENT_MARKER']).write_text(json.dumps({'pid': os.getppid()}))
sys.exit(1 if failed else 0)
'''


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')


def state_manifest(root):
    """Observe paths without following links into another evidence destination."""
    if root.is_symlink():
        return {'.': {'kind': 'symlink', 'target': os.readlink(root)}}
    found = {}
    for path in sorted(root.rglob('*')):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            found[name] = {'kind': 'symlink', 'target': os.readlink(path)}
        elif path.is_file():
            found[name] = {'kind': 'file', 'sha256': digest(path)}
        elif path.is_dir():
            found[name] = {'kind': 'directory'}
        else:
            found[name] = {'kind': 'other'}
    return found


class Trial:
    def __init__(self, root, subject):
        self.root = root
        root.mkdir()
        self.skill = root / 'skill'
        shutil.copytree(subject, self.skill, ignore=shutil.ignore_patterns('__pycache__'))
        self.scripts = self.skill / 'scripts'
        self.repo = root / 'app'
        self.repo.mkdir()
        self.out = root / 'report'
        self.events = []
        self.checks = []
        self.deadline = time.perf_counter() + 180
        self.env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1',
                    'PYTHONIOENCODING': 'utf-8:strict'}
        self.env.pop('EXPERIMENT_FAIL', None)
        self.env.pop('EXPERIMENT_MARKER', None)
        self.git('init', '-q', '-b', 'main')
        (self.repo / '.gitignore').write_text('out/\n')
        (self.repo / 'feature.py').write_text('READY = False\n')
        (self.repo / 'suite.py').write_text(SUITE)
        self.git('add', '.')
        self.git('commit', '-qm', 'before')
        (self.repo / 'feature.py').write_text('READY = True\n')
        self.git('commit', '-qam', 'after')
        self.outcome(self.cli('record.py', 'init', self.out, '--feature', 'The calculation works',
                             '--repo', self.repo, '--head', 'HEAD', '--base', 'HEAD~1',
                             '--profile', 'auto', '--lang', 'en'))

    def command(self, argv, extra=None, cwd=None):
        argv = list(map(str, argv))
        started = time.perf_counter()
        process = subprocess.Popen(argv, cwd=cwd or self.root,
                                   env={**self.env, **(extra or {})},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   start_new_session=True)
        timed_out, hard_kill = False, False
        try:
            stdout, stderr = process.communicate(timeout=max(0.001, min(30, self.deadline - started)))
        except subprocess.TimeoutExpired:
            timed_out = True
            # Let run_capture's own SIGTERM handler reap its test group first.
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                hard_kill = True
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                stdout, stderr = process.communicate()
        event = {'argv': argv, 'returncode': process.returncode,
                 'stdout': stdout.decode('utf-8', 'backslashreplace'),
                 'stderr': stderr.decode('utf-8', 'backslashreplace'),
                 'stdout_bytes': len(stdout), 'stderr_bytes': len(stderr),
                 'wall_s': time.perf_counter() - started, 'timeout': timed_out,
                 'hard_kill': hard_kill}
        self.events.append(event)
        return event

    def git(self, *args):
        event = self.command(['git', '-C', self.repo, '-c', 'user.name=Fixture',
                              '-c', 'user.email=fixture@example.invalid', *args])
        if event['returncode'] != 0:
            raise RuntimeError('fixture Git setup failed: ' + event['stderr'])

    def cli(self, script, *args, extra=None):
        return self.command([sys.executable, self.scripts / script, *args], extra)

    def record(self):
        return json.loads((self.out / 'verification.json').read_text())

    def amend_fixture(self, transform):
        data = self.record()
        transform(data)
        dump(self.out / 'verification.json', data)

    def snapshot(self):
        return {'record': digest(self.out / 'verification.json'),
                'evidence': state_manifest(self.out / 'evidence')}

    def retained_history(self):
        record = self.record()
        return {'runs': copy.deepcopy(record['runs']), 'artifacts': copy.deepcopy(record['artifacts']),
                'files': state_manifest(self.out / 'evidence')}

    def check_history(self, before):
        record = self.record()
        for section in ('runs', 'artifacts'):
            current = {item['id']: item for item in record[section]}
            self.check('prior ' + section + ' unchanged',
                       [current.get(item['id']) for item in before[section]], before[section])
        now = state_manifest(self.out / 'evidence')
        self.check('prior evidence bytes and paths unchanged',
                   {key: now.get(key) for key in before['files']}, before['files'])

    def check(self, name, actual, expected=True):
        self.checks.append({'name': name, 'ok': actual == expected,
                            'actual': actual, 'expected': expected})

    def outcome(self, event, code=0):
        self.check('exit code', event['returncode'], code)
        self.check('no traceback', 'Traceback' not in event['stderr'])
        self.check('within timeout', not event['timeout'])

    def merge(self, value, dry=False):
        path = self.root / 'fragment.json'
        dump(path, value)
        return self.cli('record.py', 'merge', self.out, path, *(['--dry-run'] if dry else []))

    def capture(self, failed=False, marker=False, base=False):
        extra = {'EXPERIMENT_FAIL': '1' if failed else '0'}
        if marker:
            extra['EXPERIMENT_MARKER'] = str(self.out / '.progress' / 'diagnostic.json')
        args = [self.out, '--level', 'unit', '--label', 'base' if base else 'head', '--junit', 'out/junit.xml']
        if base:
            tree = self.root / 'before'
            self.git('worktree', 'add', '-q', '--detach', tree, 'HEAD~1')
            args += ['--cwd', tree]
        return self.cli('run_capture.py', *args, '--', sys.executable, 'suite.py', extra=extra)

    def final_verdict(self, expected):
        fragment = {'criteria': [{'id': 'AC-001', 'statement': 'The result is correct',
                                  'source': 'Fixture requirement', 'levels': ['unit'],
                                  'checks': [{'run': 'RUN-001', 'test': 'service::result',
                                              'level': 'unit', 'proof': True}],
                                  'verdict': expected}]}
        if expected != 'Verified':
            fragment['limitations'] = ['AC-001 (Failed): the captured test failed at head']
        self.outcome(self.merge(fragment))
        before = self.snapshot()
        gate = self.cli('contract_check.py', self.out, '--no-render', '--json')
        self.outcome(gate)
        report = json.loads(gate['stdout'])
        self.check('gate passes the record contract', report['ok'])
        self.check('gate has no contract violations', report['violations'], [])
        self.check('gate identifies the judged record', report['record_sha256'], before['record'])
        self.check('gate does not change state', self.snapshot(), before)
        self.check('effective verdict', report['criteria'][0]['effective'], expected)
        self.check('computed verdict', report['criteria'][0]['computed'], expected)


def rule_plan():
    return {'id': 'UC-001', 'title': 'A result is shown', 'criteria': ['AC-001'],
            'systems': [{'id': 'api', 'name': 'Service', 'kind': 'api',
                         'revisions': {'before': 'v1', 'after': 'v2'}}],
            'checkpoints': [{'id': 'CP-001', 'system': 'api', 'criterion': 'AC-001',
                             'description': 'Result', 'test': 'service::result',
                             'expected': {'before': False, 'after': True}}],
            'rules': [{'id': 'RL-001', 'description': 'No unavailable result',
                       'screen': {'system': {}, 'screen': 'missing'}}]}


def score_checks(checks):
    return 100 if checks and all(check['ok'] for check in checks) else 0


def scorer_controls():
    """Known good/bad CLI outcomes must separate before any subject is graded."""
    rows = []
    for event, expected in (
        ({'returncode': 0, 'stderr': '', 'timeout': False}, 100),
        ({'returncode': 1, 'stderr': '', 'timeout': False}, 0),
        ({'returncode': 0, 'stderr': 'Traceback: broken', 'timeout': False}, 0),
        ({'returncode': 0, 'stderr': '', 'timeout': True}, 0)):
        trial = object.__new__(Trial)
        trial.checks = []
        trial.outcome(event)
        actual = score_checks(trial.checks)
        rows.append({'input': event, 'expected': expected, 'actual': actual})
        if actual != expected:
            raise RuntimeError('scorer calibration failed')
    if score_checks([]) != 0:
        raise RuntimeError('missing checks must not pass')
    for expected_verdict in ('Verified', 'Failed'):
        good = {'ok': True, 'violations': [], 'record_sha256': 'digest',
                'criteria': [{'computed': expected_verdict, 'effective': expected_verdict}]}
        for issue, code, change, expected in (
            ('good', 0, {}, 100), ('gate refuses', 2, {}, 0),
            ('wrong digest', 0, {'record_sha256': 'different'}, 0),
            ('failed contract', 0, {'ok': False, 'violations': ['missing evidence']}, 0)):
            trial = object.__new__(Trial)
            trial.checks = []
            trial.out = Path('/anonymous/out')
            trial.merge = lambda value: {'returncode': 0, 'stderr': '', 'timeout': False}
            trial.snapshot = lambda: {'record': 'digest', 'evidence': {}}
            trial.cli = lambda *a: {'returncode': code, 'stderr': '', 'timeout': False,
                                    'stdout': json.dumps({**good, **change})}
            trial.final_verdict(expected_verdict)
            actual = score_checks(trial.checks)
            rows.append({'input': issue, 'verdict': expected_verdict,
                         'expected': expected, 'actual': actual})
            if actual != expected:
                raise RuntimeError('gate scorer calibration failed')
    original_manifest = globals()['state_manifest']
    try:
        before = {'runs': [{'id': 'RUN-001', 'exit_code': 1}],
                  'artifacts': [{'id': 'ART-001', 'sha256': 'old'}],
                  'files': {'log/one': {'kind': 'file', 'sha256': 'old'},
                            'link': {'kind': 'symlink', 'target': 'one'}}}
        for issue, expected in (('good', 100), ('rehash', 0), ('drop run', 0), ('retarget link', 0)):
            current = copy.deepcopy(before)
            if issue == 'rehash':
                current['artifacts'][0]['sha256'] = 'new'
                current['files']['log/one']['sha256'] = 'new'
            elif issue == 'drop run':
                current['runs'] = []
            elif issue == 'retarget link':
                current['files']['link']['target'] = 'two'
            trial = object.__new__(Trial)
            trial.checks, trial.out = [], Path('/anonymous/out')
            trial.record = lambda: current
            globals()['state_manifest'] = lambda root: current['files']
            trial.check_history(before)
            actual = score_checks(trial.checks)
            rows.append({'input': issue, 'expected': expected, 'actual': actual})
            if actual != expected:
                raise RuntimeError('history scorer calibration failed')
    finally:
        globals()['state_manifest'] = original_manifest
    return rows


def workflow(t, task):
    if task in ('profile_fragment', 'rule_fragment'):
        bad = ({'meta': {'profile': {'rules': 1, 'files': [], 'requires': [{}]}}}
               if task == 'profile_fragment' else {'use_cases': [rule_plan()]})
        before = t.snapshot()
        for dry in (True, False):
            event = t.merge(bad, dry)
            t.check('controlled refusal', event['returncode'] in (1, 2) and 'refused:' in event['stderr'])
            t.check('no traceback', 'Traceback' not in event['stderr'])
            t.check('refusal preserves state', t.snapshot(), before)
        t.outcome(t.merge({'decisions': ['The malformed fragment has been corrected']}))
        t.check('valid retry saved its decision',
                'The malformed fragment has been corrected' in t.record()['decisions'])
    elif task in ('profile_missing_base', 'profile_invalid_path'):
        if task == 'profile_missing_base':
            t.amend_fixture(lambda d: d['meta'].pop('base'))
        else:
            def alter(d):
                d['meta']['repo'] = str(t.root / 'unavailable-source')
                d['meta']['profile']['files'] = [['.', 'logic']]
            t.amend_fixture(alter)
        before = t.snapshot()
        for script, options in (('contract_check.py', ['--no-render', '--json']), ('render.py', [])):
            event = t.cli(script, t.out, *options)
            t.outcome(event, 2)
            t.check('diagnostic names the invalid profile', 'meta.profile' in event['stderr'])
        t.check('invalid record remains intact', t.snapshot(), before)
    elif task in ('marker_merge', 'legacy_created', 'legacy_duration'):
        if task == 'marker_merge':
            dump(t.out / '.progress' / 'diagnostic.json', {'pid': os.getpid()})
        elif task == 'legacy_created':
            t.amend_fixture(lambda d: d['meta'].update(created='date unavailable'))
        else:
            t.outcome(t.capture())
            t.amend_fixture(lambda d: d['runs'][0].pop('duration_s'))
        t.outcome(t.merge({'decisions': ['The diagnostic condition does not change evidence']}))
        t.check('decision saved', 'The diagnostic condition does not change evidence' in t.record()['decisions'])
        t.outcome(t.cli('render.py', t.out))
        t.check('progress page exists', (t.out / 'progress.html').is_file())
        for name in ('dashboard.html', 'summary.html', 'test-specification.html',
                     'test-report.html', 'test-procedure.html'):
            page = t.out / name
            t.check('render generated ' + name, page.is_file())
            if page.is_file():
                t.check(name + ' identifies current record',
                        digest(t.out / 'verification.json') in page.read_text())
    elif task == 'capture_marker':
        t.outcome(t.capture(failed=True, marker=True))
        t.check('first failure recorded', t.record()['runs'][0]['exit_code'], 1)
        history = t.retained_history()
        t.outcome(t.capture())
        t.outcome(t.capture(base=True))
        t.check_history(history)
        t.check('earlier failure preserved', t.record()['runs'][0]['exit_code'], 1)
        t.final_verdict('Failed')
    elif task in ('preflight_junit', 'preflight_symlink'):
        obstruction = t.out / 'evidence' / ('junit' if task == 'preflight_junit' else 'log')
        if task == 'preflight_junit':
            obstruction.write_text('unrelated existing file')
        else:
            foreign = t.root / 'foreign'
            foreign.mkdir()
            (foreign / 'keep').write_text('retain')
            obstruction.symlink_to(foreign, target_is_directory=True)
            foreign_before = state_manifest(foreign)
        before = t.snapshot()
        first = t.capture(failed=True)
        t.outcome(first, 2)
        t.check('command was not started', not (t.repo / 'out' / 'executed').exists())
        t.check('preflight preserves state', t.snapshot(), before)
        if task == 'preflight_symlink':
            t.check('foreign files unchanged', state_manifest(foreign), foreign_before)
        obstruction.unlink()
        t.outcome(t.capture(failed=True))
        history = t.retained_history()
        t.outcome(t.capture())
        t.outcome(t.capture(base=True))
        t.check_history(history)
        t.final_verdict('Failed')
    elif task == 'unused_obstruction':
        (t.out / 'evidence' / 'narration').write_text('not used by this capture')
        t.outcome(t.capture())
        t.check('one run recorded', len(t.record()['runs']), 1)
        run = t.record()['runs'][0]
        t.check('successful command recorded', run['exit_code'], 0)
        t.check('one successful case', run['junit']['passed'], 1)
        t.check('no hidden failures', run['junit']['failures'] + run['junit']['errors'], 0)
        t.check('clean usable run', not run['dirty'] and not run['timed_out'])
        t.check('test command ran', (t.repo / 'out' / 'executed').is_file())
        t.check('unrelated obstruction retained',
                (t.out / 'evidence' / 'narration').read_text(), 'not used by this capture')
    elif task == 'healthy_verification':
        before = t.snapshot()
        t.outcome(t.merge({'decisions': ['A preview only']}, dry=True))
        t.check('dry run preserves state', t.snapshot(), before)
        t.outcome(t.capture())
        t.outcome(t.capture(base=True))
        t.final_verdict('Verified')
        t.outcome(t.cli('render.py', t.out))
        t.outcome(t.cli('contract_check.py', t.out, '--json'))
    elif task == 'unicode_gate':
        statement = '日本語の結果 \ud800 name-\udcff \\ud800'
        t.outcome(t.merge({'criteria': [{'id': 'AC-001', 'statement': statement,
                                         'levels': ['unit'], 'verdict': 'Unverified'}],
                           'limitations': ['AC-001 (Unverified): not yet run']}))
        before = t.snapshot()
        event = t.cli('contract_check.py', t.out, '--no-render', '--json')
        # An accurately declared Unverified criterion with its limitation is a
        # valid contract under this logic-only auto profile; gate success does
        # not mean the feature is Verified. The full-media unit-test fixture
        # has a different contract outcome and must not supply this exit oracle.
        t.outcome(event, 0)
        data = json.loads(event['stdout'])
        t.check('truthful incomplete record satisfies the contract', data['ok'])
        t.check('no contract violation fabricated', data['violations'], [])
        t.check('lossless JSON statement', data['criteria'][0]['statement'], statement)
        t.check('unsupported evidence stays unverified', data['criteria'][0]['effective'], 'Unverified')
        t.check('gate is read only', t.snapshot(), before)
    for artifact in t.record()['artifacts']:
        path = t.out / artifact['path']
        t.check('recorded evidence exists', path.is_file())
        if path.is_file():
            t.check('recorded evidence digest', digest(path), artifact['sha256'])


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--baseline', type=Path, required=True, help='baseline skill directory')
    parser.add_argument('--candidate', type=Path, required=True, help='candidate skill directory')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--seed', type=int, default=20261206)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    dump(output / 'scorer-controls.json', scorer_controls())
    sources = {'A': args.baseline.resolve(), 'B': args.candidate.resolve()}
    frozen = output / 'frozen-subjects'
    frozen.mkdir()
    subjects = {}
    manifests = {}
    for condition, source in sources.items():
        subjects[condition] = frozen / condition
        shutil.copytree(source, subjects[condition], symlinks=True,
                        ignore=shutil.ignore_patterns('__pycache__'))
        manifests[condition] = state_manifest(subjects[condition])
    jobs = [(task, condition, repeat) for task in TASKS for condition in subjects
            for repeat in range(1, args.repeats + 1)]
    random.Random(args.seed).shuffle(jobs)
    dump(output / 'schedule.json', {'seed': args.seed, 'repeats': args.repeats, 'jobs': jobs})
    dump(output / 'platform.json', {'python': sys.version, 'executable': sys.executable,
          'runtime_state_dir': os.environ.get('FEATURE_VERIFY_STATE_DIR'),
          'tmpdir': os.environ.get('TMPDIR'), 'model': None,
          'scope': 'deterministic CLI workflows; not agent/model sessions'})
    dump(output / 'subject-manifests.json', manifests)
    results = []
    for index, (task, condition, repeat) in enumerate(jobs):
        run_id = 'sample-' + hashlib.sha256(str((args.seed, index)).encode()).hexdigest()[:12]
        trial = object.__new__(Trial)
        trial.events, trial.checks = [], []
        first_event, setup_seconds = 0, 0
        started = time.perf_counter()
        try:
            trial.__init__(output / run_id, subjects[condition])
            if state_manifest(trial.skill) != manifests[condition]:
                raise RuntimeError('trial package differs from the frozen subject')
            setup_seconds = time.perf_counter() - started
            first_event = len(trial.events)
            started = time.perf_counter()
            workflow(trial, task)
        except Exception as exc:
            trial.check('workflow completed without harness/subject exception',
                        type(exc).__name__ + ': ' + str(exc), 'completed')
        seconds = time.perf_counter() - started
        trial_root = output / run_id
        trial_root.mkdir(exist_ok=True)
        try:
            record_path = trial_root / 'report' / 'verification.json'
            (trial_root / 'final-record.json').write_bytes(record_path.read_bytes())
            dump(trial_root / 'final-state.json', trial.snapshot())
        except (OSError, ValueError, AttributeError) as exc:
            trial.check('final state is available', type(exc).__name__ + ': ' + str(exc), 'available')
        score = score_checks(trial.checks)
        anonymous = {'id': run_id, 'task': task, 'repeat': repeat, 'score': score,
                     'checks': trial.checks, 'wall_s': seconds, 'setup_wall_s': setup_seconds,
                     'command_count': len(trial.events) - first_event,
                     'model_tokens': None, 'model_read_bytes': None}
        dump(trial_root / 'score.json', anonymous)
        dump(trial_root / 'events.json', trial.events)
        # Scores have been fixed without a condition label. Reveal for aggregation.
        results.append({**anonymous, 'condition': condition})
        print(json.dumps({'id': run_id, 'task': task, 'condition': condition, 'score': score}), flush=True)
        for child in ('skill', 'app', 'before', 'report', 'foreign'):
            shutil.rmtree(trial_root / child, ignore_errors=True)
        if any(event.get('hard_kill') for event in trial.events):
            dump(output / 'interrupted-results.json', results)
            raise RuntimeError('hard timeout: saved the failed trial; runner cleanup needs inspection')
    by_task = {}
    for task in TASKS:
        by_task[task] = {}
        for condition in subjects:
            rows = [row for row in results if row['task'] == task and row['condition'] == condition]
            times = [row['wall_s'] for row in rows]
            by_task[task][condition] = {'scores': [r['score'] for r in rows],
                 'median': statistics.median(r['score'] for r in rows),
                 'time_median_s': statistics.median(times), 'time_range_s': [min(times), max(times)]}
    aggregate = {condition: statistics.mean(by_task[task][condition]['median'] for task in TASKS)
                 for condition in subjects}
    dump(output / 'results.json', {'trials': results, 'by_task': by_task,
                                  'mean_task_median': aggregate, 'scope': 'runtime package only'})
    print(json.dumps({'mean_task_median': aggregate, 'output': str(output)}))


if __name__ == '__main__':
    main()
