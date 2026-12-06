#!/usr/bin/env python3
"""Compare the integration edit after inlining its unchanged tuple constants.

This checks the Python AST under the fixed vrecord definitions. It does not
measure model behavior or count as unseen acceptance of the final package.
"""
import argparse
import ast
import copy
import hashlib
import json
from pathlib import Path


def constants(text):
    assignments = {node.targets[0].id: node.value for node in ast.parse(text).body
                   if isinstance(node, ast.Assign) and len(node.targets) == 1
                   and isinstance(node.targets[0], ast.Name)}

    def value(node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            return value(assignments[node.id])
        if isinstance(node, ast.Tuple):
            return tuple(value(item) for item in node.elts)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return value(node.left) + value(node.right)
        raise ValueError('unexpected expression in the fixed vocabulary')

    return {name: value(assignments[name]) for name in
            ('AUTOMATED_LEVELS', 'PERF_LEVEL', 'PROBE_LEVELS', 'RUN_LABELS', 'RUN_LEVELS')}


class InlineVocabulary(ast.NodeTransformer):
    def __init__(self, values):
        self.values = values

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and node.id in self.values:
            return ast.parse(repr(self.values[node.id]), mode='eval').body
        return node

    def visit_Tuple(self, node):
        node = self.generic_visit(node)
        node.elts = [part for item in node.elts for part in
                     (item.value.elts if isinstance(item, ast.Starred)
                      and isinstance(item.value, ast.Tuple) else [item])]
        return node

    def visit_ImportFrom(self, node):
        if node.module == 'vrecord':
            node.names = [item for item in node.names if item.name not in ('RUN_LABELS', 'RUN_LEVELS')]
        return node


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before-package', required=True, type=Path)
    parser.add_argument('--after-package', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    raw = {}
    normalized = {}
    values = {}
    for label, root in (('before', args.before_package), ('after', args.after_package)):
        raw[label] = {name: (root / 'scripts' / name).read_bytes()
                      for name in ('vrecord.py', 'progress.py')}
        values[label] = constants(raw[label]['vrecord.py'].decode())
        tree = ast.parse(raw[label]['progress.py'].decode())
        normalized[label] = ast.dump(InlineVocabulary(values[label]).visit(copy.deepcopy(tree)),
                                     include_attributes=False)
    report = {'vrecord_bytes_equal': raw['before']['vrecord.py'] == raw['after']['vrecord.py'],
              'constants_equal': values['before'] == values['after'],
              'normalized_module_ast_equal': normalized['before'] == normalized['after'],
              'vocabulary': values['after'],
              'sha256': {label: {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
                         for label, files in raw.items()},
              'scope': 'fixed vocabulary definitions; not model evaluation or unseen final acceptance'}
    report['passed'] = all(report[key] for key in
                           ('vrecord_bytes_equal', 'constants_equal', 'normalized_module_ast_equal'))
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
