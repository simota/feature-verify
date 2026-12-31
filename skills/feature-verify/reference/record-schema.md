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

New captures also carry `environment`: the run's `namespace`, canonical
`checkout_id`, loopback `host`, named `ports`, `runtime_dir` and
`browser_profile_dir`. These values describe the environment issued to the
command, not proof that the application consumed it; no credentials or full
process environment are stored. Temporary paths are removed after capture,
so keep evidence in the checkout's ignored output paths. Older records without
this optional field remain readable. See `reference/parallel-execution.md`
for connecting application services to the assigned environment.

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

The record and dashboard use one shared lock and atomic writes. The internal
`.verification.lock` is the only implicitly allowed hidden output.

Capture, manual-media and keyframe batches allocate artifact IDs within their
locked registration transaction. They reuse the maximum recorded ID but still
check each candidate against orphan evidence filenames before creating a destination
exclusively. This preserves the next available ID order even when directory
timestamps cannot distinguish changes. Allocation state is never stored in the
record or reused by a later transaction; file hashes, symlink checks and failure
cleanup still apply.

A criterion's optional `change` holds `before`, `after` and `impact` (text),
`effect` (`improved`, `worsened`, `mixed` or `unchanged`), optionally `kept`
(what the evidence shows unchanged around it) and, when the thing
exists on one side only, `absent` (`before` or `after`). It may be revised by a
later merge, like a verdict, and sets no verdict. A `layout` artifact is the
JSON `layout_probe.js` wrote beside a picture; `describes` names that picture.
Records without either stay valid and render without them
(`reference/visual-evidence.md` §What changed).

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

An e2e capture with `--use-case UC-001 --scenario-results <path>` owns the
scenario's result, raw videos and output attachments. The raw result contains
`use_case`, the recorder-issued `run_token`, one `correlation_id`, observed
system revisions and ordered checkpoint `actual` values. Paths are normalized
to same-run artifact IDs during capture; original and normalized JSON are
retained as hashed artifacts. The `run.scenario` binding carries `use_case`,
`run_token`, `plan_sha256`, `source_artifact`, `manifest_artifact` and the
normalized `manifest`. No fragment can manufacture or replace this binding.

The raw scenario manifest may also carry top-level `device`, exactly `desktop`
or `mobile`, to label the harness's actual PC or mobile capture. One manifest
describes one device. Omit the field for an unspecified device; `null` and other
values are invalid, and older captures are not inferred to be PC. Capture keeps
this field in the normalized manifest and checks it against the saved raw
manifest. Screen-transition diagrams and their gate checks select base/head
attempts separately for each recorded device; another device cannot supply a
missing comparison state. The field does not configure the browser. See
`reference/cross-application.md` §PC and mobile patterns for capture and display.

The evaluator compares actual and expected JSON, checks each planned JUnit
case, correlation identity, revisions, attachment ownership and contents,
and raw-video ranges. UI/admin checkpoints need a recorded video segment;
DB/API/worker checkpoints need a captured output attachment. A DB attachment
must contain the same `correlation_id` and `actual` as its checkpoint. A
self-declared pass or another attempt's result cannot satisfy a checkpoint.

Every head use case requires at least two complete passing attempts; a
known failure is retained and a missing checkpoint cannot be supplied from
a different attempt. Each use case also needs a meaningful base attempt and
current review videos for both head and base. Base can stop at the missing
feature: its movie shows unreached checkpoints and preserves the before
result without converting an expected base failure into a head failure.
Missing or inconsistent use-case evidence limits the affected AC verdicts;
the gate and dashboard expose the same gaps.

The after review video's owner must be a complete passing head attempt.
Every UI/admin checkpoint in that selected attempt needs a valid `video`
observation in its associated AC, citing an intact keyframe of that
checkpoint's raw recording with a measured `at_s` inside its interval and
`matches: true`. Estimated times and another attempt's frames do not count.
The selected base movie requires such a review for every reached UI/admin
checkpoint with `state: "before"`; matching and mismatching observations
both establish that it was reviewed. Unreached base checkpoints are displayed
as gaps and require no frame. The other head repetition does not need a
duplicate manual review of every checkpoint.

`use_case_video.py` writes a `review_video` artifact with its use case, run,
commit, source IDs, ordered chapters and an input digest. Changes to its
source evidence or evaluated judgments make that movie stale. A generated
movie is a presentation of recorded evidence and is never an artifact that
can satisfy an ordinary `video` observation. Raw recordings and keyframes
remain necessary under the existing rules.

`before_after_video.py` writes a `before_after_video` artifact with its use
case, `runs` (the base run, then the head run), the head commit, the source IDs
of both, ordered chapters and an input digest over both attempts' digests.

