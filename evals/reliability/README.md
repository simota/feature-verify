# Reliability evaluation

This directory contains a deterministic CLI comparison. It is **not** a model
benchmark: a subprocess trial is not an independent LLM session, and no score
here measures skill selection, instruction comprehension or actual context
consumption. The preregistration and final limitations are in
[the plan](../../docs/skill-reliability-20261206-plan.md) and
[the report](../../docs/skill-reliability-20261206.md).

## Replay the development comparison

Use Python 3.9+ and Git. The reported execution used Python 3.12.16 and Git
2.56.1 on Linux. Run from a clone of this repository at the candidate revision.
The output, temporary fixtures and runtime registry must be outside that clone.
The subject program, fixture Git repositories and every output directory are
new for each trial. The runner copies each complete skill once before scheduling
and checks the copied package for every trial. A shared registry coordinates
ports only; no fixture state is shared between trials.

```sh
FV_REPLAY_ROOT=$(mktemp -d "${PWD%/*}/fv-replay.XXXXXXXX")
mkdir -p "$FV_REPLAY_ROOT/state" "$FV_REPLAY_ROOT/tmp"
git worktree add --detach "$FV_REPLAY_ROOT/base" da0d4cc4483fce475f0db2eb76597311e17a2280
FEATURE_VERIFY_STATE_DIR="$FV_REPLAY_ROOT/state" \
TMPDIR="$FV_REPLAY_ROOT/tmp" PYTHONDONTWRITEBYTECODE=1 \
python3 evals/reliability/run_comparison.py \
  --baseline "$FV_REPLAY_ROOT/base/skills/feature-verify" \
  --candidate "$PWD/skills/feature-verify" \
  --output "$FV_REPLAY_ROOT/comparison" --repeats 3 --seed 20261206
```

The schedule, runtime versions, complete subject hashes, scorer controls,
per-command stdout/stderr/return codes/timeouts, per-trial checks, final records,
evidence digests and all aggregate results are saved under the output directory.
Setup wall time and workflow wall time are separate. Trial source/fixture files
are removed after recording; frozen subjects and the fixture builder are
retained. Tests run no external network service. A hard timeout stops further
trials after saving the failure, since cleanup must be inspected first.

The score is 100 only when every task requirement passes, otherwise 0. Report
the median of three repetitions for each task, then the mean of those medians.
Do not treat the deliberately difficult task mix as a production failure rate.
Do not count `gate.ok=true` as a Verified feature: the record contract can be
valid while its declared, computed and effective verdicts remain Unverified or
Failed. [Scorer revisions](scorer-revisions.json) records the corrected oracle
and the requirement to preserve and rerun both subjects after a scorer repair.

The final runtime is B3 (package manifest
`a86f115b8931cc0d1cb6b18fb7f8025c29cc6362ab448d865854ab42f90dfaf4`).
Its complete 78 development trials and previous failed/retired versions are in
[study-evidence](study-evidence/README.md). B3 passed 39/39 candidate trials;
the baseline passed 6/39. These are deliberately selected recovery workflows,
not a sample of ordinary user requests.

## Regression and package checks

```sh
FEATURE_VERIFY_STATE_DIR="$FV_REPLAY_ROOT/state" \
TMPDIR="$FV_REPLAY_ROOT/tmp" PYTHONDONTWRITEBYTECODE=1 make check
python3 scripts/audit_skill_package.py skills/feature-verify
python3 evals/reliability/check_distribution.py \
  --repository "$PWD" --output "$FV_REPLAY_ROOT/distribution"
```

Do not overlap the regression suite with comparison timings. The package audit
reports file bytes, Unicode character counts and hashes. Its token/exposure
fields are null because file size is not a tokenizer or a model-read trace.

## Replay the first independent suite as a known regression

