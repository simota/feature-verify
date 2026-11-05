# Screenshots and video — capturing and reviewing what a user sees

**Read when:** PLAN, to record each criterion's `expected` text (after and
before); RUN, for the before captures; OBSERVE, for every criterion with the
`visual` or `video` level.

## Always included

Every output carries at least one screenshot and one video, each reviewed in
an observation (the video through a keyframe extracted from it). The gate
reports `no reviewed visual evidence` / `no reviewed video evidence` otherwise.
A browser tool's or the operating system's screen recording of the head build,
registered with `artifact_capture.py --kind video`, is the fallback when no
e2e run records one.

This bundle-wide minimum does not satisfy per-use-case recording requirements.
Follow `reference/cross-application.md` to retain each scenario's own raw
recordings and generate a review video for its head and base attempts. The
review movie must show all planned checkpoints, including DB/output values
that are not browser pixels, and any failure or missing step. Keep role and
application transitions visible; unrelated footage cannot fill a gap.

## Which test took a picture

A run's capture listing names, for each collected file, the test case that
attached it, when the JUnit says so:
`ART-006 screenshot …/test-results/cart-total/test-finished-1.png <- test cart.spec.ts::total (passed)`.
Playwright's JUnit reporter writes a `[[ATTACHMENT|path]]` line into the case's
`system-out` for every screenshot, video and trace it attached; any harness
that prints the same line (the Jenkins JUnit Attachments convention) is read
the same way. A relative path resolves against the JUnit file's directory,
then the run's `--cwd`, and must name a file that same run collected; anything
else links nothing.

Cite, for a criterion, pictures its own cited test attached: the same test's
picture from a base run is its before picture. The dashboard shows the
attaching test and its status under each picture and in the evidence index,
and flags an observation whose picture was attached only by tests the
criterion does not cite (`Attached by a test this criterion does not cite`), and
a before/after pair whose pictures different tests attached (`The before and
after pictures were attached by different tests`).
The link is read from the hashed JUnit and is never evidence by itself: no
level or verdict changes with it, and the client summary never names a test.
A picture with no attaching test (a manual capture, a runner that does not
write the line) is cited as before.

## Before and after

Every picture comes as a pair: the app after the change (at `meta.head`) and
before it (at `meta.base`). A `visual` or `video` level is `ok` only when it
cites a reviewed observation of each; without the before one it is `weak`
(`no before visual at the pinned base to compare with`), and the gate reports
`no reviewed before visual evidence` / `no reviewed before video evidence`.

- Sources of a before picture, in order: media an e2e `base` run wrote
  (`run_capture.py --label base --collect`, `reference/falsification.md`), then
  a manual capture of the base build running from a worktree at `meta.base`,
  registered with `artifact_capture.py <out> --state before --repo <scratch>/base
  --kind screenshot|video <file>` (refused unless that checkout is a clean
  `meta.base`). Take it in the same place and the same steps as the after
  picture, so the two differ only by the change
- Its `expected` is a separate text, `before:visual` / `before:video`, merged in
  PLAN with the after text: what the old code shows there (`No total line under
  the item list`). A before picture that already shows the feature does not
  match, and the level fails
- The observation cites it with `"state": "before"`; the dashboard shows each
  level's before pictures beside its after pictures, and a before-and-after
  overview of every criterion after the criteria table. Each image pair there
  switches between 2-up (side by side), swipe, onion skin and, for PNGs that
  differ, a difference view computed from the two files: the share of changed
  pixels, the box around them, and the after picture faded with the change
  marked (pictures of different sizes, JPEG or WebP get a note instead). Every
  view of such a pair boxes and numbers each separate region that changed, and
  lists the regions as text; specks of a few pixels are counted but not boxed
