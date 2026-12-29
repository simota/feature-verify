# Cross-application use cases and their review videos

**Read when:** SCOPE and PLAN for every use case; RUN, OBSERVE and REPORT when
a flow crosses applications, roles, a database, an API or a background worker.

## Contents

- Plan the complete business flow
- Freeze a use-case plan
- Record one complete attempt
- Record the screen transitions
- Declare transition rules
- Connect DB values to the same business entity
- Flush evidence even when a test fails
- Pace the recordings for a viewer
- Save and review each use-case video
- Save the full happy-path demo
- Interpret completeness and limits

## Plan the complete business flow

Use a business outcome as the verification unit: for example, create an order
in the customer app, inspect its persisted amount and status, open that same
order in the administration app, approve it, and return to the customer app to
check the final state. Separate applications are separate systems even when
they share one repository. A monorepo's successful build does not verify every
served application.

Run only in local or disposable environments. Use synthetic data and exclude
credentials, connection strings, tokens and unrelated personal data from
queries, logs and screen recordings. If an application, role or database is
unavailable, do not drop that system: retain its checkpoint and name the gap.

1. Inventory participating origins, roles, services, repositories or build
   identifiers, schema/fixture versions and startup commands. Pin the intended
   revision for each system before and after the change. Keep the orchestration
   checkout at `meta.head` or `meta.base`; start other repositories at their
   declared revisions. Capture the identities the harness actually observes
   rather than copying the expected revisions into a result.
2. Derive each independent outcome from the request/spec and give it an AC.
   Assign a `UC-001` ID to each flow and ordered `CP-001` checkpoints to the
   observable transitions. Cover every in-scope AC; a separate negative or
   permission flow gets its own use case and recording. *Keep a criterion that
   will stay short of `Verified` in a use case of its own* (a gap no test holds,
   a behaviour already seen to be broken): a use case is complete only when all
   its criteria are, so a gap in it holds every other criterion at `Partial`.
3. Include persisted fields, amounts/units, status transitions, relationships,
   row counts and absence of duplicate writes where the contract requires
   them. Assert the actual administration values, filters, permissions and
   displayed formatting; finding an order row is insufficient when its amount
   or status matters. Include initial states from `reference/ui-state.md`.
4. Create isolated browser contexts for different roles and applications when
   they have separate sessions. Specify authentication and fixture state for
   each. Keep their recordings separate until the review-video step orders
   them. Do not switch the customer into an admin account in the same session
   merely to make the flow easy to record.
5. Allocate a unique synthetic business entity per attempt. Propagate the
   same order/user/request ID through UI, DB, API and administration checks.
   Use a read-only query for verification; fixture setup and cleanup are
   separate operations, confined to that attempt's data.
6. For asynchronous effects, poll a precise predicate with a deadline and
   record the last actual value when the deadline expires. Do not replace a
   failed check with a longer sleep or omit it from the manifest. Wait for
   required downstream effects before cleanup; test retries and duplicate
   deliveries separately when idempotency is in scope.

## Freeze a use-case plan

Initialize with `record.py init --require-use-cases`. Merge ACs first, then a
fragment containing the plans, before the first scenario run; plans cannot be
added after scenario execution has started. All fields of a recorded plan are
immutable; correcting one requires a new output directory.

The following fragment assumes `AC-001`, `AC-002` and `AC-003` already exist
and require e2e checks. Replace the revision strings with the actual pinned
build/schema identifiers and the test selector with the exact JUnit identity.

