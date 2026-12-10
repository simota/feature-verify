"""Generated proof inputs must be parsed or refused without losing completed runs.

The generator is deterministic (SEED below), uses only the standard library,
and keeps every generated input below 100 KiB. No proof checker is simulated
by the input oracle: these tests exercise the recorder's report contract.
"""
import copy
import json
import random
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_pipeline as fixtures
import test_proofs

import contract_check
import vrecord


SEED = 0x50524F4F46
MAX_INPUT_BYTES = 100 * 1024


def report():
    return {"format": "feature-verify-proofs/1", "checker": "lean4",
            "theorems": [{"name": "total_correct", "statement": test_proofs.STATEMENT,
                          "axioms": ["propext", "Quot.sound"]}]}


def malformed_shapes():
    """Every yielded mutation violates one explicit field obligation; no filtering."""
    scalar_and_containers = (None, False, True, 0, -1, 0.5, "", " \t\n", [], {})
    for value in scalar_and_containers:
        yield "root", value
        changed = report()
        changed["format"] = value
        yield "format", changed
        for field in ("checker", "name", "statement"):
            changed = report()
            target = changed if field == "checker" else changed["theorems"][0]
            target[field] = value
            yield field, changed
    for value in (None, False, True, 0, 0.5, "theorem", {}, [], [None], [0], ["theorem"]):
        changed = report()
        changed["theorems"] = value
        yield "theorems", changed
    for value in (None, False, True, 0, 0.5, "axiom", {}, [None], [0], [False], [""], [" \n"]):
        changed = report()
        changed["theorems"][0]["axioms"] = value
        yield "axioms", changed
    for field in ("format", "checker", "theorems"):
        changed = report()
        del changed[field]
        yield "missing " + field, changed
    for field in ("name", "statement", "axioms"):
        changed = report()
        del changed["theorems"][0][field]
        yield "missing " + field, changed
    changed = report()
    changed["theorems"].append(copy.deepcopy(changed["theorems"][0]))
    yield "duplicate theorem", changed


def nested_input(depth, objects=False):
    # Build text iteratively: the test generator must not hit Python recursion
    # before the JSON reader sees the input under test.
    return (("{\"x\":" if objects else "[") * depth + "0"
            + ("}" if objects else "]") * depth).encode("utf-8")


