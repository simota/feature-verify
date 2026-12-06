"""Invalid JSON shapes are controlled errors; supported text stays lossless."""
import copy
import json
import os
import subprocess
import sys
import unittest

import test_pipeline as fixtures
import scenarios
import validation
import vrecord


VALUES = (None, False, True, 0, 1.25, '', [], {}, ['api'], {'id': 'api'})
PROFILE = {'rules': 1, 'files': [['service.py', 'logic']], 'requires': []}


def plan():
    return {'id': 'UC-001', 'title': 'A result is available', 'criteria': ['AC-001'],
            'systems': [{'id': 'api', 'name': 'Service', 'kind': 'api',
                         'revisions': {'before': 'v1', 'after': 'v2'}}],
            'checkpoints': [{'id': 'CP-001', 'system': 'api', 'criterion': 'AC-001',
                             'description': 'The result is correct', 'test': 'service::result',
                             'expected': {'before': False, 'after': True}}],
            'rules': [{'id': 'RL-001', 'description': 'The unavailable result is never returned',
                       'screen': {'system': 'api', 'screen': 'unavailable'}}]}


class ShapeProperties(unittest.TestCase):
    def test_requirement_elements_are_checked_before_set_operations(self):
        for value in VALUES:
            with self.subTest(value=value), self.assertRaises(vrecord.RecordError):
                validation.validate_profile({**PROFILE, 'requires': [value]})
        for value in ([], ['schema'], ['use_cases', 'screenshot', 'video']):
            validation.validate_profile({**PROFILE, 'requires': value})
        with self.assertRaises(vrecord.RecordError):
            validation.validate_profile({**PROFILE, 'requires': ['schema', 'schema']})

    def test_all_rule_screen_references_reject_json_type_confusion(self):
        for part in ('screen', 'after', 'unless'):
            for value in VALUES:
                candidate = plan()
                candidate['rules'][0][part] = {'system': value, 'screen': part}
                with self.subTest(part=part, value=value), self.assertRaises(vrecord.RecordError):
                    scenarios.validate_use_case(candidate)
        candidate = plan()
        candidate['rules'][0].update(after={'system': 'api', 'screen': 'pending'},
                                     unless={'system': 'api', 'screen': 'confirmed'})
        scenarios.validate_use_case(candidate)

    def test_profile_paths_match_git_names_without_rejecting_posix_characters(self):
        for name in ('', '.', '..', './file.py', 'a/../file.py', '/file.py',
                     'a//file.py', 'a/', 'bad\x00name'):
            with self.subTest(name=name), self.assertRaises(vrecord.RecordError):
                validation.validate_profile({**PROFILE, 'files': [[name, 'logic']]})
        for name in ('service.py', '.hidden', '名前.py', 'line\nbreak.py',
                     'a\\b.py', ' ', 'raw-\udcff.py'):
            validation.validate_profile({**PROFILE, 'files': [[name, 'logic']]})


class PublicBoundaries(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp

    def cli(self, script, *args):
        return subprocess.run([sys.executable, str(fixtures.SCRIPTS / script), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8',
                              env={**os.environ, 'PYTHONIOENCODING': 'utf-8:strict'}, timeout=30)

    def test_fragment_refusal_is_atomic_and_a_valid_retry_works(self):
        bad_plan = plan()
        bad_plan['rules'][0]['screen']['system'] = {}
        for fragment in ({'meta': {'profile': {**PROFILE, 'requires': [{}]}}},
                         {'use_cases': [bad_plan]}):
            path = self.scratch / 'fragment.json'
            path.write_text(json.dumps(fragment))
            before = (self.out / vrecord.RECORD).read_bytes()
            for extra in (['--dry-run'], []):
                result = self.cli('record.py', 'merge', self.out, path, *extra)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('refused:', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual((self.out / vrecord.RECORD).read_bytes(), before)
            path.write_text(json.dumps({'decisions': ['The invalid input was corrected']}))
            result = self.cli('record.py', 'merge', self.out, path)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_all_readers_reject_profiles_without_required_shape_or_base(self):
        original = vrecord.load(self.out)
        variants = []
        for profile in ({**PROFILE, 'requires': [{}]},
                        {**PROFILE, 'files': [['.', 'logic']]}):
            data = copy.deepcopy(original)
            data['meta']['profile'] = profile
            variants.append(data)
        data = copy.deepcopy(original)
        data['meta']['profile'] = PROFILE
        data['meta'].pop('base')
        variants.append(data)
        for data in variants:
            (self.out / vrecord.RECORD).write_text(json.dumps(data))
            before = (self.out / vrecord.RECORD).read_bytes()
            for script in ('contract_check.py', 'render.py', 'progress.py'):
                result = self.cli(script, self.out)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn('meta.profile', result.stderr)
                self.assertNotIn('Traceback', result.stderr)
                self.assertEqual((self.out / vrecord.RECORD).read_bytes(), before)

    def test_json_gate_round_trips_supported_unicode_on_strict_stdout(self):
        text = '表示の確認 \ud800 raw-\udcff \\ud800'
        fragment = {'criteria': [{'id': 'AC-001', 'statement': text,
                                   'levels': ['unit'], 'verdict': 'Unverified'}],
                    'limitations': ['AC-001 (Unverified): not yet run']}
        path = self.scratch / 'fragment.json'
        path.write_text(json.dumps(fragment), encoding='utf-8')
        merged = self.cli('record.py', 'merge', self.out, path)
        self.assertEqual(merged.returncode, 0, merged.stderr)
        before = (self.out / vrecord.RECORD).read_bytes()
        result = self.cli('contract_check.py', self.out, '--no-render', '--json')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        parsed = json.loads(result.stdout)
        self.assertEqual(parsed['criteria'][0]['statement'], text)
        self.assertEqual(parsed['criteria'][0]['effective'], 'Unverified')
        self.assertFalse(parsed['ok'])
        self.assertEqual((self.out / vrecord.RECORD).read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
