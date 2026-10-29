# verify-scan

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

Design rationale: `docs/design.md` (Japanese).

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
gaps or decisions. See `skills/verify-scan/reference/ui-state.md` for the workflow.

This expands the skill's coverage guidance, not the evidence gate's guarantees:
coverage is still derived and reviewed by the agent, and only recorded evidence
supports a verdict. Initial UI time is separate from before/after revisions;
unchanged base/head screenshots still have the existing visual-evidence limit.

## Install

```sh
make link                 # symlink into every installed host's skills dir
make link AGENT=claude    # one host only
make status
make unlink
```

Then invoke `verify-scan` (or `/verify-scan`).

## Scripts

Run from the source repository's root (the skill itself cites them as `scripts/...`):

```sh
S=skills/verify-scan/scripts
python3 $S/record.py init out --feature "cart total" --repo ../app --head HEAD --base main
python3 $S/run_capture.py out --level unit --label head --junit .pytest-out/junit.xml -- pytest --junitxml=.pytest-out/junit.xml  # a path ../app ignores
# e2e: see skills/verify-scan/reference/e2e.md (overlay config, --reporter=junit, --retries=0, ignored paths)
python3 $S/keyframes.py out ART-012 --scene 0.02  # or --every 0.5; adds a contact sheet
python3 $S/record.py merge out scratch/frag-001.json
python3 $S/narrate.py out ART-012                 # after the last observations: spoken captions
python3 $S/render.py out
python3 $S/contract_check.py out      # 0 ok, 1 lists each violation, 2 unreadable input
```

| Script | Owns |
|---|---|
| `record.py` | Creating the record and pinning commits; merging criteria fragments |
| `run_capture.py` | Running a test command; the run record, log, JUnit and fresh media. JUnit path aliases are fixed in hashed evidence when captured, so deleting a checkout or changing a symlink cannot change the verdict. For a feature without a screen, a probe at head and base: `--level output` keeps the files it wrote, `--level perf` times repeated runs (wall, CPU, peak memory, the command's own metrics) |
| `artifact_capture.py` | Screenshots, videos or traces from a manual browser session at a clean head (or, with `--state before`, a clean base); refuses a copy of a committed picture and warns about a capture left untracked in the checkout |
| `keyframes.py` | Timestamped stills (by interval or scene change) and a contact sheet from a recorded video, so an agent can review it |
| `narrate.py` | A narrated copy of a video: its captions (what the observations saw at each cited keyframe) spoken by `say`/`espeak-ng` and muxed with them by ffmpeg; shown beside the video, never evidence |
| `render.py` | `dashboard.html` from the record (a conclusion first — problem found, not fully verified, or none — then observations beside their images, each before-and-after image pair switchable between 2-up, swipe, onion skin and its pixel difference, with the changed regions boxed and numbered, video players captioned from the observations beside their narrated copies, video filmstrips, evidence index, a folded "check it yourself" panel with the gate command and SHA-256 values to compare, each observation labelled a self-review or another (declared) reviewer's; filters and sorting from one hash-pinned inline script), and the chat summary on stdout |
| `contract_check.py` | The gate: integrity, freshness, falsification, stability, verdict ceilings, a perf budget against base, reviewed output before and after, at least one reviewed screenshot and one reviewed video in every output, each before and after the change, and a before (base) result for every criterion's tests |

Python 3.9+ standard library and `git` 2.30+ on POSIX systems (Linux/macOS).
The recorder uses `fcntl` locks and process groups. `ffmpeg` is needed only for
keyframes and narration (which also needs `say` or `espeak-ng`); extraction has a bounded timeout (`keyframes.py --timeout`).

## Evidence integrity and limits

Every cited check and observation must satisfy its level; one passing item
cannot hide another missing or weak item. Repeated and counterexample runs
must finish normally, have intact run-owned logs and JUnit, and agree with the
captured XML. Counterexamples must use the same level and test identity.
Ambiguous test names are not evidence; prefer a unique qualified selector.

Expectations, statements and sources are immutable after their first merge,
levels can only grow, and a check or observation that shows a failure cannot be
dropped. Correcting an expectation requires a new output directory. This
prevents clearing observations and retroactively rewriting what was expected.
Missing or changed artifacts also prevent deleting or editing existing evidence
citations until their integrity is restored; new citations and explanations can
still be added.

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

## Development

```sh
make test     # offline tests: a throwaway git repo and a fake suite, no browser
make check    # tests plus document and frontmatter consistency
```

Behaviour cases for the skill text itself live in `evals/cases.json`
(see `evals/README.md`); they run against a model only on request.
