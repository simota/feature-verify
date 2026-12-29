# verification.json — schema, verdict rules and the gate

**Read when:** JUDGE and REPORT, and whenever `contract_check.py` reports a
violation you do not understand.

## Shape

```json
{
  "schema_version": 1,
  "meta": {"feature": "…", "repo": "/abs/path", "head": "<sha>", "base": "<sha>", "lang": "ja", "assessor": "…", "created": "…",
           "previous": {"path": "/abs/old-out", "sha256": "…", "head": "<sha>", "created": "…", "verdicts": {"AC-001": "Failed"}}},
  "criteria": [{"id": "AC-001", "statement": "…", "source": "…", "levels": ["unit", "e2e", "visual"], "expected": {"visual": "…", "before:visual": "…"},
                "checks": [{"run": "RUN-001", "test": "classname::name", "level": "unit", "proof": true}],
                "observations": [{"artifact": "ART-012", "level": "visual", "state": "before", "expected": "…", "observed": "…", "matches": true, "reviewer": "…"},
                                 {"artifact": "ART-006", "level": "visual", "expected": "…", "observed": "…", "matches": true, "reviewer": "…"}],
                "verdict": "Verified", "rationale": "…"},
               {"id": "AC-002", "levels": ["unit", "perf", "output"], "budget": {"wall_s": {"max_regression": 0.1, "limit": 30}},
                "checks": [{"run": "RUN-007", "level": "perf"}], "expected": {"output": "…", "before:output": "…"}}],
  "runs": [{"id": "RUN-001", "level": "unit", "label": "head", "command": ["…"], "cwd": "…", "cwd_in_repo": ".", "commit": "<sha>",
            "dirty": false, "overlay": ["…/playwright.verify.config.ts"], "exit_code": 0, "timed_out": false, "started": "…", "duration_s": 3.2,
            "log": "ART-001", "junit_artifact": "ART-002", "artifacts": ["ART-003"],
            "junit": {"tests": 2, "passed": 2, "failures": 0, "errors": 0, "skipped": 0, "cases": [{"name": "…", "classname": "…", "status": "passed"}]}}],
  "artifacts": [{"id": "ART-001", "kind": "log", "path": "evidence/log/ART-001-output.log", "sha256": "…", "bytes": 120,
                 "source": "…", "captured": "…", "run": "RUN-001", "commit": "<sha>"}],
  "limitations": [], "decisions": [], "next_steps": []
}
```

