# Proofs — machine-checked theorems as unit evidence

**Read when:** PLAN, for a criterion the repository already proves with a proof
checker (Lean, Verus, Dafny, Kani, …); RUN, before the first unit run of that
checker.

A proof checker that accepts a file has checked *some* statement on *some*
foundations. It still accepts a proof that ends in `sorry`, an `admit()`, an
`assume`, an axiom the repository declares, or a statement weaker than the one
the criterion needs; and a statement that holds for any implementation proves
nothing about this one. A proof counts here only as the statement the criterion
fixed in PLAN, proven on allowed axioms, and shown to break without the feature.

Use this only where the repository already runs the checker; writing proofs
for the feature is writing tests (SKILL.md *Test changes*).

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

- `statement`: the theorem's type as the checker prints it (Lean `#check`);
  whitespace runs compare as one space
- `axioms`: what the proof depends on, from the checker itself (Lean
  `#print axioms`), never from reading the source. For a checker without
  axioms, list each assumption the proof rests on (`admit`, `assume`,
  `external_body`, `#[verifier::external]`, `{:axiom}`); none is allowed
- `checker`: `lean4` allows `propext`, `Classical.choice` and `Quot.sound`;
  any other name allows none

Keep the wrapper that writes the JUnit and the report outside the checkout, in
scratch, like a probe (`reference/perf.md` §The probe), and name the report
with `--proof-report`:

```sh
python3 <skill>/scripts/run_capture.py <out> --level unit --label head --junit out/junit.xml --proof-report out/proofs.json -- <scratch>/prove.sh
```

The report is checked for freshness like the JUnit file and kept as the run's
`proofs` and hashed `proofs_artifact`. A missing or malformed report is a
capture problem: the run counts as a unit run without `proofs`.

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
