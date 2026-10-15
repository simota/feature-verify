# Acceptance criteria — what "verified" is measured against

**Read when:** SCOPE, before opening any test file; again in PLAN when a test
seems to cover something no criterion names.

## Source first, tests second

Derive criteria from what the feature was asked to do, in this order: the
requester's words, the issue or ticket, the spec or design doc, the PR
description, then the UI copy and API contract. Cite the source in `source`
(`issue #42`, `docs/spec.md:31`, `PR description`). When the only source is the
code itself, say so — the criterion then states what the code does, and the
summary flags that nobody stated what it should do.

## One observable behaviour per criterion

A criterion is a sentence a third person could check without asking you:

- an actor, a starting state, an action and an observable result
  (`A signed-in buyer with two items sees the cart total 1,200 after removing one`)
- the unhappy paths the source implies: invalid input, empty state, no
  permission, network failure, the boundary values of any limit
- non-functional requirements only when the source names them, with a number

Split a sentence with "and" into two criteria when each half could fail alone.
Do not invent requirements the source does not imply; list suspected gaps as
`decisions` instead.

## Levels

| Level | Required when | Evidence |
|---|---|---|
| `unit` | The behaviour is logic that can run without the app: calculation, validation, state transition, formatting, permission rule | A passing test case in a head unit run |
| `e2e` | The behaviour crosses a boundary: UI to API, API to database, a full user flow, routing, auth | A passing test case in two head e2e runs |
| `visual` | The result is something a user sees: layout, text, an error message, a disabled state, a chart | A screenshot from a head run, reviewed |
| `video` | The result is a sequence or a transition: a multi-step flow, an animation, a loading state, a toast that disappears | Keyframes from a recorded head-run video, reviewed |
| `output` | The result is data with no screen of its own: an API response, a file a batch writes, a CLI's printout | A file or console output from an output run, reviewed before and after (`reference/perf.md`) |
| `perf` | The criterion is about time, CPU, memory or throughput, or the change could slow a hot path the requester names | Timed head and base perf runs within a budget merged in PLAN (`reference/perf.md`) |

Pick the smallest set that would catch the feature being wrong. Every
criterion needs `unit`, `e2e` or `perf`; a picture or an output alone never
verifies behaviour.

The output always includes media: across all criteria, at least one carries
`visual` and one carries `video` (they may be the same criterion). Give them to
the criteria whose result a user sees or that unfold as a sequence; for a
feature with no UI, the screen where its result appears (a terminal running the
command, a page showing the data) is what is captured. `contract_check.py`
fails without a reviewed screenshot and a reviewed video keyframe, each before
the change and after it (`reference/visual-evidence.md` §Before and after).

## Fragment

```json
{"criteria": [
  {"id": "AC-001", "statement": "…", "source": "issue #42", "levels": ["unit", "e2e", "visual"]}
]}
```

Merge with `scripts/record.py merge <out> <fragment>`; checks, observations
and verdicts are added in later fragments.