class ProofInputProperties(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "proofs.json"

    def parse(self, raw):
        self.assertLessEqual(len(raw), MAX_INPUT_BYTES)
        self.path.write_bytes(raw)
        return vrecord.parse_proofs(self.path)

    def test_generated_valid_reports_preserve_the_declared_values(self):
        rng = random.Random(SEED)
        alphabet = ('a', 'Z', ' ', '\t', '\n', '∀', '証', '"', '\\')
        for iteration in range(100):
            checker = rng.choice(("lean4", "verus", "dafny", "custom-checker"))
            theorems = []
            for index in range(rng.randint(1, 8)):
                statement = "P " + "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 50)))
                axioms = [rng.choice(("propext", "Quot.sound", "custom axiom", "sorryAx"))
                          for _ in range(rng.randint(0, 8))]
                theorems.append({"name": f"theorem_{iteration}_{index}",
                                 "statement": statement, "axioms": axioms})
            value = {"format": "feature-verify-proofs/1", "checker": checker, "theorems": theorems}
            with self.subTest(seed=SEED, iteration=iteration):
                parsed = self.parse(json.dumps(value, ensure_ascii=False).encode("utf-8"))
                self.assertEqual(parsed["checker"], checker)
                self.assertEqual(len(parsed["theorems"]), len(theorems))
                for actual, original in zip(parsed["theorems"], theorems):
                    self.assertEqual(actual["name"], original["name"])
                    self.assertEqual(actual["statement"], original["statement"])
                    self.assertEqual(set(actual["axioms"]), set(original["axioms"]))
                    self.assertEqual(len(actual["axioms"]), len(set(actual["axioms"])))
                    self.assertEqual(actual["axioms"], sorted(actual["axioms"]))

    def test_every_generated_invalid_shape_is_a_controlled_refusal(self):
        for index, (field, value) in enumerate(malformed_shapes()):
            raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
            with self.subTest(index=index, field=field, value=value):
                with self.assertRaises(vrecord.RecordError):
                    self.parse(raw)

    def test_truncated_duplicate_nonfinite_and_non_utf8_inputs_are_refused(self):
        complete = json.dumps(report(), separators=(",", ":")).encode("utf-8")
        cases = [(f"prefix {length}", complete[:length]) for length in range(len(complete))]
        cases += [("duplicate key", b'{"format":1,"format":2}'),
                  ("NaN", b'{"value":NaN}'), ("infinity", b'{"value":1e999}'),
                  ("invalid utf8", b'\xff'), ("truncated utf8", b'\xe8\xa8'),
                  ("trailing document", complete + complete)]
        for label, raw in cases:
            with self.subTest(input=label):
                with self.assertRaises(vrecord.RecordError):
                    self.parse(raw)

    def test_bounded_nested_inputs_cannot_escape_as_recursion_errors(self):
        for objects in (False, True):
            for depth in (0, 1, 2, 31, 99, 100, 999, 1000, 4999, 5000, 10000):
                with self.subTest(objects=objects, depth=depth):
                    with self.assertRaises(vrecord.RecordError):
                        self.parse(nested_input(depth, objects))

    def test_decoder_recursion_limit_is_always_a_controlled_refusal(self):
        # The C JSON decoder's limit differs across Python builds; test the
        # boundary classification independently of the concrete nested inputs.
        with mock.patch.object(vrecord, "parse_json", side_effect=RecursionError("decoder depth")):
            with self.assertRaisesRegex(vrecord.RecordError, "not readable JSON"):
                self.parse(json.dumps(report()).encode("utf-8"))


class ProofCaptureProperties(unittest.TestCase):
    def test_malformed_report_sequences_preserve_runs_evidence_and_failures(self):
        proof = test_proofs.Proofs()
        self.addCleanup(proof.doCleanups)
        proof.setUp()
        proof.plan()
        code, message = proof.prove()
        self.assertEqual(code, 0, message)
        proof.falsify()
        proof.cite()
        before = vrecord.load(proof.out)
        self.assertEqual(vrecord.evaluate(proof.out, before)[0]["AC-001"]["computed"], "Verified")
        source = proof.fixture.scratch / "proof-input.bin"
        rng = random.Random(SEED)
        generated = list(malformed_shapes())
        rng.shuffle(generated)
        actions = [(nested_input(10000), True), (nested_input(10000, True), False),
                   (b'\xff', True), (b'{"unfinished":', False)]
        actions += [(json.dumps(value).encode("utf-8"), bool(index % 2))
                    for index, (_, value) in enumerate(generated[:4])]
        for index, (raw, failed) in enumerate(actions):
            with self.subTest(seed=SEED, action=index, failed=failed):
                self.assertLessEqual(len(raw), MAX_INPUT_BYTES)
                source.write_bytes(raw)
                xml = ('<testsuite><testcase classname="Cart" name="total_correct">'
                       + ('<failure message="record this failure"/>' if failed else '')
                       + '</testcase></testsuite>')
                marker = f"proof capture action {index}"
                proof.checker.write_text(
                    "from pathlib import Path\n"
                    "out=Path('out');out.mkdir(exist_ok=True)\n"
                    f"(out/'junit.xml').write_text({xml!r})\n"
                    f"(out/'proofs.json').write_bytes(Path({str(source)!r}).read_bytes())\n"
                    f"print({marker!r})\n"
                    f"raise SystemExit({int(failed)})\n", encoding="utf-8")
                saved = copy.deepcopy(before)
                digests = {art["id"]: vrecord.sha256_file(proof.out / art["path"])
                           for art in saved["artifacts"]}
                code, message = proof.prove()
                self.assertEqual(code, 0, message)
                current = vrecord.load(proof.out)
                self.assertEqual(current["runs"][:-1], saved["runs"])
                self.assertEqual(current["artifacts"][:len(saved["artifacts"])], saved["artifacts"])
                run = current["runs"][-1]
                self.assertEqual(run["exit_code"], int(failed))
                self.assertEqual(run["junit"]["failures"], int(failed))
                self.assertNotIn("proofs", run)
                self.assertNotIn("proofs_artifact", run)
                self.assertTrue(any("proof report:" in item for item in run["capture_problems"]))
                artifacts = {art["id"]: art for art in current["artifacts"]}
                for aid, digest in digests.items():
                    self.assertEqual(vrecord.sha256_file(proof.out / artifacts[aid]["path"]), digest)
                log = proof.out / artifacts[run["log"]]["path"]
                junit = proof.out / artifacts[run["junit_artifact"]]["path"]
                self.assertIn(marker, log.read_text(encoding="utf-8"))
                self.assertEqual(junit.read_text(encoding="utf-8"), xml)
                evaluation, broken, invalid = vrecord.evaluate_all(proof.out, current)
                self.assertEqual((broken, invalid), ({}, {}))
                self.assertEqual(evaluation["AC-001"]["computed"], "Failed")
                code, output = fixtures.quiet(contract_check.main, str(proof.out), "--no-render", "--json")
                self.assertEqual(code, 1, output)
                gate = json.loads(output)
                self.assertFalse(gate["ok"])
                self.assertEqual(gate["criteria"][0]["computed"], "Failed")
                before = current


if __name__ == "__main__":
    unittest.main()
