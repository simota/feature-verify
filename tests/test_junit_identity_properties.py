"""Seeded filesystem properties for captured JUnit identities.

Replay: python3 -m unittest test_junit_identity_properties
Seed 20261204; 40 generated layouts, 34 distinct spellings per layout;
24 root/cwd layouts with 8 independent binding decisions each. Expected
identities come from the files/links the generator creates, not from a second
implementation of the production path resolver. Real recorder tests below
exercise the same boundaries, including failure retention after source loss.
"""
import copy
import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

import test_pipeline as fixtures


SEED = 20261204
LAYOUTS = 40
CWD_LAYOUTS = 24
vrecord = fixtures.vrecord

REPORTER = textwrap.dedent("""\
    import json, os
    from pathlib import Path
    from xml.etree import ElementTree as ET
    failed = os.environ.get('SUITE_STATUS', 'pass') == 'fail'
    suite = ET.Element('testsuite')
    for file in json.loads(os.environ['JUNIT_FILES']):
        case = ET.SubElement(suite, 'testcase', classname='cart', name='test_total')
        if file is not None:
            case.set('file', file)
        if failed:
            ET.SubElement(case, 'failure', message='generated failure')
    Path('out').mkdir(exist_ok=True)
    ET.ElementTree(suite).write('out/junit.xml', encoding='utf-8', xml_declaration=True)
    raise SystemExit(int(failed))
""")


