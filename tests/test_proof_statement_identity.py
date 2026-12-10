"""Proof reports preserve literal text and layout while allowing plain Lean wrapping.

The generated examples have independent string-value oracles. These tests audit
the report boundary; they do not execute Lean or prove arbitrary notation equal.
"""
import json
import random
import unittest

import test_proofs as proofs

vrecord = proofs.vrecord
SEED = 20261204

# Each pair collided under the previous whitespace-run normalization. Some pairs
# are not equivalent syntax at all; unsupported syntax must never be repaired by
# the evidence auditor into a different statement.
SENSITIVE_PAIRS = (
    ("string", '"a  b" = "a b"', '"a b" = "a b"'),
    ("minimal string", '"  " = " "', '" " = " "'),
    ("raw string", 'r#"a  b"# = r#"a b"#', 'r#"a b"# = r#"a b"#'),
    ("interpolated string", 's!"a  {b}" = s!"a {b}"', 's!"a {b}" = s!"a {b}"'),
    ("escaped quote", '"a\\\"  b" = "a\\\" b"', '"a\\\" b" = "a\\\" b"'),
    ("character", "' ' = '  '", "' ' = ' '"),
    ("escape", "escaped\\ token  value", "escaped\\ token value"),
    ("quoted identifier", "«a  b» = «a b»", "«a b» = «a b»"),
    ("syntax quotation", "`(a  b) = `(a b)", "`(a b) = `(a b)"),
    ("line comment", "True -- note\n∧ False", "True -- note ∧ False"),
    ("block comment", "True /-  note -/", "True /- note -/"),
    ("closing comment", "note -/  True", "note -/ True"),
    ("unicode lambda", "(λ\n  | true => 0\n  | false => 1) true = 0",
     "(λ | true => 0 | false => 1) true = 0"),
    ("structure layout", "({ a := id\n   b } : S).a 0 = 0", "({ a := id b } : S).a 0 = 0"),
    ("linebreak term", "clear% x\n True", "clear% x True"),
    ("tab", "P\tQ", "P Q"),
    ("bare CR", "P\rQ", "P Q"),
    ("nonbreaking space", "P\u00a0Q", "P Q"),
    ("line separator", "P\u2028Q", "P Q"),
)
LAYOUT_WORDS = ("by", "do", "match", "let", "where", "if", "then", "else", "with",
                "for", "while", "calc", "have", "show", "from", "fun", "suffices", "letI", "haveI")


