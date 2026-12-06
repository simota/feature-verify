# Output and performance — features without a screen

**Read when:** PLAN, for a criterion about what a backend, batch job or CLI
returns or writes (`output`) or how fast or lean it runs (`perf`); RUN, before
the first output or perf run.

A feature without a screen still shows what changed, before and after it:
what it **output** (an API response, a written file, a dump) and how it
**performed** (time, CPU, memory, throughput). Both come from probe runs: a
request, a batch or a CLI call executed through `scripts/run_capture.py` at
`meta.head` and, in a worktree, at `meta.base`. The screenshot and video
requirement still holds: capture the terminal or client where the result
appears (`reference/visual-evidence.md`).

## The probe

- A command that exercises the feature once and exits: `curl -sf -o out/answer.json http://127.0.0.1:8080/total`,
  `./bin/batch --input fixtures/day.csv --output out/report.csv`, `python -m app.export --since 2024-01-01`
- The same argv runs at head and at base. Keep a probe script **outside the
  checkout** (in scratch), never as an untracked file in it: a base worktree
  must stay the old code, and an untracked file makes a head run dirty
- Outputs and metrics go to a path the repository ignores (`reference/e2e.md`
  §Output paths)
- Starting a server or a database is the probe's or the requester's business;
  the run kills its own process group when the command ends, so a server the
  probe starts in the background is stopped with it
- A probe run is a probe, not a test: it takes no `--junit`, its base run is
  not expected to fail, and it has no mutant label

## output

```sh
python3 <skill>/scripts/run_capture.py <out> --level output --label head --output out/answer.json -- <probe>
python3 <skill>/scripts/run_capture.py <out> --level output --label base --cwd <scratch>/base --output out/answer.json -- <probe>
```

Each `--output` file the command wrote during the run is registered as an
`output` artifact; one left from before is not (`was not written by this
run`). A file that becomes unreadable during collection supplies no output
evidence; the run's log and the other collected files are still saved, with
the problem in `capture_problems`. The log is the run's console output and may
be cited too. The exit code is recorded, not judged: the old code may answer
an error, and that is what the before shows.

The level works like `visual`: merge `expected["output"]` and
`expected["before:output"]` in PLAN, then cite one reviewed observation per
state (`"state": "before"` for the base one). Volatile values (timestamps,
generated IDs) differ every run: say in `observed` whether a difference is
the feature or noise.

The dashboard shows the two texts side by side, JSON indented with sorted
keys, the lines that differ marked. JSON is indented only when every key and
numeric value can be preserved within the preview's byte budget; duplicate
keys, out-of-range or precision-losing numbers, and indentation that would
exceed the budget are shown as written. The preview reads at most 256 KiB of
each text, and the comparison shows up to 200 lines (12 in the overview);
omitted bytes and lines are not compared. Open the full artifact link to
review the complete output.

## perf

```sh
python3 <skill>/scripts/run_capture.py <out> --level perf --label base --cwd <scratch>/base --repeat 5 --warmup 1 --metrics out/metrics.json -- <probe>
python3 <skill>/scripts/run_capture.py <out> --level perf --label head --repeat 5 --warmup 1 --metrics out/metrics.json -- <probe>
```

Alternate the labels (base, head, base, head) on an otherwise idle machine:
every usable run of the same probe on one side is pooled, and head and base
must come from the same machine.

Per timed repetition the recorder measures `wall_s`, `cpu_s` (user + system
of the command and every descendant it waited for) and `peak_rss_bytes` (the
largest single process's peak, not a sum over parallel workers). With
`--metrics PATH`, each repetition also keeps the JSON object of numbers the
command wrote to that path (`{"rows": 100000}`). Any failing repetition makes
the run unusable (exit 3). The samples and the machine are hashed as an
artifact.

On Linux a forked command starts with the recorder's own pages, so its peak is
never below the recorder's resident memory as it started the command. Each
sample keeps that as `recorder_rss_bytes`; a `peak_rss_bytes` no larger than
it measured the recorder, not the command, so it has no value. Budget the memory
of a probe that needs more than the recorder (about 15 MB, more as the record
grows).

An unreadable metrics path is reported in `capture_problems`; the completed
repetitions and their built-in timing/resource measurements are still saved.
Metrics must be strict JSON: duplicate keys, NaN/Infinity and numbers outside
the supported finite range reject all custom values for that repetition, with
the reason recorded. A repeated key never silently replaces a measurement. A
missing budgeted metric never counts as `ok`.

The metrics file must change during that repetition, with its modification time
between the repetition's start and end (allowing the same one-second timestamp
tolerance as other captured files); a future-dated file is not that
repetition's measurement. The check uses the host and checkout filesystem
clocks, so clock skew on a mounted checkout does not discard fresh
measurements. The resolved parent of the metrics file must also stay the same
during the repetition; retargeting a parent symlink cannot reuse another
file's measurements. If the path cannot be inspected before a repetition, that
repetition's custom metrics remain empty even if the command repairs the path:
freshness could not be established. A later repetition with a readable
starting state can collect metrics normally.