- When every after picture cited at a level has the same pixels as a before
  one, the level stays `weak` (`the before and after visual pictures are the
  same`), whatever the observations say: a pair that differs nowhere does not
  show the change. Capture the after picture at the moment the behaviour shows
  it. PNG comparisons include transparency, including the `tRNS` transparent
  colour in greyscale and RGB images: replacing a transparency key with an
  equivalent alpha channel does not show a change. RGB values hidden by zero
  alpha do not count as changes either; changes to alpha or to a colour with
  nonzero alpha still count. The difference view blends the after picture
  onto white before fading it, so hidden colours do not become visible there.
  PNG integrity checks stream chunks and decompressed data in fixed 64 KiB blocks,
  without retaining an RGBA image or adding it to the comparison cache. They check
  checksums, image headers, end chunks, zlib completion, scanline lengths and filter
  bytes, including 16-bit, packed and Adam7 images. Known corruption makes the PNG
  broken evidence, so failure to compare it cannot strengthen a verdict. Partial
  indexed palettes also check reconstructed indices within a 16 MiB work budget
  (including row overhead) and, when previous rows are needed, a 16 MiB temporary
  storage budget. Above those budgets, structural and compressed-data checks still
  complete; palette reconstruction is explicitly unsupported.
  Pixel comparison has separate limits: 4,000,000 pixels, 48 MiB of estimated decode
  memory including row objects and temporary buffers, and a 16 MiB total RGBA cache.
  The report's comparison section also reuses each ordered image pair's difference
  result and encoded difference image within that render, under a separate 16 MiB
  budget including retained keys and result metadata. Viewer IDs and captions stay
  specific to each criterion. This cache is discarded after the section; later
  renders recheck evidence hashes and recompute their differences.
  Larger valid captures still pass the streaming integrity checks and remain
  available for visual review; their pixel comparison is reported as unsupported,
  never as identical. Valid 16-bit, Adam7 or low-bit-depth PNGs outside the pixel
  decoder's support, and unknown critical extensions, also keep their existing
  visual-review path
- A feature with no screen also cites what it output before and after (the
  `output` level, `reference/perf.md`); the screenshot and video still show
  the terminal or client where that result appears
- A head picture, an earlier session's picture or a mock is never a before
  picture: the record ties each one to the base commit

## Initial display and loading states

For UI values and states (`reference/ui-state.md`), plan the exact observation
point as well as the value: fresh entry before editing, a held pending
response, settled data, or a specified reset/reopen path. Capture screenshots
at those points and review keyframes spanning the relevant transition; a
final screenshot after filling the form cannot establish its initial values.
Use the same preconditions and observation point at both pinned revisions.

The observation's `state: "before"` means the base revision, not the moment
before a click or before data arrives. Both a head screenshot of the initial
display and a head screenshot after loading have `state: "after"` (the
default); distinguish their behaviour in the criteria and expectations, not
by inventing new record states. Identical base/head pictures still leave the
visual level weak under the existing rule; document that limitation for an
unchanged default and retain its behavioural test evidence.

A screenshot can show a value or apparent selection, but cannot by itself
prove an input's stored value, disabled semantics or absence of an overwrite.
Keep the corresponding unit/e2e assertions. A planned loading or empty state
is reviewable evidence for that criterion; an unintended loading screen is
not evidence for the settled result.

## Sources, in order of preference

1. Media a head e2e run wrote, registered by `run_capture.py --collect` — the
   picture is tied to a test, a run and a commit
2. A screenshot taken by a browser tool (DevTools or Playwright MCP, when the
   host provides one; it may ask the requester for permission) against the
   locally running head build, registered with
   `scripts/artifact_capture.py <out> --kind screenshot <file>` — tied to a
   commit only; say so in the observation. Register it within the hour
   (`--max-age`, default 3600 seconds) of taking it. Save the file outside the
   checkout (in scratch): a capture left in the repository is an untracked
   file that makes every later run dirty. Without such a tool, this source is
   unavailable: say so in `limitations`

Never cite an image from an earlier run, a design mock, or a picture in the
repository as evidence of the running feature. Every registered screenshot and
keyframe records its `width`/`height`; a picture far smaller than the viewport
the test used is a cropped or failed capture, not evidence.

Manual captures are checked against committed bytes and Git's filtered form
under each compared pin's own `.gitattributes`. Both pins are compared,
whichever one the checkout is: a before capture also checks media paths and
nested attribute rules added at head, including paths absent from a sparse
checkout, and an after capture also checks a mock the change deleted from
base. The checks use a private index and attribute snapshot, leaving both
checkouts unchanged. The snapshot stays outside the source checkout;
capture is refused before registration if no external temporary directory is
writable. Local filter commands and their external
inputs remain trusted; the snapshot fixes attribute selection, not the filter
programs themselves. Recapture older evidence if a committed mock may have
passed through different base/head attributes; existing records are not rewritten.