A demo run (`run_capture.py --demo-results`) carries `demo`: `run_token`,
`plans_sha256`, the captured raw manifest `source_artifact`, and the
normalized `manifest` (its `video` an artifact ID) with `manifest_artifact`;
`demo_problem` says why it could not be bound. It is never a use-case attempt.
`demo_video.py` writes a `captions` artifact (the WebVTT subtitles) and one
`demo_video` artifact: `runs` (the demo run), `commit`, `sources` (its
recording and both manifests), `captions`, `chapters` (`use_case`, `start_s`,
`end_s`, one per use case, on the recording's own timeline),
`video_duration_s` and `input_sha256`. Like a review video it is never evidence.

An artifact's optional `use_case` field must be a valid `UC-001`-style ID
whenever present, including on raw evidence. Invalid optional metadata is
an unreadable-record error; it cannot reach the dashboard as an unchecked value.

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

A JUnit case is `passed`, `failed`, `error`, `skipped` or `flaky` (Surefire's
`flakyFailure`/`flakyError`: it failed, then passed on a rerun, so the build
passed). A flaky case at head fails its check; it never counts as a
counterexample. Cases with `status="notrun"`, `result="suppressed"` or
`result="skipped"` are skipped even without a `<skipped>` child, as in
GoogleTest's disabled cases. Failure, error and flaky child elements still
take precedence over those attributes.

A case whose `system-out` or `system-err` names files as `[[ATTACHMENT|path]]`
lines records them, distinct and in order, as `attachments` (at most 64). The
dashboard derives from them which test attached each collected file of the
same run (`vrecord.produced_by`; a keyframe inherits its video's). Like every
parsed field they must equal a re-parse of the hashed XML, and no check, level
or verdict reads them. A record written before they were parsed is read with
them from its XML.

When a file repeats a case — Playwright writes it once per
project — the case records `project` from its enclosing testsuite, and a check
cites it as `chromium::cart.spec.ts::total`. A case that is unique in its file
keeps its suite's hostname as `suite` instead (a blank hostname or `file` is
not kept). The two directions are treated differently. A failure is never
hidden by a guess about projects: a head run whose case of the same test
failed fails the check unless that run names a
different `project` explicitly (so a failing chromium-only or firefox-only rerun
fails it). A pass or a counterexample must be the same project: an e2e check
reads a `suite` as the project when the citation names it (`chromium::…`) or
when a run that counts reports that test under a project of that name (pytest
and vitest write the machine's name there, which a container changes from run
to run), so a firefox-only base run is no counterexample for a chromium check.

Every reader validates record shape, field types, enum values, unique IDs and
JUnit counts. Duplicate JSON keys and non-finite numbers (or integers past a
float's range) are refused. A check must identify one case uniquely, including across repetitions. Parsed results
are compared with the hashed XML, and log/JUnit artifacts must belong to the
run that cites them. Repeated and counterexample runs use the same integrity
and completion checks as the directly cited run; counterexamples additionally
match its level and case identity. Skipped or ambiguous results are not passes.
If an older recorder saved an unrun case as passed, its cached results disagree
with the XML and the run cannot count; capture again in a new output directory.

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

Visual/video evidence from a run requires a valid clean head run (a before one, a usable base run); keyframes also
require an intact, pinned source video. Manual captures are explicitly marked
`manual`, not inferred solely from their commit field.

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

A `mutant` run needs a change to tracked files, kept as its
`mutation` diff, and counts as a counterexample only when its checkout was
changed (`dirty`), its `mutation` artifact is its own and intact, and the diff
changes no test code — nothing under a test directory (`tests/`, `spec/`,
`__tests__/`, `e2e/`, `fixtures/`, …), no test, spec or helper file
(`test_*.py`, `*_test.go`, `*_spec.rb`, `*.spec.ts`, `CartTest.java`,
`conftest.py`), no runner configuration or manifest that defines the test
command (`playwright.config.ts`, `pytest.ini`, `package.json`, `pyproject.toml`,
`Makefile`, `pom.xml`, …), no submodule moved to another commit — and not the
file the cited test is defined in (its `file`, or what its classname names): a
test broken by editing test code shows nothing, and neither does one broken by
editing a file the run's command names (`python suite.py`; a path that climbs
out of the run's directory through a parent is resolved against its
`cwd_in_repo`). These are
conventions, not a proof, and which other files a command reads (a runner script, an inherited
`$RUNNER`) cannot be told from it, so `run_capture.py` refuses a mutation
outside the non-test files the pinned change modified, and a mutant run counts only in a record with a pinned base;
the mutation diff stays linked from the report for the reader to judge.

Dirty ignores local git settings: only the repository's `.gitignore` files hide
an untracked file (`.git/info/exclude` and `core.excludesFile` do not), apart
from operating-system and editor files (`.DS_Store`, `._*`, `Thumbs.db`,
`desktop.ini`, swap files, `.idea/`, `.vscode/`, `.fleet/`). A non-empty
`.git/info/attributes` is dirty; an index entry marked assume-unchanged or
skip-worktree is dirty when its content differs, including when its literal name
contains quotes, newlines or non-UTF-8 bytes; replacement objects,
`core.fsmonitor`, `core.attributesFile` and `GIT_*` environment variables are
ignored, as are a repository's external diff and textconv drivers. An
untracked `.gitignore` or `.gitattributes` is dirty even when it ignores itself,
except inside a directory a tool owns and nothing tracked lives in (one with a
`CACHEDIR.TAG` carrying the specification's signature, a `pyvenv.cfg` naming
its `home`, or under `node_modules`), or a directory a `.gitignore` in the
repository already ignores. A checked-out submodule is held to the same rules,
whatever `submodule.<name>.ignore` says. A run records why it is dirty in `dirty_reason`. The
hashes still cannot prove the workspace was not prepared to deceive (README,
*Evidence integrity and limits*).

Capture may add `checkout_problem`, `capture_problems`, `dirty_reason`,
`overlay_sha256`, `overlay_artifact` (a copy of the overlay), `demo_spec`,
`demo_spec_sha256`, `demo_spec_artifacts` (a demo run's untracked spec and helpers, and their copies;
the run is then dirty with that reason, `reference/cross-application.md`), `video_spec`,
`video_spec_sha256`, `video_spec_artifacts` (a use-case run's untracked recording spec and helpers by
path in the repository, and their copies; the run stays clean, and is unusable when they differ from
the use case's first run), `junit_paths_artifact`
(the path-identity snapshot described below) and `mutation` to a
run, and `origin` to an artifact. Screenshots and keyframes carry
`width`/`height` read from the image header (both or neither); keyframes
carry `at_s` (a reported time rounded to milliseconds, or an interval estimate
marked `at_s_estimated` when ffmpeg's frame times are missing or invalid;
scene-mode frames then omit `at_s`), and a contact sheet carries
`sheet: true` with `frames`, the IDs it tiles. A `narration` (`narrate.py`)
carries `derived_from` (its video), `cues_sha256` (the digest of the captions it
speaks), `tts` and `voice`; it is never evidence. These preserve runtime checkout changes,
media collection diagnostics, overlay hashes and original file locations.

A case's absolute `file` attribute is compared relative to its recorded repository
root (`cwd` for old records without `cwd_in_repo`), so the same test in the head
checkout and a base worktree is one identity.
Relative `file` spellings with `./` or redundant `/` separators also name the
same test when comparing runs. The stored JUnit and selector spelling are
unchanged. Missing paths, different files and projects remain distinct. A `..`
segment cannot be collapsed lexically because it may cross a symlink: a new
capture resolves it before freezing its identity, while a legacy record without
that information cannot count. No current checkout is needed to evaluate the
saved identities, and repeated aliases in one run stay ambiguous.
Reporters disagree on what a relative `file` is relative to, so when both
spellings are relative, a pass, a before result or a counterexample matches
only from a run at the same `cwd_in_repo` (records from before that field
compare as they always did); a failure, a skip or a second case of that name
in a head run is still found from any of them.

New captures record `junit_paths_version: 2`. Every distinct nonempty `file`
spelling is resolved once during capture, including relative paths, `..`, and
symlinks lexically inside the checkout. A run with file attributes adds an owned
`other` artifact, `junit_paths_artifact`, containing `version: 2`, the checkout
`root`, command `cwd`, raw `junit_sha256`, and `paths`, the complete mapping from
the raw spellings to normalized checkout-relative identities. Its ownership,
hash, version, XML/root/cwd binding and exact path set must all validate before
any identity is used. A run without file attributes needs no mapping artifact.
The version marker prevents a missing snapshot from silently using legacy
lexical interpretation. Repeated aliases remain separate cases, so duplicate
results do not become a unique pass.

For a relative spelling, capture checks both the checkout root and command cwd.
If the existing candidates identify different files, the relative base is
ambiguous and the run cannot count. If the existing candidates identify one
regular file inside the checkout, its identity is fixed. Missing ordinary
relative names may still describe generated or virtual tests: these retain
their lexical identity and the existing cwd separation only when all candidate
paths stay inside the checkout, without unresolved parent traversal. Missing
targets outside the checkout, symlink loops and non-regular sources do not
qualify for this compatibility rule.

An unbound or ambiguous path is recorded as `null` in the snapshot. Capture keeps
the run, exit code, log and raw JUnit, exits 3, and the run cannot count. Removing
or retargeting a source alias, or archiving the report after deleting the
checkouts, cannot change a complete captured identity. Evaluation never consults
the current source filesystem or rewrites the original JUnit.

Legacy records retain their old external-absolute snapshot format and safe
lexical interpretation when read alone. A legacy parent-traversing spelling
without a captured mapping cannot count. Legacy captures cannot establish the
new format's complete binding: when file-bearing legacy and version-2 runs of
the same level are mixed, the legacy runs cannot supply a passing test, repeat,
before result or falsification for a unit/e2e check, and existing citations cannot be removed while
those identities are unresolved. This is a comparison gap, not corrupt evidence:
intact recorded failures still count, including a failure in an uncited repeat
or an observed mismatch. Adding a new run or declaring NotApplicable cannot
erase those failures. A clean legacy head run otherwise keeps that level from
passing. Recapture in a new output directory instead of guessing the missing
historical filesystem state.
Legacy records do not acquire protection for internal symlinks that they never
captured. Use the updated capture, gate and renderer together; older evaluators
cannot enforce the new version marker or the complete mapping.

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
| is X; name it in limitations or decisions | Adding a limitation that starts with the ID and gives the reason, as in `SKILL.md`'s Verdict row |
| has no declared verdict / is NotApplicable without a rationale | Merging the criterion's `verdict` (and, for `NotApplicable`, a `rationale` citing where the source descoped it) |
| requires no automated level | Merging `unit`, `e2e` or `perf` into its `levels` (levels may grow), with a check for it; `perf` also needs its `budget` merged before the first perf run |
| summary.html would expose a local path / a test name / a run or artifact ID / the assessor in … | The client summary shows the feature, statements and picture observations verbatim: rewording `meta.feature`, or an observation's `observed` text that records no failure, in a later merge, or, for a statement or expectation (which never change), starting over in a new output directory with the text reworded. `record.py merge` refuses a new statement or expectation that would leak, so this arises only from text recorded before a leaking path or test name became known |
| unexpected output | Deleting the file from the output directory, or `--allow NAME` when the requester asked for it |
| head mismatch or dirty runs after adding tests | Committing the test change and starting over with `record.py init` in a new output directory |
| required use case missing / criterion has no use-case coverage | Planning every in-scope flow before execution in a new output directory; never remove an inconvenient AC |
| scenario checkpoint missing, inconsistent or not recorded by this attempt | Fixing the harness or environment and capturing the complete flow; retain the failed/partial attempt and explain it |
| missing or stale use-case review video | Running `use_case_video.py <out> UC-001 --run RUN-001` for the actual head/base attempt after final evidence, then rendering and gating again |
| has no change while … has one | Merging that criterion's `change` too |
| says its effect is improved/unchanged but its evidence shows a failure | `worsened` or `mixed`, or the evidence that is missing |
| evidence on one side only | Capturing the other side, or `change.absent` when it did not exist there |
| pictures taken under different conditions | Capturing both alike, or a limitation that starts with the criterion's ID and says why they differ |
| no before/after video / before/after video is stale | Running `before_after_video.py <out> UC-001` after final evidence, then rendering and gating again |
| no schema snapshot of database X / schema snapshot … has no before/after pair / invalid schema snapshot / not from a usable clean run | Dumping the planned database's schema at head and base with one output probe, `system` set to its plan ID; running the same dump probe at the missing state, or fixing the dump to the `feature-verify-schema/1` shape and capturing it again (`reference/data-model.md`) |
| no full happy-path demo video / demo run cannot be presented / demo video is stale | Recording one continuous demo run of every use case with `run_capture.py --demo-results` (fixing the harness when the run names a problem), then running `demo_video.py <out>`, rendering and gating again |
| no screen-transition steps in any base/head attempt / no complete passing head attempt recorded screen-transition steps | Making the e2e harness write `steps` into the scenario manifest (`reference/cross-application.md` §Record the screen transitions) and capturing the missing state for the named device again; another device's attempt cannot fill it. A bad step screenshot is captured again fresh in its run |

The progress page uses the same source-record digest to label report links as
current or needing regeneration. Its REPORT count includes the dashboard and
summary only when their stamps match the current record. An absent report is
shown separately from an unreadable file; the latter calls for checking file
permissions or storage before regenerating. This is a freshness check, not a
gate result: recorded items and current report stamps do not prove that the
feature passed verification.

Never edit `verification.json` by hand to make the gate pass.