### Budget — merged in PLAN, before the first perf run

```json
{"criteria": [{"id": "AC-004", "statement": "The nightly export stays as fast", "levels": ["unit", "perf"],
               "budget": {"wall_s": {"max_regression": 0.10, "limit": 30},
                          "rows_per_s": {"direction": "higher", "max_regression": 0.05, "derive": "rows / wall_s"}}}]}
```

- `max_regression`: how much worse the head median may be than the base median (0.10 = 10%)
- `limit` (optional): an absolute bound from the spec; the **worst** head sample must stay within it
- `direction`: `lower` (default; the measured metrics are always lower-is-better) or `higher`
- `derive`: a metric computed per sample as `A / B` from two others
- A budget cannot change once recorded, and `record.py` refuses one first
  merged after any perf run: a budget chosen after seeing the numbers fits them.
  A wrong budget means a new output directory
  - Re-sending a budget compares `max_regression` and `limit` as the exact
    decimal values written in the JSON record, just as the evaluator does.
    Equal values such as `1` and `1.0` remain interchangeable. A large integer
    and float that Python considers equal but that have different decimal
    values are different budgets and are refused. Metric names, rule keys,
    directions and derived expressions must also stay the same

Cite a head run: `{"run": "RUN-007", "level": "perf"}` (no `test`, no `proof`).

### Verdict, per budgeted metric

| Result | When |
|---|---|
| `missing` | No budget, or no usable base run of the same argv from the same place in the repository |
| `weak` | Fewer than 5 samples on either side; head and base timed on different machines; a sample without the metric (or a derived one that does not divide to a finite number, or a `peak_rss_bytes` no larger than `recorder_rss_bytes`); an unusable head run of that probe; a base median of zero or less, which no relative change can be measured against; or the base spread (IQR / median) larger than `max_regression`, which the budget cannot tell apart from noise |
| `failed` | A known head sample is past `limit`, whatever the base measured and even if another sample has no metric; or the head median is worse than the base median by more than `max_regression` (by more than `max_regression` plus the base spread, when the base is that noisy) |
| `ok` | Otherwise; the note reads `wall_s 1.20 → 1.25 (+4.2%, budget +10%)` |

An unusable head run never contributes samples or machine information to the
comparison. A limit or relative regression already proved by the usable runs
stays `failed` when another head run is unusable, so its cited check cannot be
removed; without such a failure, the unusable run keeps the level `weak`, even
if the usable samples are within budget. A check citing a run that cannot
count (a dirty head run, a base run) is treated the same way: the clean head
runs of that probe are still compared, so their failure stays `failed`, and
otherwise the citation keeps the check `weak`.

Usable runs that cannot be compared with the rest keep their samples in the
pool, so the pooled comparison is `weak`: a head or base run of the probe
without the metric (a run without `--metrics`, say), or a run timed on another
machine. They still cannot erase a relative regression that the head and base
runs of one machine already prove, with at least 5 samples on each side: that
metric stays `failed`, its note names those runs, and its cited check cannot be
removed. Only a run with no value of the metric at all is left out of that
comparison; a machine where a run misses it in some samples proves nothing,
since its other samples may contradict the regression.

An absolute limit failure needs no base comparison: one usable head sample
past the limit fails even if base is missing, either side has fewer than five
samples, or the runs came from different machines. Those gaps still prevent
relative comparison and never permit `ok`.

Derived quotients, absolute limits, relative changes and base spread are
compared exactly from the numbers' recorded decimal representations, and large
integer differences and overflowing intermediate sums keep the same
comparison. A regression equal to the budget is allowed (10 → 11 with a 10%
budget, for example); one beyond it is never excused by a rounding tolerance.
Only the numeric presentation is converted back to integers or floats. A
relative change or spread outside the report's numeric range is named as such
and its numeric detail is omitted, while its exact value still decides the
budget. A percentage too large to format directly keeps its scale explicit
(for example, `1e+308 × 100%`) in both the before-and-after overview and the
detailed metric table.

A perf level is its own before and after, so it needs no `proof`; a criterion
whose only automated level is perf still needs it in `levels`. Load,
concurrency and production metrics are out of scope: name them in
`limitations` when the criterion asks for them.
