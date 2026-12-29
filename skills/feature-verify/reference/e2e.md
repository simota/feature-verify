# E2E tests — flows, capture settings and stability

**Read when:** PLAN and RUN, for every criterion with the `e2e`, `visual` or
`video` level.

## Use-case scope

Use `reference/cross-application.md` to plan each business flow and record it
with `--use-case` and `--scenario-results`; in required-use-case mode every e2e
capture needs both. Select one use case per invocation and repeat the whole
flow twice at head. A successful test of the customer app does not cover a
missing DB assertion or administration display check.
The harness writes its actual values and recorder-issued run token, closes
all role-specific contexts, and saves both passing and failing recordings.
Referenced attachments and videos must be fresh files inside the directories
passed to `--collect`, using paths relative to `--cwd`.

## What an e2e assertion must show

The assertion checks the state the criterion names (text, URL, stored record,
response), not that a page loaded. Waiting for a selector is not an assertion.

## Initial display and lifecycle

For UI criteria, apply `reference/ui-state.md` at these observation points:

- Enter with an isolated context and explicit URL, authentication and fixture
  state. A fresh-entry case has no saved form values, stale query parameters
  or application cache that could supply the expected default. Preserve the
  authentication required by the criterion rather than blindly clearing all
  storage. Test restoration separately with known saved values, including
  conflicts between sources only when their precedence is specified.
- After navigation or opening the component, assert actual input values,
  selected options, checked/expanded states, enabled/disabled controls and
  error visibility as specified, before filling, choosing or toggling them.
  Inspect values and semantic states, not just placeholder text or CSS.
- For data-driven defaults, control the response with the repository's
  existing deferred fixture or request interception: hold it pending, assert
  the pending UI, then resolve or reject it and assert the settled UI. A fixed
  sleep or a retrying assertion that only waits for the final value misses
  incorrect initial states. Cover late responses overwriting a user's edit
  only when that interaction is in scope and its expected outcome is defined.
- Change the value, then exercise the specified reset, clear, reopen, reload
  or navigation path and assert whether values reset or persist. Reset to a
  default and restoration of saved input are different contracts; do not
  assume every path should clear the form.

These are test-mapping requirements, not authorization to change tests or
fixtures. If existing tests skip a required observation point and test changes
were not requested, report that gap and the affected criterion's limitation.

## Environment

Start the app the way the repository documents (its `dev`/`start` script,
Compose file or test server fixture), inside the captured command and in the
isolated environment described in `reference/parallel-execution.md`. Never
point e2e tests at a shared, staging or production URL. If the app cannot
start here, record the limitation and the exact command, and judge the
affected criteria on the remaining levels.

Request each listening service with `--port NAME`; wire the application's port
and the runner's URL to the corresponding `FEATURE_VERIFY_PORT_NAME` and
`FEATURE_VERIFY_URL_NAME`. Seed this capture's own database and fixture namespace.
`run_capture.py` still sets `CI=1`, but CI alone does not isolate server ports,
Compose resources or application data.

When the Playwright config has a `webServer`, let Playwright start the app and
set `reuseExistingServer: false` explicitly. Do not start a separate server
before capture or connect to one left by another checkout. A port conflict must
fail startup, not fall back to a fixed origin or another available port.

Run from the directory that holds the runner's config (`--cwd` when it is not
`meta.repo`, as in a monorepo): Playwright resolves `outputDir` and the JUnit
output name against the config's directory, so `--junit` and `--collect` are
written relative to it too.

## Output paths

`--junit` and `--collect` point at paths the repository's own `.gitignore`
already ignores, never inside the output directory. Check with
`git check-ignore -v <path>`; its first column must be a `.gitignore` in the
repository. Global ignores and `.git/info/exclude` do not count. Anything else
the run writes is an untracked file that makes the run dirty; operating-system
and editor files (`.DS_Store`, `.idea/`) are the only exception. The Playwright
template ignores `/test-results/` and `/playwright-report/`, so the commands
below write there.

Keep every `--collect` directory inside the checkout, with no symlink in the
directory or any of its parents. The recorder checks the path before execution
and again when collecting results: replacing a parent with a symlink cannot
borrow recent files from another location as this run's evidence. An invalid
collection path is not traversed; the recorder keeps the executed run's log and
JUnit and records the collection problem.

For an explicitly named JUnit, output or metrics file, keep its resolved parent
location stable during execution (during each repetition for metrics). A stable
parent symlink is allowed for these file options, but retargeting it cannot turn
an older file into fresh evidence. The source file itself must be regular, never
a symlink. Dot segments such as a new directory followed by `..` do not hide an
existing result from the pre-run snapshot. Scenario manifests keep their stricter
canonical path requirement, checked again after execution.

## Capture settings

Make the test runner produce the evidence, so each picture belongs to a test
and a run. Which path applies depends on whether the requester asked for test
changes (`reference/run-contract.md`, *Test changes*).

### Without test changes (the default)

Tracked tests and config stay untouched. For Playwright, screenshots and
videos have no command-line switch, so add an **untracked overlay config**
next to the repository's own config (same directory, so relative paths such as
`testDir` resolve the same way). It adds no assertion. Rules `run_capture.py`
enforces:

- one overlay per run, named like a runner config (`*.config.ts`,
  `*.config.json`, …), never a test or source file