class GeneratedBindings(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_generated_files_links_and_spellings_have_independent_expected_targets(self):
        rng = random.Random(SEED)
        kinds_seen = set()
        spellings_checked = 0
        for number in range(LAYOUTS):
            base = self.tmp / str(number)
            root, outside = base / 'checkout', base / 'outside'
            root.mkdir(parents=True)
            outside.mkdir()
            first_dir = rng.choice(('tests', 'space dir', '日本語', "quote'\"dir")) + str(number)
            second_dir = 'other-' + str(rng.randrange(1000000))
            first_name = rng.choice(('test_a', 'space name', '日本語', "quote'\"name")) + '.py'
            second_name = 'test_b-' + str(rng.randrange(1000000)) + '.py'
            first = root / first_dir / first_name
            second = root / second_dir / second_name
            first.parent.mkdir()
            second.parent.mkdir()
            first.write_text('first source\n')
            second.write_text('different source\n')
            foreign = outside / 'external.py'
            foreign.write_text('outside source\n')
            (first.parent / 'deep').mkdir()
            (outside / 'deep').mkdir()
            (root / 'inside-link').symlink_to(first.parent, target_is_directory=True)
            (root / 'file-alias.py').symlink_to(first)
            (root / 'jump').symlink_to(first.parent / 'deep', target_is_directory=True)
            (root / 'escape').symlink_to(outside, target_is_directory=True)
            (root / 'escape-deep').symlink_to(outside / 'deep', target_is_directory=True)
            (root / 'broken').symlink_to(outside / 'missing.py')
            (root / 'loop').symlink_to(root / 'loop')
            alias = base / 'outside-alias'
            alias.symlink_to(root, target_is_directory=True)
            first_id, second_id = first_dir + '/' + first_name, second_dir + '/' + second_name
            # The expected target is assigned when building each path, before
            # calling any production resolver. In particular, jump/.. follows
            # the symlink's target, not a lexical removal of the jump segment.
            forms = [
                ('relative', first_id, first_id),
                ('leading-dot', './' + first_id, first_id),
                ('repeated-separator', first_dir + '//' + first_name, first_id),
                ('embedded-dot', first_dir + '/./' + first_name, first_id),
                ('absolute', str(first), first_id),
                ('inside-parent', str(root) + '/' + first_dir + '/../' + first_id, first_id),
                ('relative-link', 'inside-link/' + first_name, first_id),
                ('absolute-link', str(root / 'inside-link' / first_name), first_id),
                ('link-parent', 'jump/../' + first_name, first_id),
                ('absolute-link-parent', str(root / 'jump' / '..' / first_name), first_id),
                ('outside-alias', str(alias / first_id), first_id),
                ('link-dots', './inside-link//' + first_name, first_id),
                ('file-link', 'file-alias.py', first_id),
                ('absolute-file-link', str(root / 'file-alias.py'), first_id),
                ('other-relative', second_id, second_id),
                ('other-absolute', str(second), second_id),
                ('other-dots', './' + second_dir + '//' + second_name, second_id),
                ('external-absolute', str(foreign), None),
                ('external-relative-parent', '../outside/external.py', None),
                ('external-absolute-parent', str(root / '..' / 'outside' / 'external.py'), None),
                ('external-relative-link', 'escape/external.py', None),
                ('external-absolute-link', str(root / 'escape' / 'external.py'), None),
                ('external-link-parent', 'escape-deep/../external.py', None),
                ('loop', 'loop/' + first_name, None),
                ('absolute-directory', str(first.parent), None),
                ('relative-directory', first_dir, None),
                ('nul', 'null\x00.py', None),
                ('missing-parent', 'missing/../ghost.py', None),
                ('external-missing-tail', 'escape/missing.py', None),
                ('external-broken-link', 'broken', None),
                ('virtual', 'virtual/path.py', 'virtual/path.py'),
                ('virtual-dots', './virtual//path.py', 'virtual/path.py'),
                ('virtual-absolute', str(root / 'virtual' / 'path.py'), 'virtual/path.py'),
                ('virtual-file', 'phantom.py', 'phantom.py'),
            ]
            self.assertEqual(len(forms), 34)
            rng.shuffle(forms)
            cases = [{'name': 'same', 'classname': 'cart', 'file': raw} for _, raw, _ in forms]
            # A map deduplicates raw spellings, not testcase occurrences.
            cases += [copy.deepcopy(rng.choice(cases)) for _ in range(3)]
            cases += [{'name': 'without-file'}, {'name': 'empty-file', 'file': ''}]
            mapping = vrecord.capture_junit_paths({'cases': cases}, str(root), str(root))
            self.assertEqual(set(mapping), {raw for _, raw, _ in forms})
            for kind, raw, expected in forms:
                with self.subTest(seed=SEED, layout=number, kind=kind, raw=raw):
                    self.assertEqual(mapping[raw], expected)
                    kinds_seen.add(kind)
                    spellings_checked += 1
                    if expected is not None:
                        case = {'name': 'same', 'classname': 'cart', 'file': raw}
                        with mock.patch.object(vrecord.os.path, 'realpath',
                                               side_effect=AssertionError('identity read the source filesystem')):
                            self.assertEqual(vrecord.case_identity(case, str(root), paths=mapping),
                                             ('', 'cart', 'same', expected))
                            self.assertNotEqual(vrecord.case_identity({**case, 'project': 'chromium'},
                                                                     str(root), paths=mapping),
                                                vrecord.case_identity({**case, 'project': 'firefox'},
                                                                     str(root), paths=mapping))
            self.assertEqual(len(cases), 39)
        self.assertEqual(spellings_checked, LAYOUTS * 34)
        self.assertEqual(len(kinds_seen), 34)

    def test_generated_root_and_cwd_candidates_do_not_guess_between_real_files(self):
        rng = random.Random(SEED + 1)
        for number in range(CWD_LAYOUTS):
            root = self.tmp / str(number) / 'checkout'
            package = 'pkg-' + str(rng.randrange(1000000))
            cwd = root / package
            cwd.mkdir(parents=True)
            external = root.parent / 'external.py'
            external.write_text('outside\n')
            for path in (root / 'different.py', cwd / 'different.py', root / 'root-only.py',
                         cwd / 'cwd-only.py', root / 'real.py', root / 'mixed.py'):
                path.write_text(str(path))
            (root / 'shared.py').symlink_to(root / 'real.py')
            (cwd / 'shared.py').symlink_to(root / 'real.py')
            (root / 'escape.py').symlink_to(external)
            (cwd / 'mixed.py').symlink_to(external)
            (root / 'directory').mkdir()
            expected = {'different.py': None, 'root-only.py': 'root-only.py',
                        'cwd-only.py': package + '/cwd-only.py', 'shared.py': 'real.py',
                        'escape.py': None, 'mixed.py': None, 'directory': None, 'virtual.py': 'virtual.py'}
            files = list(expected)
            rng.shuffle(files)
            junit = {'cases': [{'name': 'same', 'file': file} for file in files]}
            with self.subTest(seed=SEED + 1, layout=number, cwd=package):
                self.assertEqual(vrecord.capture_junit_paths(junit, str(root), str(cwd)), expected)


class AliasedCheckoutRoot(unittest.TestCase):
    def test_a_root_reached_through_a_symlink_keeps_virtual_and_absolute_identities(self):
        real = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, real, True)
        root = real / 'checkout'
        (root / 'tests').mkdir(parents=True)
        (root / 'tests' / 'test_a.py').write_text('source\n')
        alias = real / 'alias'
        alias.symlink_to(root, target_is_directory=True)
        cases = [{'name': 'n', 'file': raw} for raw in
                 ('virtual/path.py', 'tests/test_a.py', str(alias / 'tests' / 'test_a.py'), str(root / 'tests' / 'test_a.py'))]
        mapping = vrecord.capture_junit_paths({'cases': cases}, str(alias), str(alias))
        self.assertEqual(mapping, {'virtual/path.py': 'virtual/path.py', 'tests/test_a.py': 'tests/test_a.py',
                                   str(alias / 'tests' / 'test_a.py'): 'tests/test_a.py',
                                   str(root / 'tests' / 'test_a.py'): 'tests/test_a.py'})


