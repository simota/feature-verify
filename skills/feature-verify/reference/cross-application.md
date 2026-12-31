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
   permission flow gets its own use case and recording.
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

System kinds are `ui`, `admin`, `api`, `database` and `worker`. Every checkpoint
names one declared system and one of its use case's criteria. `test` names the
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

A head or base attempt with a scenario gap exits 3 after the run's own
diagnosis; read both lines, because a base that proves nothing still says so.
A mutant is never a use-case attempt: its scenario gap is a note, and its exit
code is that of its tests.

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
it got. The diagram shows one lane per system, screens in first-visit order
with their screenshots, transitions labelled with their step numbers and
actions, connections between systems dashed, and a return to an earlier
screen along the top. Against the other state it marks added and removed
screens and transitions, lists them, and keeps every step in a table. A
diagram covers only the recorded steps, not every path through the product;
its screenshots are evidence-grade files, but the diagram itself verifies
nothing: a bad step screenshot is shown as a gap and named by the gate, never
turned into a verdict.

The same steps give a *Data flow* view: only the hand-overs between systems
(an `api`, `db` or `job` action, or any step whose next step is on another
system), before and after, with added and removed hand-overs marked; a flow
that stays on one system is drawn as that system alone. The data model behind
them is drawn from schema snapshots (`reference/data-model.md`).

The same steps also give a *Statechart*: each screen is a state inside a
parent state for its system, with a start dot before the first step and an end
ring after the last, and each transition labelled with its action. The plan's
rules (below) mark the states that break them: *breaks* when every recorded
visit broke a rule, *may break* when only some did. The states on the shortest
recorded path to each break are outlined, and that path is listed step by
step. Each chart comes with its Mermaid `stateDiagram-v2` source for any
Mermaid viewer. Like the diagram, it shows the one recorded path and sets no
verdict.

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
- The dashboard checks each rule against the selected base and head paths of
  each device. A violation is drawn in red on the diagram, from the opening
  step to the forbidden screen, which names the rule. The rule table marks each
  rule *Fixed* (violated before, held after), *Held*, *Violated* (at head
  only), *Still violated* or *Untested* (no head path, or its `after` screen
  never appeared).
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

The dashboard and exported HTML let the reader switch between the recorded
PC, mobile and unspecified patterns. Each pattern uses only its own selected
base and head attempts, screenshots, changes, steps and data flows. A missing
before or after remains a gap for that device and is named by the gate; do not
substitute another device's capture or edit a saved manifest to relabel it.
Only recorded devices need a pair: a PC-only use case does not require a mobile
capture solely to display its diagram. Without JavaScript, every recorded
pattern remains visible.

### Save and print the diagrams

After running `scripts/render.py`, use the screen-transition HTML export link
in the dashboard's use-case section to save `screen-transitions.html`. This
single file contains every use case's before/after diagrams, changes, full step
tables and data flows for every recorded device, with missing-state and
evidence warnings. The renderer writes it on every render, with an empty state
when no use cases are planned. Screenshots and styles are embedded, so the file
can be moved and viewed offline. The feature, head/base commits and
source-record SHA-256 identify the record it presents. Embedding is limited to
8 MiB per source image and 32 MiB of image data URIs per report, counting
repeated appearances. Over-limit images show a placeholder and a size-limit
note; inspect them in the original dashboard. Screen names, actions and the
full step tables are retained. The export does not add evidence or change a
verdict.

To save one screen-transition diagram, use the link with it in the dashboard or
its button in the report. The SVG holds the whole drawing with its screenshots,
styles and a heading naming the use case, device and state, and fits the
browser window when opened. It is presentation, never evidence.

To save a PDF, use the adjacent print/PDF link: it opens the report in a new
tab and starts the browser's print dialog, where its PDF destination saves a
PDF. The report also has a print button. Printing shows every recorded device
and expands all steps, uses A4 landscape and fits each diagram to the page
width while allowing long tables to span pages.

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

The DB attachment must contain `correlation_id` and `actual` equal to the
checkpoint's captured values. The evaluator reads and compares them; merely
attaching an arbitrary JSON file or saying `passed: true` does not establish
the result. Keep the repository's documented amount representation: if its
adapter returns decimals as strings, plan and assert the required string
representation or an explicitly specified normalization. Do not coerce an
unexpected value solely to make it match.