```json
{
  "use_cases": [{
    "id": "UC-001",
    "title": "Create an order and inspect it in administration",
    "criteria": ["AC-001", "AC-002", "AC-003"],
    "systems": [
      {"id": "shop", "name": "Customer app", "kind": "ui", "revisions": {"before": "shop-A", "after": "shop-B"}},
      {"id": "orders", "name": "Orders database", "kind": "database", "revisions": {"before": "schema-7", "after": "schema-7"}},
      {"id": "admin", "name": "Administration app", "kind": "admin", "revisions": {"before": "admin-A", "after": "admin-B"}}
    ],
    "checkpoints": [
      {"id": "CP-001", "system": "shop", "criterion": "AC-001", "description": "The customer sees the created order", "test": "cross-app.spec.ts::checkout crosses apps", "expected": {"before": {"created": false}, "after": {"created": true}}},
      {"id": "CP-002", "system": "orders", "criterion": "AC-002", "description": "The same order is persisted once with the required values", "test": "cross-app.spec.ts::checkout crosses apps", "expected": {"before": {"same_order": true, "count": 0, "status": null, "amount": null}, "after": {"same_order": true, "count": 1, "status": "pending", "amount": 1200}}},
      {"id": "CP-003", "system": "admin", "criterion": "AC-003", "description": "Administration displays the same order", "test": "cross-app.spec.ts::checkout crosses apps", "expected": {"before": {"visible": false}, "after": {"same_order": true, "visible": true, "status": "Pending", "amount": "¥1,200"}}}
    ]
  }]
}
```

System kinds are `ui`, `admin`, `api`, `database` and `worker` (a library or
command-line tool is an `api`). Every checkpoint names one declared system and
one of its use case's criteria, and every declared system and criterion has at
least one checkpoint. A criterion with a `ui` or `admin` checkpoint also needs the
`video` level with `video` and `before:video` expectations, because its recording
is reviewed through keyframes; `record.py merge` warns while they are missing. `test` names the
JUnit case that performs the assertion; it must identify exactly one case.
`expected.before` and `expected.after` are JSON values compared to captured
`actual`, including nested values and types. A string `"1200"`, the number
`1200`, a missing key and `null` are different observations. Express dynamic
identity checks as stable predicates such as `same_order: true`; put the
actual entity ID in `correlation_id` and assert it in the test.

This plan supplements AC-level checks and visual expectations; it does not
replace them. Continue to merge ordinary `checks`, `observations`, `proof`
and declared verdicts as specified in `reference/record-schema.md`.

## Record one complete attempt

Run a selected use case once per capture invocation. The test command writes
its JUnit, recordings, result JSON and attachments to repository-ignored paths
under its working directory. The recorder creates `FEATURE_VERIFY_RUN_TOKEN`
before starting the command; copy its value into the manifest. Never invent or
reuse a token, write result JSON after capture, or register an earlier run's
recordings as the current scenario.

```sh
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --use-case UC-001 --scenario-results test-results/scenario.json --junit playwright-report/junit.xml --collect test-results -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=playwright-report/junit.xml npx playwright test cross-app.spec.ts --grep '^checkout crosses apps$' --project=chromium --reporter=junit --retries=0
```

Repeat that command for a second independent head attempt. Use the normal
overlay arguments from `reference/e2e.md` when capture configuration is
untracked. Base attempts use `--label base --cwd <base-worktree>` with the same
use case and manifest arguments, and e2e mutant captures keep them as well.
Follow `reference/falsification.md` for unchanged head tests.

**Rehearse the harness first.** Every recorded head attempt counts for good, so
one harness mistake costs the whole output directory. Add `--rehearse` to the
same command, at head and in the base worktree, until it says the harness is
ready: it runs and judges the attempt as the recorder will, keeps nothing, and
nothing from it can be cited. A rehearsal is for the harness only. When it
shows the feature giving a wrong value, check that the harness reads the value
correctly, then record that attempt; never leave the failure out of the record.

Each recorded attempt is judged at once. `UNUSABLE scenario` (exit 3) means it
does not count, with the reason per checkpoint: a head one stays a gap, so start
over in a new output directory; a base one is captured again. `FAILED` means the
attempt is sound and the feature did not give the planned value: evidence of a
failure (exit 0). At base, unreached checkpoints and values that differ from the
plan are listed but do not spoil the attempt. Read the run's own diagnosis too: a
base that proves nothing still says so. A mutant is never a use-case attempt: its
scenario gap is a note, and its exit code is that of its tests.

