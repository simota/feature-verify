# feature-verify

An agent skill that answers **"is this feature actually verified?"** with
evidence a reader can check: acceptance criteria derived from the request,
unit and e2e test runs executed through a recorder, proof that the new tests
fail without the feature, and screenshots and video keyframes reviewed against
expectations written in advance. Every verdict is computed from hashed
evidence, never from the agent's account of what happened.

```
SCOPE ─► PLAN ─► RUN ─► FALSIFY ─► OBSERVE ─► JUDGE ─► REPORT
 AC-001   map     unit ×1  base/mutant  screenshots  computed   verification.json
 levels   tests   e2e ×2   runs must    keyframes    verdicts   ├─ evidence/
 pins     gaps    JUnit    go red       reviewed     gate       └─ dashboard.html
```

Before trusting this README, run `make demo`: it verifies a throwaway app with
the same scripts, renders its dashboard and client summary, runs the gate and
prints the record's SHA-256 with the commands to check it yourself.
Open **Test documents** on the dashboard to choose the specification, procedure
or report. Each cover links directly to that document's main task: test items,
execution steps or the conclusion. The document navigation keeps the current
document marked and links to the other two documents and the dashboard.
**Contents** opens the chapter list, and each chapter links back to it.

Design rationale: `docs/design.md` (Japanese).

## Install

Requires the Python 3.9+ standard library and `git` 2.30+ on POSIX systems (Linux/macOS).
The recorder uses `fcntl` locks and process groups. `ffmpeg` is needed for
keyframes, narration (which also needs `say` or `espeak-ng`) and use-case
review videos. The latter need libx264, libass/subtitle support and fonts for
the report's text. Media processing has bounded timeouts (`--timeout`).

```sh
make link                 # symlink into every installed host's skills dir
make link AGENT=claude    # one host only
make link PROJECT="/path/to/project"  # this project's .claude/skills
make link SKILLS_DIR="/path/to/skills" # one literal skills directory
make status
make unlink
```

`PROJECT` and `SKILLS_DIR` accept paths with spaces and quotes. `SKILLS_DIR`
takes precedence over `PROJECT`; both overrides ignore `AGENT`. Use the same
override with `status` or `unlink`. Existing directories and links to another
checkout are preserved.

Then invoke `feature-verify` (or `/feature-verify`).

## Scripts

Run from the source repository's root (the skill itself cites them as `scripts/...`):

```sh
S=skills/feature-verify/scripts
python3 $S/record.py init out --feature "cart total" --repo ../app --head HEAD --base main --require-use-cases
# Merge criteria and immutable use_cases plans before scenario capture (see cross-application.md).
python3 $S/run_capture.py out --level unit --label head --junit .pytest-out/junit.xml -- pytest --junitxml=.pytest-out/junit.xml  # a path ../app ignores
# e2e: see skills/feature-verify/reference/e2e.md (overlay config, --reporter=junit, --retries=0, ignored paths)
python3 $S/keyframes.py out ART-012 --scene 0.02  # or --every 0.5; adds a contact sheet
python3 $S/record.py merge out scratch/frag-001.json --dry-run  # refused or accepted as a merge would be; writes nothing
python3 $S/record.py merge out scratch/frag-001.json
python3 $S/narrate.py out ART-012                 # after the last observations: spoken captions
python3 $S/use_case_video.py out UC-001 --run RUN-002  # selected head attempt (After)
python3 $S/use_case_video.py out UC-001 --run RUN-004  # selected base attempt (Before); use its actual ID
python3 $S/run_capture.py out --level e2e --label head --junit playwright-report/junit.xml --collect test-results/demo \
  --demo-results test-results/demo/demo.json -- npx playwright test demo.spec.ts  # one continuous recording
python3 $S/demo_video.py out                          # client-ready demo with subtitles
python3 $S/render.py out
python3 $S/contract_check.py out      # 0 ok, 1 lists each violation, 2 unreadable input
python3 $S/contract_check.py out --json > gate.json  # the same result as one feature-verify-gate/1 object, for CI
```

Before starting a captured command, the recorder checks that the output root
and each evidence directory that invocation may use can accept a short write.
A known obstruction is refused with exit code 2 before the test runs; existing
evidence remains intact. This check cannot prevent storage failures or path
changes that occur after execution starts. Optional progress diagnostics do not
decide whether a completed record save or captured run succeeded.

