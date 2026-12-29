# Proofs — machine-checked theorems as unit evidence

**Read when:** PLAN, for a criterion the repository proves with a proof
checker (Lean, Verus, Dafny, Kani, …) or the requester asked to prove; RUN,
before the first unit run of that checker.

A proof checker that accepts a file has checked *some* statement on *some*
foundations. It still accepts a proof that ends in `sorry`, an `admit()`, an
`assume`, an axiom the repository declares, or a statement weaker than the one
the criterion needs; and a statement that holds for any implementation proves
nothing about this one. A proof counts here only as the statement the criterion
fixed in PLAN, proven on allowed axioms, and shown to break without the feature.

Proofs the repository already has are run as they are. New proofs, and a
checker the repository does not run yet, are test changes: written only when
the requester asks (§Writing proofs).

## The checker run

The checker is an ordinary unit run (`reference/unit-tests.md`): one JUnit test
case per theorem, named like the theorem, failing when the checker rejects it.
The same command also writes a proof report to an ignored path:

```json
{"format": "feature-verify-proofs/1", "checker": "lean4",
 "theorems": [{"name": "total_correct",
               "statement": "∀ (c : Cart), total c = (c.items.map price).sum",
               "axioms": ["propext", "Quot.sound"]}]}
```

- `statement`: the theorem's type as the checker prints it (Lean `#check`).
  Identical text always matches. Only plain `lean4` statements may differ in
  runs of spaces, LF or CRLF, so ordinary printer wrapping still matches.
  Quotes, escapes, quoted identifiers, comments and layout words (`by`, `do`,
  `match`, `let`, `where`, `if`, `then`, `else`, `with`, `for`, `while`, `calc`,
  `have`, `show`, `from`, `fun`, `suffices`, `letI`, `haveI`) require exact text.
  The same applies to `λ`, braces, `:=`, `=>` and `%` forms such as `clear%`:
  standard Lean syntax can use indentation or a linebreak as a separator.
  Tabs, lone CR, other whitespace and every other checker name also require
  exact text. In those cases, use the same printer
  configuration in PLAN and RUN; a formatting difference is an unverified
  statement, never permission to rewrite PLAN after seeing the proof
- `axioms`: what the proof depends on, from the checker itself (Lean
  `#print axioms`), never from reading the source. For a checker without
  axioms, list each assumption the proof rests on (`admit`, an `assume`
  beyond the fixed statement's own hypotheses, `external_body`,
  `#[verifier::external]`, `{:axiom}`); none is allowed. A `kani::assume`
  that states a hypothesis the fixed statement itself contains is part of the
  statement, not an assumption
- `checker`: `lean4` allows `propext`, `Classical.choice` and `Quot.sound`;
  any other name allows none

This comparison audits report text; it is not a Lean parser or a proof that
arbitrary expressions mean the same thing. Lean permits custom syntax and
notation, which this guard does not interpret. The wrapper must print the
checker's actual theorem type faithfully, and the reviewer must check that
the fixed statement expresses the criterion. A different string literal such
as `"a  b"` versus `"a b"` must never be treated as printer wrapping.

Keep the wrapper that writes the JUnit and the report outside the checkout, in
scratch, like a probe (`reference/perf.md` §The probe), and name the report
with `--proof-report`:

```sh
python3 <skill>/scripts/run_capture.py <out> --level unit --label head --junit out/junit.xml --proof-report out/proofs.json -- <scratch>/prove.sh
```

The report is checked for freshness like the JUnit file and kept as the run's
`proofs` and hashed `proofs_artifact`. A missing or malformed report is a
capture problem: the run counts as a unit run without `proofs`.
This includes JSON nested beyond the decoder's recursion limit. A malformed
supplement must not discard a command that already ended: its exit code, log
and JUnit remain recorded, and an actual head failure still counts as failure.

## Fixing the statements

In PLAN, before the first run with a proof report, merge per theorem the
statement the criterion needs, in the checker's own notation:

```json
{"criteria": [{"id": "AC-001", "theorems": {"total_correct": "∀ (c : Cart), total c = (c.items.map price).sum"}}]}
```

Write it from the criterion, not from the proof file: a statement copied from
the proof only repeats what was proven. `theorems` never changes once recorded,
and `record.py` refuses it after the first proof run; a wrong one is corrected
in a new output directory. The criterion must list `unit`.

## Verdict

A unit check whose cited case is a theorem is `ok` only when its test checks
are `ok` (`reference/unit-tests.md`, `reference/falsification.md`) and every
clean head unit run that holds that case:

- recorded a proof report naming the theorem
- reports the declared statement
- reports no axiom outside the checker's allowed set

Otherwise the check is `weak` with the reason. A cited theorem that a report
names but the criterion does not declare is `weak` too. Mark the check `proof` and break
the feature in a mutant run (`reference/falsification.md`): a theorem that
still checks with the implementation broken has a statement that does not
depend on it.

## Writing proofs

Only when the requester asked for proofs. The theorems, their harnesses and
the checker's project config (a `lakefile`, a Kani or Verus setup in the test
crate, a Dafny project file) are test files and test config: they decide
verdicts, so they follow `reference/run-contract.md` *Test changes* and count only once committed.

1. Merge the criterion's `theorems` first, written from the criterion
   (§Fixing the statements), then write the proof. *Never weaken a fixed
   statement to make its proof go through*: a statement that cannot be proven
   leaves the theorem unproven and the criterion at most `Partial`,
   with the reason in `limitations`.
   *A hypothesis the criterion does not state weakens it*: a `kani::assume`,
   an `if` around the assertion, a `requires` or a premise in the theorem,
   written into the fixed statement or the proof alike. When the criterion
   fails for some inputs, name the counterexample in `limitations` and ask the
   requester whether to narrow the criterion; narrowing it changes the source,
   never the proof.
2. *A proof checks the feature's own code*: the theorem is about the
   definitions the feature ships (Lean definitions in the repository, a Kani or
   Verus harness calling the crate's functions, a Dafny lemma over its
   methods). A model or re-implementation written for the proof proves only
   that model; the mutant run exposes it, since it still checks with the
   implementation broken.
3. Put proofs and harnesses only in test files, never in the feature's
   non-test code. When the checker needs annotations in the feature's own
   files (a Verus `ensures`, a Dafny contract on the shipped method), that is
   a change to the feature: do not make it, and name the criterion in
   `limitations` with why.
4. Never end a proof in `sorry`, `admit`, an assumption the fixed statement
   does not contain or a new axiom to get a green run: the verdict rejects it
   anyway (§Verdict). Name the gap instead. A `kani::assume` that states the
   fixed statement's own hypothesis (`lo <= x && x <= hi` for "when
   lo <= x <= hi") is how Kani writes that statement, not an escape.
5. Ask once to commit, then start over in a new output directory with
   `record.py init --head <that commit>` (same `--base`) and merge the same
   `theorems` there before its first proof run. The new proofs overlaid on
   `meta.base` give the base run; a mutant run at the new head breaks the
   feature's code under them (`reference/falsification.md`).
