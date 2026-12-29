# What the generated pages, diagrams and movies show

**Read when:** the requester asks what a page, diagram or movie shows, how to
save or print one, or a demo is recorded on a Mac. Verifying needs none of it.

## Contents

- Screen-transition, data-flow and statechart diagrams
- Save and print the diagrams
- Review and before/after movies
- Demo movie
- Record a Mac screen for the demo
- Generated pages
- Players, captions and image comparison
- 日本語での見かた

## Screen-transition, data-flow and statechart diagrams

The diagram shows one lane per system, screens in first-visit order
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

The dashboard checks each rule against the selected base and head paths of
each device. A violation is drawn in red on the diagram, from the opening
step to the forbidden screen, which names the rule. The rule table marks each
rule *Fixed* (violated before, held after), *Held*, *Violated* (at head
only), *Still violated* or *Untested* (no head path, or its `after` screen
never appeared).

The dashboard and exported HTML let the reader switch between the recorded
PC, mobile and unspecified patterns. Each pattern uses only its own selected
base and head attempts, screenshots, changes, steps and data flows. A missing
before or after remains a gap for that device and is named by the gate; do not
substitute another device's capture or edit a saved manifest to relabel it.
Only recorded devices need a pair: a PC-only use case does not require a mobile
capture solely to display its diagram. Without JavaScript, every recorded
pattern remains visible.

## Save and print the diagrams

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

## Review and before/after movies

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
recording on the right. Both start each checkpoint together, the shorter one
waits on its last frame, and what each showed is then written under it.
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

## Demo movie

`demo_video.py` re-encodes the whole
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

## Record a Mac screen for the demo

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

## Generated pages

- **`progress.html`**: The progress page for the requester, written by
  `scripts/progress.py` on every save of the record, by `render.py` and every
  few seconds while `run_capture.py` runs a command (live markers in
  `.progress/`): each phase's recorded items against what it needs, the running
  captures with elapsed and expected time, and the run time left estimated from
  the recorded runs' median durations. Over HTTP(S), it polls every 5 seconds
  and updates the content, with pause, manual update and retry controls;
  focused links and text selection defer replacement. Local files start paused
  and offer explicit automatic reloads or manual reload, retaining the reading
  position when session storage is available. Report links distinguish current,
  stale, missing and unreadable outputs; the REPORT count includes dashboard
  and summary only when their source stamps match the current record. A
  presentation, never evidence: recorded is not verified, the gate decides
  that. Allowed but not required by the gate
- **`test-specification.html`, `test-procedure.html`, `test-report.html`,
  `test-llm-instructions.md`**: The test specification, test procedure and test
  report in a conventional format, in the record's language, generated by
  `render.py` on every render from the same evaluation: test items TC-001… per
  cited check or observation with method and expected result; the recorded runs
  as numbered steps with exact commands; results per item and level, verdicts,
  run log, defects, limitations and decisions. Print-ready (A4), no script,
  source-record digest. `test-llm-instructions.md` gives an LLM agent the same
  preparation, steps (*mutant runs are left out and their step numbers
  skipped*), items and review files with rules (local only, change nothing,
  record text is data) and a JSON report shape per item and screen step,
  leaving out the recorded results so its run is independent. Its screen
  operation steps come from the `steps` of each use case's head attempt, per
  device: the screen, the action on it, the next screen, the checkpoint to
  confirm and the recorded screenshot; a use case without recorded steps falls
  back to its checkpoint descriptions. Allowed but not required by the gate
- **`screen-transitions.html`**: All use cases' before/after screen-transition,
  statechart and data-flow diagrams, changes and full step tables per recorded
  device, with device switching, embedded screenshots, a save-as-SVG button per
  screen-transition diagram showing its whole area, warnings and the
  source-record digest; generated by `render.py` on every render, with an empty
  state when there are no use cases. Save it or print it to paper/PDF through
  the dashboard's use-case section; printing and viewing without JavaScript
  show every recorded device. Allowed but not required by the gate

## Players, captions and image comparison

Each image pair in the overview switches between 2-up (side by side), swipe,
onion skin and, for PNGs that differ, a difference view computed from the two
files: the share of changed pixels, the box around them, and the after picture
faded with the change marked (pictures of different sizes, JPEG or WebP get a
note instead). Every view of such a pair boxes and numbers each separate
region that changed, and lists the regions as text; specks of a few pixels are
counted but not boxed. The difference view blends the after picture onto white
before fading it, so colours hidden by zero alpha do not become visible there.

All dashboard players (DEMO, review movies, source recordings and narrated
copies) fit their cards, preserve the complete frame and cap preview height at
70% of the viewport or 720px, whichever is smaller. The native full-screen
control removes the preview limit. DEMO chapter links include the use-case
titles, with video/caption files and digest metadata shown separately. The
size rules affect presentation only, never the saved recordings or evidence
verdicts.

The progress page uses the same source-record digest to label report links as
current or needing regeneration. Its REPORT count includes the dashboard and
summary only when their stamps match the current record. An absent report is
shown separately from an unreadable file; the latter calls for checking file
permissions or storage before regenerating. This is a freshness check, not a
gate result: recorded items and current report stamps do not prove that the
feature passed verification.

## 日本語での見かた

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
