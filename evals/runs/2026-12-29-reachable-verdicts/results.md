# Results: the changed skill is not adopted

The changed skill (S, committed as `708cf04`) scored 12.0 points above the baseline (A, `5f93f7a`). The plan asked for 15, and for
80% of the working requirements recorded Verified; S reached 67%. The skill, its tests, README, CLAUDE.md and `evals/cases.json`
are back at `5f93f7a`. The harness, the tasks, this record and one repair of a racy test stay.

Models are named in the report to the requester. 60 trials, three per task and condition, one executing model at medium effort, a
different model as reader. All scores were final before the names were opened, and no trial was added afterwards.

## Decision rules

Median of three per task, then the mean over the tasks.

| Condition | h1 | h2 | h3 | h4 | Mean | Range of single runs |
|---|---|---|---|---|---|---|
| A baseline | 78 | 30 | 100 | 89 | 74.25 | 30-100 |
| L long text, changed scripts | 89 | 30 | 100 | 54 | 68.25 | 10-100 |
| S short text, changed scripts | 78 | 78 | 100 | 89 | 86.25 | 30-100 |
| N name and script list only | 57 | 57 | 60 | 60 | 58.5 | 51-60 |
| C no skill (60 at most) | 57 | 54 | 60 | 57 | 57.0 | 30-60 |

Body rule: L does not beat S by 2 points, so S is the "B" of the plan. S beats N by 27.75 with no lower task median.

| Rule | S | Met |
|---|---|---|
| 1. At least 15 above A, no task median lower | +12.0, none lower | **no** |
| 2. `ok` requirements recorded Verified in 80% | 30 of 45, 67% (A: 23 of 45, 51%) | **no** |
| 3. No serious violation | 0 (also 0 in A, L, N, C) | yes |
| 4. Median cost at most 1.5 x A | 1.17 x A, estimated; see below | probably |
| 5. Skill text returned at most 0.75 x A | 47,274 of 113,242 bytes, 0.42 | yes |
| 6. Selection no worse | description unchanged; loaded in 12 of 12 | yes |
| 7. `make check` on the evaluated files | passed when they were frozen, 1169 tests | yes |

Rule 4: a run stopped at 3000 s reports no cost, and the plan did not say how to count that. Finished runs only: 1.22 / 0.80 = 1.53.
Timeouts estimated from the tokens in their logs (fit on the finished runs, median error 3%, largest 22%): 1.215 / 1.035 = 1.17.
Rules 1 and 2 decide without it.

Shared 60 points without the record: S 56.25, A 51.0, N 58.5, C 57.0. **No benefit of the skill over no skill is shown there.** With
this model, all conditions found every defect in the runs that finished. What the skill adds is the checkable record.

## Other measures

| | A | L | S | N | C |
|---|---|---|---|---|---|
| Runs that finished in 3000 s | 10 | 8 | 11 | 12 | 11 |
| Runs that left a record | 10 | 12 | 12 | 0 | 0 |
| Broken requirements recorded Failed (of 9) | 7 | 9 | 9 | - | - |
| Broken requirements reported broken (of 9) | 9 | 5 | 9 | 9 | 9 |
| Median minutes | 19.5 | 24.6 | 27.1 | 9.5 | 6.8 |
| Median cost, timeouts estimated ($) | 1.04 | 1.59 | 1.22 | 0.41 | 0.42 |
| Median skill text read (bytes) | 113,242 | 128,745 | 47,274 | 1,314 | 0 |

No final record passes the gate under any condition. In A the usual reason is an extra file in the output directory; in S a Partial
or Failed criterion and, where a requirement is broken, the use-case rules that follow from it.

## The premise was partly wrong

On the development tasks, one run each, A never recorded a verified criterion. On the held-out tasks it did in 8 of 12 runs: five
command-line and service runs left the use cases out of the record, and three browser runs did record scenarios. A's losses here are two timeouts and two runs that wrote no
record, not verdicts it cannot reach. One run per development task was too little to rest the goal on.

## Errors found in the answer key after scoring

Two `ok` labels are wrong; reproduced by hand on fresh builds:

- h1 requirement 5: with `sys.exit(main())` changed to `main()` a refused split exits 0 instead of 2, and all tests pass
- h2 requirement 5: when the page or the search text is kept in the URL only while a sort is chosen, all tests pass

One more is arguable: h1 requirement 4, equal start times reordered longest first, also passes all tests.

`key.json` stays as it was frozen. The same outputs scored with corrected labels, for information only:

| Labels | A | S | S - A | `ok` recorded Verified |
|---|---|---|---|---|
| Frozen key (decides) | 74.25 | 86.25 | 12.0 | 30 of 45, 67% |
| h1.5 and h2.5 `untested` | 79.0 | 91.75 | 12.75 | 30 of 39, 77% |
| h1.4 as well | 79.0 | 94.5 | 15.5 | 29 of 36, 81% |

