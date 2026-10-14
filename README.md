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
python3 $S/run_capture.py out --level unit --label head --junit out/junit.xml -- pytest --junitxml=out/junit.xml
python3 $S/run_capture.py out --level e2e --label head --junit out/junit.xml --collect test-results -- npx playwright test
python3 $S/keyframes.py out ART-012
python3 $S/record.py merge out scratch/frag-001.json
python3 $S/render.py out
python3 $S/contract_check.py out      # 0 ok, 1 lists each violation, 2 unreadable input
```

| Script | Owns |
|---|---|
| `record.py` | Creating the record and pinning commits; merging criteria fragments |
| `run_capture.py` | Running a test command; the run record, log, JUnit and fresh media |
| `artifact_capture.py` | Screenshots from a manual browser session at a clean head |
| `keyframes.py` | Stills from a recorded video, so an agent can review it |
| `render.py` | `dashboard.html` from the record |
| `contract_check.py` | The gate: integrity, freshness, falsification, stability, verdict ceilings |

Python 3.9+ standard library and `git`. `ffmpeg` only for keyframes.

## Development

```sh
make test     # offline tests: a throwaway git repo and a fake suite, no browser
make check    # tests plus document and frontmatter consistency
```

Behaviour cases for the skill text itself live in `evals/cases.json`
(see `evals/README.md`); they run against a model only on request.