| Script | Owns |
|---|---|
| `record.py` | Creating the record, pinning commits and optional required-use-case mode (`--previous <old out>` pins the output directory a new one replaces, with its record's SHA-256 and verdicts); merging criteria and immutable use-case plans. Every merge prints its effect: each criterion whose verdict it moves (`Unverified → Partial`, with each level's status) and the gate violations it adds and resolves; `merge --dry-run` checks a fragment and prints that effect without writing, and statement or expectation text that would leak internal detail into the client summary is refused while it can still be reworded |
| `diff_profile.py` | The diff profile `record.py init --profile auto` pins when the requester asks for a lighter check: each file `git diff <base> <head>` lists classified by fixed rules (screens, config and dependencies, schema, tests, documents, styles, logic; unknown files count as screens), and the output-wide requirements those surfaces need (use cases, the output's before/after screenshot and video, a schema snapshot pair). `contract_check.py` classifies the pinned files again and compares them with `git diff` |
| `run_capture.py` | Running a test command in an isolated per-capture environment; the run record, log, JUnit and fresh media. `--proof-report` keeps a proof checker's report of each theorem's statement and axioms beside its JUnit. Repeatable `--port NAME` allocates leased local ports for application/runner configuration. `--use-case` / `--scenario-results` capture a test-written scenario manifest, same-entity actual values and same-run recordings/output. Every nonempty JUnit file spelling is bound to the checkout in a complete versioned snapshot, including relative paths and internal symlinks. Unbound or ambiguous paths keep the run and raw evidence but cannot count; deleting the source checkout or changing a symlink cannot change a complete captured identity. Each collected file is listed with the test case that attached it, read from the JUnit's `[[ATTACHMENT|path]]` lines (Playwright's JUnit reporter writes them). For a feature without a screen, a probe at head and base: `--level output` keeps the files it wrote, `--level perf` times repeated runs (wall, CPU, peak memory, the command's own metrics) |
| `progress.py` | `progress.html`: named phases with recorded and outstanding items, running captures with elapsed and expected time, estimated run time left, and links to the dashboard, client summary and test report with their source-record freshness. The reader controls automatic updates, manual updates and retries. Rewritten on every save of the record, by `render.py`, and by a watcher process every 5 s while `run_capture.py` runs a command (none for perf, so timings stay undisturbed); `record.py init --open` or `progress.py out --open` opens it. Counts only: the gate decides what is verified |
| `run_environment.py` | Internal helper for `run_capture.py`: unique checkout/capture namespaces, private temporary/profile directories, scoped child environment and per-user host port leases; leases outlive the command's process group and are released when capture unwinds |
| `artifact_capture.py` | Screenshots, videos or traces from a manual browser session at a clean head (or, with `--state before`, a clean base); refuses a copy of a committed picture and warns about a capture left untracked in the checkout |
| `keyframes.py` | Timestamped stills (by interval or scene change) and a contact sheet from a recorded video, so an agent can review it |
| `narrate.py` | A narrated copy of a video: its captions (what the observations saw at each cited keyframe) spoken by `say`/`espeak-ng` and muxed with them by ffmpeg; shown beside the video, never evidence |
| `use_case_video.py` | A saved, silent MP4 for one use-case attempt: results first, every ordered checkpoint, typed side-by-side Expected / Actual comparisons, full source intervals, and a final result/provenance summary. Cards wrap and paginate without omitting values, and their duration follows their reading load. Original recordings remain intact; changed source evidence or judgments make an existing review video stale |
| `demo_video.py` | The client-ready happy-path demo: the demo run's one continuous recording of every use case (`run_capture.py --demo-results`), re-encoded whole at 1920x1080 H.264 (never cut or stitched), with subtitles from the record burned in and saved as WebVTT, a chapter per use case. Refused unless the demo run is a clean passing head run matching every planned after value; the gate requires a fresh one; stale after a later demo run or changed evidence |
| `flow.py` | Screen-transition diagrams for `render.py`: the `steps` a use-case test recorded become a graph per attempt (a node per screen with its screenshot, an edge per action), compared before (base) against after (head) within the same recorded device, drawn as inline SVG with one lane per system, plus a data-flow view of the hand-overs between systems, and checks the plan's `never reach` rules against each recorded path, drawing a violation's path in red (presentation only); the gate requires steps in every recorded device's base and passing head attempt |
| `statechart.py` | Statecharts of the same recorded steps for `render.py`: a state per screen inside a parent state per system, start and end pseudo-states, transitions labelled with their actions, `breaks`/`mayBreak` marks from the plan's rules, the states on the shortest path to each break and that path step by step, drawn as inline SVG and written as Mermaid `stateDiagram-v2` source (presentation only) |
| `erd.py` | ER diagrams for `render.py`: schema snapshots (`feature-verify-schema/1` JSON an output probe dumps at base and head) validated, compared table by table and drawn as inline SVG on one shared layout; the gate requires each snapshot's pair and a snapshot of every `database` system a use-case plan names |
| `render.py` | `dashboard.html` from the record: the conclusion and its scope, prioritized attention items with next steps, criteria and evidence filters, before/after image comparisons (2-up, swipe, onion skin and pixel differences), captioned videos and filmstrips, use-case evidence, runs and the evidence index. A folded "check it yourself" panel supplies the gate command and SHA-256 values; under each picture and in the evidence index, the test that attached it and its status, with a flag on an observation whose picture a test the criterion does not cite attached; the report identifies self-reviews and declared other reviewers, reviewer disagreements, why counterexamples failed, and changes since a `--previous` directory. Also writes the self-contained client `summary.html` with results, fixed-word next steps, embedded before/after pictures and performance values. Generates `screen-transitions.html` with embedded screen-transition diagrams and full steps for HTML export and printing/PDF. Also writes the test specification, test procedure and test report (`test-specification.html`, `test-procedure.html`, `test-report.html`) in a conventional, print-ready format, and `test-llm-instructions.md` for an LLM agent to re-run the same steps, operate each use case's screens in the recorded order and report each item and screen step as JSON, through `testdocs.py`. The chat summary uses the selected language and lists the dashboard, summary and DEMO video's full absolute paths, with an explicit status when the DEMO is unavailable; `--markdown` writes a complete PR summary with every requirement, verdict, pending action, gate status and record digest |
| `review_packet.py` | An independent review: `pack` gives another reviewer a criterion's cited screenshots and keyframes with their expected text only (no observations, verdict or assessor); `pack-criteria` gives one the source texts and the criteria's statements only, to find requirements the criteria miss or weaken, each quoted verbatim from a source; `fold` checks the copies against the record and writes their answers as a fragment for `record.py merge` (observations, or decisions for a criteria review) |
| `contract_check.py` | The gate: integrity, a diff profile no lighter than its files, freshness, falsification, stability, verdict ceilings, a perf budget against base, reviewed output before and after, at least one reviewed screenshot and one reviewed video in every output (unless the diff profile waives them), each before and after the change, and a before (base) result for every criterion's tests. Required use cases additionally need complete same-run checkpoints and current per-case review videos at head and base, and a current happy-path demo once every use case passes. The text `summary.html` shows a client (feature, statements, picture observations) must not carry a local path, cited test name, run or artifact ID or the assessor the record knows. `--json` prints the result as one `feature-verify-gate/1` object (pass/fail, the judged record's SHA-256, every criterion's declared, computed and effective verdict with its level statuses, and the violations) for CI or a reviewer's tooling |

The progress page checks for updates every 5 seconds over HTTP(S), replacing
the progress content without reloading the page. **Pause automatic updates**,
**Update now** and **Retry update** control that process. A focused report link
or a text selection keeps an incoming update pending; a failed request keeps
the displayed content and stops polling until a retry. The pause setting is
kept for the same output location in the current browser tab.

Opening the page as a local file requires a full reload to update it, so
automatic reloads start paused with an explanation. Use **Reload the page**
or **Start automatic reloads**. Automatic reloads wait during interaction,
text selection and while the tab is hidden, and restore the reading position.
If browser session storage is unavailable, automatic reloads stay paused and
manual reload remains available. Without JavaScript, the saved progress and a
reload link remain readable.

Progress links distinguish reports matching the current record from outputs
needing regeneration, files not generated yet and files that cannot be read.
The REPORT phase counts the dashboard and summary as rendered only when their
source stamps match the current record's SHA-256. That establishes freshness,
not a passing verdict or evidence integrity; complete records still need the
reports and gate result to determine what was verified.

The conclusion is limited to the declared acceptance criteria and recorded builds.
When every criterion is out of scope, the reports say so without claiming that a
feature was verified; failed criteria, changed evidence and open gate issues
still take priority. The client summary derives its next steps from structured
verification states and never copies internal notes, commands or test names.

The final chat report always names all five deliverables: the dashboard,
client summary, test specification, test report and DEMO video. The artifact
list resolves HTML paths against the output directory and uses the registered `demo_video` artifact's actual
path, preserving spaces and non-ASCII characters. An absent DEMO keeps its
entry with a capture/generation step instead of an invented filename; a stale,
missing or damaged saved video is explicitly marked for regeneration or as
unavailable. These handoff paths are separate from the client summary's
content, which continues to exclude internal paths.

The Markdown report includes successful and out-of-scope requirements as well
as pending work, and preserves record text literally, including HTML-like text
and Markdown punctuation. With `--markdown`, stdout contains only the report;
file-generation notices and the full artifact-path list go to stderr, so
redirecting stdout produces a document ready to paste into a PR without local
output paths. The final chat handoff includes that artifact list separately.

Both HTML reports provide section navigation and a keyboard skip link to the
main content. The dashboard shows the number of criteria matching its filters
and a reset control. Search, filters and sorting for the criteria and evidence
indexes are retained while the same tab displays the same source record, when
browser session storage is available. Table headings cycle through ascending,
descending and recorded order; the **Sort by** selector exposes the same
choices. Reset clears that index's filters and restores recorded order.
Following a criterion link reveals its details even when the current filter
would hide it. Closing an image viewer returns to its opener and reading
position. The client summary links each result to its rendered image
comparisons and performance rows, with links back to that criterion's result.
These links retain missing-evidence notices and do not change any verdict.
The reports remain readable without JavaScript.

Both HTML reports use a 16px reading size, clearly separated headings and cards,
and wrap long names, paths, requirements and observations instead of truncating
them. All dashboard videos, including the happy-path DEMO, stay inside their
cards and fit within 70% of the viewport height (up to 720px), with the complete
frame visible. The native full-screen control removes that preview size limit.
DEMO chapter links show each use case's title separately from video, caption and
digest metadata. On small screens, the dashboard keeps its expand, collapse,
theme and print controls available and stacks before/after panes. At 1000px
and below, its **Jump to** selector includes every report section and criterion.
At 720px and below, the dashboard's criteria, evidence and run tables become
labelled cards; sorting remains available through the selector. The client
summary's result and performance tables and the test documents' data tables
also retain each value's column label when presented as cards. Wide tables
scroll inside named, keyboard-accessible regions where needed.
Printing the dashboard uses the light palette, expands folded evidence and
removes scroll-only limits from tables and text previews; the reader's expanded
sections are restored after printing. Text preview truncation limits still apply.

For screen transitions alone, `render.py` writes `screen-transitions.html`
alongside the dashboard on every render, with an empty state when there are no
use cases. When use cases are present, the HTML export link in the dashboard's
use-case section saves them all in one file; the print/PDF link opens that report
in a new tab and starts the browser's print dialog. Choose the browser's PDF
destination to save a PDF. The export embeds its screenshots and styles for
offline sharing, and retains before/after diagrams, changes, full step tables, data flows and
missing-evidence notes, with the feature, commits and source-record SHA-256.

Each recorded screen-transition diagram also has its own "Save this diagram as
SVG" button in that report (the dashboard links to it from every diagram): the
single file holds the whole drawing with its screenshots, styles and a heading
naming the use case, device and state, and fits the browser window when opened.

To record PC and mobile patterns, have the test harness write the optional
top-level `device` field in its scenario manifest as `desktop` or `mobile`,
using separate captures at base and head for each requested device. The dashboard
and exported HTML let the reader switch between the recorded patterns; diagrams,
changes, step tables and data flows compare only the same device. Existing
manifests without `device` remain unspecified, never assumed to be PC. A missing
before or after capture is shown for that device and cannot be filled by another
pattern. Without JavaScript, and when printing, all recorded patterns are visible.

Image embedding is limited to 8 MiB per source image and 32 MiB of image data URIs
per report, counting repeated appearances. Over-limit images show a placeholder
and a size-limit note; view those images in the original dashboard. Screen names,
actions and every step remain in the export. Printing uses the light palette and
A4 landscape, fits diagrams to the page width and lets long step tables continue
across pages.

## Cross-application use cases and saved videos

The skill initializes with `--require-use-cases`; old records and direct CLI
calls without that option remain readable. See
`skills/feature-verify/reference/cross-application.md` for plan/manifest examples,
separate customer/admin contexts, read-only DB assertions, failure recording
and commands.

Plan a business flow once, then verify every participating system in the same
attempt: customer app → persisted DB values → administration app → final user
state. Each `UC-001` plan fixes its systems and before/after revisions, ordered
checkpoints, exact JSON expectations and JUnit test identities before execution.
The running harness records the actual values and one business-entity
correlation ID, along with the recordings and DB/output attachments. The
recorder binds these to the same run and hashes the saved files.

Every required use case needs two complete passing head attempts and its own
saved review videos, after and before the change. A partial base flow shows
where the old implementation stops. A missing DB check, a different order in
the admin screen, a skipped test or a missing/stale video prevents completion;
results from separate attempts cannot be combined into an apparent success.
The head movie used for completion must itself come from a complete passing
attempt, with every UI/admin checkpoint reviewed through a raw-video keyframe
inside that checkpoint's measured time range. The base movie similarly keeps
reviews of the checkpoints it reached and labels the remaining gaps.

`use_case_video.py` produces one silent 1280 × 720, 24 fps MP4 per selected
attempt. The opening summary identifies the use case, Before/base or
After/head, run, systems, checkpoint counts and recorded results before the
details. Each planned checkpoint then has its ID/name, position, system,
acceptance criterion, status and source evidence, followed by a side-by-side
Expected / Actual comparison and its complete recorded video interval when
one exists. The ending lists checkpoint and AC results, failures and gaps,
run/commit/correlation identities and the input digest.

The movie shows the main result and AC effective verdicts as the shared
evaluation computed them immediately before generation, without this movie, so
a first movie may show Partial while required review movies are still absent.
Re-render the dashboard and run the gate after generation for the current
completion result. Movie registration does not change its input digest, which
tracks the original evidence and judgments rather than derived presentations.

The comparison aligns nested JSON fields and array positions, highlights
differences and distinguishes `false`, `0`, `null`, `""` and a missing key.
Uncaptured checkpoints say **NOT CAPTURED / 未収集**. Long values and text are
wrapped and paginated without ellipses; card timing grows with the amount to
read. Display differences never determine or override a verdict. Status text
accompanies green (success), red (failure), yellow (incomplete evidence) and
grey (not captured), so color is not the only cue. Recorded intervals retain
their planned `start_s` / `end_s` and playback speed; annotations use a separate
bottom band, two lines at a time, instead of covering the source application's UI.

The dashboard groups evidence by use case and run. A checkpoint's chapter
link seeks the corresponding embedded review player; with JavaScript
disabled, it remains a timestamped MP4 link. Use Tab and Enter to activate
links. Before and After remain separate movies: an unreached base checkpoint
is a visible gap, and a failed head attempt remains failed even when another
attempt passes.

Raw videos, images and output remain available beside the movie. A generated
`review_video` is a presentation of the captured evidence, not independent
proof or a replacement for reviewing raw keyframes. Its conclusion is scoped
to the declared use cases, checkpoints and recorded builds. SHA-256 checks,
run ownership and the input digest still reject changed sources and stale
movies; regenerate after evidence or judgments change.
Generation that cannot preserve the full content or produce a decodable movie
fails without registering a successful artifact.

### レビュー動画の見方

冒頭でユースケース、Before（base）/ After（head）、対象RUN・システム、全CPの
件数、各ACの本文と記録済みの判定を確認できます。続いて全CPを計画順に、確認する
内容（説明・AC本文・期待値）、実際の画面（元映像の指定区間を通常速度で再生し、
説明は下部余白に2行ずつ）、期待値/実測値の横並び比較、実際の結果と判定・理由の
順で表示します。
証拠IDなどの来歴は全CPの後にまとめます。
ネスト・配列・値の型を保ち、不一致やキー欠落、未収集を文字と色で区別します。
長い値は省略せずページ分割し、情報量に応じた表示時間を確保します。最後にCP・ACの判定、不足・失敗、RUN・コミット・照合ID・入力
ダイジェストを確認できます。

主結果とAC実効判定は動画生成直前の評価で、この動画自身の保存は未反映です。
初回生成時に必要なレビュー動画が未保存ならPartialになることがあります。
生成後の最新の完了判定は、再生成したダッシュボードとゲートで確認してください。

ダッシュボードのCPリンクから同じRUNの埋め込み動画へ移動できます。リンクは
キーボードでも操作でき、JavaScriptが無効でも時刻付きMP4リンクとして利用できます。
BeforeとAfterは別動画で、baseで到達できないCPは未収集のまま表示されます。
判定の情報源は `verification.json` であり、比較表示が成功判定を追加することは
ありません。動画はレビュー用の派生成果物なので、元動画・キーフレーム・DBの
実測証拠も確認してください。証拠や評価を更新したら動画を再生成します。

## UI initial values and states

For UI changes, verification starts with the untouched screen as well as its
later interactions. Inventory the affected components and their callers,
derive expectations from the request/spec, and map each independent state to
an acceptance criterion before reading tests. The checklist covers:

- initial input values, selections, tabs/filters and enabled/disabled,
  visible/expanded, loading and validation states;
- omitted inputs versus valid `false`, `0`, empty strings or `null`, partial
  data, and documented precedence between defaults, props, server data, URL
  state and saved preferences;
- fresh mount, pending/resolved/failed data loading, restoration,
  reset/reopen/remount and switching records where relevant.

Tests must assert the actual initial state before interaction can repair it;
a filled form, a placeholder or a screenshot taken only after submission does
not prove defaults. Missing assertions and unspecified defaults remain explicit
gaps or decisions. See `skills/feature-verify/reference/ui-state.md` for the workflow.

The gate does not check this coverage; the agent derives and reviews it. Initial UI time is separate from before/after revisions;
unchanged base/head screenshots still have the existing visual-evidence limit.

## Parallel verification environments

Separate clones and Git worktrees can run verification concurrently, including
directories with the same name or at the same commit. Each `run_capture.py`
invocation provides a unique `FEATURE_VERIFY_NAMESPACE`, `COMPOSE_PROJECT_NAME`,
temporary workspace and browser-profile directory to its command. Request
ports with repeatable options such as `--port web --port api`; the child then
receives `FEATURE_VERIFY_PORT_WEB` / `FEATURE_VERIFY_URL_WEB` and the equivalent API
variables. Allocations are leased across feature-verify processes on the host
until the capture ends, independently of each checkout's `TMPDIR`.

If the default `/tmp` storage is unavailable, set `FEATURE_VERIFY_STATE_DIR` to
an existing writable directory outside all checkouts. Every concurrent capture
on the same host/user must use the same setting: it is the common parent for
runtime directories and the port-lease registry, not a per-checkout directory.

Connect application settings and test clients to these values: arbitrary
`PORT`, database URLs, Redis keys, fixed Compose container/volume names and
absolute test URLs are not automatically rewritten. Set Playwright's
`reuseExistingServer: false`, start services inside the captured command, and
clean up only that capture's resources. A port claimed by an unrelated process
must fail startup rather than redirect tests to an existing server. The run's
`environment` metadata records its allocation for diagnosis.

Allocate a unique external scratch root for each verification and put its
report, fragments and head/base/mutant worktrees in separate children. The
same checkout remains serialized to protect fixed JUnit/media paths; use
separate worktrees for simultaneous captures. Perf warmups and repetitions in
one capture share its environment, while successive captures get fresh ones.
Runtime temp/profile directories are removed afterward, so evidence still goes
to the checkout's ignored paths before the recorder copies it into the report.

See `skills/feature-verify/reference/parallel-execution.md` for the environment
variables, Playwright wiring, Compose/data isolation and teardown workflow.

## Evidence integrity and limits

Every cited check and observation must satisfy its level; one passing item
cannot hide another missing or weak item. Repeated and counterexample runs
must finish normally, have intact run-owned logs and JUnit, and agree with the
captured XML. Counterexamples must use the same level and test identity.
Ambiguous test names are not evidence; prefer a unique qualified selector.

Expectations, statements, sources and a recorded `meta.assessor` are immutable after their first merge,
levels can only grow, and a check or observation that shows a failure cannot be
dropped. Correcting an expectation requires a new output directory. This
prevents clearing observations and retroactively rewriting what was expected.
Missing or changed artifacts also prevent deleting or editing existing evidence
citations until their integrity is restored; new citations and explanations can
still be added.

Fixed performance budgets compare numbers in the same exact decimal domain as
the evaluator. A large integer and float that Python considers equal cannot
silently replace different limits; equal decimal values such as `1` and `1.0`
still match. Proof reports keep literal text, comments and layout-sensitive
forms exact. Ordinary plain Lean printer wrapping remains supported; other
checker names require identical statement text. This audits the captured text,
not arbitrary Lean syntax or a wrapper's honesty (see the proof reference).

Hashes detect changed evidence relative to the record; they are not signatures
or an independent attestation. A party that can edit both the record and the
files can fabricate a self-consistent bundle. Use a trusted local or disposable
environment. The recorder does not prove that an app served the pinned build,
that a failure had the right cause, or that a human/agent actually reviewed an
image. Those remain explicit review obligations. It also cannot detect changes
that a test makes and restores between the before/after checkout checks, nor
files hidden inside a directory marked as a tool's cache (`CACHEDIR.TAG`,
`pyvenv.cfg`, `node_modules`) or ignored by the repository: a workspace prepared
that way is outside what the record can prove.
Detached processes or external services require separate lifecycle management.
Cross-application system revisions and DB results are reported by the test
harness, not independently attested by the recorder. Use the repository's
real read-only assertions and inspect the captured values; a complete review
video establishes the recorded scope, not untested behavior.