## Keep the recording harness out of the branch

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
The files do not make the run dirty, so its results count. Their hashes
(`video_spec_sha256`) and copies (`video_spec_artifacts`) are evidence, and an
altered copy makes the run unusable.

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
Implement them in the untracked `--video-spec` files, only when tests were
requested; their absence is a coverage gap, not permission to invent results.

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
- When the change is about waiting, start `start_s` at the same action on both
  sides, such as the click: the before/after movie starts both there, at one
  speed, with every wait kept and the seconds shown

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

Generate a review video for every use case, including failed or
partial attempts needed to explain the result, and one before/after video.
Each is a silent 1920 × 1080, 30 fps MP4 whose scenes show one thing at a time:

1. **Opening (at most 9 s).** Before or After, the use case, this attempt's
   result with its count of checkpoints as expected, and the checkpoints to come.
2. **One scene per planned checkpoint, in order.** The header holds the
   description and position. Recorded footage plays between the header and a
   footer that never covers it: first what to look at (the reviewed `expected`),
   then, on the held last frame, the result and what was observed. A
   checkpoint without footage, or one not as expected, gets a table of
   Expected / Actual fields, those that differ first, with the reasons.
3. **Closing (at most 12 s).** Every checkpoint's result, those not as expected
   first, the use case's result so far, the run, commit and system revisions.

