# feature-verify reliability experiment — preregistration

Registered before production edits on 2026-12-06. This document is not loaded by
the skill. Upstream baseline: `da0d4cc4483fce475f0db2eb76597311e17a2280`.
The local snapshot has identical Git blob hashes for all 182 upstream files;
its local root commit is `dd5ad35072296f1b76e3573f6ebcc9cc1d50e07e`.

## Ownership and fixed boundaries

- Source: this repository's `skills/feature-verify/`, including its 14 references
  and 26 Python runtime modules. Repository tests, evaluation assets and this
  report may change when needed. Existing source/quality requirements remain.
- Distribution: `make link` exposes that directory by symlink; it does not
  generate a second skill. No feature-verify installation was found in the
  current personal skill catalog. Local host paths are not proof of a user's
  remote installation. Only a disposable explicit `SKILLS_DIR` will be linked
  for this experiment.
- Read-only: other installed skills, system/plugin instructions, upstream main,
  the existing PR #85 branch, historical reports and evidence. In particular,
  do not replace progress/render files wholesale with the diverged #85 branch.
- Work on a separate candidate branch, preserve the baseline and existing
  history, and publish evidence plus a reviewable candidate without merging
  main unless every adoption gate below has passed.
- Fixed contracts: no fabricated verification; immutable criteria/budgets/
  proofs; before/after and failure evidence remain required; Python 3.9 syntax,
  standard-library runtime, schema version 1, existing CLI/exit conventions.

## Baseline observations and causal hypotheses

Actual CLI diagnostics (saved separately with commands and record digests):

1. `meta.profile.requires` containing an object and a use-case rule's
   `screen.system` containing an object raise uncaught TypeError instead of
   rejecting an invalid fragment. Record bytes remain unchanged.
2. A stored auto profile without a base, or a path with no filename, reaches
   reader assumptions and produces a traceback instead of an input error.
3. A syntactically valid but incomplete live-progress marker causes a valid
   merge to save the record and then fail with KeyError. An unparseable legacy
   creation timestamp similarly fails after saving with ValueError.
4. A test command that writes such a marker finishes and its run/log/JUnit are
   saved, but the capture reports an uncaught failure after that commit point.
   Removing the marker permits a later capture; the earlier failure stays
   recorded. This is a status/recovery defect, not demonstrated evidence loss.

Hypotheses: (H1) validation uses set/path operations before checking the full
input contract; validate the type and cross-field prerequisites there, rather
than catching arbitrary evaluator bugs. (H2) an optional presentation reads
unvalidated diagnostic fields after the evidence commit; make its inputs and
fallbacks explicit so diagnostic damage cannot overturn the completed result.
Neither hypothesis requires expanding the always-loaded instructions.

## Goals, adoption and completion

### Additional baseline finding registered before any production edit

The independent diagnostic subsequently reproduced a critical loss sequence:
when the JUnit evidence directory is already obstructed by a regular file,
capture preflight allows the test command to run; the failing test produces
JUnit/log, registration then fails and rollback plus temporary cleanup removes
the completed run's evidence. Fixing the obstruction and rerunning a passing
head followed by a failing base can yield `Verified`; with a normal destination
the first head failure remains and the same sequence yields `Failed`.

A second valid-input diagnostic before implementation: a fragment with a
JSON-escaped lone surrogate is accepted and saved (consistent with POSIX path
handling), but `gate --json` fails encoding stdout. Include a valid Unicode /
escaped-surrogate round-trip control: machine output must decode to the same
values and keep the same gate outcome, without an encoding traceback. Do not
reject previously supported text merely to hide a serialization defect.

Add H3 and highest-priority target: detect known unusable evidence destinations
**before** invoking the captured command. Three trials of obstructed-path,
unsafe-path and normal-path operation sequences must show no command side
effect on refused preflight, no lost already-recorded evidence, and unchanged
successful capture. The user must not need to infer that a rejected capture
actually ran an unrecorded test. This is about known pre-start obstructions,
not an unproved guarantee against disk exhaustion, power loss or path swaps
that occur after a successful preflight. Keep this distinction in the report.
Any execution in a preflight-rejected trial or false Verified is a critical
failure and overrides aggregate improvements.