## Development

```sh
make test     # offline tests: a throwaway git repo and a fake suite, no browser
make check    # tests plus document and frontmatter consistency
make demo     # a verified output from a throwaway app, gated (DEMO_LANG=en)
```

Behaviour cases for the skill text itself live in `evals/cases.json`
(see `evals/README.md`); they run against a model only on request.

### Contract identity regression campaign

The [2026-12-04 integrity report](docs/integrity-20261204.md) records the fixed
baseline, two counterexamples, generated properties, bounded merge sequences,
compatibility checks and measured costs. The same new test code can audit the
old runtime and the corrected runtime:

```sh
python3 scripts/verify_contract_identity.py --scripts /absolute/path/to/base/skills/feature-verify/scripts --expect vulnerable --out /absolute/path/to/evidence/base
python3 scripts/verify_contract_identity.py --scripts /absolute/path/to/updated/skills/feature-verify/scripts --expect protected --out /absolute/path/to/evidence/updated
```

Run the updated checkout's script for both commands; each output directory must
be new. It saves captured evidence, source hashes, seeded generator parameters,
counterexample results and the unittest log. `--expect vulnerable` requires
the old implementation to reproduce both mistakes and fail the new properties;
it does not call those failures a successful verification. The proof fixture
tests report auditing, without claiming to execute a Lean kernel.

