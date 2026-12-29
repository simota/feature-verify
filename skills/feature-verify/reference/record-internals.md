# Record internals: identity, integrity and cleanliness checks

**Read when:** a message names one of these fields or checks and
`reference/record-schema.md` does not explain it, or a script is being changed.

## Contents

- Environment and artifact IDs
- Dirty checkouts
- Fields a capture may add
- JUnit file identity
- Image integrity and comparison limits
- Manual captures and Git filters
- Keyframe times and decoder errors
- JUnit cases and project identity
- Counterexample and mutation rules
- Scenario, movie and demo fields

- Environment and artifact IDs
- Dirty checkouts
- Fields a capture may add
- JUnit file identity
- Image integrity and comparison limits
- Manual captures and Git filters
- Keyframe times and decoder errors

## Environment and artifact IDs

New captures also carry `environment`: the run's `namespace`, canonical
`checkout_id`, loopback `host`, named `ports`, `runtime_dir` and
`browser_profile_dir`. These values describe the environment issued to the
command, not proof that the application consumed it; no credentials or full
process environment are stored. Temporary paths are removed after capture,
so keep evidence in the checkout's ignored output paths. Older records without
this optional field remain readable. See `reference/parallel-execution.md`
for connecting application services to the assigned environment.

The record and dashboard use one shared lock and atomic writes. The internal
`.verification.lock` is the only implicitly allowed hidden output.

Capture, manual-media and keyframe batches allocate artifact IDs within their
locked registration transaction. They reuse the maximum recorded ID but still
check each candidate against orphan evidence filenames before creating a destination
exclusively. This preserves the next available ID order even when directory
timestamps cannot distinguish changes. Allocation state is never stored in the
record or reused by a later transaction; file hashes, symlink checks and failure
cleanup still apply.

## Dirty checkouts

Dirty ignores local git settings: only the repository's `.gitignore` files hide
an untracked file (`.git/info/exclude` and `core.excludesFile` do not), apart
from operating-system and editor files (`.DS_Store`, `._*`, `Thumbs.db`,
`desktop.ini`, swap files, `.idea/`, `.vscode/`, `.fleet/`). A non-empty
`.git/info/attributes` is dirty; an index entry marked assume-unchanged or
skip-worktree is dirty when its content differs, including when its literal name
contains quotes, newlines or non-UTF-8 bytes; replacement objects,
`core.fsmonitor`, `core.attributesFile` and `GIT_*` environment variables are
ignored, as are a repository's external diff and textconv drivers. An
untracked `.gitignore` or `.gitattributes` is dirty even when it ignores itself,
except inside a directory a tool owns and nothing tracked lives in (one with a
`CACHEDIR.TAG` carrying the specification's signature, a `pyvenv.cfg` naming
its `home`, or under `node_modules`), or a directory a `.gitignore` in the
repository already ignores. A checked-out submodule is held to the same rules,
whatever `submodule.<name>.ignore` says. A run records why it is dirty in `dirty_reason`. The
hashes still cannot prove the workspace was not prepared to deceive (README,
*Evidence integrity and limits*).

## Fields a capture may add

