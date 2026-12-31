# Results: before/after comparison on the first screen

The old reports (scripts of `939b3bb`) and the new ones were built from the same evidence. Questions, answers,
scoring and targets were fixed in `evals/comparison/key.json` first. **The primary target was not met**: in the last round readers of
the new report end with two more correct answers (58 against 56 of 60), but one topic is below the old report. They know more from
the first screen and need fewer operations in every round.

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
| 5, `heldout-5`, `bad611e` | 56 | 58 | 4 | 34 |
| 5, second scorer | 56 | 58 | 4 | 34 |

No answer contradicted the key at the end in any round; one first-screen answer of the new version did in round 2 by one of two scorers.

In round 3 the losses are in "what has not changed" (12 answers: old 10 and 10, new 7 and 5). Readers of the new report stopped at
its list, which named sections but not the values; readers of the old one had to read the raw observations. Topics below the old
version in round 3: m1 (8 of 10), m3 (9), m6 (8), and m2 (9) by one scorer.

Round 4 read the answer to that: a `kept` sentence per criterion, shown under the effect. "What has not changed" is now level, 11 of 12
for both versions by both scorers, and 6 of 12 against 0 from the first screen. The change text author and the topics were new, so this
is a comparison between rounds, not a test of `kept` alone. The remaining losses are one or two answers each in p1 (whom the unasked
cutoff change harms), p3 (all six cars, not only the three with a loaner; one criterion passing) and p6 (where the buttons moved).

Round 5 read shorter texts, with the pictures on the first screen of every topic and device. By topic at the end: r2 (10 against 8)
and r6 (10 against 8) are above the old version, r1, r4 and r5 are level at 10, and **r3 is below it (8 against 10)**: one reader did
not say where the lost medication warning had been, the other named the visit records and the owner but not the other data that
stayed. A difference of two answers with two readers per version is not evidence of a lasting gain. The question how far to trust the
comparison is answered from no first screen, by neither version. The two scorers agree on all 240 judgements (235 and 238 of 240 in
two earlier rounds). Their logs show separate work, but they are the same model, so they do not count as two independent opinions.

## Operations after opening, median per topic

| Round | PC, old | PC, new | Phone, old | Phone, new |
|---|---|---|---|---|
| 1 | 6 | 3 | 9 | 2 |
| 2 | 7 | 1.5 | 10 | 3 |
| 3 | 12 | 2 | 9 | 3.5 |
| 4 | 9 | 1.5 | 8 | 5 |
| 5 | 6 | 1.5 | 9.5 | 3 |

Several readers sent a few scrolls at once, so the counts are upper bounds.

## Targets

| Target | Met |
|---|---|
| Final correct share above the old version, no topic lower | **no**: equal in round 1, within one answer in round 2, lower in rounds 3 and 4, two answers above in round 5 with r3 lower |
| First-screen correct answers at least doubled | yes, in every round |
| Median operations at most half | yes over both devices in every round; on the phone alone not in round 4 (8 to 5), again in round 5 (9.5 to 3) |
| Rules, evidence meaning, old records, IDs, limits, `make check` kept | yes |

## Appearance, asked separately

First screens side by side, two evaluators with the sides swapped, 14 pairs in round 1 and 12 in round 3 (final scripts, before the
last wording change). Round 1: new 20, old 7, same 1. Round 3: new 11, old 12, same 1.
Round 4, 12 pairs: new 6, old 18; on the phone 1 to 11, where the sentences fill the first screen before any picture. The new screen wins where the pictures can be
read (a cut-out place); it loses where whole screens are shrunk, for JSON tables, and for dense text on a phone.

Round 5, 12 pairs: new 12, old 12, and 6 to 6 on the phone; both evaluators chose the same version in every pair. The new screen won r2 and
r4 on both devices, r1 on the phone and r3 on the PC; it lost r5 (a narrow JSON table) and r6 (small step pictures) on both.

## Changed after round 3, read in round 4

Renumbered items as one change; a key renamed in every element as two rows; switched-off controls no longer listed as still there;
a lost column matched to its criterion by title; no alarm for additions to a rebuilt screen; per-column counts of what stayed;
the table header on phones. The unasked-change notes and the names of what stayed were added after round 2 and read in round 3.

## Changed after round 4, read in round 5

Each text of a change is limited to 100 columns by the gate; the texts of rounds 2 and 4 that are longer stay as they were read. An
unasked change is shown in the assessor's sentence where the limitations name it. A path is compared by its first and last screens.
Tags no longer cover the text they point at, and a phone shows less decoration.

## Changed after round 5, read by nobody yet

Both readers of the new report named the same false statements, so they were fixed: an item a criterion is about was still called
unasked (r5), as was the new control a shorter path is made of (r6); two different screens were folded into "repeated twice" and
"screen moves 0 → 0" was shown for a path whose screens share one name (r6); a title told in other pieces counted as gone (r3); a
row was named by its number alone (r1). Another round needs new topics, a blind author of the `change` sentences and four new readers.

## Known weak spots

- The cut-out shows one place; a second changed row can lie outside it and is then only on the locator and in the list.
- Whole screens side by side are too small to read on a phone without opening the original picture.
- What is unconfirmed, and how the evidence was taken, needs one scroll: no first screen answers how far to trust the comparison.
- After a redesign the list of small unasked changes is long and can bury the one that matters (r3).
- An unasked change the limitations do not name is shown by its key only, such as `orders[id=A-20483]`.
- Step pictures are too small to read, and a JSON table wraps on a phone.
- A `kept` text is checked against the layouts only where it is quoted and the criterion has screenshots without a video.
- "No problem" beside a red note reads as a contradiction to some readers; the verdict covers the criteria only.