The harness writes this shape; it is not an agent-authored result fragment:

```json
{
  "use_case": "UC-001",
  "run_token": "<FEATURE_VERIFY_RUN_TOKEN from this process>",
  "correlation_id": "order-test-123",
  "systems": {"shop": "shop-B", "orders": "schema-7", "admin": "admin-B"},
  "checkpoints": [
    {"id": "CP-001", "correlation_id": "order-test-123", "actual": {"created": true}, "video": {"path": "test-results/customer.webm", "start_s": 0, "end_s": 8.4}},
    {"id": "CP-002", "correlation_id": "order-test-123", "actual": {"same_order": true, "count": 1, "status": "pending", "amount": 1200}, "evidence": ["test-results/order-db.json"]},
    {"id": "CP-003", "correlation_id": "order-test-123", "actual": {"same_order": true, "visible": true, "status": "Pending", "amount": "¥1,200"}, "video": {"path": "test-results/admin.webm", "start_s": 0, "end_s": 6.1}}
  ]
}
```

Use paths relative to the capture working directory, without symlinks or parent
traversal. Put every referenced attachment and video inside an explicit
`--collect` directory. UI/admin checkpoints require a raw recorded video
segment; DB/API/worker checkpoints require captured output attachments. Segment
times are seconds in that particular video, measured from its media timeline,
not wall-clock time or the beginning of another page's recording. When exact
checkpoint boundaries are unavailable, use the whole valid recording and review
it; do not guess a narrower range or use a duration beyond its end.

The recorder checks freshness and copies the manifest and referenced files,
resolving their paths to run-owned artifact IDs. Re-evaluation uses the saved
bytes, not the original checkout. Every checkpoint in one attempt must use
that attempt's correlation ID and system revisions, and the manifest must
list the observed checkpoints in their planned order. A partial base attempt
may omit checkpoints, but it must preserve the relative order of those it
reached; reordered results cannot count as a valid attempt.
Never combine checkpoints from different attempts to create a complete scenario.

## Record the screen transitions

The harness also writes `steps` into the manifest of every use case, with or
without a UI: every screen or system the test passed through, in order. The
dashboard turns the steps of the selected base and head attempts into before
and after screen-transition and data-flow diagrams. The gate names a use case
with no steps in any base attempt, or none in a complete passing head attempt
when there is one, and a step screenshot that is not owned by its run. It checks
each recorded device separately and never fills a missing state with another
device's attempt.

```json
"steps": [
  {"system": "shop", "screen": "cart", "title": "Cart", "screenshot": "test-results/steps/01-cart.png", "action": {"kind": "click", "label": "Checkout"}, "checkpoint": "CP-001"},
  {"system": "shop", "screen": "confirm", "title": "Order confirmed", "screenshot": "test-results/steps/02-confirm.png", "action": {"kind": "db", "label": "insert order"}},
  {"system": "orders", "screen": "orders", "title": "orders row", "action": {"kind": "navigate", "label": "open the admin order page"}, "checkpoint": "CP-002"},
  {"system": "admin", "screen": "order", "title": "Admin order", "screenshot": "test-results/steps/04-admin.png", "checkpoint": "CP-003"}
]
```

- `system` is one of the plan's systems; `screen` is a stable key for the
  screen (a route or page name, not a URL with IDs), so repeated visits
  become one screen; `title` is what a reader sees.
- `screenshot` is required on a UI/admin step and absent on any other: take
  it when the screen has settled, inside a `--collect` directory, fresh in
  this run. The recorder binds it to a run-owned `screenshot` artifact.
- `action` is what the test did on this screen to reach the next step:
  `kind` is one of `navigate`, `click`, `input`, `select`, `submit`, `api`,
  `db`, `job`, `wait`, `other`, and `label` names the control or call
  (`Checkout`, `POST /orders`). The last step has none.
- `checkpoint` optionally names the planned checkpoint the step serves.

Record the steps the test actually performed, in the base run too, as far as
it got. The diagrams drawn from them verify nothing; what they show is in
`reference/presentation.md`.