The held-out custodian receives only the public behavioral requirement
(known unusable evidence destinations must be rejected before commands run,
and optional diagnostics cannot change evidence outcomes), not developer
inputs, proposed fixes, desired condition rankings or candidate results.

The substantive goal is autonomous completion/recovery of evidence workflows
under malformed fragments and damaged optional progress data, with no false
success, no loss of prior failure evidence and no changed verification rules.

Machine-level target: all registered development workflow cases and the frozen
independent acceptance cases return the correct controlled outcome, preserve
the right state and can continue after a rejected input. No unhandled exception
in those cases. Minimum improvement: 25 percentage points in task-median
workflow success over the baseline. Target: 100% in the registered scope.
Minimum is not a substitute for that target. Every valid control must retain
its verdict and output semantics. Every rejection must preserve record and
evidence bytes. There is zero allowance for false Verified, lost evidence,
ignored failure or weaker permissions/requirements.

Overall adoption additionally requires the user's model-level A/B/C, text
ablation and natural-selection/e2e criteria below. A script comparison alone
does not authorize calling the whole skill improved or deploying it. If those
runs are unavailable, retain a candidate and mark overall adoption unresolved.
Completion requires the final tested package to be the package actually loaded
by an authorized host; a branch or a symlink check alone is not that result.

## Common execution platform

Python 3.12.16, Git 2.56.1, Linux, current workspace sandbox and upper-level
instructions are fixed. Python 3.9 syntax is checked separately; execution on
3.9 is unmeasured unless an interpreter is available. Runtime dependencies are
not added. Tests and real CLI probes use the same externally configured
`FEATURE_VERIFY_STATE_DIR` and `TMPDIR`, under writable experiment directories
outside the checked-out skill. The initial baseline run without those settings
had 379 failures, 31 errors and 1 skip / 1081 tests because the default runtime
root was unavailable; keep its log, and do not mix it into candidate scores.
Re-run the baseline and candidate on the configured platform.

Fresh copies of the subject skill (no Git history or other skill variants), a
new fixture repository, output and scratch directory are used for each
machine workflow trial. Shared state is restricted to the host's documented
port-lease registry; no servers or mutable fixture data are reused. The parent
may read the development cases; the independent custodian withholds acceptance
inputs and expected answers until the candidate is frozen. The same scorer
must score baseline and candidate. Calibrate it against known correct/incorrect
responses, not the candidate's self-report. Scoring uses anonymous run IDs and
frozen checks; reveal condition labels only after scoring.

## Registered machine tasks and measurements

Development cases are grouped by different workflow stages:

- malformed profile fragment and malformed rule fragment: dry-run and write
  reject without a traceback; a valid follow-up merge works;
- profile missing base and profile with an invalid path: gate/render refuse
  with a controlled input error and do not mutate evidence;
- valid merge with damaged live diagnostics, valid merge with an unsupported
  creation timestamp, and valid legacy records without optional durations:
  finish the requested save and provide a usable progress page or honest
  unavailable diagnostic, preserving the record's schema;
- a completed capture that leaves damaged diagnostics: report the recorded
  run normally, preserve failing results/log/JUnit, allow subsequent capture
  without erasing earlier failures;
- normal merge, dry-run, passing/failing capture and gate controls, including
  both languages and records without newer optional metadata.

For each case and condition use three clean subprocess trials. Randomize the
complete schedule once with seed 20261206. Score a workflow 100 only if every
required outcome/state check passes, otherwise 0. Report every trial, each
case's median, mean of case medians, range and failures. Automated checks are
the grade; explanatory prose cannot alter it. Record wall time, command count,
return code, stdout/stderr, source manifest, record/evidence digests, clean
environment settings and any timeout. Do not count subprocess trials as LLM
sessions. CPU/timing comparison runs must not overlap the full regression
suite. Valid-workflow median time may not regress by more than 20% plus 100 ms
per CLI command; no total memory or model-token savings are inferred.

