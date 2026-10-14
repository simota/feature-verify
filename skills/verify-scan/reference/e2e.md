# E2E tests — flows, capture settings and stability

**Read when:** PLAN and RUN, for every criterion with the `e2e`, `visual` or
`video` level.

## Environment

Start the app the way the repository documents (its `dev`/`start` script,
Compose file or test server fixture) on a local port with seed or fixture
data. Never point e2e tests at a shared, staging or production URL. If the app
cannot start here, record the limitation and the exact command, and judge the
affected criteria on the remaining levels.

## Capture settings

Make the test runner produce the evidence, so each picture belongs to a test
and a run. Which path applies depends on whether the requester asked for test
changes (`SKILL.md`, *Test changes*).

### Without test changes (the default)

Tracked tests and config stay untouched. For Playwright, screenshots and
videos have no command-line switch, so add an **untracked overlay config**
next to the repository's own config (same directory, so relative paths such as
`testDir` resolve the same way). It adds no assertion and changes no tracked
file; name it with `--overlay` on every run so it is recorded and does not make
the run dirty (any other untracked, unignored file does), and delete it after
the runs. `run_capture.py` accepts only a runner-config name (`*.config.ts`,
`*.config.json`, …) as an overlay, never a test or source file:

```ts
// playwright.verify.config.ts — untracked, removed after the runs
import base from './playwright.config';
import { defineConfig } from '@playwright/test';
export default defineConfig(base, {
  use: { screenshot: 'on', video: 'on', trace: 'retain-on-failure' },
  outputDir: 'test-results', retries: 0,
});
```

`screenshot: 'on'` captures the page at the end of each test, after its
assertions. For Cypress, pass `--config video=true` and
`--reporter mocha-junit-reporter` on the command line. When the runner offers
no way to capture without a tracked change, the `visual`/`video` levels rest on
manual screenshots (`reference/visual-evidence.md`) or stay unverified with a
limitation.

### With test changes (only when asked)

Inside a test, take a named screenshot right after the assertion that
matters, named after the criterion so the review is unambiguous:
`await page.screenshot({ path: 'test-results/AC-001-total.png' })`
(Cypress: `cy.screenshot('AC-001-total')`). Capture settings can then go in
the tracked config. Commit, then `record.py init` again in a new output
directory before any run.

## Run twice

Two passing head runs are required for every e2e check; one failure in any
clean head run makes the check flaky and the criterion `Failed` for good in
this output directory — the record keeps every run. A failure caused by the
environment (the app was not up yet, a port in use) is still recorded: fix the
environment and start over in a new output directory, naming the discarded
directory in `decisions`. Do not retry until green: retries hide flakiness, so
every run has retries off and writes JUnit to the path given to `--junit`:

```sh
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --junit out/junit.xml --collect test-results --overlay playwright.verify.config.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=out/junit.xml npx playwright test --config playwright.verify.config.ts --reporter=junit --retries=0
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --junit out/junit.xml --collect test-results --overlay playwright.verify.config.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=out/junit.xml npx playwright test --config playwright.verify.config.ts --reporter=junit --retries=0
```

With test changes committed, drop `--overlay` and `--config` and keep the rest.

## What an e2e assertion must show

The assertion checks the state the criterion names (text, URL, stored record,
response), not that a page loaded. Waiting for a selector is not an assertion.
