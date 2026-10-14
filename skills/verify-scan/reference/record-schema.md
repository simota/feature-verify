# verification.json — schema, verdict rules and the gate

**Read when:** JUDGE and REPORT, and whenever `contract_check.py` reports a
violation you do not understand.

## Shape

```json
{
  "schema_version": 1,
  "meta": {"feature": "…", "repo": "/abs/path", "head": "<sha>", "base": "<sha>", "lang": "ja", "assessor": "…", "created": "…"},
  "criteria": [{"id": "AC-001", "statement": "…", "source": "…", "levels": ["unit", "e2e", "visual"], "expected": {"visual": "…"},
                "checks": [{"run": "RUN-001", "test": "classname::name", "level": "unit", "proof": true}],
                "observations": [{"artifact": "ART-006", "level": "visual", "expected": "…", "observed": "…", "matches": true, "reviewer": "…"}],
                "verdict": "Verified", "rationale": "…"}],
  "runs": [{"id": "RUN-001", "level": "unit", "label": "head", "command": ["…"], "cwd": "…", "commit": "<sha>",
            "dirty": false, "overlay": ["…/playwright.verify.config.ts"], "exit_code": 0, "timed_out": false, "started": "…", "duration_s": 3.2,
            "log": "ART-001", "junit_artifact": "ART-002", "artifacts": ["ART-003"],
            "junit": {"tests": 2, "passed": 2, "failures": 0, "errors": 0, "skipped": 0, "cases": [{"name": "…", "classname": "…", "status": "passed"}]}}],
  "artifacts": [{"id": "ART-001", "kind": "log", "path": "evidence/log/ART-001-output.log", "sha256": "…", "bytes": 120,
                 "source": "…", "captured": "…", "run": "RUN-001", "commit": "<sha>"}],
  "limitations": [], "decisions": [], "next_steps": []
}
```

Owners: `meta` pins from `record.py init`; `runs` from `run_capture.py`;
`artifacts` from the capture scripts; everything else from fragments.

## Level status

| Status | Meaning |
|---|---|
| `ok` | Evidence present, fresh, intact, passing (and proven, when `proof`) |
| `weak` | Evidence exists but does not count: dirty or wrong commit, skipped, a single e2e run, not falsified, a tampered or misattributed artifact, a timed-out run, an exit code that disagrees with its JUnit, or another head run of that level that failed without readable JUnit |
| `failed` | A cited test failed or errored at head, failed in another head run (flaky), or an observation does not match |
| `missing` | Nothing cited, an unknown run or artifact, or the test is not in the run's results |

A level takes `failed` if any item failed, else `ok` if any item is ok. The
computed verdict follows the table in `SKILL.md`.

## Resolving violations

| Violation | Resolve by |
|---|---|
| declares X but the evidence supports Y | Gathering the missing evidence, or declaring Y with a rationale |
| evidence shows a failure | Declaring `Failed`; fixing the feature is a separate request |
| no longer matches its captured SHA-256 | Capturing again; never re-hashing a changed file |
| exit code disagrees with its JUnit | Pointing `--junit` at the file this command writes |
| not rendered from the current verification.json | Running `render.py` after the last merge (JUDGE's `--no-render` skips this check) |
| merge expected[…] in PLAN, before opening any image | Merging the criterion's `expected` in its own earlier fragment, then the observation repeating it verbatim |
| head mismatch or dirty runs after adding tests | Committing the test change and starting over with `record.py init` in a new output directory |

Never edit `verification.json` by hand to make the gate pass.
