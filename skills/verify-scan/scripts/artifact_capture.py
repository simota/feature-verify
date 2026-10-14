#!/usr/bin/env python3
"""Register a screenshot, video or trace taken outside a recorded test run.

    python3 artifact_capture.py OUT --kind screenshot|video|trace [--repo DIR] [--note TEXT] FILE [FILE ...]

For evidence a browser tool produced during a manual walk-through (e.g. a
DevTools or Playwright MCP screenshot of the running app). Each FILE is copied
into OUT/evidence/<kind>/, hashed, and stamped with the commit and dirty state
of DIR (default: `meta.repo`); DIR must be a clean checkout of the pinned
head, though the FILEs themselves may sit untracked inside it; a FILE
committed to the repository (a design mock, a fixture image) is refused. The file must have been written within the last
`--max-age` seconds (default 3600), so an old picture cannot stand in for the
build under review. Prefer `run_capture.py --collect`: a test run ties the
picture to an assertion, a manual capture only to a commit.

Exit codes: 0 registered, 1 refused (reason on stderr), 2 unreadable record.
"""
import argparse
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vrecord import (  # noqa: E402
    MEDIA_KINDS, RecordError, git, git_commit, git_dirty, load, locked, register_artifact, registering, save,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--kind", choices=MEDIA_KINDS, required=True)
    parser.add_argument("--repo")
    parser.add_argument("--note")
    parser.add_argument("--max-age", type=float, default=3600)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    try:
        if not math.isfinite(args.max_age) or args.max_age <= 0:
            raise RecordError("--max-age must be a finite number greater than zero")
        with locked(args.out):
            record = load(args.out)
            repo = Path(args.repo or record["meta"]["repo"])
            paths = [Path(name) for name in args.files]
            # A browser tool may save the capture inside the checkout; the capture itself is not a change.
            commit, dirty = git_commit(repo), git_dirty(repo, paths)
            if commit != record["meta"]["head"] or dirty:
                raise RecordError(f"{repo} is at {commit[:12]}{' (dirty)' if dirty else ''}, "
                                  "not a clean checkout of the pinned head")
            top = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
            inside = [str(p.resolve()) for p in paths if top in p.resolve().parents]
            tracked = {(top / name).resolve() for name in
                       (git(repo, "ls-files", "-z", "--full-name", "--", *inside) if inside else "").split("\0")
                       if name}
            for path in paths:
                if not path.is_file() or path.is_symlink():
                    raise RecordError(f"{path}: not a regular file")
                if path.resolve() in tracked:
                    raise RecordError(f"{path}: committed to the repository; a picture in the repository "
                                      "is not a capture of the running feature")
                age = time.time() - path.stat().st_mtime
                if age > args.max_age or age < -1:
                    raise RecordError(f"{path}: stale or future-dated; capture it again")
            with registering(args.out, record):
                entries = [register_artifact(args.out, record, path, args.kind, commit=commit,
                                             manual=True, note=args.note) for path in paths]
                save(args.out, record)
            for entry in entries:
                print(f"{entry['id']} {args.kind} {entry['path']} sha256:{entry['sha256'][:12]}")
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