A perf run (`--level perf`) has no JUnit; it carries `samples` (one per timed
repetition: `exit_code`, `wall_s`, `cpu_s`, `peak_rss_bytes`, `metrics`, and
on Linux `recorder_rss_bytes`, the recorder's memory as it started the command),
`host`, `warmup` and `samples_artifact`, the hashed copy the samples are
compared with. A unit run of a proof checker (`--proof-report`) also carries
`proofs` (`checker`, and per theorem `name`, `statement`, `axioms`) and
`proofs_artifact`, the hashed report they are compared with
(`reference/proofs.md`). An output run (`--level output`) has no JUnit; the files it
wrote are `output` artifacts in its `artifacts` (`reference/perf.md`).

`meta.previous` is written only by `record.py init --previous <old-out>`: the
output directory this one replaces, with its record's SHA-256 and each
criterion's effective verdict as evaluated then. The dashboard shows how each
verdict moved and whether the old record is still the one pinned; nothing of
the old directory counts as evidence here.

Owners: `meta` pins from `record.py init`; `runs` from `run_capture.py`;
`artifacts` from the capture scripts; everything else from fragments.

`record.py init` refuses an output directory inside the repository and a
`--base` that resolves to the head commit. A capture whose record write fails
removes the evidence files it copied. The dashboard's run table states why a
run does not count.

## Use-case plans and captured scenarios

Schema version 1 also accepts `use_cases`, an array of immutable plans
(`reference/cross-application.md` has a full example). Each plan has an
`id` (`UC-001`), `title`, `criteria`, `systems` and ordered `checkpoints`.
Each system declares `id`, `name`, `kind` and `revisions.before`/`after`;
each checkpoint declares `id` (`CP-001`), `system`, `criterion`, `description`,
a qualified JUnit `test`, and JSON `expected.before`/`after` values.
A plan may add `rules` (`RL-001`, `description`, a forbidden `screen` and
optionally `after` and `unless`, each `{system, screen}`); they are drawn on
the screen-transition diagram and set no verdict
(`reference/cross-application.md` §Declare transition rules).

`record.py init --require-use-cases` pins `meta.require_use_cases`; fragments
cannot disable it. The skill uses this mode so every in-scope criterion has
use-case coverage. Old records without the option or plans retain their
existing behavior. Plans are merged before scenario execution and cannot be
edited, dropped or added retrospectively to fit the results.

The evaluator compares actual and expected JSON, checks each planned JUnit
case, correlation identity, revisions, attachment ownership and contents,
and raw-video ranges. UI/admin checkpoints need a recorded video segment;
DB/API/worker checkpoints need a captured JSON attachment with exactly the
`correlation_id` and `actual` of its checkpoint. A
self-declared pass or another attempt's result cannot satisfy a checkpoint.

## Level status

| Status | Meaning |
|---|---|
| `ok` | Evidence present, fresh, intact, passing (and proven, when `proof`) |
| `weak` | Evidence exists but does not count: dirty or wrong commit, skipped, a single e2e run, not falsified, a tampered or misattributed artifact, a timed-out run, an exit code that disagrees with its JUnit, a test name ambiguous in another head run, or another head run of that level whose results cannot be read (no or unreadable JUnit, timed out, tampered) |
| `failed` | A cited test failed or errored at head, failed in another head run (flaky), or an observation does not match |
| `missing` | Nothing cited, an unknown run or artifact, or the test is not in the cited run's results or matches more than one case there |

A level takes `failed` if any item failed. Otherwise **all cited items** must be
`ok`. The computed
verdict follows the table in `SKILL.md`.
An unknown cited run cannot hide a failure that the selector identifies uniquely
across usable clean head runs of the same level. That check stays `failed`, and
the diagnostic also names the unknown run; ambiguous or unusable results do not
establish such a failure.

A case that is skipped in another
head run makes the check `weak`; only a failure or error there makes it
`failed` — whether or not the cited run itself counts.

The report counts each criterion's *effective* verdict: the computed one, or
the declared one when it is more cautious (declared `Failed` always counts).
A criterion whose effective verdict is not `Verified` is named in
`limitations` or `decisions`, with the reason in its `rationale`. An entry
names the IDs it starts with (`AC-003 (Partial): …`, `AC-002, AC-004: …`); an
ID quoted later in an entry, as in a sentence copied from an issue, names
nothing, and so does one inside a parenthesis the entry opens after its first
ID (`AC-001 (AC-002 in the issue is another ticket): …` names only AC-001).

An observation's `state` is `after` (the default: media at `meta.head`) or
`before` (media at `meta.base`, from a usable base run or a manual capture
there; it repeats `expected["before:<level>"]`). A usable observation that does
not match makes the level `failed`, even with no `after` observation yet; a
missing after cannot hide a known mismatch behind `NotApplicable`. Otherwise,
a level with only `before` observations is `missing`, and one whose observations
are all `ok` but include no `before` one is `weak`. Each check's `before` results
are the same case's statuses in usable base runs; the gate requires one for
every criterion with checks.

An `output` observation cites an `output` artifact or the log of an output
run, under the same before/after rules. A perf check cites a head perf run and
is judged per budgeted metric against the base runs of the same probe
(`reference/perf.md` §Verdict); its before is that base, so the gate's
`has no before result` applies only to unit/e2e checks, and `proof` only to
criteria with unit or e2e levels. `budget` is frozen like `expected`, and must
be merged before the first perf run; `theorems` likewise before the first run
with a proof report.

`expected` text cannot be removed or replaced after the first merge; nor can
`statement` or `source`, and `levels` can only grow: a fragment's `levels`
replaces the list, so it repeats every recorded level and adds the new one.
`limitations`, `decisions` and `next_steps` are append-only: a fragment adds
entries that are not there yet and never removes one, so a corrected entry is
a new one. A cited run or artifact ID nothing has recorded is merged with a
warning and normally counts as missing evidence. An observation must repeat
`expected` text from an earlier merge call, even if several fragments are
supplied together. Start a new output directory to correct a planned
expectation rather than rewriting the evidence contract.

A cited check or
observation whose evidence shows a failure cannot be dropped or edited by a
later fragment — declare `Failed` instead. While any captured artifact is missing
or changed, existing checks and observations cannot be removed or edited: the
damaged evidence may hide a recorded failure. Restore the captured bytes before
changing those citations, or start a new output directory. Adding citations and
appending explanations or limitations remain allowed. The same citation protection
applies while a JUnit file identity cannot be established: an unknown path cannot
exonerate a recorded failure. Restore its captured mapping, or recapture in a new
output directory when the mapping was never recorded.

Because none of this can be taken back, try a fragment first with
`record.py merge <out> <fragment> --dry-run`: it is refused or accepted exactly
as the merge would be and writes nothing. Both print the effect: each criterion
the fragment names or whose effective verdict moves, as
`AC-001 Unverified → Partial · unit ok · e2e missing (no evidence cited)`,
then the record's gate violations (`contract_check.py --no-render` apart from
the output set) with those it adds (`+`) and resolves (`−`). A new `statement`
or `expected` text that the client summary would show with a local path, a
cited test name, a run or artifact ID or the assessor is refused, since neither
can be reworded once recorded; a leak in the mutable `meta.feature` is merged
and listed as an added violation.

