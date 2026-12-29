# Evaluation harness

Runs a skill version against small repositories with known answers and scores the result. It needs Linux with `unshare`
(root), Chromium, ffmpeg, and a signed-in `claude` command line; every run is sent to the model provider and costs money.
Keep trial directories outside this repository.

| File | Does |
|---|---|
| `trial.sh` | One trial: builds the repository, installs one skill copy (or `none`), runs a fresh headless session. `iso.sh` hides everything else of the machine's user state |
| `sched.py` | All trials in a seeded random order, four at a time; repeats a provider or container failure once |
| `score.py` | `prepare` copies outputs to randomly named directories, `judge` has a reader extract what each says, `final` scores against `key.json` |
| `iso_eval.sh` | Recomputes a record's verdicts with one fixed evaluator |
| `stats.py` | Cost, time, tools and the bytes of skill text actually returned to the model |
| `selection.py`, `select_repo.sh` | Which skill a request loads first |
| `decide.py` | Medians, ranges and counts from the scores file |
| `dev/` | Tasks used while developing |
| `heldout-2026-12-29/` | Tasks, key and label checks of that evaluation, as frozen. Spent, and two labels are wrong: see its `results.md` under `evals/runs/` |

```sh
export FV_MODEL=<executing model> FV_JUDGE_MODEL=<reading model>
T=$PWD/evals/harness/heldout-2026-12-29; W=$(mktemp -d); mkdir "$W/A" "$W/S"
git archive 5f93f7a:skills/feature-verify | tar -x -C "$W/A"; git archive 708cf04:skills/feature-verify | tar -x -C "$W/S"
python3 evals/harness/sched.py "$W/runs" "$T/build.sh" "$T/prompts" h1,h2,h3,h4 A="$W/A",S="$W/S",C=none 3 20261229
python3 evals/harness/score.py prepare "$W/runs" "$W/judge" 7 && python3 evals/harness/score.py judge "$W/judge"
python3 evals/harness/score.py final "$W/runs" "$W/judge" "$T/key.json" "$W/scores.json" "$W/A/scripts"
```

A new comparison needs new tasks: write them before the candidate exists, keep them from the people and agents who edit the skill,
and fix the conditions and thresholds first.
