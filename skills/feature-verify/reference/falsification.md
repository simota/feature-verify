# Falsification — showing the tests can fail

**Read when:** FALSIFY, for each criterion's key unit or e2e test, and before
marking any check `proof`.

Every criterion with tests needs a before result: a usable `base` run that
holds one of its cited tests, whatever that test's status there. The dashboard
shows it beside the head result, and without it the gate reports `AC-001 has no
before result`. A mutant run alone is a counterexample, not a before result.
An e2e base run with `--collect` also supplies the before pictures
(`reference/visual-evidence.md` §Before and after).

A green test proves the feature only if the same test is red without it.
Tests written after the code often pass for the wrong reason: an assertion that
is always true, a fixture that already contains the expected value, a mock
that returns it. This phase runs the head tests where the feature is absent.

## Base run (a change with a parent commit)

Use this verification's unique external `<scratch>` root from
`reference/parallel-execution.md`, never a shared directory named only `base`
or `mutant`. Each capture gets a new runtime namespace. Request the same named
services with `--port NAME` as at head, but consume this base invocation's
assigned ports and URLs. Create and seed its own DB/cache/queue resources; do
not point old code at head's running services or data. This also applies to
mutant runs and makes separate clones/worktrees safe to run concurrently.

1. `git worktree add --detach <scratch>/base <meta.base>` — never check out the
   base in the requester's working tree
2. Install dependencies there the way the repository documents (`npm ci`,
   `uv sync`, …): a worktree has none of the ignored ones, and a run that fails
   on a missing module fails for the wrong reason
3. Copy every new or changed test and test-support file from head into the
   worktree, unchanged (`git -C <scratch>/base checkout <meta.head> -- <test files>`);
   for an e2e run, also copy the overlay config and name it with `--overlay`
   and `--config` as at head, and copy a use case's `--video-spec` files to the
   same paths and name them again. Remove test files deleted at head; a renamed test
   needs both the old name removed and the new file copied. If a test/support
   file became a directory at head, replace the old file with that directory
   and copy its head test/support files unchanged; the directory must not be a
   symlink. A directory not present at head cannot stand in for a deleted test.

   Keeping an old test unchanged at base is not enough: head may have changed
   its assertion. All such changed files are required because a command or a
   JUnit case does not identify every helper it reads. Unit/e2e captures check
   the pinned change's test files, helpers, fixtures and snapshots before and
   after execution, even outside the command's working directory.

   `run_capture.py` refuses a base run with any other change: a file that is
   not test code, a test that differs from head's (in content or executable
   bit), a file head does not have, or anything that changes which files git
   sees (an untracked `.gitignore`). Manifests and runner configuration
   (`package.json`, `pyproject.toml`, `jest.config.js`, `.gitignore`, …) stay
   base's own: head's could break the run by itself. The recorder reports a
   missing or different copy; it never checks out, overwrites or removes files
   for you.

   Tests inside a submodule cannot be overlaid: use a mutant run for them.
   Output/perf probes do not execute head's tests, so they keep the original
   base checkout without requiring these test copies
4. Run the same command with `--label base --cwd <scratch>/base`; a relative
   `--junit` path is resolved against `--cwd`
5. The cited test case must **fail or error** there. A missing case means it
   did not run. `run_capture.py` exits 3 with `NO COUNTEREXAMPLE` when no case
   failed. When the run was killed or its results unreadable, fix that and
   capture again. When every case passed, the test does not depend on the
   feature: try a mutant run, or name the criterion in `limitations` with why —
   never change the base checkout to make a test fail
6. `git worktree remove --force <scratch>/base` when done — after the before
   captures (`artifact_capture.py --state before --repo <scratch>/base`) — so the
   requester's repository keeps no worktree

```sh
python3 <skill>/scripts/run_capture.py <out> --level unit --label base --cwd <scratch>/base --junit <ignored>/junit.xml -- <unit command>
```

Read the failure message (the record keeps it per case, and the dashboard
shows it next to the counterexample): it must fail on the criterion's
assertion, not on an import error or missing fixture. A wrong-reason failure is
a limitation, not proof. A failure because the new function or element does
not exist at base shows the test depends on the feature, not that its
assertion works. That is enough for a happy path, not for an unhappy path (an
error, a rejection, a limit): for those, add a mutant run that keeps the API
and breaks the check.

A changed test or runner with an unconventional filename can also be identified
by the command, a JUnit `file`, or a path/module `classname`. A base run using a
different version is recorded with its actual results but cannot count. This
does not allow copying arbitrary product code or runner setup from head: when
the recorder cannot safely recognize an overlay as test code, record the
limitation instead of manufacturing a counterexample. A regular base file whose
bytes equal a head symlink's target text is not the same test, either; head test
copies must be regular files.