### Declare transition rules

When a criterion says a screen must never be reached, or never reached in
some situation (an order confirmed without payment, the cart shown after
logout), state it in the plan as optional `rules`, before the first scenario
run like the rest of the plan. Write a rule before seeing a recorded path, from
the criterion's words, never from the diagram.

```json
"rules": [
  {"id": "RL-001", "description": "An order is never confirmed without a payment", "screen": {"system": "shop", "screen": "confirm"}, "unless": {"system": "shop", "screen": "payment"}},
  {"id": "RL-002", "description": "After logout the account page is never shown", "after": {"system": "shop", "screen": "logout"}, "screen": {"system": "shop", "screen": "account"}, "unless": {"system": "shop", "screen": "login"}}
]
```

- `screen` is the forbidden screen, keyed by `system` and `screen` as in
  `steps`. Without `after` the rule holds from the first step; with `after` it
  opens at each visit to that screen. A visit to `unless` closes it until the
  next `after`. The three screens differ.
- A rule checks one recorded path, not every path the product allows, and sets
  no verdict. A violation at head is a finding: test it as a criterion's
  check or observation. *Held* never stands in for a check.

### PC and mobile patterns

To show both patterns for one use case, have the harness write the optional
top-level `device` field alongside `use_case` and `steps`: `"device": "desktop"`
for PC or `"device": "mobile"` for mobile. One manifest describes one device;
capture separate base and head runs for each requested pattern, keeping the
same use-case ID. Set the field from the harness's actual configured target.
It labels the capture; it does not configure a browser or resize a screenshot.
Other values, including `null`, are invalid. Omit the field for an unspecified
device; existing manifests without it remain unspecified, never inferred to
be PC from their screenshots.

## Connect DB values to the same business entity

Use the application's existing test database adapter and parameterized reads.
Read the real persisted values after the user action, not a mock response or
the object sent to the API. Check every requested field and the row count.
For example, with a repository-provided PostgreSQL test fixture:

```ts
const result = await orderDb.query(
  'SELECT id, status, amount FROM orders WHERE id = $1', [orderId]);
const actual = {
  same_order: result.rows.every(row => row.id === orderId),
  count: result.rows.length,
  status: result.rows[0]?.status ?? null,
  amount: result.rows[0]?.amount ?? null,
};
const dbEvidence = { correlation_id: orderId, actual };
await fs.writeFile('test-results/order-db.json', JSON.stringify(dbEvidence));
manifest.checkpoints.push({
  id: 'CP-002', correlation_id: orderId, actual,
  evidence: ['test-results/order-db.json'],
});
expect.soft(actual).toEqual({
  same_order: true, count: 1, status: 'pending', amount: 1200,
});
```

The attachment of a DB, API or worker checkpoint is JSON with exactly two keys,
`correlation_id` and `actual`, equal to the checkpoint's captured values. The evaluator reads and compares them; merely
attaching an arbitrary JSON file or saying `passed: true` does not establish
the result. Keep the repository's documented amount representation: if its
adapter returns decimals as strings, plan and assert the required string
representation or an explicitly specified normalization. Do not coerce an
unexpected value solely to make it match.

## Keep the recording harness out of the branch

*Every use case gets a recording spec, whether or not tests were asked for*: it
records evidence, it is not a test change. When tests were not asked for, no
criterion's `checks` cite its cases, so behaviour the repository's own tests
do not hold stays a gap.

The spec that records a use case, writes its scenario manifest and measures its
clips is never committed, and neither is a helper only it uses. Committed e2e
tests cover the behaviour with ordinary assertions and run without ffmpeg.
Write the recording spec as an untracked file where the runner finds it, name it
with `--video-spec`, pass the same path to the runner, and name each untracked
helper with a further `--video-spec`. List the committed e2e specs in the same
command, so one run holds both:

