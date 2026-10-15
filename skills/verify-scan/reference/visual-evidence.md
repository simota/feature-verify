# Screenshots and video — capturing and reviewing what a user sees

**Read when:** PLAN, to record each criterion's `expected` text; OBSERVE, for
every criterion with the `visual` or `video` level.

## Always included

Every output carries at least one screenshot and one video, each reviewed in
an observation (the video through a keyframe extracted from it). The gate
reports `no reviewed visual evidence` / `no reviewed video evidence` otherwise.
A browser tool's or the operating system's screen recording of the head build,
registered with `artifact_capture.py --kind video`, is the fallback when no
e2e run records one.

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
`at_s` (its presentation time as ffmpeg reports it; `at_s_estimated` marks an
interval position used when ffmpeg reported none) and `width`/`height`. A
contact sheet of all frames in order (`sheet: true`) is registered too: open it
first to see the whole sequence in one image read, then open the single frames
that show the state before, the transition and the state after, and cite each
in its own observation (a sheet cited as evidence is `weak`), naming its time in `observed`. Without ffmpeg, the
`video` level stays unverified and the limitation names the command.

## Review protocol

1. In PLAN, before any image exists or is opened, merge each criterion's
   `expected` text per level: the exact text, the element's state, its
   position relative to its neighbours. `record.py` refuses an observation
   whose level has no `expected` recorded in an earlier merge, refuses an
   observation whose `expected` differs from it, and refuses changing it once
   merged. Fragments add levels one at a time; a later fragment never has to
   repeat an earlier level's text
   ```json
   {"criteria": [{"id": "AC-001", "expected": {"visual": "Cart total shows ¥1,200 under the item list"}}]}
   ```
2. In OBSERVE, copy that text unchanged into the observation's `expected`,
   open the image with the image-reading tool and describe what is there in
   `observed`, in the same terms
3. `matches` is true only when every part of `expected` is visibly present.
   Unreadable, cropped, loading or blank images are `matches: false` with the
   reason
4. Look beyond the criterion: overlapping text, an error toast, a console
   error banner, a broken layout. Each one goes in `limitations` or
   `decisions`, even when the criterion matches

```json
{"criteria": [{"id": "AC-001", "observations": [
  {"artifact": "ART-006", "level": "visual", "expected": "Cart total shows ¥1,200 under the item list",
   "observed": "Cart total ¥1,200 under one item row; no error banner", "matches": true, "reviewer": "agent"}
]}]}
```

`observations` replaces the whole list; send every observation together.

## Independence

The agent that wrote the tests or the feature should not be the only reviewer
of its screenshots. With subagents, give a fresh reviewer the criterion, the
`expected` text and the image paths only, and record its result with
`reviewer` set to it.