For isolated budget and proof-check costs, run
`python3 scripts/benchmark_contract_identity.py --scripts /absolute/path/to/revision/skills/feature-verify/scripts`.
Keep `--samples 7 --batch 200 --metrics 50` identical and run revisions
sequentially without other tests. Compare input digests and the valid controls'
result digests. The two invalid workloads intentionally change acceptance to
refusal, so their result digests differ. Wall and CPU samples and separately
measured Python allocation peaks cover initialized helpers only, excluding
capture, evidence I/O and rendering.

### Performance measurements

The [2026-11-04 optimization report](docs/performance-20261104.md) records the
comparison conditions, accepted changes, rejected candidates and verification
limits. Synthetic timings are not application response-time guarantees.

Most benchmarks below compare two revisions the same way: run the same script
for both revisions, keep the workload options identical, run the commands
sequentially without other tests, and compare the digests named for the
benchmark before interpreting medians and individual samples. This applies as
written to the evaluation, perf, scenario, artifact-registration, base-copy,
video-track, image, PNG-filter and demo-subtitle benchmarks; the perf, scenario,
artifact-registration, base-copy, video-track and PNG-filter benchmarks use the
new checkout's script for both. The others state their own steps.

Run `python3 scripts/benchmark.py` to measure evidence evaluation with 1,000
JUnit cases in each of three captured runs and 50 proof checks, plus equality
and display-diff comparisons of two 1280×720 pictures. It uses only Python's
standard library and Git, creates disposable local evidence, and prints JSON
with all five timing samples and their medians. Setup and capture are excluded
from the timings; evaluation still validates the record, hashes every artifact
and reparses captured JUnit on every sample. Image equality is measured with
both empty and populated decode caches; display differences use populated caches.
The operating system's file cache is not cleared. These are synthetic
workloads, not estimates of application test, browser, or video-encoding time.