```sh
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --port web --junit playwright-report/junit.xml --collect test-results --overlay playwright.verify.config.ts --use-case UC-001 --scenario-results test-results/scenario.json --video-spec e2e/uc-001.spec.ts --video-spec e2e/uc-001-recording.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=playwright-report/junit.xml npx playwright test e2e/cart.spec.ts e2e/uc-001.spec.ts --config playwright.verify.config.ts --reporter=junit --retries=0
```

`run_capture.py` checks each file: untracked, not committed at the pinned head,
named once, unchanged while the command runs, inside the checkout. The first is
named like a spec and passed to the runner; a helper sits in the spec's directory
or below it, and none is test configuration (`package.json`, `conftest.py`, …).
They do not make the run dirty; an altered copy makes it unusable.

Every run of a use case uses the same files: copy them unchanged, at the same
paths, into the base and mutant worktrees and name them there too. A run whose
files differ from the use case's first run is refused; after correcting a spec,
start over in a new output directory with `record.py init --previous <old out>`.
Create the files after the unit run and delete them after the last run that uses
them: any run that does not name them is dirty while they exist.

## Flush evidence even when a test fails

Capture values before asserting them. Keep success and failure recordings
(`video: 'on'`, with explicit size), and close every independently created
context before saving its video. A test fixture's default context settings do
not automatically configure additional `browser.newContext()` calls.

The following JavaScript lifecycle sketch uses repository fixtures/helpers for
the business actions and build identities. `inspectFlow` records actual values
before assertions, including the read-only DB example above. `videoDuration`
must inspect the finalized media through the runner's media API or ffmpeg.
Implement them in the untracked `--video-spec` files; what they cannot reach
is a coverage gap, not permission to invent results.

```js
import { test, expect } from '@playwright/test';
import * as fs from 'node:fs/promises';

test('checkout crosses apps', async ({ browser }) => {
  await fs.mkdir('test-results', { recursive: true });
  const manifest = {
    use_case: 'UC-001', run_token: process.env.FEATURE_VERIFY_RUN_TOKEN,
    correlation_id: await allocateTestOrderId(),
    systems: await inspectRunningBuilds(), checkpoints: [],
  };
  const sessions = [];
  const captureErrors = [];
  try {
    for (const role of ['customer', 'admin']) {
      const context = await browser.newContext({
        storageState: await roleStorageState(role),
        recordVideo: { dir: 'test-results/raw', size: { width: 1280, height: 720 } },
      });
      // Keep the context even if page creation or navigation fails.
      const session = { role, context, page: null };
      sessions.push(session);
      session.page = await context.newPage();
    }
    await inspectFlow(sessions, manifest); // actions + assertions, not a result stub
  } finally {
    const closed = await Promise.allSettled(sessions.map(s => s.context.close()));
    for (const result of closed)
      if (result.status === 'rejected') captureErrors.push(String(result.reason));
    try {
      for (const session of sessions) {
        const video = session.page?.video();
        if (!video) continue;
        try {
          const path = `test-results/${session.role}.webm`;
          await video.saveAs(path);
          const end_s = await videoDuration(path);
          const id = session.role === 'customer' ? 'CP-001' : 'CP-003';
          const checkpoint = manifest.checkpoints.find(c => c.id === id);
          if (checkpoint) checkpoint.video = { path, start_s: 0, end_s };
        } catch (error) { captureErrors.push(String(error)); }
      }
    } finally {
      await fs.writeFile('test-results/scenario.json', JSON.stringify(manifest));
      await cleanupTestOrder(manifest.correlation_id); // after evidence is saved
    }
    expect.soft(captureErrors, 'recording errors').toEqual([]);
  }
});
```

If execution stops before a checkpoint, leave it absent and save the partial
manifest and available videos. Do not fill its `actual` with its expectation.
Failures remain in the record even if a later attempt succeeds. A capture
marked `UNUSABLE` or `DIRTY` does not become verified by rendering a movie.

## Pace the recordings for a viewer

The movies are made from these recordings, so *record at a pace a person can
follow*. This applies to the untracked recording specs only, never to committed
tests:

- Wait for each result with an assertion, then hold the screen for about one
  second (`page.waitForTimeout(1000)`) so the viewer sees it before it changes
- Type with `locator.pressSequentially(text, { delay: 60 })` instead of `fill`
- Scroll the asserted element into view and keep it visible at the end of the
  checkpoint's interval: the movie holds that last frame
- Start `start_s` when the screen the checkpoint concerns is shown and end
  `end_s` after its result was held; leave login and setup outside
- Use the same viewport, data and steps at base and head, so that the
  before/after movie differs only where the feature does

## Save and review each use-case video

After raw-keyframe observations and the final checks have been merged, run
these with the actual IDs of a head attempt and its base comparison, not the
example IDs:

```sh
python3 <skill>/scripts/use_case_video.py <out> UC-001 --run RUN-002  # head / After
python3 <skill>/scripts/use_case_video.py <out> UC-001 --run RUN-004  # base / Before
python3 <skill>/scripts/before_after_video.py <out> UC-001            # both, side by side
python3 <skill>/scripts/render.py <out>
python3 <skill>/scripts/contract_check.py <out>
```

Generate a review video for every use case, including failed or partial
attempts needed to explain the result, and one before/after video, which pairs
the latest complete passing head attempt with the latest usable base attempt
(`--before RUN-004 --after RUN-002` names others). A movie shows the result as it
was just before it was made, so the first one can say Partial; the dashboard and
gate give the current result. If evidence or judgments change afterwards,
generate it again before rendering and gating.

The head movie used to complete the use case must belong to a complete passing
head attempt. A movie of an incomplete attempt cannot count merely because
two different attempts passed. For each UI/admin checkpoint in the selected
movie, extract and open a raw-video keyframe whose measured `at_s` is inside
that checkpoint's `start_s`/`end_s` interval. Cite it as a `video` observation
in the checkpoint's own AC, with `state: "after"` and `matches: true`.
An estimated timestamp, a frame from another clip or a review-movie frame
cannot establish this review. Inspect each displayed assertion, not just one
representative frame for the whole use case.

For the selected base movie, review every UI/admin checkpoint the attempt
actually reached, using a measured frame inside its interval and
`state: "before"`. A matching observation or an honestly recorded mismatch
counts as a review; the normal AC mismatch rules still apply. Unreached base
checkpoints are visibly labelled gaps and need no invented frame. This
checkpoint review is required for the selected movies; the other passing
head repetition still needs complete automatic evidence but need not repeat
every manual frame observation.

Keep raw video and raw output attachments. A `review_video` is derived
presentation and never raw evidence; its captions and success cards cannot
satisfy a video observation. Review raw-video keyframes using
`reference/visual-evidence.md`, and inspect DB/output attachments as well as
their cards. If ffmpeg is absent or
generation fails, report the missing recording and the exact command;
do not substitute an HTML page, storyboard, old recording or success-only clip.

## Save the full happy-path demo

The demo a client receives is one continuous recording of the feature
working, never clips joined together. Record it in a dedicated demo run after
the use-case attempts and before their movies are made, because a later e2e run
makes the movies stale: one harness spec walks every use case's happy path in
plan order, in one session, while the whole screen is recorded.

```sh
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --junit playwright-report/junit.xml --collect test-results/demo --demo-results test-results/demo/demo.json --demo-spec e2e/demo.spec.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=playwright-report/junit.xml npx playwright test e2e/demo.spec.ts --project=chromium --reporter=junit --retries=0
python3 <skill>/scripts/demo_video.py <out>
python3 <skill>/scripts/render.py <out>
python3 <skill>/scripts/contract_check.py <out>
```

The demo spec exists only to make the video: never commit it. Write it as an
untracked file where the runner finds it, name it with `--demo-spec` and pass
the same path to the runner; name each untracked helper with a further
`--demo-spec` (also one the use-case attempts name with `--video-spec`), and
delete it after `demo_video.py` has run. The run is marked dirty for exactly
that reason and its JUnit never counts for a check; any other uncommitted file
makes `demo_video.py` refuse the run.

