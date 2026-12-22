# Parallel execution — separate verification environments

**Read when:** SCOPE and PLAN for every verification, before starting a local
service, and when another clone, worktree or verification may run concurrently.

## Contents

- [Separate the verification workspace](#separate-the-verification-workspace)
- [Environment provided to each command](#environment-provided-to-each-command)
- [Wire the application and browser to the same port](#wire-the-application-and-browser-to-the-same-port)
- [Isolate data and external processes](#isolate-data-and-external-processes)

## Separate the verification workspace

Create a unique scratch root outside every checkout under test. Put the report,
fragments and head/base/mutant worktrees in separate children of that root.
Never derive the root only from the repository name, branch or commit: two
clones can have all three in common. For example, with an absolute parent that
already exists outside the checkouts:

```sh
scan_parent=/absolute/path/outside-checkouts
scan_scratch=$(mktemp -d "$scan_parent/feature-verify.XXXXXXXX")
scan_out="$scan_scratch/report"
python3 <skill>/scripts/record.py init "$scan_out" --repo <repo> --head <head> --base <base> --feature "<feature>" --require-use-cases --lang en --assessor "<host> (<model>)"
git -C <repo> worktree add --detach "$scan_scratch/base" <base>
```

Here `<scratch>` in other references means this invocation's unique root.
A replacement report still uses `record.py init --previous <old out>`.

Different clones and worktrees can run concurrently. Captures in the **same
checkout remain serialized** by its Git-directory lock, because the runner may
write fixed JUnit and media paths. Do not bypass that lock; use another worktree
when parallel commands must run against the same revision. Record writes keep
their separate output-directory lock.

Keep the report for the final handoff; remove only this invocation's worktrees
with `git worktree remove` after their last capture.

## Environment provided to each command

`scripts/run_capture.py` automatically creates a new environment for each
capture, including unit, e2e, output, perf, base, mutant and demo runs. It passes
these variables to the command and its children:

| Variable | Use |
|---|---|
| `FEATURE_VERIFY_NAMESPACE` | Unique identifier for this capture: canonical checkout identity plus random suffix; use it in DB/schema, cache, queue and fixture names |
| `FEATURE_VERIFY_CHECKOUT_ID` | Identity derived from the canonical checkout path; distinct for separate clones/worktrees, even with the same directory name |
| `COMPOSE_PROJECT_NAME` | This capture's namespace, separating ordinary Compose containers, networks and named volumes |
| `FEATURE_VERIFY_RUNTIME_DIR` | Private temporary workspace for runtime files |
| `TMPDIR`, `TMP`, `TEMP` | Private temporary directory inside that workspace |
| `FEATURE_VERIFY_BROWSER_PROFILE_DIR` | Private directory to pass explicitly to a persistent browser context, if one is needed |
| `FEATURE_VERIFY_HOST` | `127.0.0.1`, the interface used for allocated ports |
| `FEATURE_VERIFY_PORT_WEB` | Local port requested with `--port web`; repeat the option for other services |
| `FEATURE_VERIFY_URL_WEB` | `http://127.0.0.1:<allocated port>` for that service |

These values exist **inside the captured command**, not in the calling shell.
Read them in the runner/config/fixture, or expand them in a shell launched after
`--`. The recorder does not rewrite arbitrary `PORT`, `DATABASE_URL`, Redis or
application settings. An application that keeps its fixed settings still shares
those resources: connect every service and client before running it. Manual
browser captures outside `run_capture.py` need their own isolated service and
browser setup using the same rules; they do not inherit this environment.

Port names start with an ASCII letter and contain at most 32 ASCII letters,
digits or underscores. They are normalized to uppercase; duplicate names after
normalization are refused. For example, `--port web --port api` supplies both
`FEATURE_VERIFY_PORT_WEB` / `FEATURE_VERIFY_URL_WEB` and
`FEATURE_VERIFY_PORT_API` / `FEATURE_VERIFY_URL_API`.

Every capture gets fresh names and runtime directories, even when it uses the
same checkout and report as the preceding run; perf warmups and measured
repetitions within one capture share its environment. Seed each new capture's
own data; do not rely on state left by a previous head or base attempt. Tests
with parallel workers must also distinguish worker/test names inside the
capture's namespace when they mutate the same database or cache.

Write JUnit, screenshots, recordings, scenario manifests and outputs to the
repository's ignored paths as usual; `--collect` must remain inside the
checkout. The recorder copies them into the report's `evidence/` before
returning. Runtime directories are removed after the capture unwinds. The
run's `environment` metadata records the assigned namespace and ports for
diagnosis, not proof that the application used them.

The default runtime and lease-registry parent is `/tmp`. When that location is
unavailable, set `FEATURE_VERIFY_STATE_DIR` in the calling environment to an
existing writable directory outside all checkouts. Every concurrent capture
on the same host and user must use the same parent, including captures launched
from different shells or clones. A per-run or per-checkout setting would split
the lease registry and lose coordination. `TMPDIR` may still differ between
callers; it never selects the lease registry.

## Wire the application and browser to the same port

Request each listening service explicitly. For a repository whose `npm run dev`
starts Vite, the Playwright overlay can use its strict-port option:

```ts
import base from './playwright.config';
import { defineConfig } from '@playwright/test';

const port = process.env.FEATURE_VERIFY_PORT_WEB;
const url = process.env.FEATURE_VERIFY_URL_WEB;
if (!port || !url) throw new Error('Run with run_capture.py --port web');

export default defineConfig(base, {
  webServer: {
    command: `npm run dev -- --host 127.0.0.1 --port ${port} --strictPort`,
    url,
    reuseExistingServer: false,
  },
  use: { baseURL: url },
});
```

Adapt the command to the repository's actual server, retain its required
environment and capture settings, and make an occupied port fail startup rather
than silently selecting another one. For multiple servers, configure every
entry in `webServer`, each client URL and every project-level `use.baseURL`;
absolute URLs in tests must follow the same assigned origins. Merge this with
the capture overlay in `reference/e2e.md`; only one overlay is allowed.

Start the app through the captured runner's server fixture. Do not connect to a
server another directory started, and set `reuseExistingServer: false`
explicitly: a successful response from an existing server does not establish
that the pinned checkout was tested. Where the repository already exposes a
health/identity response, check its expected namespace or revision before the
flow as well as waiting for HTTP readiness, because an HTTP 200 alone does not
identify the serving checkout. Adding an endpoint or test assertion still
follows the skill's test-change authorization.

After merging the use-case plan, capture one attempt with the corresponding
service allocation, then capture the complete flow again for stability:

```sh
python3 <skill>/scripts/run_capture.py <out> --level e2e --label head --port web --junit playwright-report/junit.xml --collect test-results --use-case UC-001 --scenario-results test-results/scenario.json --video-spec e2e/uc-001.spec.ts --overlay playwright.verify.config.ts -- env PLAYWRIGHT_JUNIT_OUTPUT_NAME=playwright-report/junit.xml npx playwright test e2e/uc-001.spec.ts --config playwright.verify.config.ts --reporter=junit --retries=0
```

## Isolate data and external processes

Use existing environment settings or a permitted temporary overlay. If isolation
requires changing tracked application code, configuration, tests or fixtures,
follow the skill's existing change-authorization rules; without authorization,
report the blocked level and the required setup as a limitation.

Create the test database/schema and fixture data under `FEATURE_VERIFY_NAMESPACE`,
and point both the application and the assertion/probe connection at it. Apply
the namespace to Redis keys, queues and other mutable services too. Never reuse
a shared development database just because its process is local.

For Compose, keep `COMPOSE_PROJECT_NAME` from the recorder. Do not override it
with a fixed `-p` argument. Remove fixed `container_name` values, or derive them
from the namespace. External volumes/networks, explicit volume `name` values
and shared host bind mounts are not isolated by the project name; replace them
with per-capture resources. Publish only the ports requested by `--port`, on
`127.0.0.1`, and pass those same ports to clients. A database reachable only on
the capture's private Compose network needs no published host port.

Use separate browser contexts for roles; pass
`FEATURE_VERIFY_BROWSER_PROFILE_DIR` when a persistent profile is needed, with
role/worker subdirectories for concurrent contexts. Do not point it at the
user's normal browser profile.

The captured harness owns startup and teardown. Use its `finally`/cleanup hook
to stop only its own services and remove only its own data; a shell wrapper can
trap exit/interrupt and run `docker compose -p "$COMPOSE_PROJECT_NAME" down
--volumes`. This cleanup must run while the command is still alive: the recorder
stops the command's process group on timeout/interruption, but cannot clean up a
detached Docker service or a database automatically. Do not leave detached
services behind, use broad `pkill`, stop other projects or prune shared volumes.

A process outside feature-verify can claim a port between allocation and server
startup. Treat such a bind failure as a failed run; never reuse the other
server or silently fall back to a fixed URL. Investigate the recorded failure
and follow the fresh output-directory rule in `reference/e2e.md`.

Ports are checked for availability and leased across cooperating feature-verify
processes for the capture's lifetime, using a shared per-user host registry
independent of checkout and `TMPDIR`. The lease files remain in place after
unlocking; do not delete the registry while captures run. The direct command
inherits lease descriptors, so a surviving command can retain its reservation
after the recorder is killed abruptly. This is not a guarantee for detached
processes or descendants that close the descriptors. Normal teardown stops the
command's process group before releasing runtime resources; abrupt termination
may leave temporary files or detached services that require cleanup of that
invocation's resources only.