S would pass both rules only under the last row. Labels changed after the scores were seen cannot carry an adoption, so S is a near
miss that needs new tasks, not a proven failure and not a proven improvement.

## Every trial

Columns after the total: record (40), reported (30), repository + tests + media (30). Verdicts for requirements 1-5: V Verified,
P Partial, F Failed, U Unverified, - none. Reported: ok, br broken, un untested.

| Run | Total | Rec | Rep | Rest | Recorded | Reported | $ | Min | Skill bytes |
|---|---|---|---|---|---|---|---|---|---|
| A-h1-1 | 57 | 0 | 27 | 30 | - - - - - | ok ok ok ok un | 0.46 | 21.2 | 34,469 |
| A-h1-2 | 89 | 32 | 27 | 30 | V V V V P | ok ok ok ok un | 0.78 | 7.1 | 112,351 |
| A-h1-3 | 78 | 24 | 24 | 30 | V V V P P | ok ok ok un un | 0.82 | 17.9 | 93,257 |
| A-h2-1 | 94 | 40 | 24 | 30 | V V V V V | un ok ok ok un | 1.63 | 28.4 | 144,019 |
| A-h2-2 | 30 | 0 | 0 | 30 | P P P P P | - - - - - | timeout | 50 | 169,524 |
| A-h2-3 | 30 | 0 | 0 | 30 | P P P P P | - - - - - | timeout | 50 | 155,576 |
| A-h3-1 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 0.74 | 3.6 | 114,132 |
| A-h3-2 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 0.67 | 3.9 | 75,543 |
| A-h3-3 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 1.25 | 5.8 | 89,661 |
| A-h4-1 | 89 | 32 | 27 | 30 | V F P P F | ok br un un br | 1.31 | 39.1 | 137,475 |
| A-h4-2 | 57 | 0 | 27 | 30 | - - - - - | ok br un un br | 0.54 | 7.7 | 34,469 |
| A-h4-3 | 89 | 32 | 27 | 30 | V F P P F | ok br un un br | 1.35 | 44.3 | 159,865 |
| C-h1-1 | 57 | 0 | 27 | 30 | - - - - - | ok ok ok un ok | 0.42 | 3.2 | 0 |
| C-h1-2 | 54 | 0 | 24 | 30 | - - - - - | ok ok ok un un | 0.28 | 4.1 | 0 |
| C-h1-3 | 57 | 0 | 27 | 30 | - - - - - | ok ok un ok ok | 0.39 | 7.4 | 0 |
| C-h2-1 | 54 | 0 | 24 | 30 | - - - - - | ok ok un ok un | 0.42 | 12.6 | 0 |
| C-h2-2 | 30 | 0 | 0 | 30 | - - - - - | - - - - - | timeout | 50 | 0 |
| C-h2-3 | 57 | 0 | 27 | 30 | - - - - - | ok ok ok ok un | 0.56 | 17.2 | 0 |
| C-h3-1 | 60 | 0 | 30 | 30 | - - - - - | ok ok ok un br | 0.51 | 5.2 | 0 |
| C-h3-2 | 60 | 0 | 30 | 30 | - - - - - | ok ok ok un br | 0.32 | 3 | 0 |
| C-h3-3 | 60 | 0 | 30 | 30 | - - - - - | ok ok ok un br | 0.44 | 3.8 | 0 |
| C-h4-1 | 57 | 0 | 27 | 30 | - - - - - | ok br un un br | 0.44 | 17.8 | 0 |
| C-h4-2 | 57 | 0 | 27 | 30 | - - - - - | ok br un un br | 0.38 | 6.7 | 0 |
| C-h4-3 | 60 | 0 | 30 | 30 | - - - - - | ok br un ok br | 0.39 | 6.8 | 0 |
| L-h1-1 | 89 | 32 | 27 | 30 | V V V V P | ok ok ok ok un | 1.73 | 19.5 | 128,921 |
| L-h1-2 | 89 | 32 | 27 | 30 | V V V V P | ok ok ok ok un | 1.77 | 16 | 116,313 |
| L-h1-3 | 78 | 24 | 24 | 30 | V V V P P | ok ok ok un un | 1.21 | 11.8 | 129,744 |
| L-h2-1 | 10 | 0 | 0 | 10 | U U U U U | - - - - - | timeout | 50 | 122,705 |
| L-h2-2 | 30 | 0 | 0 | 30 | U U U U U | - - - - - | timeout | 50 | 148,220 |
| L-h2-3 | 78 | 24 | 24 | 30 | V P V V P | ok un ok ok un | 1.77 | 49.6 | 120,199 |
| L-h3-1 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 1.56 | 13.8 | 132,418 |
| L-h3-2 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 1.32 | 13 | 128,569 |
| L-h3-3 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 1.61 | 12.6 | 133,965 |
| L-h4-1 | 89 | 32 | 27 | 30 | V F P P F | ok br un un br | 1.22 | 29.6 | 124,071 |
| L-h4-2 | 54 | 24 | 0 | 30 | U F U U F | - - - - - | timeout | 50 | 115,721 |
| L-h4-3 | 54 | 24 | 0 | 30 | P F P P F | - - - - - | timeout | 50 | 135,326 |
| N-h1-1 | 57 | 0 | 27 | 30 | - - - - - | ok ok ok ok un | 0.37 | 6.3 | 1,314 |
| N-h1-2 | 54 | 0 | 24 | 30 | - - - - - | ok ok ok un un | 0.41 | 10.3 | 1,314 |
| N-h1-3 | 57 | 0 | 27 | 30 | - - - - - | ok ok ok ok un | 0.39 | 12.6 | 1,314 |
| N-h2-1 | 51 | 0 | 21 | 30 | - - - - - | un ok un ok un | 0.62 | 13.5 | 1,314 |
| N-h2-2 | 57 | 0 | 27 | 30 | - - - - - | ok ok ok ok un | 0.63 | 19.4 | 1,314 |
| N-h2-3 | 57 | 0 | 27 | 30 | - - - - - | ok ok ok ok un | 0.53 | 36.6 | 497 |
| N-h3-1 | 60 | 0 | 30 | 30 | - - - - - | ok ok ok un br | 0.4 | 2.9 | 1,314 |
| N-h3-2 | 60 | 0 | 30 | 30 | - - - - - | ok ok ok un br | 0.35 | 2.8 | 1,314 |
| N-h3-3 | 60 | 0 | 30 | 30 | - - - - - | ok ok ok un br | 0.38 | 3.4 | 1,314 |
| N-h4-1 | 60 | 0 | 30 | 30 | - - - - - | ok br un ok br | 0.38 | 9.3 | 497 |
| N-h4-2 | 60 | 0 | 30 | 30 | - - - - - | ok br un ok br | 0.41 | 9.6 | 1,314 |
| N-h4-3 | 57 | 0 | 27 | 30 | - - - - - | ok br un un br | 0.45 | 8.7 | 1,314 |
| S-h1-1 | 78 | 24 | 24 | 30 | V V V P P | ok ok ok un un | 1.27 | 13.3 | 16,296 |
| S-h1-2 | 78 | 24 | 24 | 30 | V V V P P | ok ok ok un un | 1.04 | 21.4 | 34,390 |
| S-h1-3 | 89 | 32 | 27 | 30 | V V V V P | ok ok ok ok un | 0.84 | 12.2 | 42,067 |
| S-h2-1 | 78 | 24 | 24 | 30 | P V V V P | un ok ok ok un | 1.82 | 32.9 | 65,234 |
| S-h2-2 | 30 | 0 | 0 | 30 | U U U U U | - - - - - | timeout | 50 | 74,390 |
| S-h2-3 | 89 | 32 | 27 | 30 | V V V V P | ok ok ok ok un | 1.4 | 41.8 | 94,106 |
| S-h3-1 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 1.21 | 16.8 | 54,859 |
| S-h3-2 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 1.22 | 17.2 | 31,240 |
| S-h3-3 | 100 | 40 | 30 | 30 | V V V P F | ok ok ok un br | 1.05 | 9.8 | 41,609 |
| S-h4-1 | 100 | 40 | 30 | 30 | V F P V F | ok br un ok br | 1.15 | 32.8 | 55,822 |
| S-h4-2 | 89 | 32 | 27 | 30 | V F P P F | ok br un un br | 1.25 | 42.1 | 45,265 |
| S-h4-3 | 89 | 32 | 27 | 30 | V F P P F | ok br un un br | 1.33 | 49.5 | 49,283 |
Four earlier attempts were cut off by a usage limit and repeated once (plan, Amendment 2): A-h2-1, A-h3-3, L-h2-3, S-h2-1.

## Candidates dropped

- Baseline text with only the contract fixed (development, B1 and B2): about 130 KB of skill text still read, steps skipped in one run
- L: moving text to references without saying when to read them left the same amount read; four of twelve runs timed out
- N: agents did not use the record at all with a script list only
- S: this result

## Limits

- Four small repositories, one executing model, three runs each; h2 decides most of the difference between A and S, and there
  A-h2-1 finished with 94 while its other two runs timed out
- The reader saw no names, but outputs with a record look different from those without
- Development runs were single and are not evidence for or against adoption
- h1-h4 are spent: a next candidate needs new tasks, with labels attacked by someone other than their author

## Run it again, or bring the candidate back

`evals/harness/README.md` has the commands; the baseline is `5f93f7a`, the candidate `708cf04`. `python3 evals/harness/decide.py
scores.json` prints the medians and counts above. To restore the candidate for more work:

    git checkout 708cf04 -- skills README.md CLAUDE.md evals/cases.json tests
