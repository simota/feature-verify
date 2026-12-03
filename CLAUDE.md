# CLAUDE.md

## What this repo is

The source of the `feature-verify` agent skill: `skills/feature-verify/SKILL.md` (the instructions an agent follows), `skills/feature-verify/reference/*.md` (per-phase docs loaded on demand) and `skills/feature-verify/scripts/*.py` (the recorder, gate and renderer the skill runs). The skill answers "is this feature actually verified?" with verdicts computed from hashed evidence, never from what the agent says happened. Design rationale (Japanese): `docs/design.md`.

Python 3.9+ standard library only, `git` 2.30+, POSIX (`fcntl` locks, process groups). `ffmpeg` only for `keyframes.py`. CI (`.github/workflows/ci.yml`) runs `make check` on Python 3.9 and 3.12; keep code 3.9-compatible and dependency-free.

## Commands

```sh
make test     # offline unittest suite (~2 min): throwaway git repos + a fake test suite, no browser
make check    # make test, then doc-reference and frontmatter consistency checks
make link AGENT=claude   # symlink the skill into ~/.claude/skills (also: unlink, status)
```

`make demo` (demo.py in the repository-root scripts directory) builds a gated output from the `tests/test_pipeline.py` fixture into a temporary directory.

Single test (tests import each other as modules, so run from `tests/`):

```sh
cd tests && PYTHONDONTWRITEBYTECODE=1 python3 -m unittest test_media.Dashboard.test_observation_card_index_lightbox_and_cases
```

`make check` also enforces: every `reference/*.md` is named in `SKILL.md` and starts with a `**Read when:**` header; the SKILL.md `description` is ≤ 400 chars; no cited path reaches through `../`; every backticked `reference/…`, `scripts/…` or repo path in any Markdown file exists (`scripts/ci/check_doc_refs.py`).

## Architecture

One record, `<out>/verification.json`, is the single source of the report. Scripts own disjoint parts of it, and all of them write through `vrecord.py` under a file lock:

