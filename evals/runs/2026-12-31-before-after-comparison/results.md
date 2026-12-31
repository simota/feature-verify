# Results: before/after comparison on the first screen

The old reports (scripts of `939b3bb`) and the new ones were built from the same evidence. Questions, answers,
scoring and targets were fixed in `evals/comparison/key.json` first. **The primary target was not met**: readers of the new
report do not end up with more correct answers. They know more from the first screen and need fewer operations.

Readers are agents, not people: this says nothing about human speed or satisfaction. Each reader saw one version, one device,
every topic of the round once. Scorers saw shuffled answers without version. The `change` sentences came from other agents that saw
the evidence and the skill text, not the answers. The agent coordinating the evaluation also wrote the change to the scripts.

## Correct answers of 60 (round 1: 70), two readers per version

| Round, topics, new version | Final, old | Final, new | First screen, old | First screen, new |
|---|---|---|---|---|
| 1, `heldout`, `8428795` | 67 | 67 | 4 | 37 |
| 2, `heldout-2`, `9983dfe` | 58 | 59 | 2 | 22 |
| 2, second scorer | 55 | 54 | 2 | 24 |
| 3, `heldout-3`, `fb86a8e` | 58 | 54 | 2 | 32 |
| 3, second scorer | 58 | 52 | 0 | 31 |
| 4, `heldout-4`, `2b29c00` | 59 | 57 | 0 | 26 |
| 4, second scorer | 59 | 55 | 0 | 26 |

No answer contradicted the key at the end in any round; one first-screen answer of the new version did in round 2 by one of two scorers.

In round 3 the losses are in "what has not changed" (12 answers: old 10 and 10, new 7 and 5). Readers of the new report stopped at
its list, which named sections but not the values; readers of the old one had to read the raw observations. Topics below the old
version in round 3: m1 (8 of 10), m3 (9), m6 (8), and m2 (9) by one scorer.

Round 4 read the answer to that: a `kept` sentence per criterion, shown under the effect. "What has not changed" is now level, 11 of 12
for both versions by both scorers, and 6 of 12 against 0 from the first screen. The change text author and the topics were new, so this
is a comparison between rounds, not a test of `kept` alone. The remaining losses are one or two answers each in p1 (whom the unasked
cutoff change harms), p3 (all six cars, not only the three with a loaner; one criterion passing) and p6 (where the buttons moved).

## Operations after opening, median per topic

| Round | PC, old | PC, new | Phone, old | Phone, new |
|---|---|---|---|---|
| 1 | 6 | 3 | 9 | 2 |
| 2 | 7 | 1.5 | 10 | 3 |
| 3 | 12 | 2 | 9 | 3.5 |
| 4 | 9 | 1.5 | 8 | 5 |

Several readers sent a few scrolls at once, so the counts are upper bounds.

## Targets

| Target | Met |
|---|---|
| Final correct share above the old version, no topic lower | **no**: equal in round 1, within one answer in round 2, lower in rounds 3 and 4 |
| First-screen correct answers at least doubled | yes, in every round |
| Median operations at most half | yes over both devices in every round; on the phone alone not in round 4 (8 to 5) |
| Rules, evidence meaning, old records, IDs, limits, `make check` kept | yes |

## Appearance, asked separately

First screens side by side, two evaluators with the sides swapped, 14 pairs in round 1 and 12 in round 3 (final scripts, before the
last wording change). Round 1: new 20, old 7, same 1. Round 3: new 11, old 12, same 1.
Round 4, 12 pairs: new 6, old 18; on the phone 1 to 11, where the sentences fill the first screen before any picture. The new screen wins where the pictures can be
read (a cut-out place); it loses where whole screens are shrunk, for JSON tables, and for dense text on a phone.

## Changed after round 3, read in round 4

Renumbered items as one change; a key renamed in every element as two rows; switched-off controls no longer listed as still there;
a lost column matched to its criterion by title; no alarm for additions to a rebuilt screen; per-column counts of what stayed;
the table header on phones. The unasked-change notes and the names of what stayed were added after round 2 and read in round 3.
Nothing has changed since round 4. Another round needs new topics, a blind author of the `change` sentences and four new readers.

## Known weak spots

- The cut-out shows one place; a second changed row can lie outside it and is then only on the locator and in the list.
- Whole screens side by side are too small to read on a phone without opening the original picture.
- On a phone the opening text, now one line longer, pushes the pictures off the first screen.
- The red "to check" line names the change but not its meaning: `sites[code=S03]` instead of the site, 16:30 → 15:30 without "cutoff".
- After an operation, its expected result (`renewed`) can be listed as a change no criterion mentions.
- The "added here" and "was here" tags can cover the text they point at.
- A `kept` text is checked against the layouts only where it is quoted and the criterion has screenshots without a video.
- "No problem" beside a red note reads as a contradiction to some readers; the verdict covers the criteria only.
