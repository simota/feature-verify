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
  PNG decompression is bounded by the scanline size its dimensions require,
  and truncated or overfull image data is reported as unsupported before any
  full-width rows are allocated. This does not impose a new pixel-count limit
  on valid captures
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
The flag distinguishes a reported time from an estimate; it does not promise
sub-millisecond precision. Distinct frames within one millisecond can share a
recorded time and be grouped in the filmstrip or captions. A
contact sheet of all frames in order (`sheet: true`) is registered too: open it
first to see the whole sequence in one image read, then open the single frames
that show the state before, the transition and the state after, and cite each
in its own observation (a sheet cited as evidence is `weak`), naming its time in `observed`. Without ffmpeg, the
`video` level stays unverified and the limitation names the command.

## Captions and narration

Use-case review videos are a separate presentation produced by
`scripts/use_case_video.py`. Their ordered clips, expected/actual evidence
cards and computed summary are saved in a `review_video` artifact. It is
silent and leaves the original video/audio untouched. Inspect every displayed
checkpoint against the underlying raw recording or output attachment, and
regenerate the movie if its evidence or judgments change. A review video or
its success card never substitutes for a raw video's keyframe observation.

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

Every raw video on the dashboard carries captions made from its observations: an
opening cue naming each criterion that cites its keyframes, then, at each
cited keyframe's time, what the observation saw there (a keyframe whose bytes
changed since capture says nothing). `render.py` builds them from the record
each time, so they follow the observations. After the last observations merge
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
format or an incomplete payload (exit 3), no narration is registered and the captions still show;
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

`reviewer` names who looked at the image: exactly the text passed to `--assessor`
when you reviewed it yourself, the fresh reviewer's name when it did. The
dashboard labels each observation a self-review (no reviewer, or the assessor)
or another reviewer's (declared), and counts the latter beside the conclusion.
Both names are declared text: the label never changes a level or a verdict, so
never name a reviewer that did not open the image.