class ProofStatementIdentity(unittest.TestCase):
    def audit(self, declared, reported, checker="lean4"):
        """Call the existing report auditor with one passing theorem and no axioms."""
        check = {"run": "RUN-001", "test": "Proof::theorem", "level": "unit"}
        criterion = {"theorems": {"theorem": declared}}
        run = {"id": "RUN-001", "level": "unit", "label": "head", "commit": "head",
               "dirty": False, "cwd": "/fixture", "junit": {"cases": [
                   {"name": "theorem", "classname": "Proof", "status": "passed"}]},
               "proofs": {"checker": checker, "theorems": [
                   {"name": "theorem", "statement": reported, "axioms": []}]}}
        runs = {run["id"]: run}
        index = vrecord._CaseIndex(runs, {}, (check["test"],))
        return vrecord._proof_status(check, criterion, {"meta": {"head": "head"}},
                                    runs, {}, index, ("ok", "passed"))

    def test_sensitive_text_is_not_collapsed(self):
        for kind, declared, reported in SENSITIVE_PAIRS:
            with self.subTest(kind=kind):
                status, note = self.audit(declared, reported)
                self.assertEqual(status, "weak", (declared, reported, note))
                self.assertIn("not the declared statement", note)
                self.assertIn(repr(reported), note)

    def test_exact_sensitive_statements_are_still_accepted(self):
        for kind, declared, reported in SENSITIVE_PAIRS:
            for statement in (declared, reported):
                with self.subTest(kind=kind, statement=statement):
                    self.assertEqual(self.audit(statement, statement), ("ok", "passed"))

    def test_layout_words_require_exact_text(self):
        for word in LAYOUT_WORDS:
            declared, reported = f"P ({word}\n  Q)", f"P ({word} Q)"
            with self.subTest(word=word):
                self.assertEqual(self.audit(declared, reported)[0], "weak")
                self.assertEqual(self.audit(declared, declared), ("ok", "passed"))
                self.assertEqual(self.audit(reported, reported), ("ok", "passed"))

    def test_plain_lean_statement_keeps_ordinary_wrapping(self):
        declared = "∀ (c : Cart), total c = (c.items.map price).sum"
        for separator in (" ", "  ", "\n    ", "\r\n    "):
            with self.subTest(separator=repr(separator)):
                reported = declared.replace(", ", "," + separator)
                self.assertEqual(self.audit(declared, reported), ("ok", "passed"))

    def test_layout_word_fragments_inside_identifiers_do_not_trigger_layout(self):
        declared = "bypass doSomething matching letter somewhere format whileLoop"
        self.assertEqual(self.audit(declared, declared.replace(" ", "\n  ")), ("ok", "passed"))

    def test_other_checker_names_require_exact_text(self):
        declared = "P\n  Q"
        for checker in ("dafny", "verus", "kani", "custom", "Lean4", "lean4 "):
            with self.subTest(checker=checker):
                self.assertEqual(self.audit(declared, "P Q", checker)[0], "weak")
                self.assertEqual(self.audit(declared, declared, checker), ("ok", "passed"))

    def test_mismatch_note_keeps_original_spaces_and_linebreaks(self):
        reported = '"a  b"\n  = "a b"'
        status, note = self.audit('"a b" = "a b"', reported)
        self.assertEqual(status, "weak")
        self.assertIn(repr(reported), note)

    def test_generated_different_string_values_cannot_share_a_proof(self):
        rng = random.Random(SEED)
        alphabet = "ab09_日本語"
        for iteration in range(256):
            prefix = "".join(rng.choice(alphabet) for _ in range(rng.randrange(7)))
            suffix = "".join(rng.choice(alphabet) for _ in range(rng.randrange(7)))
            original = prefix + " " * rng.randrange(2, 10) + suffix
            reduced = prefix + " " + suffix
            self.assertNotEqual(original, reduced)  # Independent string-value oracle.
            quoted_original = json.dumps(original, ensure_ascii=False)
            quoted_reduced = json.dumps(reduced, ensure_ascii=False)
            declared = f"{quoted_original} = {quoted_reduced}"
            reported = f"{quoted_reduced} = {quoted_reduced}"
            with self.subTest(seed=SEED, iteration=iteration, original=original, reduced=reduced):
                self.assertEqual(self.audit(declared, reported)[0], "weak")
                self.assertEqual(self.audit(declared, declared), ("ok", "passed"))

    def test_generated_plain_wrapping_preserves_the_fixed_token_sequence(self):
        rng = random.Random(SEED + 1)
        separators = (" ", "  ", "\n ", "\r\n    ")
        for iteration in range(256):
            variable = "x" + str(rng.randrange(10000))
            tokens = ("∀", f"({variable}", ":", "Nat),", variable, "=", variable)
            declared = " ".join(tokens)
            reported = tokens[0] + "".join(rng.choice(separators) + token for token in tokens[1:])
            with self.subTest(seed=SEED + 1, iteration=iteration, reported=reported):
                self.assertEqual(self.audit(declared, reported), ("ok", "passed"))

    def test_captured_different_literal_statement_cannot_be_verified(self):
        fixture = proofs.Proofs()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.plan({"total_correct": '"a  b" = "a b"'})
        code, output = fixture.prove(env={"PROOF_STATEMENT": '"a b" = "a b"', "PROOF_AXIOMS": "[]"})
        self.assertEqual(code, 0, output)
        fixture.falsify()
        fixture.cite()
        evaluation, broken, invalid = vrecord.evaluate_all(fixture.out, vrecord.load(fixture.out))
        self.assertEqual(broken, {})
        self.assertEqual(invalid, {})
        result = evaluation["AC-001"]
        self.assertEqual(result["levels"]["unit"][0], "weak")
        self.assertEqual(result["computed"], "Unverified")
        self.assertEqual(result["effective"], "Unverified")
        self.assertTrue(result["falsified"][0])  # Auditing does not erase the base failure.

    def test_captured_exact_literal_statement_can_still_be_verified(self):
        fixture = proofs.Proofs()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        statement = '"a  b" = "a  b"'
        fixture.plan({"total_correct": statement})
        code, output = fixture.prove(env={"PROOF_STATEMENT": statement, "PROOF_AXIOMS": "[]"})
        self.assertEqual(code, 0, output)
        fixture.falsify()
        fixture.cite()
        result = vrecord.evaluate(fixture.out, vrecord.load(fixture.out))[0]["AC-001"]
        self.assertEqual(result["computed"], "Verified")
        self.assertEqual(result["levels"]["unit"][0], "ok")


if __name__ == "__main__":
    unittest.main()