For a filtered test, the accepted copy is either head's stored blob or its
checkout bytes using head's pinned `.gitattributes`, including nested rules.
Base's old attributes cannot turn a different assertion into the same test.
If `git checkout <meta.head> -- <test files>` applies base's different filter,
copy the test from a clean head checkout instead; do not edit base's attributes
or runner setup. Attribute checks use a private index and never rewrite the
requester's index or files. Snapshots stay outside the source checkout; the
check refuses to continue if no external temporary directory is writable.
Filter commands/configuration are still the local trusted Git environment:
their executable code and external inputs are not pinned or attested by this
check.

Older captures did not require an untouched base test to match head. Their
records contain no snapshot of the base test files, so re-rendering or checking
an old record cannot establish that the same tests ran. If tests or their support
changed between the pins, recapture in a new output directory with the required
head copies; do not rewrite the saved evidence.

## Mutant run (the base cannot run the new tests, or the test passes there)

A mutant run needs a pinned base whose change modifies at least one non-test
file. Without a pinned base, start over in a new output directory with
`record.py init --base <the commit before the feature>`. For a change that only
adds tests no mutant can prove anything: name the criterion in `limitations`
with why.

Break the feature on purpose in its own worktree at `meta.head`
(`git worktree add --detach <scratch>/mutant <meta.head>`), with dependencies
installed as for a base run. Invert the condition, return the old value,
remove the call — in the feature's code, never in the test. One mutation per
run, named in `limitations` or `decisions` so a reader knows what was broken.
Run with `--label mutant`, then remove the worktree. Never leave a mutation in
the requester's tree.

The mutation may break only the change's non-test files
(`git diff --name-only <base> <head>`).
Which files a test command reads cannot be told from the command, but the
feature's own files are known. `run_capture.py` refuses any other mutation,
and any mutation of test code, a test helper, a file the command names
(`python suite.py`), the runner's configuration or a submodule's commit. Test
or runner edits remain disallowed even when their source contains Git
submodule examples; such text does not turn a regular file into a submodule.
An older capture with these edits cannot supply proof: recapture a permitted
feature mutation instead.

`run_capture.py` refuses a base or mutant run in the requester's checkout
(`meta.repo`) or a worktree inside it, a mutant run at any other commit, and a
mutant run on a checkout with no change to tracked files: a failure there is a
head failure, not proof. The diff is kept as the run's `mutation` artifact; the
saved mutation diff is checked again when evaluating a record.

The mutation is the checkout's only change: an untracked file beside it (a new
`conftest.py`) is refused too. Files the repository ignores (dependencies,
build output) are read by every run alike and are not checked; a workspace
prepared to deceive is outside what the record can prove (README, *Evidence
integrity and limits*).

## Falsify initial-state assertions

For defaults and initialization (`reference/ui-state.md`), make the wrong
value or state appear while leaving the component and its API usable: remove
the initializer, select the wrong option, reverse the defined source
precedence, or replace a valid falsy input with a fallback. Choose one
mutation relevant to the criterion, within the changed non-test files allowed
above. The same test must fail on the initial assertion before it fills or
changes the control; a missing component or import error does not demonstrate
that the default-value assertion works.

An existing default may already pass at base. Keep that before result and use
a permitted mutant if possible; if the relevant code is outside the allowed
change, record the proof limitation instead of changing unrelated code,
fixtures or tests to manufacture a failure.

## Recording

Mark the check `"proof": true`. `contract_check.py` then requires a failing
case of that test in a base run at `meta.base` or in a mutant run; without it
the level is `weak` and the criterion cannot be `Verified`.

A red run proves something only when it failed for the reason the feature
gives: an import error, a timeout or a missing fixture also turns a test red.
Under each proof check the dashboard folds out **Why it went red**: every
counterexample run with its status and the failure message its JUnit recorded,
an `error` (not an assertion failure) flagged, and a mutant's `mutation.diff`.
Read it before relying on the proof; when the message shows the wrong cause,
name the check in `decisions` and falsify it again. The display never changes
a level.

A property-based test used as proof runs with the seed pinned at head
(`reference/unit-tests.md` §Property-based tests), and its counterexample run
uses that same seed. Its failure message should name the shrunk input: read it
as the reason, and when that input does not exercise the feature (it trips a
validation the base also has), the run is not proof. A red that appears only
under some seeds is luck, not a counterexample.

Not every check needs proof: one proven test per criterion is enough. A level
whose checks carry no `proof` can still be `ok`, but `contract_check.py`
refuses a `Verified` criterion with no `proof` check that is not named in
`limitations` or `decisions` — with why no test could be falsified (`AC-004:
no base run — the test predates the feature, and no mutation keeps the API`).

Visual and video levels are falsified by the review itself — the expected
state is written before the image is opened.
