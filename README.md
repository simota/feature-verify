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
python3 $S/before_after_video.py out UC-001           # before and after side by side in one movie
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
| `run_capture.py` | Running a test command in an isolated per-capture environment; the run record, log, JUnit and fresh media. `--proof-report` keeps a proof checker's report of each theorem's statement and axioms beside its JUnit. Repeatable `--port NAME` allocates leased local ports for application/runner configuration. `--use-case` / `--scenario-results` capture a test-written scenario manifest, same-entity actual values and same-run recordings/output; `--video-spec` names the untracked spec that records them, so committed e2e tests need no ffmpeg. Every nonempty JUnit file spelling is bound to the checkout in a complete versioned snapshot, including relative paths and internal symlinks. Unbound or ambiguous paths keep the run and raw evidence but cannot count; deleting the source checkout or changing a symlink cannot change a complete captured identity. Each collected file is listed with the test case that attached it, read from the JUnit's `[[ATTACHMENT|path]]` lines (Playwright's JUnit reporter writes them). For a feature without a screen, a probe at head and base: `--level output` keeps the files it wrote, `--level perf` times repeated runs (wall, CPU, peak memory, the command's own metrics) |
| `progress.py` | `progress.html`: named phases with recorded and outstanding items, running captures with elapsed and expected time, estimated run time left, and links to the dashboard, client summary and test report with their source-record freshness. The reader controls automatic updates, manual updates and retries. Rewritten on every save of the record, by `render.py`, and by a watcher process every 5 s while `run_capture.py` runs a command (none for perf, so timings stay undisturbed); `record.py init --open` or `progress.py out --open` opens it. Counts only: the gate decides what is verified |
| `run_environment.py` | Internal helper for `run_capture.py`: unique checkout/capture namespaces, private temporary/profile directories, scoped child environment and per-user host port leases; leases outlive the command's process group and are released when capture unwinds |
| `artifact_capture.py` | Screenshots, videos or traces from a manual browser session at a clean head (or, with `--state before`, a clean base); refuses a copy of a committed picture and warns about a capture left untracked in the checkout |
| `keyframes.py` | Timestamped stills (by interval or scene change) and a contact sheet from a recorded video, so an agent can review it |
| `narrate.py` | A narrated copy of a video: its captions (what the observations saw at each cited keyframe) spoken by `say`/`espeak-ng` and muxed with them by ffmpeg; shown beside the video, never evidence |
| `use_case_video.py` | A saved, silent MP4 for one use-case attempt, one checkpoint per scene at a readable pace: what to look at, the recorded footage, then the held last frame with the observation and result; an Expected / Actual table, differing fields first, where there is no footage or the result is not as expected. Original recordings remain intact; changed source evidence or judgments make an existing review video stale |
| `before_after_video.py` | One MP4 per use case with the base recording on the left and the head recording on the right, in step at every checkpoint, and a closing before / after list. The gate reports a missing or stale one once both attempts exist |
| `video_scenes.py` | Internal helper of the movie scripts: layout, text fitting, reading time, footage pacing and encoding |
| `demo_video.py` | The client-ready happy-path demo: the demo run's one continuous recording of every use case (`run_capture.py --demo-results`), re-encoded whole at 1920x1080 H.264 (never cut or stitched), with subtitles from the record burned in and saved as WebVTT, a chapter per use case. Refused unless the demo run is a clean passing head run matching every planned after value; the gate requires a fresh one; stale after a later demo run or changed evidence |
| `flow.py` | Screen-transition diagrams for `render.py`: the `steps` a use-case test recorded become a graph per attempt (a node per screen with its screenshot, an edge per action), compared before (base) against after (head) within the same recorded device, drawn as inline SVG with one lane per system, plus a data-flow view of the hand-overs between systems, and checks the plan's `never reach` rules against each recorded path, drawing a violation's path in red (presentation only); the gate requires steps in every recorded device's base and passing head attempt |
| `statechart.py` | Statecharts of the same recorded steps for `render.py`: a state per screen inside a parent state per system, start and end pseudo-states, transitions labelled with their actions, `breaks`/`mayBreak` marks from the plan's rules, the states on the shortest path to each break and that path step by step, drawn as inline SVG and written as Mermaid `stateDiagram-v2` source (presentation only) |
| `erd.py` | ER diagrams for `render.py`: schema snapshots (`feature-verify-schema/1` JSON an output probe dumps at base and head) validated, compared table by table and drawn as inline SVG on one shared layout; the gate requires each snapshot's pair and a snapshot of every `database` system a use-case plan names |
| `render.py` | `dashboard.html` from the record: the conclusion and its scope, prioritized attention items with next steps, criteria and evidence filters, before/after image comparisons (2-up, swipe, onion skin and pixel differences), captioned videos and filmstrips, use-case evidence, runs and the evidence index. A folded "check it yourself" panel supplies the gate command and SHA-256 values; under each picture and in the evidence index, the test that attached it and its status, with a flag on an observation whose picture a test the criterion does not cite attached; the report identifies self-reviews and declared other reviewers, reviewer disagreements, why counterexamples failed, and changes since a `--previous` directory. Also writes the self-contained client `summary.html` with results, fixed-word next steps, embedded before/after pictures and performance values. Generates `screen-transitions.html` with embedded screen-transition diagrams and full steps for HTML export and printing/PDF. Also writes the test specification, test procedure and test report (`test-specification.html`, `test-procedure.html`, `test-report.html`) in a conventional, print-ready format, and `test-llm-instructions.md` for an LLM agent to re-run the same steps without the mutant runs, operate each use case's screens in the recorded order and report each item and screen step as JSON, through `testdocs.py`. The chat summary uses the selected language and lists the dashboard, summary and DEMO video's full absolute paths, with an explicit status when the DEMO is unavailable; `--markdown` writes a complete PR summary with every requirement, verdict, pending action, gate status and record digest |
| `change.py` | The comparison both reports open with: the gravest change large, before and after, and the others below it, each drawn as its evidence calls for (a cut-out, whole screens, steps, seconds, values), with what stayed the same, what no criterion mentions and how far to trust it |
| `pairing.py` | Internal helper: which elements of a before and an after picture correspond, from their layouts or, without them, from aligned rows of pixels; and which observation stands for each side, on every page and in the gate |
| `layout_probe.js` | Evaluated in the page by a capture spec: visible texts, their boxes and the capture conditions, saved beside a screenshot |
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

`use_case_video.py` produces one silent 1920 × 1080, 30 fps MP4 per selected
attempt: a short opening with the result, one scene per planned checkpoint and a
closing list of every checkpoint's result with the run, commit and system
revisions. Footage plays between a header and a footer that never cover it, says
first what to look at, then holds its last frame with the observation and the
result. A checkpoint without footage, or one not as expected, gets an
Expected / Actual table with the differing fields first.

`before_after_video.py` produces one MP4 per use case with the base recording on
the left and the head recording on the right, checkpoint by checkpoint in step,
and a closing list of what each checkpoint showed before and after. Both sides
run at one speed under their elapsed seconds, and no wait is shortened.

Pages last their reading time. Intervals under 3 seconds play at 0.75x or 0.5x,
stretches without any change are shortened and an empty opening page is skipped;
the picture names a changed speed or shortened stretch.

The movie shows the use case's result as the shared
evaluation computed it immediately before generation, without this movie, so
a first movie may show Partial while required review movies are still absent.
Re-render the dashboard and run the gate after generation for the current
completion result. Movie registration does not change its input digest, which
tracks the original evidence and judgments rather than derived presentations.

The tables distinguish `false`, `0`, `null`, `""` and a missing key. Uncaptured
checkpoints say **NOT CAPTURED / 未収集**. A page shows up to five fields and
two reasons and counts the rest; the dashboard holds all of them. Display
differences never determine or override a verdict. A mark and text accompany
green (success), red (failure), yellow (incomplete evidence) and grey (not
captured), so color is not the only cue.

The dashboard groups evidence by use case and run. A checkpoint's chapter
link seeks the corresponding embedded review player; with JavaScript
disabled, it remains a timestamped MP4 link. Use Tab and Enter to activate
links. Each attempt keeps its own review movie, and the before/after movie sits
above them: an unreached base checkpoint is a visible gap, and a failed head attempt remains failed even when another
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

冒頭で変更前・変更後の別、ユースケース、結果、確認項目を示し、確認項目ごとに
1場面ずつ進みます。録画の場面は「見るところ」を読んでから再生が始まり、最後の画面で
止まって観察した内容と結果を表示します。録画のない項目と期待どおりでない項目は、
期待値と実測値の表で差のある項目を先に示します。収まらない項目は件数を示し、全件は
ダッシュボードで確認できます。短い区間はゆっくり再生し、動きのない区間は短縮して、
どちらも画面に明記します。

`before_after_video.py` の動画は、左に変更前、右に変更後の録画を並べ、同じ確認項目を
同じ速さで同時に再生し、経過秒数を示します。待ち時間は短縮しません。最後に確認項目ごとの変更前と変更後を一覧で示します。

ユースケース全体の判定は動画生成直前の評価で、この動画自身の保存は未反映です。
初回生成時に必要なレビュー動画が未保存ならPartialになることがあります。
生成後の最新の完了判定は、再生成したダッシュボードとゲートで確認してください。

ダッシュボードのCPリンクから同じRUNの埋め込み動画へ移動できます。リンクは
キーボードでも操作でき、JavaScriptが無効でも時刻付きMP4リンクとして利用できます。
レビュー動画はBeforeとAfterで分かれ、baseで到達できないCPは未収集のまま表示されます。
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
make check    # document and frontmatter consistency, then the tests
make demo     # a verified output from a throwaway app, gated (DEMO_LANG=en)
```

The tests run in several processes (`scripts/ci/run_tests.py`; `TEST_JOBS=1` for one after another).
The tests write many small repositories; on Linux, `TMPDIR=/dev/shm make check` keeps them in memory
and takes about a tenth less time.
While editing, name the modules or classes concerned; `make check` stays the gate before a commit:

```sh
python3 scripts/ci/run_tests.py test_media.Dashboard test_summary
python3 scripts/ci/run_tests.py --shuffle 7 --durations 20   # all tests, random order, slowest listed
python3 scripts/benchmark_check.py main . --samples 5        # time `make check` of two revisions
```

Behaviour cases for the skill text itself live in `evals/cases.json`
(see `evals/README.md`); they run against a model only on request.

Benchmarks and regression replays live in the repository-root scripts directory: `benchmark*.py`,
`verify_contract_identity.py`, `check_path_snapshot_model.py` (each script's docstring and `--help`).
Removed measurement reports and study archives: `git log --diff-filter=D --stat -- docs evals/reliability`.