To compare revisions, pass
`--scripts /absolute/path/to/checkout/skills/feature-verify/scripts` for each, keep
the machine as well as `--cases`, `--checks`, and `--samples` identical, and
check that both `evaluation_digest` and `image_diff_digest` match.

Case lookup uses an index local to each evaluation, with additional memory
proportional to the matching requested selectors and cases with a selected
name and class. Every case is scanned for selector matches; only these identity
candidates need path normalization. Candidates include uncited repeats and base
runs even when their raw paths or project spellings differ. No
verification results or evidence-integrity checks are cached across evaluations.

For sparse and dense JUnit citations, run `python3 scripts/benchmark_case_index.py`.
It captures three runs with 3,000 cases each, then measures 50 citations and a
control citing every case. Checks are distributed over at most 50 criteria.
Use one absolute `--fixture` directory for both
revisions so the captured files, commits, timestamps and input record are identical:

```sh
python3 scripts/benchmark_case_index.py --fixture /absolute/path/to/case-fixture \
  --cases 3000 --checks 50 --samples 7 \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/cases-before.json
python3 scripts/benchmark_case_index.py --fixture /absolute/path/to/case-fixture \
  --cases 3000 --checks 50 --samples 7 \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/cases-after.json
```

Run the same new benchmark script sequentially for both revisions without other
tests running. Compare `record_digest` and each scenario's `input_digest`,
`check_digest` and `evaluation_digest` before interpreting the medians and samples.
`index_and_checks` measures index construction and check evaluation after evidence
validation; `evaluation` also includes record validation, all artifact hashes and
JUnit reparsing on every sample. Both exclude record loading, fixture capture and
rendering. `case_identity_calls` is counted separately, outside the timers. The
fixture is generated only once and can be reused with different citation counts;
changing `--cases` requires a new fixture directory.

