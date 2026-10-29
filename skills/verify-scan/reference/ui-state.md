# UI initial values and state coverage

**Read when:** SCOPE and PLAN for a change with UI components or a composed
screen; again when mapping tests, capturing initial states or falsifying defaults.

## Contents

- Inventory the contract
- Cover the relevant starting states
- Assert the state before changing it
- Make asynchronous boundaries observable
- Prove the default matters
- Record coverage and its limits

## Inventory the contract

Before reading tests, list the affected components, their callers and the
user-visible state each owns. Include shared-component consumers affected by
the change; a correct component default can still be overridden incorrectly
by a form, page, route or persisted preference. Limit the inventory to the
change and the source-implied regression surface, not every screen in the app.

For each independent expectation, keep a row in the PLAN notes:

| Component / screen | Entry conditions and state | Expected value or state | Source | Criterion | Test / capture or gap |
|---|---|---|---|---|---|
| Create form / quantity | Fresh mount, no saved draft | `1` before input | Issue's stated default | AC-001 | Missing pre-input assertion |
| Create form / save | Required name empty | Disabled | Form contract | AC-002 | Existing initial-state test |
| Edit form / quantity | Stored quantity is `0` | Preserve `0` | Edit contract | AC-003 | Missing zero-value case |

These are examples, not universal defaults. Use the request, spec, design,
UI/API contract or other source order in `reference/criteria.md`. A default
assignment, prop declaration, schema default or browser-provided fallback in
the implementation identifies what to inspect; its existence alone does not
prove the intended value reaches the user. Do not require an explicit
initializer when the contract is satisfied by an intentional implicit default.

When a source does not define a value, whether `null` is valid, or which input
wins, record that uncertainty in `decisions`. If only the code documents the
behaviour, label the criterion as code-derived and flag the missing requirement
as `reference/criteria.md` requires; do not present it as agreed intent or use
the implementation's default constant as the assertion's oracle.

## Cover the relevant starting states

Choose applicable rows and split behaviours that can fail independently into
separate criteria. A working submit or click path cannot stand in for them.

| Area | Values and states to inspect |
|---|---|
| Inputs and selectors | Text, textarea, number/date/range values; selected option(s), radio, checkbox/switch checked or indeterminate state; omitted props/options and partial initial objects |
| Navigation and controls | Initial tab, filter, sort, page, expanded section, open/closed dialog; visible/hidden, enabled/disabled and read-only state; focus where specified |
| Validation and feedback | Required/invalid state, initial error text, touched/dirty flags exposed to the user, submit availability, loading indicator and empty state |
| Sources of initial data | Component defaults and caller props; server/edit data; URL query/route state; local/session storage and saved preferences; their documented precedence and invalid/stale-value fallback |
| Lifecycle | Fresh mount, before async data, after success/empty/error, restoration, reset/clear/cancel, close and reopen, route re-entry/remount or switching the edited record |

Exercise omitted/undefined inputs separately from explicit `false`, `0`, `""`
and `null` when the contract distinguishes them. A blanket truthiness fallback
can overwrite valid values, while a nullish fallback may wrongly preserve an
empty string when the contract says it is invalid. Test the specified boundary,
not one preferred fallback operator. For partial data, check both the provided
fields and the missing fields' defaults.

Keep a fresh-start scenario and a restoration scenario separate. Name the
initial URL, relevant storage/cookies, account/permissions and server fixture.
Use a new isolated browser context or the repository's equivalent, with the
authentication the scenario needs; exclude stale feature state without
accidentally logging out. Seed saved values only for restoration/edit scenarios.
When multiple sources may supply a value, test their documented priority with
conflicting values. Do not invent a universal URL/props/storage/server order.

For reset and re-entry, first change the state to a distinct value, then assert
the specified result: the original edit record, a fresh create default or the
retained draft, as the source requires. Check stale errors, touched state and
dependent selections too when applicable. Remounts and record switches must
not silently inherit the previous component instance's state unless specified.
Use representative supported cases and interacting boundaries; do not demand
an unbounded Cartesian product. Note omitted relevant scenarios and why.

## Assert the state before changing it

