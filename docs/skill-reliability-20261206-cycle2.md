# Reliability experiment: second candidate registration

Registered after the first independent suite was scored and disclosed, and
before the second production edit. The original plan and all its adoption
thresholds remain in force. This is a new bounded cycle, not another attempt
to call the first acceptance set unseen.

## Fixed observations

Candidate B1 is local commit `32fe531784a4d0e15606b3a2245046c929a11fc2`,
package manifest `331198f5142336c3131c0f87d68cadbfae1459d6239091efe4ece98d1f049737`.
The first custodian locked scores at
`4efd0b42edf40b86c98bc5cdc48d83a232049abf1f48e82fcfa5a77339233dc5`
before receiving the condition mapping. All 636 subprocess trials completed.
Baseline A passed 88/106 cases in each of three repetitions (264/318 runs);
B1 passed 104/106 (312/318). Both B1 failures repeated in all three trials.

H054 supplies null for a stored run's demo source artifact collection: the
reader reaches len before a type check and raises TypeError. H055 supplies a
mapping: its keys pass as artifact identifiers, so readers and gate accept an
invalid collection. These observations are now development information. Do
not call this 106-case suite held out for any subsequent candidate.

## Hypothesis and scope

The collection's existing schema checks run after length/iteration assumptions.
Validate the list type and its documented companion-field contract at the
input boundary, then retain existing cardinality and identifier checks. Do not
repair malformed stored input silently, reject legitimate legacy omissions,
or weaken evidence/verdict rules. Add bounded JSON-shape regression inputs and
valid collection controls through the real reader/merge CLIs.

Only runtime validation, directly required tests and experiment/report assets
may change. Name, description, SKILL text and references remain frozen. No
new dependency or schema version, and no broad exception suppression.

## Comparison and fixed budget

One additional production candidate is allowed in this cycle. Validate it on
focused development regressions, then freeze its complete package before
comparisons. Run all 13 original development workflows and all 106 consumed
acceptance cases three times for A and the final candidate; explicitly label
the latter as known regressions. Do not reuse the first scores as if the final
candidate had produced them.

A new fresh-context custodian, without the development results, is preparing
24 independent operation-sequence cases from public behavior and schema
requirements. Their inputs, expected checks and a random schedule (seed
20261207) must be sealed before the candidate is supplied. Each anonymous
condition receives three clean subprocess runs per case. No model session is
implied. The new custodian may not read candidate source or the prior private
suite. Its automatic scorer is calibrated on correct and incorrect controls.

Total planned final-candidate comparison budget: (13 + 106 + 24) x 2 x 3 =
858 subprocess workflow trials, plus focused regressions, one full configured
make check and installation-path checks. No discretionary reruns for higher
scores. Preserve pre-start infrastructure failures and retry once only under
the original rule. Run timing blocks sequentially, without the full regression
suite or other heavy experiments at the same time. Every comparison must use
the same final runtime package, scorer and common platform within its block.

## Decision

The target remains 100% correct outcomes over all registered workflow cases,
zero critical evidence loss or false acceptance, unchanged valid controls and
the registered time bounds. The original 25-point minimum improvement is not
lowered. In the first independent task mix the baseline already scores 83.02%,
so even 100% cannot reach +25 points; this is a limitation of the original
metric/task-mix registration, not permission to reweight or remove controls.
Report that threshold as unmet for that mix even if all defects are repaired.
Do not aggregate deliberately different task mixes to hide this fact.

The model-level A/B/C, text-value, natural selection and actual-host loading
gates remain unexecuted and blocking. Even a fully passing runtime candidate
must remain an unadopted review branch. If this final bounded candidate exposes
another failure, retain the result and an exact next experiment; do not adapt
again to the fresh suite in this cycle. After final verification, publish the
complete evidence and candidate without merging main or installing it into
the user's real host.