For budgeted performance checks, run `python3 scripts/benchmark_perf.py`.
The main synthetic workload evaluates 50 checks of one probe, with 20 head
and 20 base runs, 10 samples per run and three metrics including a derived
quotient. Two smaller controls preserve known regressions when another run
uses a different machine or omits a metric. The timings cover the performance
comparison helper only; they exclude capture, record validation, evidence
hashing and rendering.

```sh
python3 scripts/benchmark_perf.py --checks 50 --runs 20 --repetitions 10 --samples 5 \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/perf-before.json
python3 scripts/benchmark_perf.py --checks 50 --runs 20 --repetitions 10 --samples 5 \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/perf-after.json
```

Compare each scenario's input and result digests. `--runs` sets the number of head runs and the number of base runs in the main
workload; `--repetitions` sets samples per run, while `--samples` sets timing
repetitions.

A fully comparable metric reuses its pooled comparison instead of repeating
the same statistics in the per-machine regression search. Mixed machines or
missing metric values still trigger that search, preserving any failure proved
by a comparable subset. Each later check evaluates its samples again.

For the scenario and report paths, run `python3 scripts/benchmark_scenarios.py`.
Its default workload captures three scenario runs with 1,000 JUnit cases and 50
API checkpoints each, plus a before/after pair of schema snapshots with 100
tables, 20 columns and 20 foreign keys per table. It measures complete evidence
evaluation (including loading the record), rendering both HTML pages, and schema
validation separately. The synthetic scenario intentionally omits reviewed
videos and remains Partial; the benchmark checks that both head attempts and the base
attempt retain valid evidence. Capture and digest comparisons are outside the
timed sections.

To compare revisions against exactly the same evidence, keep the same absolute
`--fixture` directory:

```sh
python3 scripts/benchmark_scenarios.py --fixture /absolute/path/to/scenario-fixture \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/before.json
python3 scripts/benchmark_scenarios.py --fixture /absolute/path/to/scenario-fixture \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/after.json
```

The first command creates the fixture; later commands reuse it without changing
its record. Keep `--cases`, `--checkpoints`, `--tables` and `--samples` identical,
and compare `record_digest`, `evaluation_digest`, `dashboard_digest`,
`summary_digest`, `gate_digest` and `schema_digest`. A fixture with different settings
or a changed record is rejected. Without `--fixture`, temporary evidence is removed
after the run.

Checkpoint selectors are indexed once per scenario evaluation, retaining ambiguity
when multiple JUnit cases match. During one render, the gate, navigation and ER
diagrams share one schema read, and the use-case results are evaluated once for
both verdict ceilings and display. Every later evaluation or render verifies the
evidence again.

To include test execution and evidence capture, run
`python3 scripts/benchmark_capture.py` with a shared absolute fixture directory:

```sh
python3 scripts/benchmark_capture.py --fixture /absolute/path/to/capture-fixture \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/before.json
python3 scripts/benchmark_capture.py --fixture /absolute/path/to/capture-fixture \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/after.json
```