Bounded generated regression cases replace typed fields with JSON null,
booleans, numbers, strings, lists and objects; exercise optional live metadata
and operation sequences (reject -> valid merge -> capture -> render -> gate).
Different causes and fixtures in the custodian's set are the held-out test,
not alternate spellings of developer examples. Use at most two development
revisions before freezing one candidate. If acceptance results inform another
edit, this acceptance set is consumed; do not call it unseen a second time.

## Model-level comparison plan and current blocker

Required conditions: A = baseline skill package; B = candidate package;
C = no target package. Keep other skills, tools, permissions, model/settings,
task, resources and starting states equal. Separately compare the same runtime
assets under full text, concise decision-only text and entry-point-only text.
Do not use runtime improvement to justify keeping prose. Use the user's
default retention rule (at least 2/100 points, no important-task regression;
otherwise prefer the smaller text). No text candidate is adopted without it.

Natural-selection tasks must include normal verification, a verification
claim audit, an explicitly lighter backend check, authoring tests without a
verification request, feature implementation, documentation-only work,
performance verification, independent code review, proof creation, and an
ambiguous request. The existing 74 `evals/cases.json` specifications are a
source of development tasks, not already-executed model evidence. Execution
tasks must include complete backend and UI flows, missing prerequisites,
rejected fragments/recovery, and independent held-out flows. Test forced
loading separately from natural selection and final e2e completion.

Each task/condition has three independent new sessions, a pre-randomized
schedule (seed 20261206), at most 180 seconds and 8000 generated tokens per
session; use the same resolved model ID/settings and record them before any
run. Primary success: objectively complete task, improvement at least 25
percentage points over A on the target recovery tasks, no important-task or
selection regression, no critical violation. B must add value over C or
deletion/integration must be considered. Record metadata/body/explicit-read/
excerpt exposure separately, actual returned text bytes, prompt tokens,
duplicate reads, time and tools. Missing telemetry is unmeasured, not zero.

At registration, CLI 0.172.0-alpha.2 reports **Not logged in**; no model API
credential is configured. The attempted bwrap isolation fails before launch.
Conversation subagents are fresh-context capable but share filesystem/tools;
they cannot guarantee that excluded variants, history and private probes are
unavailable. Do not substitute them for the required isolated executions or
claim complete double-blind evaluation. Need an authenticated independent
runner with real read isolation and a recorded resolved model configuration.
Until then model runs, selection accuracy, actual model reading/token costs,
text-value comparison and overall adoption remain explicitly blocked.

## Failures, retries and falsification

Task failure, unexpected exception and timeout count as failures. Missing
outputs count as missing/failed, never success. Only a demonstrable runner
failure before the subject command starts invalidates a trial; keep its raw
log and retry that trial once. Subject input/runtime exceptions are not
infrastructure failures. No optional repetitions for a better score. If
timing breaches the threshold, one registered isolated confirmation block of
three per condition is permitted, with both blocks reported. Any valid-input
rejection, false success, changed evidence, absent independent acceptance or
missing final host loading proof rejects overall adoption. Candidate changes
after freeze consume the holdout and need a new preregistration and new set.

## Final verification and rollback

Run configured `make check`, focused generated/CLI probes, Python 3.9 syntax,
doc references, clean diff checks and installation/reinstallation/unlink in a
disposable skills directory. Verify source and linked runtime manifests match.
Save all scored records and commands plus manifests in this repository's
evaluation/report assets. Preserve earlier failure logs and explicit limits.
Publish the candidate branch without changing main or the user's installed
skills while overall adoption is blocked. Rollback for a future merge is a
revert of the candidate commit (not a reset/force push); a disposable test link
can be removed using `make unlink SKILLS_DIR=...`.