A `base` run is
recorded only when its checkout differs from `meta.base` by test files copied
unchanged from `meta.head` (and the named overlay and `--video-spec` files). A filtered copy must match
head's stored bytes or the checkout conversion under head's pinned attributes,
not base's different rules.

A `mutant` run changes only non-test files the pinned change modified; a test
broken by editing test code, its runner or a file the command names shows
nothing. A JUnit case that failed and then passed on a rerun is `flaky` and
fails its check. When a file repeats a case per project, a check cites it as
`chromium::cart.spec.ts::total`, and its counterexample must be of the same
project.

A checkout is dirty when a tracked file changed or an untracked one is not
ignored by a `.gitignore` in the repository; `dirty_reason` says which.
`reference/record-internals.md` lists the special cases.

The same test in the head checkout and a base worktree is one identity: a
case's `file` is resolved against the checkout during capture. A path that is
ambiguous or leaves the checkout makes the run unusable (exit 3); capture again
in a new output directory (`reference/record-internals.md` §JUnit file identity).

## Resolving violations

| Violation | Resolve by |
|---|---|
| declares X but the evidence supports Y | Gathering the missing evidence, or declaring Y with a rationale |
| evidence shows a failure | Declaring `Failed`; fixing the feature is a separate request |
| a head run failed because of the environment, not the feature | Fixing the environment and starting over in a new output directory with `record.py init --previous <this one>`; the failed run stays in this record |
| no longer matches its captured SHA-256 | Capturing again; never re-hashing a changed file |
| exit code disagrees with its JUnit | Pointing `--junit` at the file this command writes |
| not rendered from the current verification.json | Running `render.py` after the last merge (JUDGE's `--no-render` skips this check) |
| merge expected[…] in PLAN, before opening any image | Merging the criterion's `expected` in its own earlier fragment, then the observation repeating it verbatim |
| no before X at the pinned base / no reviewed before X evidence | Capturing the same screen at `meta.base` (`artifact_capture.py --state before --repo <base worktree>`, or an e2e base run with `--collect`) and citing it with `"state": "before"` |
| has no before result | A base run of the criterion's tests (`reference/falsification.md`) |
| is Verified without a falsified check | Marking its key test `proof` after a base or mutant run, or naming it in `limitations` with why no test could be falsified |
| is X; name it in limitations or decisions | Adding a limitation that starts with the ID and gives the reason, as in `reference/run-contract.md`'s Verdict row |
| has no declared verdict / is NotApplicable without a rationale | Merging the criterion's `verdict` (and, for `NotApplicable`, a `rationale` citing where the source descoped it) |
| requires no automated level | Merging `unit`, `e2e` or `perf` into its `levels` (levels may grow), with a check for it; `perf` also needs its `budget` merged before the first perf run |
| summary.html would expose a local path / a test name / a run or artifact ID / the assessor in … | The client summary shows the feature, statements and picture observations verbatim: rewording `meta.feature`, or an observation's `observed` text that records no failure, in a later merge, or, for a statement or expectation (which never change), starting over in a new output directory with the text reworded. `record.py merge` refuses a new statement or expectation that would leak, so this arises only from text recorded before a leaking path or test name became known |
| unexpected output | Deleting the file from the output directory, or `--allow NAME` when the requester asked for it |
| head mismatch or dirty runs after adding tests | Committing the test change and starting over with `record.py init` in a new output directory |
| required use case missing / criterion has no use-case coverage | Planning every in-scope flow before execution in a new output directory; never remove an inconvenient AC |
| scenario checkpoint missing, inconsistent or not recorded by this attempt | Fixing the harness or environment and capturing the complete flow; retain the failed/partial attempt and explain it |
| missing or stale use-case review video | Running `use_case_video.py <out> UC-001 --run RUN-001` for the actual head/base attempt after final evidence, then rendering and gating again |
| no before/after video / before/after video is stale | Running `before_after_video.py <out> UC-001` after final evidence, then rendering and gating again |
| no schema snapshot of database X / schema snapshot … has no before/after pair / invalid schema snapshot / not from a usable clean run | Dumping the planned database's schema at head and base with one output probe, `system` set to its plan ID; running the same dump probe at the missing state, or fixing the dump to the `feature-verify-schema/1` shape and capturing it again (`reference/data-model.md`) |
| no full happy-path demo video / demo run cannot be presented / demo video is stale | Recording one continuous demo run of every use case with `run_capture.py --demo-results` (fixing the harness when the run names a problem), then running `demo_video.py <out>`, rendering and gating again |
| no screen-transition steps in any base/head attempt / no complete passing head attempt recorded screen-transition steps | Making the e2e harness write `steps` into the scenario manifest (`reference/cross-application.md` §Record the screen transitions) and capturing the missing state for the named device again; another device's attempt cannot fill it. A bad step screenshot is captured again fresh in its run |

Never edit `verification.json` by hand to make the gate pass.
