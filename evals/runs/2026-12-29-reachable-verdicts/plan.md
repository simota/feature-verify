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

## Amendment 1, before any held-out run and with the held-out tasks still sealed

Development runs showed that a 6 KB instruction file with the changed scripts did the whole process, while longer texts were read
in full every time. The body conditions are therefore fixed as follows; score, thresholds, tasks and repetitions are unchanged.

- L: the changed skill with the long SKILL.md (31 KB, the baseline's structure with the contract fixed), all references
- S: the changed skill as committed: a short SKILL.md that is enough for an ordinary change, and the same references, each to be
  read only when its condition applies
- N: S's scripts with only the name, the description and a list of the scripts; no other text
- A and C as before

"B" in the decision rules is the smallest of L and S that the body rule keeps; it alone must meet rules 1-7. S is the smaller
one. N is not a candidate for adoption on this evidence unless it also wins by the body rule against S; it has no text for the cases the
held-out tasks do not cover (proofs, budgets, schema snapshots, lighter checks), so dropping the text would lose existing abilities.

The verdict evaluator is A's `contract_check.py --json --no-render`, run on a copy of the run's directory at its original path.

### Frozen contents

`find . -type f | LC_ALL=C sort | xargs sha256sum | sha256sum` inside each skill copy, taken before the first held-out run:

| Condition | Manifest | SKILL.md |
|---|---|---|
| A | `10e46087188542d0cfc20a8df469f2db249cd93103f2e779b2e4165647746016` | 35,139 bytes |
| L | `8d666f5620c166ca68404d3d7a9bf356586918dcada0c102d6c8cb14d5fb4491` | 31,205 bytes |
| S | `3517e4c5fc7b455dadfce7d2b07bea1873437cde6cfef4851fc018476f10e24d` | 12,009 bytes |
| N | `afb7144aa3facc1a83a6a8285ee655bd4939b397ebdd07bd4c439444125515e2` | 1,144 bytes |

Held-out inputs (sha256): `key.json` f00684a879e8b5aa78506279793fb428ecd6a890bdfa070d8b63624b0fa60920, `build.sh`
e31fc9cdc12b3a543ffe3e15819bb73fbe108385d23a4b00534d6d357d5ac06c.

The scorer reads every closing message of a session, not only the last one, and takes minutes from the wall clock: a session that waits
for its own background work closes more than once. Both were fixed on development runs.

## Amendment 2, after a usage limit and before any held-out output was read or scored

The account's usage limit stopped the evaluation. Of 60 trials 4 had finished (A-h1-1, A-h4-2, C-h1-2, S-h3-3), 4 were cut off while
working (A-h2-1, A-h3-3, L-h2-3, S-h2-1), and 52 were refused before the model's first turn because the scheduler kept starting
sessions after the limit.

- The 4 finished trials stay. The 4 cut off use up their one repetition for a provider failure
- The 52 refused sessions produced nothing and are not trials; they run for the first time now
- Order, seed, tasks, conditions, repetitions, thresholds and the frozen files are unchanged. The scheduler now stops at a usage limit
  and can be resumed; that is its only change
