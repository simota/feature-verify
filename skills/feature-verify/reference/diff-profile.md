# Diff profile — a lighter check scoped to what the change touches

**Read when:** SCOPE, only when the requester asks for a lighter or quicker
check, or one scoped to the change ("軽く", "簡易で", "差分に応じて").

## When to use it

Only on the requester's request, *never on your own judgement*: a small diff is
not a request. Pass `--profile auto` to `record.py init` with `--base`, leave
out `--require-use-cases` (the profile sets it when the files need it), and
record the requester's words in `decisions`, so a reader can trace every waived
requirement back to the request. Without the request, initialize as usual; the
default `full` profile requires everything.

## What it computes

`scripts/diff_profile.py` classifies every file `git diff <base> <head>` lists
(renames as a deletion and an addition) by fixed rules, first match wins:

| Surface | Files |
|---|---|
| `app` | Dependency, build and CI files (manifests, lock files, `Dockerfile`, `Makefile`, `.github/`), a moved submodule, and every file no rule below names: scripts and components (`.js`, `.ts`, `.vue`…), templates (`.html`, `.erb`), `.php`, configuration |
| `schema` | `migrations/`, `alembic/`, `.sql`, `schema.rb`, `.prisma` |
| `test` | `tests/`, `test/`, `spec/`, `e2e/` where the name is reliable (below), `__tests__/`, `test_*.py`, `*_test.*`, `*.test.*`, `*.spec.*` |
| `doc` | `docs/` where the name is reliable (below), `.md`, `.rst`, `.adoc`, `LICENSE`, `CHANGELOG` |
| `style` | Stylesheets, images, fonts, `.po`, translation catalogues (`.json`, `.yml`, `.properties`, `.xlf`…) in `locales/` and `i18n/` |
| `logic` | Server and library code (`.py`, `.go`, `.rb`, `.java`, `.kt`, `.rs`, `.cs`, `.ex`, `.scala`, C/C++) outside `templates/`, `views/`, `components/` and `pages/` |

A screen can live in a directory of any name (`app/spec/page.tsx`,
`resources/views/test/index.blade.php`), so a wrong guess has to make the
profile heavier. A test or document directory name is reliable at the top of
the repository, at the top of a package (`packages/*/`, `apps/*/`, `libs/*/`,
`services/*/`, `crates/*/`, `frontend/`, `backend/`, `client/`, `server/`),
anywhere below such a directory, and in `src/test/java` and its siblings
(`kotlin`, `scala`, `groovy`, `resources`). Elsewhere the file's own name and the
other rules decide: `app/docs/page.tsx` and a helper such as
`src/cart/tests/render.ts` are `app`, `app/docs/logo.png` is `style`. A file
those rules call `logic` or `doc` stays `test` in a test directory and `style`
in a translation directory. Code in a translation directory
(`src/i18n/index.ts`, also `i18n/en.ts`) is `app`.

The output-wide requirements follow from the union of the surfaces:

| Requirement | Needed when the change has |
|---|---|
| Use cases (plans, two complete head attempts, steps, review videos, the demo) | `app` |
| A reviewed before and after screenshot in the output | `app` or `style` |
| A reviewed before and after video in the output | `app` |
| A before and after schema snapshot pair (`reference/data-model.md`) | `schema` |

A change of `doc` files only is refused: there is no behaviour to verify.

## What it never waives

Everything else in the Run contract holds: criteria from the source and their
fresh review, the regression surface, clean head runs, two passing e2e runs,
a before result for every criterion's tests, `proof` checks, verdict
ceilings. Levels are still chosen from the behaviour: a `logic` change whose
result a user sees still carries `visual` on that criterion, with its before
and after observations. Only the "every output shows one of each" rule goes.

## The gate

The profile sits in `meta.profile`, pinned by `init`: a fragment cannot
change it. `contract_check.py` classifies the stored files again and, while
the repository is reachable, compares them with `git diff` of the pinned
commits; a profile lighter than either fails the gate. When the rules change
version, start over in a new output directory with `--profile auto`. The
dashboard lists the classified files and waived requirements; `summary.html`
names what was left out without file names.