- `vrecord.py`, the shared model: storage, locking, atomic writes, hashing, git pins, artifact registration, and the **verdict evaluation** (`evaluate_all`) that both the gate and the renderer use. Level/state/verdict vocabularies (`LEVELS`, `STATES`, `VERDICTS`, `IMAGE_KINDS`) live here.
- `validation.py`: shape validation of the record and of merge fragments (allowed keys per criterion/check/observation).
- `record.py`: `init` (pins `head`/`base`, and with `--previous` the replaced output directory's record digest and verdicts, shown only) and `merge` (criteria fragments; enforces immutability of `statement`/`source`/`expected`, levels only grow, failure evidence can't be dropped).
- `run_capture.py` (+ `junit.py`): runs a test command, records the run, log, JUnit and fresh media; decides dirty/unusable runs. Only path that writes `runs`.
- `artifact_capture.py`, `keyframes.py`: register manual captures and video keyframes/contact sheets as artifacts.
- `narrate.py`, a narrated copy of a video (`narration` artifact, never evidence): captions built from the observations of its keyframes (`cues`, also used by `render.py` for every player's caption track), spoken by `say`/`espeak-ng` and muxed by ffmpeg.
- `demo_video.py`, the client-ready happy-path demo: the demo run's (`run_capture.py --demo-results`) one continuous recording of every use case, re-encoded whole at 1080p with subtitles burned in and saved as a WebVTT `captions` artifact (`demo_video` artifact; presentation, never evidence, never a use-case attempt); the gate always requires a fresh one, so it fails until a clean passing demo run is presented.
- `flow.py`: before/after screen-transition diagrams (inline SVG) and data-flow diagrams from the `steps` of scenario manifests; called by `render.py`. The gate requires steps in each use case's base and passing head attempt (`scenarios.flow_problems`).
- `statechart.py`: before/after statecharts (inline SVG plus Mermaid source) from the same `steps`, marking the states that break a plan rule and the shortest recorded path to each break; called by `render.py`.
- `erd.py`: before/after ER diagrams from `feature-verify-schema/1` snapshots that output probe runs dumped; `record_violations(..., out=)` names unpaired or invalid snapshots and every planned `database` system without one.
- `review_packet.py`, independent review hand-over: `pack` copies a criterion's cited pictures with their expected text only, `pack-criteria` the source texts with the criteria's statements only, `fold` turns the reviewer's answers into a fragment for `record.py merge` (never writes the record).
- `progress.py` writes `progress.html`, the requester's progress page with pausable updates (presentation, never evidence): phase items counted from the record, running captures from `.progress/` markers, run time left from recorded run durations. `vrecord.save` and `render.py` rewrite it; `run_capture.py` keeps a watcher process (not a thread: the command is forked with `preexec_fn`) rewriting it while a command runs. HTTP(S) updates the content in place; local files start paused and offer explicit automatic reloads or manual reload with position restoration. Source-stamp checks distinguish current reports from stale, missing and unreadable outputs; they are freshness checks, not verdicts. The gate allows it and `.progress/`.
- `contract_check.py`, the gate (`record_violations`, including `summary_leaks` for the client page's free text): integrity, freshness, falsification, stability, verdict ceilings, required before/after media. `render.py` calls it to show violations on the dashboard.
- `render.py`: `dashboard.html` from the record plus the chat summary on stdout. The page is self-contained: inline CSS, ja/en label dict `TEXT` (keep both languages' keys in sync), and one inline `SCRIPT` allowed by its SHA-256 in the CSP. Record text is only ever HTML-escaped into the page, never passed to the script. The page carries a `feature-verify-source` meta digest of the record that `contract_check.py` compares.

Key domain rules that cut across files (details in `SKILL.md` "Run contract"): levels are `unit`/`e2e` (checks of test cases in runs), `perf` (checks of a probe run's timed samples against a `budget`, head vs base), and `visual`/`video`/`output` (observations of captured files); `output`/`perf` runs execute a probe without JUnit (`reference/perf.md`); a unit check of a theorem (`run_capture.py --proof-report`) is ok only as the statement fixed in the criterion's `theorems`, on the checker's allowed axioms (`reference/proofs.md`); every visual/video level needs a reviewed `before` (at `meta.base`) and `after` (at `meta.head`) observation; a declared verdict may be more cautious than the computed one, never stronger.

## Tests

- `tests/test_pipeline.py` is also the fixture module (`import test_pipeline as fixtures` in other tests): it builds a throwaway git repo whose "suite" is a small Python script emitting JUnit XML and a screenshot, then drives capture → merge → render → gate.
- `tests/test_media.py` covers capture, keyframes (ffmpeg mocked) and the dashboard HTML (asserts on exact markup; update them when changing `render.py` output).
- `tests/test_hardening.py` covers tampering, dirty-tree and symlink edge cases.
- `tests/test_probes.py` covers output and perf probe runs (a probe script kept outside the fixture checkout).
- `tests/test_evals.py` keeps `evals/cases.json` well-formed and checks each guarded instruction still exists in `SKILL.md`. When an instruction in the skill text changes, add or adjust the eval case that guards it in the same change. Evals themselves run against a model only on request (`evals/README.md`).

## Editing conventions

- Japanese UI copy in `TEXT` (render.py, summary.py) uses です・ます; English copy is plain and declarative.
- Commit messages: imperative sentence subject, no conventional-commit prefix, bullet body; changes land via PRs merged with merge commits.
- A behaviour change usually touches the script, the matching `reference/*.md` / `SKILL.md` text, `README.md`'s script table when relevant, and tests together.
- Paths inside the skill's own docs are relative to the skill directory (`scripts/…`, `reference/…`); fenced commands there must not use repo-root paths or write under `/tmp/`.
