# Acceptance criteria — what "verified" is measured against

**Read when:** SCOPE, before opening any test file; again in PLAN when a test
seems to cover something no criterion names.

## Source first, tests second

Derive criteria from what the feature was asked to do, in this order:

- the requester's words
- the issue or ticket
- the spec or design doc
- the PR description
- the UI copy and API contract

Cite the source in `source`
(`issue #42`, `docs/spec.md:31`, `PR description`). When the only source is the
code itself, say so — the criterion then states what the code does, and the
summary flags that nobody stated what it should do.

A migration, upgrade, rename, cache or timer change also implies that the
flows using the changed code keep working, whatever the source names. Add those
code-derived criteria from the diff's consumers
(`reference/regression-surface.md`).

## One observable behaviour per criterion

A criterion is a sentence a third person could check without asking you:

- an actor, a starting state, an action and an observable result
  (`A signed-in buyer with two items sees the cart total 1,200 after removing one`)
- the unhappy paths the source implies: invalid input, empty state, no
  permission, network failure, the boundary values of any limit
- non-functional requirements only when the source names them, with a number

Split a sentence with "and" into two criteria when each half could fail alone.
List suspected gaps as `decisions`; do not invent requirements the source does
not imply.

## UI values and states before interaction

For a UI change, use `reference/ui-state.md` to inventory the affected
components, including reused components whose defaults or data sources can
change. Include their observable initial values and states as criteria before
mapping tests: a successful edit or submission does not establish that the
initial display was correct. Opening a screen or mounting a component may be
the only action; no fill, selection or toggle is needed to make a criterion.

Separate fresh entry, restored state, pending data, settled data and reset or
reopen behaviour when the source defines them and each can fail independently.
Name the preconditions, the observation point and the source of each expected
value. An intentional empty value, `0` or `false` can be correct; an unspecified
default is a decision to resolve, not permission to demand a non-empty value
or copy the implementation's current value into the expected result.

## Levels

| Level | Required when | Evidence |
|---|---|---|
| `unit` | The behaviour is logic that can run without the app: calculation, validation, default resolution, component initialization, state transition, formatting, permission rule | A passing test case in a head unit run, or a theorem its checker proved as declared (`reference/proofs.md`) |
| `e2e` | The behaviour crosses a boundary: UI to API, API to database, a full user flow, routing, auth | A passing test case in two head e2e runs |
| `visual` | The result is something a user sees: layout, text, an error message, a disabled state, a chart | A screenshot from a head run, reviewed |
| `video` | The result is a sequence or a transition: a multi-step flow, an animation, a loading state, a toast that disappears | Keyframes from a recorded head-run video, reviewed |
| `output` | The result is data with no screen of its own: an API response, a file a batch writes, a CLI's printout | A file or console output from an output run, reviewed before and after (`reference/perf.md`) |
| `perf` | The criterion is about time, CPU, memory or throughput, or the change could slow a hot path the requester names | Timed head and base perf runs within a budget merged in PLAN (`reference/perf.md`) |

Pick the smallest set that would catch the feature being wrong. Every
criterion needs `unit`, `e2e` or `perf`; a picture or an output alone never
verifies behaviour.

`contract_check.py` fails without a reviewed screenshot and a reviewed video
keyframe, each before the change and after it (`reference/visual-evidence.md`
§Before and after). Across all criteria, at least one carries `visual` and
one carries `video` (they may be the same criterion). Give them to the criteria
whose result a user sees or that unfold as a sequence; for a feature with no
UI, the screen where its result appears (a terminal running the command, a page
showing the data) is what is captured.

## Fragment

```json
{"criteria": [
  {"id": "AC-001", "statement": "…", "source": "issue #42", "levels": ["unit", "e2e", "visual"]}
]}
```

Merge with `scripts/record.py merge <out> <fragment>`; checks, observations
and verdicts are added in later fragments.

## Independent review

The agent that wrote the criteria should not be the only one to judge them
against the source. A criterion that asks less than its source (a dropped
unhappy path, a value turned into "no error", a condition left out) passes
every later check and still verifies the wrong thing; nothing in the gate can
see that. So, right after the merge above and before PLAN, have a fresh
reviewer read the source and the criteria, and nothing else.

Save the text each criterion cites (the requester's words, the issue, the
spec section, the PR description) as UTF-8 files in scratch, verbatim, then:

```sh
python3 <skill>/scripts/review_packet.py <out> pack-criteria --source <scratch>/issue-42.md --to <scratch>/review-criteria
```

The directory holds copies of the sources and each criterion's ID, statement
and cited source, never its levels, tests or your notes, and an
`answers.json` form. Give the reviewer only that directory. They set
`complete` to `true` once they have read everything and list each finding with
a verbatim `quote` of the source: `missing` for a requirement no criterion
covers, `weaker` (with its `criterion`) for a criterion that asks less than the
quoted text. `scripts/review_packet.py <out> fold <dir>` refuses a quote that is
in no source, a changed source copy, a criterion merged after the packet and the
assessor as reviewer, and writes
`<dir>/fragment.json` with one `decisions` entry per finding, or one saying the
reviewer found none; merge it with `record.py merge`. The entries start with the
reviewer, never with a criterion ID, so they never name a criterion in the
sense of the *Verdict* row.

Act on each finding before PLAN: a `missing` one becomes a new criterion in
another fragment, or stays a decision when the source does not imply it; a
`weaker` one means the recorded statement is wrong, so start a new output
directory with `record.py init --previous <out>` and write the criterion
correctly. The review is declared text: it never changes a level or a verdict.