## Video → keyframes

An agent cannot watch a video. Extract stills first, by scene change when the
criterion is a transition (a toast, a page change, a loading state), so a short
state between two fixed samples is not skipped; by interval otherwise. A page
change or a toast scores only about 0.01-0.05, so start the threshold at 0.02;
`keyframes.py` warns when fewer than three frames pass. The artifact IDs of a
run's videos are printed by `run_capture.py` and listed in the dashboard's
evidence index:

```sh
python3 <skill>/scripts/keyframes.py <out> ART-012 --scene 0.02 --max 16
python3 <skill>/scripts/keyframes.py <out> ART-012 --every 0.5 --max 16
```

Each frame is a `keyframe` artifact with `derived_from` set to the video,
`at_s` (its presentation time from ffmpeg's numbered `showinfo` frame records,
rounded to milliseconds; with `--every`, the frame on screen at that time, never a
later one) and `width`/`height`. Decimal and scientific notation
are accepted; video metadata is not a source of timestamps or duration.
Missing, malformed, non-finite, negative or misaligned frame times fall back
to interval positions marked `at_s_estimated`, or unknown times in scene mode.
Repeated frame numbers make the times ambiguous even past `--max`; multiple
duration headers (including `N/A`) leave the duration unknown. This also
rejects log lines imitated by metadata keys containing newlines.
Extraction refuses decoder errors even when ffmpeg returns zero; a damaged
recording cannot silently turn missing or concealed frames into registered
keyframe evidence. Narration also decodes the complete source before copying
its video stream, and refuses decoder or muxing errors without registering a
narrated copy. Recapture damaged media instead of treating a playable fragment
as a complete recording.
The flag distinguishes a reported time from an estimate; it does not promise
sub-millisecond precision. Distinct frames within one millisecond can share a
recorded time and be grouped in the filmstrip or captions. A
contact sheet of all frames in order (`sheet: true`) is registered too: open it
first to see the whole sequence in one image read, then open the single frames
that show the state before, the transition and the state after, and cite each
in its own observation (a sheet cited as evidence is `weak`), naming its time in `observed`. Without ffmpeg, the
`video` level stays unverified and the limitation names the command.

## Use-case review movies

Use-case review videos are a separate presentation produced by
`scripts/use_case_video.py`, saved as a `review_video` artifact. After the last
checks and raw-keyframe observations have been merged, generate the selected
head and base attempts separately, then render and gate:

```sh
python3 <skill>/scripts/use_case_video.py <out> UC-001 --run RUN-002  # actual head ID
python3 <skill>/scripts/use_case_video.py <out> UC-001 --run RUN-004  # actual base ID
python3 <skill>/scripts/render.py <out>
python3 <skill>/scripts/contract_check.py <out>
```

The silent 1280 × 720, 24 fps movie explains itself: a viewer learns what
was verified and what the screen and data actually did without the record.
It opens with the selected use case, Before/base or After/head, run, systems,
each declared AC with its statement, checkpoint counts and evaluated result.
Then every planned checkpoint follows in order, even if execution stopped
before reaching one, as what to check (description, AC statement, system and
the expected value field by field), the original clip's whole `start_s` /
`end_s` interval at normal speed when recorded (annotations in a separate
bottom band, at most two lines at a time, so the source UI remains visible),
the Expected / Actual comparison, and what happened with its result and the
reasons. Provenance (source artifact IDs, test, correlation, measured review
times, interval) follows the last checkpoint, then the summary with each AC's
statement and verdict.
The source video/audio, screenshots and output bytes are not edited.

Expected / Actual cards align corresponding JSON fields and array positions,
retain types and distinguish matches, differences and missing values. `false`,
`0`, `null`, `""` and an absent key are never interchangeable; an uncaptured
checkpoint says **NOT CAPTURED / 未収集**. Long values, keys and Japanese or
English descriptions continue across wrapped, paginated cards with enough
reading time for their content. Literal braces, backslashes and control
characters are displayed as escapes, not interpreted as ASS commands.
Safety limits cause an explicit refusal, not silent clipping or omission.
The display comparison does not determine any verdict. Color reinforces
status text: success green, failure red, incomplete evidence yellow and
missing capture grey.