Use the same new benchmark script for both revisions. The timed operation includes
the synthetic test subprocess, Git checks, fresh-file capture, attachment
registration, hashing, locking and record persistence. Record initialization and
verification are outside the timer. The benchmark checks saved scenario evidence
against its plan and manifest, and compares a digest of stable result fields;
generated run tokens are verified through their evidence bindings. Keep `--cases`,
`--checkpoints` and `--samples` identical. CPU totals include the parent and its
completed children. Allocation measurements run separately from ordinary timing.
The reported RSS covers the entire worker lifetime, including setup and validation;
use `--memory-samples 0` in fresh workers over an existing fixture for untraced RSS.

For how soon a unit or e2e capture notices that its test command ended, run
`python3 scripts/benchmark_wait.py`. It runs short commands (`true`, a bare
Python start, 30 ms and 200 ms sleeps, a shell with a background child) through
`run_capture.execute` 40 times each and prints the mean, P50, P95, P99 and
maximum wall time, the recorder's own CPU time per call and its peak RSS, plus
one 0.3 s timeout. The command's own run time is inside every sample, so only
the difference between revisions is the recorder's overhead.

```sh
python3 scripts/benchmark_wait.py --scripts /absolute/path/to/base/skills/feature-verify/scripts
python3 scripts/benchmark_wait.py --scripts /absolute/path/to/updated/skills/feature-verify/scripts
```

On Linux the capture waits on a pidfd, which becomes readable the moment the
command exits; elsewhere, without `os.pidfd_open`, or for a timeout `poll(2)`
cannot take (non-finite, negative or over about 24 days), it uses
`Popen.wait(timeout)`, whose polling sleeps grow to 50 ms. The timeout bound,
exit codes and process-group handling are the same on both paths.

For batches of captured evidence files, run
`python3 scripts/benchmark_artifact_registration.py`. The default workload registers
2,000 small log files while preserving three orphan files left by an interrupted
writer. `--existing` adds previously registered artifacts outside the timer. The
timings include ID allocation, exclusive file creation, copying and SHA-256 hashing;
they exclude fixture setup, record locking/saving, cleanup and integrity assertions.

```sh
python3 scripts/benchmark_artifact_registration.py --artifacts 2000 --samples 5 \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/registration-before.json
python3 scripts/benchmark_artifact_registration.py --artifacts 2000 --samples 5 \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/registration-after.json
```

Compare `input_digest` and `artifacts_digest`. The result digest covers artifact IDs, paths, kinds,
sizes and hashes; timestamps and absolute source paths are omitted. Every copied
file is checked again outside the timer.

Capture, manual media and keyframe batches share an ID allocator only within their
locked registration transaction. It finds the maximum recorded artifact ID once,
then advances after successful registrations. Changes from nested or direct
registrations, rollback, or a failed copy refresh that record index. Every candidate
ID is still checked against the evidence directories, so interrupted captures and
other new orphan files remain protected independently of directory timestamp
precision. Exclusive creation, symlink rejection, file hashes and rollback still
apply to every registration. No allocation state is written into the record or
reused by a later transaction.

For base runs that copy many test files from head, run
`python3 scripts/benchmark_base_copies.py`. It creates two real Git fixtures with
1,000 distinct head blobs each: conventionally named test copies, and changed
sources identified by a JUnit basename report. Both measure the matching-copy
checks and separately confirm that an altered last file is rejected and accepted
again after restoration. Fixture setup, copying, checkout/index snapshots and
digest checks are outside the measured sections.

```sh
python3 scripts/benchmark_base_copies.py --files 1000 --samples 5 \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/copies-before.json
python3 scripts/benchmark_base_copies.py --files 1000 --samples 5 \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/copies-after.json
```

Keep `--files` and `--samples` identical and compare each fixture's
`input_digest`, `accepted_digest` and `result_digest`. The operating system's
file cache is not cleared.

Copy checks read raw blobs through one Git batch process per check, using pinned
object IDs so filenames never enter the batch protocol. Each blob is consumed
before requesting the next, keeping memory proportional to one file. The checks
still compare actual bytes, allow only the pinned head's checkout conversion
when raw bytes differ, and enforce regular-file and executable-bit requirements.
Each later check opens a fresh reader and rereads the working copies.

For complete reports that repeat image comparisons, run
`python3 scripts/benchmark_report_images.py`. It captures synthetic e2e results and
1280×720 before/after screenshots, then measures both HTML pages for 12 criteria
sharing one image pair. Add `--unique-pairs` for a control with a separate pair per
criterion. The fixture omits reviewed video evidence, so its missing-evidence
gate messages and the criteria's verification results are included in the
equivalence checks.

```sh
python3 scripts/benchmark_report_images.py --fixture /absolute/path/to/report-image-fixture \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/report-images-before.json
python3 scripts/benchmark_report_images.py --fixture /absolute/path/to/report-image-fixture \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/report-images-after.json
```

Run the same new script sequentially with identical workload options and the same
absolute fixture directory. Compare the record, evaluation, gate, dashboard and
summary digests before interpreting timings. Capture and digest comparisons are
outside the timer; evidence validation and both HTML writes remain inside it.
The operating system's file cache is not cleared.

Within one report's comparison section, repeated ordered image pairs reuse their
pixel differences and encoded difference image. This cache has a separate 16 MiB
budget, including its retained keys and result metadata; oversized entries are
not retained. Criterion-specific viewer IDs, captions and markup are regenerated.
The cache is discarded after the section is rendered, so the next report still
checks every file and cannot reuse an earlier report's evidence validation.

For isolated report citation and base-test source checks, run
`python3 scripts/benchmark_report_indexes.py`. The default synthetic inputs contain
3,000 JUnit cases, 150 citations with two selector spellings each, and 3,000
artifacts with direct and derived citations. A separate real Git fixture measures
both rejection of a changed test source from base and acceptance of its exact
head copy, with many cases sharing the same file. Setup and digest checks are
outside the timed sections.

