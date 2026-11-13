# Unit tests — mapping, running and judging

**Read when:** PLAN and RUN, for every criterion with the `unit` level.

## Map before running

For each criterion, read the candidate tests and keep only those whose
assertion would fail if the criterion were false. Reject a test as evidence
when it:

- asserts only that no exception was raised, or that a mock was called
- mocks the very unit whose behaviour the criterion describes
- compares against a value computed by the code under test (a tautological oracle)
- is skipped, marked expected-failure, or guarded by an environment flag that is off
- covers a neighbouring case, not the boundary the criterion names

Record what is missing as a gap.

Write a new test only when the requester asked
for tests; place it beside the existing ones in the repository's framework and
style. A new test changes the tree: commit it with the requester's go-ahead and
start over in a new output directory with `record.py init --head <that commit>`
(`SKILL.md`, *Test changes*); runs from an uncommitted tree never count.

## Initial values and component state

For UI criteria, map the cases in `reference/ui-state.md` to tests of the
real initializer or component. Assert the actual rendered value, selection,
checked, disabled and validation state before the first state-changing user
action; a placeholder, a successful render or a later filled value is not
evidence of a default. Use an expectation derived from the source, not the
component's exported default constant.

Where the contract distinguishes them, exercise omitted inputs, explicit
`undefined` or `null`, and valid `false`, `0` or empty strings separately. A
fixture that supplies the desired default bypasses the fallback under test.
Keep external data mocks at the boundary; do not mock the initializer or
prepopulate the state it should produce. Only where the component's contract
supports them, cover controlled/uncontrolled usage, prop changes and
reset/remount. For asynchronous initialization, hold the dependency pending, assert
that state, release or reject it, and assert the resulting state; an
eventual-only assertion cannot establish what appeared while loading.

## Emit JUnit XML

`<ignored>` is a directory the repository's own `.gitignore` already ignores
(check with `git check-ignore -v`: the matching rule must come from a
`.gitignore` in the repository), never inside the output directory: any
other file the run writes makes it dirty. Global ignores do not count, so a
cache the repository does not ignore itself is dirt too — for pytest, run with
`PYTHONDONTWRITEBYTECODE=1` and `-p no:cacheprovider` when `__pycache__/` or
`.pytest_cache/` is not in `.gitignore`.

| Framework | Flag |
|---|---|
| pytest | `--junitxml=<ignored>/junit.xml` |
| unittest | run through `pytest` (`python -m pytest --junitxml=…` collects `unittest.TestCase` classes); if pytest is not installed and the repository does not use `xmlrunner`, the unit level stops there: name it in `limitations`, never install a runner |
| Jest | `jest-junit` reporter (`JEST_JUNIT_OUTPUT_FILE=<ignored>/junit.xml`) |
| Vitest | `--reporter=junit --outputFile=<ignored>/junit.xml` |
| Go | `gotestsum --junitfile <ignored>/junit.xml` |
| JUnit / Gradle / Maven | one XML per class in `build/test-results` or `target/surefire-reports`; `--junit` reads one file, so run a single class, or merge the reports into one file inside the captured command with a tool the repository already uses (otherwise the exit code disagrees with the partial JUnit and the run does not count) |
| RSpec | `rspec_junit_formatter` |

## Run

```sh
python3 <skill>/scripts/run_capture.py <out> --level unit --label head --junit <ignored>/junit.xml -- <the repo's unit test command>
```

Run the whole suite once, not only the cited tests: a criterion's test passing
while a neighbouring test fails is still worth a limitation. Cite a test by
`classname::name` exactly as the JUnit file names it; `run_capture.py` prints
the counts, and the record holds every case.

## Check fragment

```json
{"criteria": [{"id": "AC-001", "checks": [
  {"run": "RUN-001", "test": "tests.test_cart::test_total_after_remove", "level": "unit", "proof": true}
]}]}
```

`checks` replaces the whole list; send every check of the criterion together.
