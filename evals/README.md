# Behaviour evals

`tests/` checks the scripts. These cases check the **skill text**: whether
an agent that loads `skills/feature-verify/SKILL.md` follows it on the paths
where an instruction could be misread. Each case names the instruction it
guards, the synthetic repository it needs, the request, and properties of the
finished run that can be decided mechanically or with one yes/no question.

- Cases live in `evals/cases.json`; `tests/test_evals.py` keeps them well-formed
  and checks that every guarded instruction still exists in the skill. When an
  instruction changes, add or adjust the case that guards it in the same change
- Running a case sends the skill text and the synthetic repository to a model
  provider. Do it only on request, with the requester's own key and a named
  model, and keep every result, passed or not, under `evals/runs/` with the
  model, the date and the commit of the skill text
- `evals/comparison/` checks something else: whether a reader understands a
  finished report. `build.py` makes real reports from small apps, `view.cjs`
  shows them to a reader and logs each operation, and `key.json` holds the five
  questions, the answers and the targets. `heldout/` and `heldout-2/` to `heldout-5/` were each
  read once for a final comparison; tune on `dev/`, and write new topics for the
  next one. Some `change` texts of rounds 2 and 4 are longer than the gate now allows;
  they are kept as they were read
- A pass is evidence for that model, those cases and that date only
