# Final integration correction registration

The B2 package passed the 13 development, 106 known-regression and 24 new
workflow cases. Its final configured make check then ran 1113 tests in
249.220 seconds and failed the existing Vocabulary test: progress.py repeats
the head/base/mutant tuple instead of using vrecord's single source of truth.
One optional narration test was skipped. Keep this failed log and all B2
scores. A behavioral comparison does not override a repository quality gate.

This separate integration correction permits exactly one mechanical runtime
edit: import RUN_LABELS and RUN_LEVELS already defined by the unchanged
vrecord.py, and use them for the live-marker membership checks. Their values
and order must equal the previous inline tuples. No schema, predicate,
diagnostic fallback, test expectation, task or score may otherwise change.

Before any further comparison, verify normalized AST equivalence under those
unchanged constant definitions, and run the entire configured make check.
This explicitly changes the improvement workflow: repository-wide gates now
precede spending another comparison block. The earlier ordering caused an
avoidable late failure and is not presented as an efficient process.

Freeze this final B3 package after the gate passes. Replay all existing 143
workflow tasks for baseline A and B3 three times with the same respective
scorers, schedules and environment settings: 858 additional subprocess trials.
Every formerly private suite is now a known regression; do not call it unseen
for B3. Retain B2's independently prepared evaluation as evidence about B2,
and separately report the fixed-constant equivalence check and actual B3 runs.
Verify the final disposable installation manifest again. No additional
production candidates or score-dependent repetitions are planned here.

Original goals and thresholds remain unchanged. A successful integration gate
or equivalence check does not substitute for model A/B/C, text ablation,
selection/e2e, truly unseen final-candidate acceptance or actual-host loading.
Overall adoption remains blocked. Publish a reviewable final candidate and
complete raw evidence; do not merge main or install into a real user's host.