Capture may add `checkout_problem`, `capture_problems`, `dirty_reason`,
`overlay_sha256`, `overlay_artifact` (a copy of the overlay), `demo_spec`,
`demo_spec_sha256`, `demo_spec_artifacts` (a demo run's untracked spec and helpers, and their copies;
the run is then dirty with that reason, `reference/cross-application.md`), `video_spec`,
`video_spec_sha256`, `video_spec_artifacts` (a use-case run's untracked recording spec and helpers by
path in the repository, and their copies; the run stays clean, and is unusable when they differ from
the use case's first run), `junit_paths_artifact`
(the path-identity snapshot described below) and `mutation` to a
run, and `origin` to an artifact. Screenshots and keyframes carry
`width`/`height` read from the image header (both or neither); keyframes
carry `at_s` (a reported time rounded to milliseconds, or an interval estimate
marked `at_s_estimated` when ffmpeg's frame times are missing or invalid;
scene-mode frames then omit `at_s`), and a contact sheet carries
`sheet: true` with `frames`, the IDs it tiles. A `narration` (`narrate.py`)
carries `derived_from` (its video), `cues_sha256` (the digest of the captions it
speaks), `tts` and `voice`; it is never evidence. These preserve runtime checkout changes,
media collection diagnostics, overlay hashes and original file locations.

## JUnit file identity

A case's absolute `file` attribute is compared relative to its recorded repository
root (`cwd` for old records without `cwd_in_repo`), so the same test in the head
checkout and a base worktree is one identity.
Relative `file` spellings with `./` or redundant `/` separators also name the
same test when comparing runs. The stored JUnit and selector spelling are
unchanged. Missing paths, different files and projects remain distinct. A `..`
segment cannot be collapsed lexically because it may cross a symlink: a new
capture resolves it before freezing its identity, while a legacy record without
that information cannot count. No current checkout is needed to evaluate the
saved identities, and repeated aliases in one run stay ambiguous.
Reporters disagree on what a relative `file` is relative to, so when both
spellings are relative, a pass, a before result or a counterexample matches
only from a run at the same `cwd_in_repo` (records from before that field
compare as they always did); a failure, a skip or a second case of that name
in a head run is still found from any of them.

New captures record `junit_paths_version: 2`. Every distinct nonempty `file`
spelling is resolved once during capture, including relative paths, `..`, and
symlinks lexically inside the checkout. A run with file attributes adds an owned
`other` artifact, `junit_paths_artifact`, containing `version: 2`, the checkout
`root`, command `cwd`, raw `junit_sha256`, and `paths`, the complete mapping from
the raw spellings to normalized checkout-relative identities. Its ownership,
hash, version, XML/root/cwd binding and exact path set must all validate before
any identity is used. A run without file attributes needs no mapping artifact.
The version marker prevents a missing snapshot from silently using legacy
lexical interpretation. Repeated aliases remain separate cases, so duplicate
results do not become a unique pass.

For a relative spelling, capture checks both the checkout root and command cwd.
If the existing candidates identify different files, the relative base is
ambiguous and the run cannot count. If the existing candidates identify one
regular file inside the checkout, its identity is fixed. Missing ordinary
relative names may still describe generated or virtual tests: these retain
their lexical identity and the existing cwd separation only when all candidate
paths stay inside the checkout, without unresolved parent traversal. Missing
targets outside the checkout, symlink loops and non-regular sources do not
qualify for this compatibility rule.

An unbound or ambiguous path is recorded as `null` in the snapshot. Capture keeps
the run, exit code, log and raw JUnit, exits 3, and the run cannot count. Removing
or retargeting a source alias, or archiving the report after deleting the
checkouts, cannot change a complete captured identity. Evaluation never consults
the current source filesystem or rewrites the original JUnit.

Legacy records retain their old external-absolute snapshot format and safe
lexical interpretation when read alone. A legacy parent-traversing spelling
without a captured mapping cannot count. Legacy captures cannot establish the
new format's complete binding: when file-bearing legacy and version-2 runs of
the same level are mixed, the legacy runs cannot supply a passing test, repeat,
before result or falsification for a unit/e2e check, and existing citations cannot be removed while
those identities are unresolved. This is a comparison gap, not corrupt evidence:
intact recorded failures still count, including a failure in an uncited repeat
or an observed mismatch. Adding a new run or declaring NotApplicable cannot
erase those failures. A clean legacy head run otherwise keeps that level from
passing. Recapture in a new output directory instead of guessing the missing
historical filesystem state.
Legacy records do not acquire protection for internal symlinks that they never
captured. Use the updated capture, gate and renderer together; older evaluators
cannot enforce the new version marker or the complete mapping.

## Image integrity and comparison limits

PNG comparisons include transparency, including the `tRNS` transparent colour
in greyscale and RGB images: replacing a transparency key with an equivalent
alpha channel does not show a change. RGB values hidden by zero alpha do not
count as changes either; changes to alpha or to a colour with nonzero alpha
still count.

PNG integrity checks stream chunks and decompressed data in fixed 64 KiB
blocks, without retaining an RGBA image or adding it to the comparison cache.
They check checksums, image headers, end chunks, zlib completion, scanline
lengths and filter bytes, including 16-bit, packed and Adam7 images. Known
corruption makes the PNG broken evidence, so failure to compare it cannot
strengthen a verdict. Partial indexed palettes also check reconstructed
indices within a 16 MiB work budget (including row overhead) and, when
previous rows are needed, a 16 MiB temporary storage budget. Above those
budgets, structural and compressed-data checks still complete; palette
reconstruction is explicitly unsupported.

Pixel comparison has separate limits: 4,000,000 pixels, 48 MiB of estimated
decode memory including row objects and temporary buffers, and a 16 MiB total
RGBA cache. Larger valid captures still pass the streaming integrity checks and
remain available for visual review; their pixel comparison is reported as
unsupported, never as identical. Valid 16-bit, Adam7 or low-bit-depth PNGs
outside the pixel decoder's support, and unknown critical extensions, also keep
their existing visual-review path. Within one render, the report's comparison
section reuses each ordered image pair's difference result and encoded
difference image under a separate 16 MiB budget including retained keys and
result metadata. Viewer IDs and captions stay specific to each criterion. This
cache is discarded after the section; later renders recheck evidence hashes and
recompute their differences.

## Manual captures and Git filters

Manual captures are checked against committed bytes and Git's filtered form
under each compared pin's own `.gitattributes`. Both pins are compared,
whichever one the checkout is: a before capture also checks media paths and
nested attribute rules added at head, including paths absent from a sparse
checkout, and an after capture also checks a mock the change deleted from
base. The checks use a private index and attribute snapshot and leave both
checkouts unchanged. The snapshot stays outside the source checkout; capture
is refused before registration if no external temporary directory is
writable. Local filter commands and their external inputs remain trusted; the
snapshot fixes attribute selection, not the filter programs themselves.
Recapture older evidence if a committed mock may have passed through different
base/head attributes; existing records are not rewritten.

## Keyframe times and decoder errors

Each frame is a `keyframe` artifact with `derived_from` set to the video,
`at_s` (its presentation time from ffmpeg's numbered `showinfo` frame records,
rounded to milliseconds; with `--every`, the frame on screen at that time, never a
later one) and `width`/`height`. Decimal and scientific notation are accepted;
video metadata is not a source of timestamps or duration. Missing, malformed,
non-finite, negative or misaligned frame times fall back to interval positions
marked `at_s_estimated`, or unknown times in scene mode. Repeated frame numbers
make the times ambiguous even past `--max`; multiple duration headers
(including `N/A`) leave the duration unknown. Log lines imitated by metadata
keys containing newlines are rejected too. The flag distinguishes a reported
time from an estimate; it does not promise sub-millisecond precision. Distinct
frames within one millisecond can share a recorded time and be grouped in the
filmstrip or captions.

Extraction refuses decoder errors even when ffmpeg returns zero, so a damaged
recording cannot silently turn missing or concealed frames into registered
keyframe evidence. Narration also decodes the complete source before copying
its video stream, and refuses decoder or muxing errors without registering a
narrated copy. Recapture damaged media instead of treating a playable fragment
as a complete recording.

## JUnit cases and project identity

A JUnit case is `passed`, `failed`, `error`, `skipped` or `flaky` (Surefire's
`flakyFailure`/`flakyError`: it failed, then passed on a rerun, so the build
passed). A flaky case at head fails its check; it never counts as a
counterexample. Cases with `status="notrun"`, `result="suppressed"` or
`result="skipped"` are skipped even without a `<skipped>` child, as in
GoogleTest's disabled cases. Failure, error and flaky child elements still
take precedence over those attributes.

A case whose `system-out` or `system-err` names files as `[[ATTACHMENT|path]]`
lines records them, distinct and in order, as `attachments` (at most 64). The
dashboard derives from them which test attached each collected file of the
same run (`vrecord.produced_by`; a keyframe inherits its video's). Like every
parsed field they must equal a re-parse of the hashed XML, and no check, level
or verdict reads them. A record written before they were parsed is read with
them from its XML.

When a file repeats a case — Playwright writes it once per
project — the case records `project` from its enclosing testsuite, and a check
cites it as `chromium::cart.spec.ts::total`. A case that is unique in its file
keeps its suite's hostname as `suite` instead (a blank hostname or `file` is
not kept). The two directions are treated differently. A failure is never
hidden by a guess about projects: a head run whose case of the same test
failed fails the check unless that run names a
different `project` explicitly (so a failing chromium-only or firefox-only rerun
fails it). A pass or a counterexample must be the same project: an e2e check
reads a `suite` as the project when the citation names it (`chromium::…`) or
when a run that counts reports that test under a project of that name (pytest
and vitest write the machine's name there, which a container changes from run
to run), so a firefox-only base run is no counterexample for a chromium check.

Every reader validates record shape, field types, enum values, unique IDs and
JUnit counts. Duplicate JSON keys and non-finite numbers (or integers past a
float's range) are refused. A check must identify one case uniquely, including across repetitions. Parsed results
are compared with the hashed XML, and log/JUnit artifacts must belong to the
run that cites them. Repeated and counterexample runs use the same integrity
and completion checks as the directly cited run; counterexamples additionally
match its level and case identity. Skipped or ambiguous results are not passes.
If an older recorder saved an unrun case as passed, its cached results disagree
with the XML and the run cannot count; capture again in a new output directory.

Visual/video evidence from a run requires a valid clean head run (a before one, a usable base run); keyframes also
require an intact, pinned source video. Manual captures are explicitly marked
`manual`, not inferred solely from their commit field.

## Counterexample and mutation rules

A `mutant` run needs a change to tracked files, kept as its
`mutation` diff, and counts as a counterexample only when its checkout was
changed (`dirty`), its `mutation` artifact is its own and intact, and the diff
changes no test code — nothing under a test directory (`tests/`, `spec/`,
`__tests__/`, `e2e/`, `fixtures/`, …), no test, spec or helper file
(`test_*.py`, `*_test.go`, `*_spec.rb`, `*.spec.ts`, `CartTest.java`,
`conftest.py`), no runner configuration or manifest that defines the test
command (`playwright.config.ts`, `pytest.ini`, `package.json`, `pyproject.toml`,
`Makefile`, `pom.xml`, …), no submodule moved to another commit — and not the
file the cited test is defined in (its `file`, or what its classname names): a
test broken by editing test code shows nothing, and neither does one broken by
editing a file the run's command names (`python suite.py`; a path that climbs
out of the run's directory through a parent is resolved against its
`cwd_in_repo`). These are
conventions, not a proof, and which other files a command reads (a runner script, an inherited
`$RUNNER`) cannot be told from it, so `run_capture.py` refuses a mutation
outside the non-test files the pinned change modified, and a mutant run counts only in a record with a pinned base;
the mutation diff stays linked from the report for the reader to judge.

## Scenario, movie and demo fields

An e2e capture with `--use-case UC-001 --scenario-results <path>` owns the
scenario's result, raw videos and output attachments. The raw result contains
`use_case`, the recorder-issued `run_token`, one `correlation_id`, observed
system revisions and ordered checkpoint `actual` values. Paths are normalized
to same-run artifact IDs during capture; original and normalized JSON are
retained as hashed artifacts. The `run.scenario` binding carries `use_case`,
`run_token`, `plan_sha256`, `source_artifact`, `manifest_artifact` and the
normalized `manifest`. No fragment can manufacture or replace this binding.

`use_case_video.py` writes a `review_video` artifact with its use case, run,
commit, source IDs, ordered chapters and an input digest. Changes to its
source evidence or evaluated judgments make that movie stale. A generated
movie is a presentation of recorded evidence and is never an artifact that
can satisfy an ordinary `video` observation. Raw recordings and keyframes
remain necessary under the existing rules.

`before_after_video.py` writes a `before_after_video` artifact with its use
case, `runs` (the base run, then the head run), the head commit, the source IDs
of both, ordered chapters and an input digest over both attempts' digests.

A demo run (`run_capture.py --demo-results`) carries `demo`: `run_token`,
`plans_sha256`, the captured raw manifest `source_artifact`, and the
normalized `manifest` (its `video` an artifact ID) with `manifest_artifact`;
`demo_problem` says why it could not be bound. It is never a use-case attempt.
`demo_video.py` writes a `captions` artifact (the WebVTT subtitles) and one
`demo_video` artifact: `runs` (the demo run), `commit`, `sources` (its
recording and both manifests), `captions`, `chapters` (`use_case`, `start_s`,
`end_s`, one per use case, on the recording's own timeline),
`video_duration_s` and `input_sha256`. Like a review video it is never evidence.

An artifact's optional `use_case` field must be a valid `UC-001`-style ID
whenever present, including on raw evidence. Invalid optional metadata is
an unreadable-record error; it cannot reach the dashboard as an unchecked value.