class RecordedIdentityProperties(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Pipeline()
        self.addCleanup(self.fixture.doCleanups)
        with mock.patch.object(fixtures, 'SUITE', REPORTER):
            self.fixture.setUp()
        self.repo, self.out, self.scratch = self.fixture.repo, self.fixture.out, self.fixture.scratch
        (self.repo / 'out').mkdir(exist_ok=True)

    def capture(self, files, failed=False):
        with mock.patch.dict(os.environ, {'JUNIT_FILES': json.dumps(files),
                                          'SUITE_STATUS': 'fail' if failed else 'pass'}):
            code, output = fixtures.quiet(fixtures.run_capture.main, str(self.out), '--level', 'unit',
                                          '--label', 'head', '--junit', 'out/junit.xml',
                                          '--', sys.executable, 'suite.py')
        data = vrecord.load(self.out)
        return code, output, data['runs'][-1]

    def cite(self, run='RUN-001'):
        code, output = self.fixture.merge({'criteria': [{
            'id': 'AC-001', 'statement': 'The result matches the requirement', 'levels': ['unit'],
            'checks': [{'run': run, 'test': 'cart::test_total', 'level': 'unit'}],
            'verdict': 'Verified'}]})
        self.assertEqual(code, 0, output)

    def result(self, out=None):
        out = out or self.out
        return vrecord.evaluate_all(out, vrecord.load(out))[0]['AC-001']

    def snapshot(self, run):
        data = vrecord.load(self.out)
        artifact = next(a for a in data['artifacts'] if a['id'] == run['junit_paths_artifact'])
        path = self.out / artifact['path']
        return artifact, path, json.loads(path.read_text())

    def test_real_capture_rejects_all_five_external_spellings_and_keeps_finished_runs(self):
        outside = self.scratch / "outside '日本語.py"
        outside.write_text('not a checkout source\n')
        link = self.repo / 'out' / 'external.py'
        link.symlink_to(outside)
        forms = [('external-absolute', str(outside)),
                 ('relative-parent', '../scratch/' + outside.name),
                 ('absolute-parent', str(self.repo / '..' / 'scratch' / outside.name)),
                 ('absolute-inside-link', str(link)), ('relative-inside-link', 'out/external.py')]
        random.Random(SEED + 2).shuffle(forms)
        for kind, raw in forms:
            with self.subTest(seed=SEED + 2, kind=kind, raw=raw):
                code, output, run = self.capture([raw])
                self.assertEqual(run['exit_code'], 0)
                self.assertIn('log', run)
                self.assertEqual(run['junit']['cases'][0]['status'], 'passed')
                # This assertion fails on the old real capture path, before
                # checking any new API or snapshot metadata.
                self.assertEqual(code, 3, output)
                self.assertIn('identity could not be bound', output)
                _, _, snapshot = self.snapshot(run)
                self.assertEqual(snapshot['paths'], {raw: None})
                _, _, invalid = vrecord.evaluate_all(self.out, vrecord.load(self.out))
                self.assertIn(run['id'], invalid)
        self.assertEqual(len(vrecord.load(self.out)['runs']), 5)

    def test_real_capture_accepts_internal_forms_and_keeps_duplicate_cases_ambiguous(self):
        inside = self.repo / 'out' / "inside '日本語.py"
        inside.symlink_to(self.repo / 'suite.py')
        (self.repo / 'out' / 'jump').symlink_to(self.repo / 'out', target_is_directory=True)
        alias = self.scratch / 'checkout-alias'
        alias.symlink_to(self.repo, target_is_directory=True)
        forms = ['suite.py', './suite.py', 'out/../suite.py', str(self.repo / 'suite.py'),
                 str(self.repo) + '/./suite.py', 'out/' + inside.name, str(inside),
                 './out//' + inside.name, str(alias / 'suite.py'), 'out/jump/../suite.py']
        random.Random(SEED + 3).shuffle(forms)
        for raw in forms:
            with self.subTest(seed=SEED + 3, raw=raw):
                code, output, run = self.capture([raw])
                self.assertEqual(code, 0, output)
                _, _, snapshot = self.snapshot(run)
                self.assertEqual(snapshot['paths'], {raw: 'suite.py'})
        self.cite()
        self.assertEqual(self.result()['computed'], 'Verified')
        code, output, duplicate = self.capture(['suite.py', 'out/' + inside.name])
        self.assertEqual(code, 0, output)
        self.assertEqual(len(duplicate['junit']['cases']), 2)
        _, _, snapshot = self.snapshot(duplicate)
        self.assertEqual(set(snapshot['paths'].values()), {'suite.py'})
        result = self.result()
        self.assertEqual(result['checks'][0][0], 'weak', result)
        self.assertIn('ambiguous', result['checks'][0][1])

    def make_failure(self, absolute=False):
        alias = self.repo / 'out' / "failure '日本語.py"
        alias.symlink_to(self.repo / 'suite.py')
        raw = str(alias) if absolute else 'out/' + alias.name
        code, output, _ = self.capture(['suite.py'])
        self.assertEqual(code, 0, output)
        self.cite()
        self.assertEqual(self.result()['computed'], 'Verified')
        code, output, run = self.capture([raw], failed=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.result()['computed'], 'Failed')
        return alias, run

    def check_failure_lifecycle(self, absolute):
        alias, _ = self.make_failure(absolute)
        expected = self.result()
        record_bytes = (self.out / 'verification.json').read_bytes()
        other = self.repo / 'out' / 'different.py'
        other.write_text('a different source\n')
        outside = self.scratch / 'outside.py'
        outside.write_text('an external source\n')
        realpath = vrecord.os.path.realpath

        def no_source_resolution(path, *args, **kwargs):
            self.assertFalse(str(path).startswith(str(self.repo)), 'evaluation read the source checkout')
            return realpath(path, *args, **kwargs)

        actions = [('unlink', None), ('retarget-inside', other), ('retarget-outside', outside),
                   ('restore-link', self.repo / 'suite.py')]
        for action, target in actions:
            with self.subTest(absolute=absolute, operation=action):
                if alias.is_symlink():
                    alias.unlink()
                if target is not None:
                    alias.symlink_to(target)
                with mock.patch.object(vrecord.os.path, 'realpath', side_effect=no_source_resolution):
                    self.assertEqual(self.result(), expected)
                self.assertEqual((self.out / 'verification.json').read_bytes(), record_bytes)
        archived = self.fixture.tmp / 'archived'
        shutil.copytree(self.out, archived)
        shutil.rmtree(self.repo)
        with mock.patch.object(vrecord.os.path, 'realpath', side_effect=no_source_resolution):
            self.assertEqual(self.result(archived), expected)
        self.assertEqual((archived / 'verification.json').read_bytes(), record_bytes)

    def test_relative_internal_alias_failure_survives_source_operations_and_archiving(self):
        self.check_failure_lifecycle(False)

    def test_absolute_internal_alias_failure_survives_source_operations_and_archiving(self):
        self.check_failure_lifecycle(True)

    def test_generated_snapshot_damage_never_releases_failed_citations(self):
        _, run = self.make_failure()
        original = vrecord.load(self.out)
        expected = self.result()
        artifact, path, snapshot = self.snapshot(run)
        original_bytes = path.read_bytes()
        mutations = ['missing', 'corrupt', 'reference-removed', 'other-run', 'other-commit',
                     'root', 'cwd', 'xml', 'missing-path', 'extra-path', 'absolute-value',
                     'parent-value', 'nul-value', 'null-value', 'version', 'legacy-replacement']
        random.Random(SEED + 4).shuffle(mutations)
        for mutation in mutations:
            with self.subTest(seed=SEED + 4, mutation=mutation):
                data, altered = copy.deepcopy(original), copy.deepcopy(snapshot)
                art = next(a for a in data['artifacts'] if a['id'] == artifact['id'])
                key = next(iter(altered['paths']))
                try:
                    if mutation == 'missing':
                        path.unlink()
                    elif mutation == 'corrupt':
                        path.write_bytes(b'{}')
                    elif mutation == 'reference-removed':
                        data['runs'][-1].pop('junit_paths_artifact')
                    elif mutation == 'other-run':
                        art['run'] = data['runs'][0]['id']
                    elif mutation == 'other-commit':
                        art['commit'] = data['meta']['base']
                    else:
                        if mutation in ('root', 'cwd'):
                            altered[mutation] = str(self.scratch)
                        elif mutation == 'xml':
                            altered['junit_sha256'] = '0' * 64
                        elif mutation == 'missing-path':
                            del altered['paths'][key]
                        elif mutation == 'extra-path':
                            altered['paths']['uncaptured.py'] = 'suite.py'
                        elif mutation == 'version':
                            altered['version'] = True
                        elif mutation == 'legacy-replacement':
                            altered = {key: altered[key] for key in ('root', 'junit_sha256', 'paths')}
                            altered['paths'] = {}
                        else:
                            altered['paths'][key] = {'absolute-value': '/suite.py',
                                                    'parent-value': '../suite.py',
                                                    'nul-value': 'null\x00.py', 'null-value': None}[mutation]
                        path.write_text(json.dumps(altered))
                        # Structural corruption must be caught even when its
                        # artifact hash/size are self-consistent.
                        art.update(sha256=vrecord.sha256_file(path), bytes=path.stat().st_size)
                    vrecord.save(self.out, data)
                    self.assertNotEqual(self.result()['computed'], 'Verified')
                    before_merge = (self.out / 'verification.json').read_bytes()
                    code, output = self.fixture.merge({'criteria': [{'id': 'AC-001', 'checks': []}]})
                    self.assertNotEqual(code, 0, output)
                    self.assertIn('cannot be removed or edited', output)
                    self.assertEqual((self.out / 'verification.json').read_bytes(), before_merge)
                finally:
                    path.write_bytes(original_bytes)
                    vrecord.save(self.out, original)
                self.assertEqual(self.result(), expected)

    def test_cases_without_file_need_no_snapshot_and_still_count(self):
        code, output, run = self.capture([None])
        self.assertEqual(code, 0, output)
        self.assertEqual(run['junit_paths_version'], 2)
        self.assertNotIn('junit_paths_artifact', run)
        self.cite()
        self.assertEqual(self.result()['computed'], 'Verified')


if __name__ == '__main__':
    unittest.main()