Map a test only when it asserts the actual value/state before a fill, select,
toggle, reset or submit can repair it. Opening the screen or dialog is the
entry action; then inspect its untouched controls. Distinguish a placeholder,
label, option list or default attribute from the control's current value and
selection. A generic render/snapshot or "element exists" check is insufficient
unless it specifically fails for the source-defined incorrect initial state.

At `unit`, test default resolution, state initialization and reset logic, and
use the repository's component test runner for rendered props/state without a
live app. At `e2e`, check the composed screen when callers, routing, persistence
or server data can change the value. Assert exact values, checked/selected,
enabled/disabled, visible/expanded and validation state as appropriate; visual
appearance alone cannot prove the backing value or submitted payload. Where
specified, submit without editing and verify that the payload agrees with the
displayed defaults. Add `visual` for user-visible results and `video` for
sequences according to `reference/criteria.md`; do not remove a required level
merely because evidence is inconvenient.

Reject fixtures or setup hooks that assign the expected value directly to the
control/store before the application initializes it. A server fixture may
supply the input data the contract calls for, but must not supply the missing
client default that the test is meant to prove. An override-prop test alone
does not cover omitted props. Trace each gap to its criterion; add or change
tests only when requested, following `SKILL.md`'s *Test changes* contract.

## Make asynchronous boundaries observable

For async initial data or dependent options, separately check the state while
the request is pending and after success, empty data or error, as applicable.
Use the runner's existing request interception/deferred fixture to hold and
release the response: assert pending controls first, release it, then assert
the resolved values and enabled/disabled state. An eventual-value assertion
can hide a wrong first render, flicker or a briefly enabled submit button;
an arbitrary sleep does not establish which state was observed.

Where the contract allows editing before data arrives, change a value while
the response is held and check whether that edit is preserved or replaced as
specified. For record switches or dependent requests, resolve responses out
of order when relevant and verify an older response cannot initialize the
new record incorrectly. If no deterministic way exists to observe a required
boundary with the permitted tooling, keep it as an evidence gap.

Plan screenshots at the untouched, pending and settled checkpoints, and video
keyframes for the transition; an end-of-test screenshot after submission
proves none of the earlier states. Hold transient states long enough to
capture and assert them deterministically; do not claim keyframe sampling
alone proves that no brief invalid state ever appeared.

## Prove the default matters

For a default-specific proof, the test must fail because the value/state is
wrong while the component and its interface still exist. A base failure that
only says the new element is missing does not show the default assertion works.
When permitted by `reference/falsification.md`, mutate an eligible changed
product file to remove/change the default, overwrite a valid zero/false value,
invert the initial disabled state, break precedence or omit the reset.
Keep the test, fixtures and API intact, and inspect the failing assertion.

Use the same test identity/level and the existing base/mutant recorder rules.
If the base passes an unchanged default and no eligible changed product file
can be mutated, explain the lack of proof by criterion; never change unrelated
files or manufacture a base failure to make coverage look complete.

## Record coverage and its limits

Record each initial-state expectation using existing `statement`, `source`,
`levels`, `expected`, `checks` and `observations`, and name missing coverage or
unknown requirements in `limitations`/`decisions`. Keep the inventory as scratch
PLAN notes; do not add fields to the record or an extra report output. Every
applicable row must map to a criterion or a stated unresolved source/scope
decision. Read the existing tests only after this inventory so their assertions
cannot silently define the scope.

UI initial/edited/reset time is independent of the revision comparison:
observation `state: "before"` means `meta.base`, and `state: "after"` (the
default) means `meta.head`. An untouched form captured at head is still
`after`. Name its UI checkpoint and entry conditions in `statement`, `expected`
and `observed`; compare the same checkpoint at base and head.

Keep the existing evidence gates. Identical base/head pictures remain weak
visual evidence even for an unchanged initial state; passing behaviour tests
do not override that visual limit. Report the supported `Partial`/`Unverified`
verdict and limitation where appropriate instead of changing the expectation,
forcing a cosmetic difference or dropping the level. This inventory makes
coverage gaps explicit; neither it nor the record gate automatically proves
that every component or every possible initial state was exercised.
