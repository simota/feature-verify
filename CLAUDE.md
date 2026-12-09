# CLAUDE.md

Source of the `feature-verify` agent skill: `skills/feature-verify/SKILL.md` (instructions; its "Run contract" table holds the cross-file domain rules), `skills/feature-verify/reference/*.md` (per-phase docs), `skills/feature-verify/scripts/*.py` (recorder, gate, renderer; each module docstring states its role). Python 3.9+ standard library only, `git` 2.30+, POSIX.

## Commands

```sh
make check                    # the gate CI runs: tests, then doc/frontmatter/stdlib checks
make test TESTS=test_media.Dashboard.test_observation_card_index_lightbox_and_cases   # narrowed run
make demo                     # gated output from the tests/test_pipeline.py fixture
```

`make test` prints one summary line naming the tested tree and a log path, and every failure in full. Exit 2 with `HOST ...` lines means the host cannot run the suite (unwritable `FEATURE_VERIFY_STATE_DIR`, default `/tmp`, or no local port binding): fix the host, not the code.

## Map

- `vrecord.py`: shared model, locking, hashing, git pins, `evaluate_all` (verdicts for gate and renderer), vocabularies `LEVELS`/`STATES`/`VERDICTS`/`IMAGE_KINDS`. All record writes go through it.
- `validation.py`: allowed keys of the record and merge fragments. `record.py`: `init`, `merge` (immutability rules).
- `run_capture.py` (+ `junit.py`, `run_environment.py`): the only writer of `runs`.
- `contract_check.py`: the gate (`record_violations`, `summary_leaks`). `render.py`, `summary.py`, `testdocs.py`, `progress.py`: generated pages with ja/en `TEXT`.
- `tests/test_pipeline.py` doubles as the fixture module (`import test_pipeline as fixtures`). `tests/test_media.py` asserts exact dashboard markup. `tests/test_evals.py` ties `evals/cases.json` to SKILL.md sentences.

## Rules no check enforces

- A behaviour change updates the script, its `reference/*.md` / `SKILL.md` text, README's script table where listed, and tests together; a changed SKILL.md instruction gets its `evals/cases.json` case in the same change.
- Japanese `TEXT` copy uses です・ます; English copy is plain and declarative.
- Commits: imperative subject, no conventional-commit prefix, bullet body; land via PRs merged with merge commits.