- named with `--overlay` and loaded by the command itself (`--config <path>`),
  so the exemption covers what the run actually reads
- recorded with its hash and copied into the evidence

Run the unit suite first: while the overlay exists, every other run sees an
untracked file and is dirty. Create the overlay just before the e2e runs and
delete it after the last run that uses it; the base or mutant run in FALSIFY
copies it too (or copy it back from the run's `overlay_artifact`).

This example assumes one Vite server whose `dev` script accepts `--host`,
`--port` and `--strictPort`. Adapt the startup command to the repository and
preserve any required options; for multiple servers/projects, wire every
origin as described in `reference/parallel-execution.md`.

```ts
// playwright.verify.config.ts — untracked, created before the e2e runs, removed after
import base from './playwright.config';
import { defineConfig } from '@playwright/test';
const port = process.env.FEATURE_VERIFY_PORT_WEB;
const url = process.env.FEATURE_VERIFY_URL_WEB;
if (!port || !url) throw new Error('Run with run_capture.py --port web');
export default defineConfig(base, {
  webServer: { command: `npm run dev -- --host 127.0.0.1 --port ${port} --strictPort`,
               url, reuseExistingServer: false },
  use: { baseURL: url, screenshot: 'on', trace: 'retain-on-failure',
         video: { mode: 'on', size: base.use?.viewport ?? { width: 1280, height: 720 } } },
  outputDir: 'test-results', retries: 0,
});
```

`screenshot: 'on'` captures the page at the end of each test, after its
assertions. Playwright records video at a reduced size unless `size` is set;
the setting above keeps keyframes at the viewport's size. With the JUnit
reporter, each case also names the files it attached (`[[ATTACHMENT|…]]` in
its `system-out`), so the capture listing and the dashboard say which test
took each picture (`reference/visual-evidence.md` *Which test took a
picture*); keep that reporter's attachment output on.

An end-of-test screenshot after editing cannot show the original defaults.
For initial-state criteria, use an existing initial-only test or usable video
keyframes, a manual initial capture, or (when changes were requested) a named
screenshot immediately after the initial assertions and before editing.
An overlay still adds no assertions; missing initial assertions remain a gap.

For multiple contexts created explicitly by tests, set `recordVideo` and its
size on each context; a test fixture's `use.video` option alone does not apply
to arbitrary `browser.newContext()` calls. Close every context in `finally`
before saving its `page.video()`. Keep failures as well as successful attempts
and flush the scenario manifest even if a business assertion fails. Missing
instrumentation requires an authorized test change or remains a named gap.

For Cypress, `--config video=true` needs no file change, but a JUnit reporter
does unless the repository already has one installed (`mocha-junit-reporter`):
without it there is no JUnit, so the e2e level stays unverified with a
limitation rather than a package change. When the runner offers no way to
capture without a tracked change, the `visual`/`video` levels rest on manual
screenshots (`reference/visual-evidence.md`) or stay unverified with a
limitation.

### With test changes (only when asked)

Inside a test, take a named screenshot right after the assertion that
matters, named after the criterion so the review is unambiguous:
`await page.screenshot({ path: 'test-results/AC-001-total.png' })`
(Cypress: `cy.screenshot('AC-001-total')`). Commit, then `record.py init` again
in a new output directory before any run.

Committed e2e tests run without ffmpeg, in the repository's own CI as well. Keep
every recording setting (`video`, `recordVideo`), scenario manifest and ffmpeg
call out of the committed tests, their helpers and the tracked config. Video
settings stay in the untracked overlay; the spec that records a use case and
writes its manifest is an untracked file named with `--video-spec`
(`reference/cross-application.md` *Keep the recording harness out of the
branch*). Before asking to commit, run the new tests once on the tracked config
with no ffmpeg on `PATH`; that trial is not a capture and is never evidence.

## Run twice

Two passing head runs are required for every e2e check. Do not retry until
green: retries hide flakiness, so every run has retries off and writes JUnit to
the path given to `--junit`.

```sh
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --port web --junit playwright-report/junit.xml --collect test-results --overlay playwright.verify.config.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=playwright-report/junit.xml npx playwright test --config playwright.verify.config.ts --reporter=junit --retries=0
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --port web --junit playwright-report/junit.xml --collect test-results --overlay playwright.verify.config.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=playwright-report/junit.xml npx playwright test --config playwright.verify.config.ts --reporter=junit --retries=0
```

With test changes committed, keep `--overlay` and `--config`: the overlay still holds
the video settings.

`run_capture.py` prints `DIRTY (<reason>)` when a head run will not count; fix
the reason before the second run.

One failure in any clean head run makes the check flaky and the criterion
`Failed` for good in this output directory; the record keeps every run. A
failure caused by the environment (the app was not up yet, a port in use) is
still recorded: fix the environment and start over in a new output directory
initialized with `record.py init --previous <discarded directory>`, and say
why in `decisions`.

A check cites one head run; the gate finds the other head runs of the same
test itself and requires every one to pass. Cite a case as
`<classname>::<name>` as the JUnit file names it (Playwright's classname is the
spec file). With several projects (`chromium`, `firefox`, …), each case
appears once per project; then, and only then, cite it with the project first
(`chromium::cart.spec.ts::total`), or run one project with `--project`.