The original 106-case suite was held out for candidate B1. Its two failures
informed candidate B2, so it is a **known regression** for B2. Its frozen input,
scorer, calibration, anonymous scores, all raw trials and condition mapping are
in [independent-cli](independent-cli/README.publication.md). The two archive
formats have identical decompressed tar bytes; publication compression did not
modify inputs, grades or observations.

The suite's original environment paths are recorded verbatim. For a portable
replay, this wrapper copies the sealed assets to a new experiment directory and
overrides only the state/temp paths in memory, identically for both conditions.
It verifies all sealed bytes before execution and records the actual paths.

```sh
python3 evals/reliability/replay_independent.py \
  --subject-a "$FV_REPLAY_ROOT/base" --subject-b "$PWD" \
  --output "$FV_REPLAY_ROOT/known-regression" \
  --state "$FV_REPLAY_ROOT/state" --tmp "$FV_REPLAY_ROOT/tmp"
```

Do not launch this while the development comparison or full regression suite
is running. The fixed schedule has 636 workflow trials. The wrapper's exit 0
means that the experiment completed; use the saved scores and criteria for
adoption. A third party must not call this now-published suite unseen.

## Model evaluation remains a separate gate

The plan requires baseline/candidate/no-target-skill comparisons, text-only
ablations with common runtime assets, and natural request -> selection ->
execution -> validation trials, with three new isolated sessions per condition.
The current environment's Codex CLI is unauthenticated. Conversation subagents
share filesystem and tools and cannot establish the required exclusion of
other variants, prior answers and private probes. A successful unshare process
probe alone does not create an authenticated model runner or restrict those
conversation tools. None of the runtime results substitute for that gate.

Before resuming model evaluation, record the resolved model ID/settings and
prove that each runner can only read its assigned package, common skills and
fixture, with no excluded package in Git history/cache/index/backups. Freeze the
natural-language tasks and independent acceptance fixtures before candidate
results. Capture actual prompt-token and text-exposure telemetry, tool traces,
artifacts and post-run state. Apply the registered criteria; do not merge the
candidate solely because its Python tests pass.

## Final assembly and the boundary of the evidence

B2 passed the independently prepared 24 operation sequences, then failed the
existing repository-wide vocabulary guard. B3 replaces the copied tuples with
the identical shared constants. The recorded fixed-constant AST check shows
the integration edit does not change that module's normalized structure.
The entire configured `make check` ran before B3 comparison: 1113 tests,
no failures, one optional narration skip, document/reference checks passed.

B3 was then run on all 143 tasks for both conditions three times (858 workflow
trials). The candidate passed 429/429. **Every B3 task is now known regression.**
Its score is not relabeled unseen just because B2's separate earlier evaluation
was independently prepared. Model adoption and final unseen acceptance remain
unresolved.

- [Final 106-case regression](final-known-regression/README.md): 318/318 candidate
  trials versus 264/318 baseline, all raw commands, states and times.
- [Final 24-sequence regression](final-workflow-regression/README.md): 72/72 versus
  54/72, all raw commands, states and times; includes portable replay commands.
- [Earlier independent B2 evaluation](workflow-qualification/README.md): retain
  its original timing, anonymous score lock, disclosure and limitations.
- [Final distribution check](study-evidence/final-distribution-check.json): source,
  executed copy and disposable link share the same package manifest. This does
  not establish loading by a real authenticated model host.

For the structural check, use the B2 package saved in the earlier qualification
subjects and the final B3 package. This is separate from behavioral scoring:

```sh
python3 evals/reliability/check_integration_equivalence.py \
  --before-package /absolute/path/to/B2/skills/feature-verify \
  --after-package "$PWD/skills/feature-verify" \
  --output "$FV_REPLAY_ROOT/integration-equivalence.json"
```

All original thresholds remain. The broad 106-case mix has an 83.02% baseline,
so its maximum gain is 16.98 points: it does not meet the registered 25-point
gain, even at 100% correct outcomes. Do not reweight that mix after seeing it.
The independent 24-sequence result was +25 points, and the development result
was +84.62 points. These are different task sets and are reported separately.