The closing summary retains all checkpoint results, AC effective verdicts,
failures/gaps and run/commit/correlation identities, along with the input
digest and a derived-material notice. In the dashboard, checkpoint links
seek the same use case and run's embedded movie; they are keyboard links and
remain timestamped MP4 links when JavaScript is unavailable. Before and After
never share a player target. Inspect every checkpoint against its underlying
raw recording or output attachment. A review movie or its success card never
substitutes for a raw video's keyframe observation.

Both the main result and AC effective verdicts are a snapshot of the shared
evaluation **immediately before generation**. They do not yet include saving
this movie. A first movie can therefore say Partial because a required review
movie was still absent. After generation, the newly rendered dashboard and
`contract_check.py` give the current completion result. This does not weaken
the gate: original-evidence SHA-256 checks, run ownership, complete ordered
chapters and the input digest remain required. Regenerate after any evidence
or judgment change; a stale movie is not made current by re-rendering HTML.

For a use-case movie to satisfy completion, its selected head attempt must
itself be complete and passing. Every UI/admin checkpoint in that movie needs
an intact keyframe of its own raw video cited in that checkpoint's AC, with a
measured `at_s` inside the checkpoint's video interval, `state: "after"` and
`matches: true`. Frames with `at_s_estimated`, another attempt's frames and
frames outside the interval do not count. The selected base movie needs the
same review for every reached UI/admin checkpoint, with `state: "before"`;
an observed match or mismatch counts as a review, while unreached checkpoints
remain explicitly missing. Other repeated head attempts still need complete
automatic evidence but do not require duplicate manual keyframe reviews.

### レビュー動画と一次証拠の区別

レビュー動画は、動画だけで「何を検証し、画面とデータが実際にどうなったか」が
分かるように構成します。冒頭で結果・対象範囲と各ACの本文を示し、全CPを計画順に
「確認する内容（説明・AC本文・期待値）→ 実際の画面（元映像の該当区間）→ 期待値/
実測値の比較 → 実際の結果と判定・理由」の順でたどります。証拠IDなどの来歴は全CPの
後にまとめ、最後にACごとの本文と判定を含む結果・根拠サマリーを置きます。Beforeはbase、Afterはheadの
別動画です。到達できないbaseのCPは未収集と表示し、失敗や証拠不足を省略しません。
JSONの型・ネスト・配列を保持し、長い値をページ分割して全表示します。色だけでなく
文字でも判定と差分を示し、元映像のUIには字幕を重ねません。

動画内の主結果とAC実効判定は生成直前の評価で、この動画自身の保存はまだ反映されて
いません。初回生成時に必要な動画が未保存ならPartialと表示されることがあります。
生成後の最新の完了判定は、再生成したダッシュボードとゲートで確認してください。
ダッシュボードのCPリンクは同じUC・RUNの動画へ移動し、JavaScriptが無効でも
時刻付きMP4リンクとして利用できます。

動画は確認しやすく並べた派生成果物で、一次証拠を増やすものではありません。
元動画のキーフレームを測定時刻とともに確認し、DB・出力の実測データも照合します。
比較表示だけでは判定を変更できません。元証拠や評価を変更した場合はレビュー動画を
再生成してからダッシュボードを更新し、ゲートを実行します。生成失敗時は成功成果物を
登録せず、不足と失敗理由を報告します。

## Captions and narration

All dashboard players (DEMO, review movies, source recordings and narrated
copies) fit their cards, preserve the complete frame and cap preview height at
70% of the viewport or 720px, whichever is smaller. Use the native full-screen
control for a larger view; that mode removes the preview limit. DEMO chapter
links include the use-case titles, with video/caption files and digest metadata
shown separately. The size rules affect presentation only, never the saved
recordings or evidence verdicts.

Every raw video on the dashboard carries captions made from its observations: an
opening cue naming each criterion that cites its keyframes, then, at each
cited keyframe's time, what the observation saw there (a keyframe whose bytes
changed since capture says nothing). Each heading or observation takes its own
line and at most two show at a time at the bottom of the player, taking turns
within the cue, so a long cue never covers the video. `render.py` builds them
from the record each time, so they follow the observations. After the last observations merge
(JUDGE), give each cited video, before and after, a spoken narration of the
same captions:

```sh
python3 <skill>/scripts/narrate.py <out> ART-012              # --voice NAME to pick another voice
```

It speaks the captions with macOS `say` (else `espeak-ng`/`espeak`), in a
voice of the record's language, and has ffmpeg add the speech and the captions
to a copy of the video, registered as a `narration` artifact beside it (the
video stream is copied, never re-encoded). A narration is never evidence:
no observation cites it, and a frame is still reviewed through its keyframe.
When observations change after it was made, the dashboard marks it out of date;
run `narrate.py` again. Without a synthesizer or ffmpeg, or when the synthesizer
writes no audio (a sandboxed `say` can), an unreadable WAV, an unsupported PCM
format, an incomplete payload, or a timeline that exceeds PCM WAV's size limit
(exit 3), no narration is registered and the captions still show;
record `narration not made: <reason>` in `limitations`.

## Review protocol

1. In PLAN, before any image exists or is opened, merge each criterion's
   `expected` text per level: the exact text, the element's state, its
   position relative to its neighbours. `record.py` refuses an observation
   whose level has no `expected` recorded in an earlier merge, refuses an
   observation whose `expected` differs from it, and refuses changing it once
   merged. Fragments add levels one at a time; a later fragment never has to
   repeat an earlier level's text
   ```json
   {"criteria": [{"id": "AC-001", "expected": {"visual": "Cart total shows ¥1,200 under the item list",
                                               "before:visual": "No total line under the item list"}}]}
   ```
2. In OBSERVE, copy that text unchanged into the observation's `expected`,
   open the image with the image-reading tool and describe what is there in
   `observed`, in the same terms
3. `matches` is true only when every part of `expected` is visibly present.
   Unreadable or cropped images, and loading or blank images when the
   expectation requires a settled result, are `matches: false` with the
   reason. A loading or empty state matches only when it is the explicitly
   planned state and its expected indicators are visible
4. Look beyond the criterion: overlapping text, an error toast, a console
   error banner, a broken layout. Each one goes in `limitations` or
   `decisions`, even when the criterion matches

```json
{"criteria": [{"id": "AC-001", "observations": [
  {"artifact": "ART-012", "level": "visual", "state": "before", "expected": "No total line under the item list",
   "observed": "Item list with one row and no total line", "matches": true, "reviewer": "<assessor>"},
  {"artifact": "ART-006", "level": "visual", "expected": "Cart total shows ¥1,200 under the item list",
   "observed": "Cart total ¥1,200 under one item row; no error banner", "matches": true, "reviewer": "<subagent>"}
]}]}
```

`observations` replaces the whole list; send every observation together.

## Independence

The agent that wrote the tests or the feature should not be the only reviewer
of its screenshots. With subagents, give a fresh reviewer the criterion, the
`expected` text and the image paths only, and record its result with
`reviewer` set to it.

`scripts/review_packet.py <out> pack AC-001 --to <scratch>/review-AC-001` writes
that hand-over: neutral copies of the criterion's cited screenshots and
keyframes with the `expected` text of each, and an `answers.json` form, never
your observed text, matches, verdict or name. Give the reviewer only that
directory. `scripts/review_packet.py <out> fold <dir>` checks the copies are
still the recorded bytes and writes `<dir>/fragment.json` with the criterion's
observations plus the reviewer's; merge it with `record.py merge`. When two
reviewers judge the same picture differently, the level is `failed` and the
dashboard names the disagreement under *Needs attention*: put it in
`decisions` for a human, never settle it by counting reviewers.

`reviewer` names who looked at the image: exactly the text passed to `--assessor`
when you reviewed it yourself, the fresh reviewer's name when it did. The
dashboard labels each observation a self-review (no reviewer, or the assessor)
or another reviewer's (declared), and counts the latter beside the conclusion.
Both names are declared text: the label never changes a level or a verdict, so
never name a reviewer that did not open the image. A recorded assessor cannot be renamed by a merge,
so the assessor's own reviews never come to read as another reviewer's.
