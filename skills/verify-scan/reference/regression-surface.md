# Regression surface — what the change can break without anyone asking

**Read when:** SCOPE and PLAN for a change that migrates or upgrades a
framework or library, renames identifiers, keys or enum values, adds a cache,
fallback or optional dependency, or adds or changes a timer; again in FALSIFY
for the criteria this file adds.

## Contents

- The change states its own requirements
- Migrations and dependency upgrades
- Names that cross a boundary
- Data that only some fixtures have
- Failures that look like a value
- Timing in the code under test
- Wiring between parts
- Falsifying regression criteria

## The change states its own requirements

A migration, upgrade, rename or performance change rarely comes with a spec,
yet it always implies one: every flow that used the changed code still
behaves as before. Those flows are criteria even when the request names none
of them. Derive them from the diff, not from the tests:

1. List what the diff changes that other code depends on: an upgraded package,
   a migrated API, a renamed constant or key, a new cache or fallback, a timer
2. Search the whole repository for each consumer, including templates, client
   code and configuration that read it by name; a consumer outside the diff is
   the one most likely to break
3. Write one criterion per consumer flow a user or caller can observe, with
   `source` naming the diff line and saying it is code-derived
   (`reference/criteria.md`), and give each the levels its result needs

Limit the list to the changed surface and its consumers. When it is too large
to cover, rank it by how often the flow is used and how silently it would fail,
cover the top of the ranking, and name the rest in `limitations` with the
search that found them.

## Migrations and dependency upgrades

A framework or library upgrade fails silently more often than it fails loudly.
Patterns that pass a smoke test while the feature does nothing:

- An assignment or mutation the new version no longer propagates (writing to
  an input the new version treats as read-only, a binding or event renamed by
  the new version): no error, no effect
- A component whose default changed with its major version: what it shows when
  the bound value is absent at first render, or arrives after it, or is reset.
  Inventory these as initial states (`reference/ui-state.md`); the dependency's
  documented defaults are part of the contract to check
- An option, prop or callback the new version ignores or renamed

For each consumer, the test performs the user's action and asserts the
effect the user relies on (the field filled, the month shown, the dialog
open). A page that renders without a console error does not establish that
any of these work.

## Names that cross a boundary

A constant, enum case, JSON key or category value produced on one side and
read by name on the other fails as an undefined value, not as an error, once
either side renames it. For each renamed or newly produced name:

- Search every consumer for the old spelling, including client code that
  receives server values through templates, serialized props or API responses
- Make a criterion for each consumer screen or caller that branches on the
  name, and check it with data that contains every value the producer can emit

## Data that only some fixtures have

A screen can pass with empty data and fail with real data: a chart that maps
categories, a table that formats every row, a summary that indexes by key.
When a criterion's flow renders data, its fixture holds at least one record
for every branch the rendering takes, including every category or key the
producer can return. Record which values the fixture covers; an empty-state
pass is evidence for the empty state only.

## Failures that look like a value

A cache, fallback, retry or optional dependency that catches an error and
returns `0`, an empty list or a default turns a failure into a plausible
result that no "no error" assertion catches. For each such path:

- Add a criterion that, with the dependency failing (a read-only or missing
  directory, a write that returns false, an unreachable service), the result
  equals what the uncached or primary path returns, and the failure is logged
  where the source says it should be
- Reproduce the constraints of the environment the change will run in
  (permissions, read-only file systems, missing optional services) in the
  throwaway environment. When a constraint cannot be reproduced, name it in
  `limitations` with what would show the failure

## Timing in the code under test

A fixed timeout, debounce or sleep in the code makes the result depend on
how fast something else answers. When the change adds or relies on one, cover
an answer faster than the interval and one slower than it, controlling the
delay (request interception, a fake clock) rather than hoping the environment
is slow. An e2e that only meets the fast case proves nothing about the slow
one.

## Wiring between parts

An event emitted with no listener, a handler registered on the wrong element,
a route without its middleware: each part passes its own unit test and the
whole does nothing. When the change touches a part that signals another, the
criterion is the effect at the far end (the dialog opens, the middleware
rejects), checked at `e2e` through the user's action.

## Falsifying regression criteria

A regression criterion usually passes at base too: that is its before result,
not its proof. Prove it with a `mutant` run that reverts or breaks the
consumer-facing line the change depends on (restore the old name in one
consumer, drop the listener, make the cache write fail without the fallback)
and see the same test fail (`reference/falsification.md`). A regression
criterion that fails at head is the finding: report it `Failed` with the
consumer it broke.