Record the screen, not a page. Applications and roles keep their isolated
browser contexts (each in its own headed window); the recording sees every
window the viewer would see, so moving from the customer app to
administration is one continuous shot. On a Linux runner, start a virtual
display at a fixed 1920x1080, open the headed windows on it and record that
display for the whole spec:

```sh
Xvfb :99 -screen 0 1920x1080x24 &
DISPLAY=:99 ffmpeg -nostdin -y -f x11grab -video_size 1920x1080 -framerate 30 -i :99 -c:v libx264 -preset ultrafast -crf 18 test-results/demo/screen.mp4 &
```

On a local Mac, which has no virtual display, record a real screen as
`reference/presentation.md` §Record a Mac screen for the demo says.

Start the recorder before the first action. After the last checkpoint, stop it
with SIGINT so the file is finalized; the recorders above read no stdin, so `q`
does not reach them. Measure every time on that recording's own timeline: note
the recorder's start, then take `start_s` / `end_s` for each use case and
checkpoint as seconds since then. Run the demo spec with the same synthetic
data rules as the attempts, with a fresh entity per use case, and pace it as in
[Pace the recordings for a viewer](#pace-the-recordings-for-a-viewer).

The harness writes this shape; the recorder issues `FEATURE_VERIFY_RUN_TOKEN`
and sets `FEATURE_VERIFY_DEMO=1`:

```json
{
  "run_token": "<FEATURE_VERIFY_RUN_TOKEN from this process>",
  "video": "test-results/demo/screen.mp4",
  "use_cases": [
    {"use_case": "UC-001", "correlation_id": "order-demo-1", "systems": {"shop": "shop-B", "orders": "schema-7", "admin": "admin-B"},
     "start_s": 2.0, "end_s": 41.5,
     "checkpoints": [
       {"id": "CP-001", "correlation_id": "order-demo-1", "actual": {"created": true}, "start_s": 4.1, "end_s": 12.8},
       {"id": "CP-002", "correlation_id": "order-demo-1", "actual": {"same_order": true, "count": 1, "status": "pending", "amount": 1200}, "start_s": 12.8, "end_s": 14.0},
       {"id": "CP-003", "correlation_id": "order-demo-1", "actual": {"same_order": true, "visible": true, "status": "Pending", "amount": "¥1,200"}, "start_s": 14.0, "end_s": 41.5}]}
  ]
}
```

Every planned use case appears once, in plan order, with every planned
checkpoint in order; times only move forward and each checkpoint lies inside
its use case. The recording must be a fresh file inside a `--collect`
directory. A demo run never replaces the two passing attempts per use case.

`demo_video.py` presents the latest demo run only when it is clean, at the
pinned head, its tests all passed, its systems are the planned after
revisions, and every checkpoint's `actual` equals the planned after value;
otherwise it refuses and the gate names the problem. It is a
presentation: it satisfies no observation, verdict or use-case completion.

## Interpret completeness and limits

A head use case needs every checkpoint in each of at least two complete passing
attempts, and the reviewed movies above. Mismatches and failed JUnit cases stay
failures; missing checkpoints, ambiguous selectors, unmatched entity IDs, wrong
revisions, changed attachments and stale movies prevent completion. A video of
one use case cannot satisfy another's recording requirement.

Base is a comparison against the previous implementation, where the new flow
may stop partway. Capture the actual unavailable control/error at that point
as a checkpoint with its own raw evidence, so the base attempt contains a
meaningful observation. Preserve its failed JUnit result and actual partial
evidence, show the unreachable checkpoints and produce its comparison
recording. Do not
fabricate base success or classify an expected base failure as a head failure.
The existing before-result, falsification and reviewed-media requirements still
apply; missing baseline evidence remains a visible limitation.

State the conclusion for the declared use cases, checkpoints, revisions, data
and recorded attempts. Hashes detect later changes; they do not prove which
external build served a request or that the scope covers every behavior.