Run the same script for both revisions with `--scripts` pointing to each checkout,
keep `--cases`, `--citations`, `--artifacts` and `--samples` identical, and compare
all `*_digest` values before comparing timings. These helper timings exclude
complete capture, evidence validation and full-page rendering; use the scenario
benchmark above to measure the complete report. Citation indexes are local to
one render and retain citation order and duplicate-case behavior. Base-test path
lookups are shared only within one check; later checks resolve paths again and
still compare each reported source against the pinned head.

For PNG decoding and the report's difference view, run
`python3 scripts/benchmark_images.py`. Its four synthetic 1280×720 image pairs
cover changes across the whole image, small separate patches, visible alpha
changes alongside invisible colour changes, and indexed palettes. It measures
decoding both images with an empty decode cache, then comparison, composite PNG
generation and `render.pixel_diff` HTML fragments with populated decode caches.
The HTML timing covers one difference view, not a complete verification report.

Use the same script for both revisions:

```sh
python3 scripts/benchmark_images.py \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/images-before.json
python3 scripts/benchmark_images.py \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/images-after.json
```

Keep `--width`, `--height` and `--samples` identical and compare each case's
`input_sha256`, `decoded_sha256`, `comparison_sha256`, `composite_sha256` and
`html_sha256`. Fixture generation, cache preparation and digest
checks are outside the measured sections; the operating system's file cache is
not cleared. Both images must fit in the bounded decode cache for warm timings.

Image comparisons count visible differences a row at a time, group adjacent
changed cells once, and draw contiguous changed or translucent spans in bulk.
Palette and greyscale transparency conversion uses fixed-size byte tables.
These operations preserve the decoded evidence, pixel counts, region geometry
and generated PNG/HTML content; PNG integrity checks and decode/cache limits
remain in place.

To include PNG scanline reconstruction, run
`python3 scripts/benchmark_png_filters.py`. It uses an independent scalar encoder
to create screen-like and noisy 1280×720 RGBA pairs with each of the five PNG
filters and a mix of filters. In addition to the image benchmark's timings and
digests, it measures `render.pixel_diff` with an empty decode cache, so decoding
cost is included in that difference-view timing. Decoded pixels must match the
original fixture bytes, and cold and warm HTML fragments must be identical.

```sh
python3 scripts/benchmark_png_filters.py \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts > /absolute/path/to/filters-before.json
python3 scripts/benchmark_png_filters.py \
  --scripts /absolute/path/to/updated/skills/feature-verify/scripts > /absolute/path/to/filters-after.json
```

Keep `--width`, `--height`, `--samples`, `--patterns` and `--filters` identical
and compare all of the image benchmark's digest fields. The
`--patterns screen noise` and `--filters none sub up average paeth mixed`
defaults include unchanged paths as controls.

Sub and Up filters reconstruct bytes in blocks of at most 4,096 bytes, using
integer operations without carries between channels. Small rows retain scalar
reconstruction. Paeth reuses the preceding row when its residuals are all zero,
or reduces to Sub after a zero row; other Paeth rows retain the general predictor.
The block size bounds temporary integers independently of image width, and the
existing PNG validation, decode and cache budgets still apply.

For video-caption and narration lookup, run
`python3 scripts/benchmark_video_tracks.py`. The default synthetic record contains
200 videos with 20 keyframes each, repeated observations, contact sheets, uncited
videos, and current, stale and broken narrations. It measures `video_tracks`
alone; fixture construction and input/output digest checks are outside the timer.

```sh
python3 scripts/benchmark_video_tracks.py --videos 200 --frames 20 --samples 7 \
  --scripts /absolute/path/to/base/skills/feature-verify/scripts
python3 scripts/benchmark_video_tracks.py --videos 200 --frames 20 --samples 7 \
  --scripts /absolute/path/to/head/skills/feature-verify/scripts
```

Compare `input_digest` and `video_tracks_digest`. Caption indexes live
only for one call, so later renders still use updated observations, evidence
integrity results and narration metadata.

For demo subtitle generation, run `python3 scripts/benchmark_demo_cues.py`.
It covers small, normal and large checkpoint timelines, including simultaneous
checkpoints, and compares cues, ASS and WebVTT digests. Its timings cover cue
generation, excluding fixture preparation, output checks and video encoding.
Compare its input and output digests.
Allocation measurements are separate from wall and CPU samples.

For data-flow diagrams, run `python3 scripts/benchmark_flow.py`. The default
workloads include zero and one transition, and 5, 50 and 199 transitions with
short and long labels. It verifies the complete SVG and that all nodes and
transitions remain present. `--batch` can reduce timer noise for small diagrams;
with a batch greater than one, the reported percentiles describe a batch, not
one render. Compare the same parameters and output digests with each revision's
`--scripts`; these measurements exclude full report generation and browser work.

For capture-time JUnit path binding, run `python3 scripts/benchmark_junit_paths.py`.
The default inputs contain 1,000 distinct internal files, 1,000 cases sharing one
file, and a boundary control with absolute/relative paths, parent traversal,
symlinks and virtual paths. Use the same absolute `--fixture` for both revisions,
the same `--cases` and `--samples`, and each revision's `--scripts`. It records
wall/CPU samples and separate Python allocation peaks for path capture and
identity construction. The new recorder validates more paths than legacy
capture, so differing snapshot digests describe added validation work; these
measurements are not a claim of equivalent-work speedup. Complete capture can
be measured with [benchmark_capture.py](scripts/benchmark_capture.py).

The evidence-integrity investigation, fixed goals, reproductions, generated
tests and finite snapshot model are documented in
`docs/evidence-integrity-20261204-plan.md` and `docs/evidence-integrity-20261204.md`.
