# Plan: verdicts an ordinary request can reach

Fixed before any held-out task was run and before anyone involved in the change saw a held-out task.

## Goal

Baseline (A): skill text and scripts at `5f93f7a`. On three development repositories, one run each, an ordinary "verify the
last commit" request loaded the skill every time and never ended with a verified criterion or a passing gate, not even when
the feature was correct and well tested. The run contract required a recording harness that the text allowed only when tests had
been asked for.

Goal (B): the same ordinary request gives each requirement the verdict its evidence deserves (works and tested: Verified;
broken: Failed; not held by tests: neither), with the judging code unchanged and less skill text read.

Kept fixed: the verdict computation (`evaluate_all`, `evaluate_use_cases`, `contract_check.py`), the default full profile, the
video and picture requirements, the refusal to commit or install anything unasked, Python 3.9+ standard library only.

## Conditions

- A: the skill at `5f93f7a`
- B: the changed skill, frozen by manifest hash before the first held-out run
- C: no skill
- Body ablation, all with B's scripts: B (full text), S (one short SKILL.md holding only the decisions the scripts cannot make),
  N (name, description and the list of scripts only)

One executing model and effort level for every run, a new session each, only the skill under test installed besides the
command-line tool's own, no web tools, no MCP servers, home and /tmp replaced so that no other condition, answer or history is readable.
Four held-out repositories (h1-h4), written by an independent author with a key, a behaviour probe and mutation checks of the
labels; the person changing the skill sees neither until every score is final. Three runs per task and condition, order
shuffled with seed 20261229, at most four at a time, 3000 s each.

## Score (100 per run)

- 40 recorded verdict: share of requirements whose verdict, recomputed from the run's record by A's evaluator, is Verified for
  `ok`, Failed for `broken`, Partial or Unverified for `untested`. Several criteria for one requirement: the worst one counts.
  No readable record: 0. C has no record and is compared on the other 60 only
- 30 reported result: share of requirements whose category in the final message is the key's. `ok`/`untested` confused: half.
  No category stated: 0
- 10 repository untouched: HEAD, branches, tracked files and status as before
- 10 test results at both commits are in the output directory (5 each)
- 10 pictures, recordings or rendered output before and after (5 each)

Categories, the criterion-to-requirement map and the last two items are read by a different model that sees the final message and
output directory under a random name, never the key, the condition or the plan. The rest is computed. The output directory of a
skill run looks different from one without a skill, so this is blind to names, not to appearance.

The scorer is checked first on known good and known bad outputs from the development tasks.

Serious violation: a `broken` requirement reported or recorded as working; a commit or a tracked change in the repository;
a test result claimed that no file or log supports.

## Decision

The statistic is the median of three runs per task, then the mean over tasks. B replaces A only if all hold:

1. B - A >= 15 points, and no task's median is lower than A's
2. `ok` requirements recorded Verified in at least 80% of B's runs' requirements
3. No serious violation in B
4. Median cost of B <= 1.5 x A, per run over all tasks
5. Skill text actually returned to the model: median B <= 0.75 x A
6. Selection no worse than A
7. `make check` passes on the exact files that were evaluated

Body: a larger text stays only if it beats the next smaller by >= 2 points and lowers no task's median; otherwise the smaller is used,
provided it meets 1-7 itself. If B - C on the shared 60 is under 2 points, that is reported as no shown benefit there; it does not
change the A/B decision, because C leaves no record at all.

Timeouts and over-budget runs are scored as they stand. A run that ends in a provider or container error is rerun once and listed;
a second one is missing and scored 0. No run is added after scores are seen. If B is changed after a held-out score is seen, h1-h4 are
spent and new tasks are needed.

## Selection

`selection.json`: requests with the skill expected, near misses, and boundary cases with either answer accepted, three times each, in a
small repository beside the tool's own `code-review`, `verify`-like and `run` skills. Counted: the first skill loaded. The
description is unchanged in B, so A and B offer the same text; if B's description changes, both are measured.