A page shows up to five fields and two reasons and counts the rest ("35 more
fields, 0 of them differing"); text too long for its place ends in "…". The
dashboard holds every field, reason, evidence ID and original recording. Values
stay typed: `false`, `0`, `null`, `""` and an absent key are distinct. A
checkpoint that was never captured says **NOT CAPTURED / 未収集**.

Pages last as long as they take to read (about 7 Japanese or 17 Latin
characters a second). Footage waits on its first frame until its caption can
have been read. An interval under 3 seconds plays at 0.75x or 0.5x, a stretch
of 2.5 seconds or more in which the picture does not change is shortened, and
an empty page before the first content is skipped; the picture names a changed
speed or shortened stretch. Everything else plays at the recorded speed.

`before_after_video.py` puts the base recording on the left and the head
recording on the right. Both start each checkpoint together and run at one
speed under their elapsed seconds; no wait is shortened, because that would
change the difference in time. The one that ends first says so and holds its
last frame. Then the criterion's `change` (or what each showed) is written
under both.
Checkpoints without footage become a before / after table with the changed
fields first; one the base never reached says so and is not called a change.
The closing page lists every checkpoint before and after. It pairs the latest
complete passing head attempt with the latest usable base attempt on the same
device; name others with `--before RUN-004 --after RUN-002`. The gate reports a
missing or stale one once both attempts exist. It sets no verdict.

The use case's result uses the shared evaluators' snapshot
immediately before generation, including the current review-video
requirements. That snapshot cannot include the movie being generated, so an
initial movie can show Partial because one of the required movies is still
missing; the dashboard and gate rendered after generation show the current
completion result. The input digest continues to track original evidence and
judgments, excluding derived movie registration; the video does not attempt
to predict or overwrite its own completion status.
If evidence or judgments change after generation, regenerate the review
video before rendering and gating.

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

Success is green, failure red, incomplete evidence yellow and missing capture
grey; every status also has a mark and text.
Braces, backslashes and control characters use visible escapes so external
text cannot become subtitle commands.

The dashboard groups recordings, checkpoints and original evidence by use
case and run. Activate a checkpoint's chapter link to seek that run's
embedded review player. Tab and Enter work as for an ordinary link; without
JavaScript, the link opens the MP4 at its timestamp. A chapter never selects
a different run or substitutes an After movie for a Before attempt. The
dashboard remains self-contained, with its existing hash-authorized script
and no external JavaScript dependency.

Chapter links require the same movie provenance and freshness checks as the
gate: the movie and its original sources belong to this run and commit, all
checkpoint evidence is present, and chapters cover the planned checkpoints
in order. A movie with invalid provenance stays visible with a regeneration
warning but supplies no chapter links; a current valid movie is preferred
over a newer invalid one. Current diagnostic movies of failed or partial
attempts remain navigable, even though completion still requires the
passing/baseline evidence and raw-frame reviews described above.

Keyframe, raw-interval and chapter links preserve the recorded time as decimal
seconds, without six-significant-digit rounding or exponent notation. Mutant
attempts remain visible as counterexamples, explicitly separate from the
Before/After labels; they do not count as successful head attempts.

### 日本語での確認手順

上記のコマンドに実際のheadとbaseのRUN IDを指定すると、AfterとBeforeのMP4と、
左に変更前・右に変更後を並べた比較動画を保存します。どれも冒頭で結果と確認項目を
示し、確認項目ごとに1場面ずつ進みます。録画の場面は「見るところ」を読んでから
再生が始まり、最後の画面で止まって、観察した内容と結果を表示します。字幕は録画に
重なりません。3秒未満の区間は0.75倍速か0.5倍速で再生し、2.5秒以上動きのない区間は
短縮し、最初の内容が出る前の空白ページは飛ばします。速度の変更と短縮は画面に表示します。

録画のない確認項目と期待どおりでない確認項目は、期待値と実測値の表で示し、
差のある項目を先に出します。1画面に出すのは5項目と理由2件までで、残りは件数を
示します。全項目、理由、証拠ID、元の録画はダッシュボードで確認できます。
`false`、`0`、`null`、空文字列、キー不存在は別の値です。未収集のCPに実測値を
埋めることはありません。

比較動画は、同じ確認項目の録画を左右同時に始め、短いほうを最後の画面で止めて
待ちます。変更前に到達していない確認項目はそう表示し、変化とは呼びません。

ダッシュボードのCPリンクは同じRUNの動画へ移動し、
キーボードでも利用できます。JavaScriptが無効でも時刻付きMP4リンクが残ります。
キーフレーム・元録画の区間・チャプターへのリンクは、記録された時刻を丸めずに
十進秒で保持します。変異版の実行は「変異版（反証）」と表示し、変更後の成功実行には数えません。
主結果とAC実効判定は生成直前の評価なので、この動画自身の保存は未反映です。
初回生成時に動画不足でPartialになる場合があります。最新の完了判定は動画生成後に
再生成したダッシュボードとゲートで確認してください。
baseで到達できなかったCPは欠落のまま、失敗したheadは失敗のまま確認します。
レビュー動画は一次証拠ではありません。元の録画、測定時刻付きキーフレーム、
DBの実測データを保ち、証拠や評価を変更した後は再生成・再描画・ゲート検証を行います。
コマンドが何も出力しなかった場合、その実行の空のコンソールログも出典に含められます。
チェックポイントの証拠、manifest、動画の空ファイルは引き続き拒否します。

## Save the full happy-path demo

The demo a client receives is one continuous recording of the feature
working, never clips joined together. Record it in a dedicated demo run after
the use-case attempts: one harness spec walks every use case's happy path in
plan order, in one session, while the whole screen is recorded.

```sh
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --junit playwright-report/junit.xml --collect test-results/demo --demo-results test-results/demo/demo.json --demo-spec e2e/demo.spec.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=playwright-report/junit.xml npx playwright test e2e/demo.spec.ts --project=chromium --reporter=junit --retries=0
python3 <skill>/scripts/demo_video.py <out>
python3 <skill>/scripts/render.py <out>
python3 <skill>/scripts/contract_check.py <out>
```

The demo spec exists only to make the video: never commit it. Write it as an
untracked file where the runner finds it (here `e2e/demo.spec.ts`, inside the
harness's `testDir`), name it with `--demo-spec` and pass the same path to the
runner, and delete it after `demo_video.py` has run. A helper written only for
the demo (pacing, window placement, recorder start and stop) is report-only
too: keep it untracked and name it with a further `--demo-spec` after the spec.
A helper the use-case attempts also use is named with `--demo-spec` here and
with `--video-spec` in those attempts; a helper the committed e2e tests import
is committed with them. `run_capture.py` checks each demo file: untracked,
never tracked or committed at the pinned head, named once, unchanged while the
command runs; the first one is named like a spec and passed to the runner. It
records their hashes in `demo_spec_sha256` and copies as `demo_spec_artifacts`,
which the demo's sources and freshness include. The run is marked dirty with
exactly that reason, so its JUnit never counts for a check; any other
uncommitted file (an unnamed helper, an edited test) names itself instead and
`demo_video.py` refuses the run.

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

On a local Mac there is no virtual display: ffmpeg's `avfoundation` device
records a real screen, so prepare that screen first. Grant the terminal (or
the IDE running the harness) *Screen & System Audio Recording* in System
Settings › Privacy & Security, then restart it; without it the recording may
lack the windows' content, so check one short test recording first.

Everything visible on the recorded screen ends up in the demo, so use a
separate desktop (Space) with only the demo windows, turn on Do Not
Disturb so no notification appears, and hide the Dock and other apps' windows.
Open the headed windows at the same position and size, filling the screen's
visible area (Playwright launch args `--window-position=0,0` and
`--window-size=` the screen's width and height in points, one window in front
at a time), and find the screen's device index:

```sh
ffmpeg -hide_banner -f avfoundation -list_devices true -i ""
ffmpeg -nostdin -y -f avfoundation -capture_cursor 1 -capture_mouse_clicks 1 -framerate 30 -pixel_format uyvy422 -i "1:none" -c:v libx264 -preset ultrafast -crf 18 -pix_fmt yuv420p test-results/demo/screen.mp4 &
```

`1:none` is `Capture screen 0` from the device list (its index varies by
machine) with no audio. On a Retina screen the recording can be larger than
the screen's size in points; check a test recording's size rather than
assuming one. `demo_video.py` scales and letterboxes any size to 1920x1080,
so record the whole screen rather than guessing a region. The menu bar stays
in the picture; to leave it out, add `-vf crop=W:H:X:Y` with the
window's area in pixels, measured on one frame of a test recording. If the
device cannot keep 30 fps it drops frames and logs a warning; record at the
screen's own rate (`-framerate 60` on a 60 Hz display) rather than leaving
gaps. Do not use the screenshot toolbar or QuickTime: the harness cannot
measure their start time, so the manifest's times could not be trusted.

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
directory. A demo run without `--demo-spec` counts as a head e2e run for its JUnit; with
one it counts for none. Either way it is never a use-case attempt and does not replace the two passing attempts per use case.

`demo_video.py` presents the latest demo run only when it is clean, at the
pinned head, its tests all passed, its systems are the planned after
revisions, and every checkpoint's `actual` equals the planned after value;
otherwise it refuses and the gate names the problem. It re-encodes the whole
recording once (1920x1080, 30 fps, H.264 High, yuv420p,
faststart, no audio) and checks that the result is as long as the recording:
nothing is cut, reordered or joined. The recording fills 1600x900 between two
bands, so the subtitles never cover it. Subtitles come from the record: the use
case playing (`1/2 UC-001: title`) at the top, the checkpoint happening at the
bottom while it happens, with the captured actual value of a database, API or
worker checkpoint. They are burned into the picture, so every player shows
them, and saved as a WebVTT `captions` artifact that the dashboard's player
uses and that can be handed to a client with the MP4. The `demo_video`
artifact records the demo run, its sources, one chapter per use case and an
input digest; a later demo run or changed evidence makes it stale. Like a
review video it is a presentation: it satisfies no observation, verdict or
use-case completion, and the dashboard shows it above the use cases with a
jump to each one.

## Interpret completeness and limits

A head use case needs every checkpoint in each of at least two complete passing
attempts and a review movie of a complete passing attempt with every UI/admin
checkpoint reviewed as above. Expected/actual mismatches and failed JUnit cases
remain failures; missing checkpoints, ambiguous selectors, unmatched entity
IDs, wrong revisions, missing or modified attachments and stale/missing review
videos prevent completion. Every in-scope criterion must be mapped to a use
case when required mode is active. A video from one use case cannot satisfy
another use case's recording requirement.

Base is a comparison against the previous implementation, where the new flow
may stop partway. Capture the actual unavailable control/error at that point
as a checkpoint with its own raw evidence, so the base attempt contains a
meaningful observation. Preserve its failed JUnit result and actual partial
evidence, show the unreachable checkpoints and produce its comparison
recording. Do not
fabricate base success or classify an expected base failure as a head failure.
The existing before-result, falsification and reviewed-media requirements still
apply; missing baseline evidence remains a visible limitation.

State the conclusion as applying to the declared use cases, checkpoints,
revisions, data and recorded attempts. The harness reports system identity
and query results; hashes detect later changes but do not independently prove
which external build served a request, that a query actually ran, or that the
planned scope covers every possible behavior. A reviewer should be able to
see every required result and every gap in the saved video, without mistaking
that scoped evidence for a guarantee about untested behavior.
