#!/usr/bin/env python3
"""Register a screenshot, video or trace taken outside a recorded test run.

    python3 artifact_capture.py OUT --kind screenshot|video|trace [--state before|after] [--repo DIR]
                                [--note TEXT] [--max-age SECONDS] FILE [FILE ...]

For evidence a browser tool produced during a manual walk-through (e.g. a
DevTools or Playwright MCP screenshot of the running app). Each FILE is copied
into OUT/evidence/<kind>/, hashed, and stamped with the commit and dirty state
of DIR (default: `meta.repo`); DIR must be a clean checkout of the pinned
head, though the FILEs themselves may sit untracked inside it. With
`--state before`, the capture shows the app without the change: DIR must be a
clean checkout of the pinned base (a worktree at `meta.base`). Each FILE must
have a suffix of its kind (.png .jpg .jpeg .webp, .webm .mp4 .mov, .zip) and
start like one (an image header, a WebM/MP4/QuickTime container, a zip), and
a FILE whose bytes are committed at head or base (a design mock, a fixture
image, or a copy of one) is refused. The file must have been written within
the last `--max-age` seconds (default 3600): that catches a picture left over from an
earlier session, not a fresh copy of an old one, so the reviewer still compares
what it shows with the build under review. Prefer `run_capture.py --collect`: a test run ties the
picture to an assertion, a manual capture only to a commit.

Exit codes: 0 registered, 1 refused (reason on stderr), 2 unreadable record.
"""
import argparse
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pairing import checked_layout, layout_beside  # noqa: E402
from vrecord import (  # noqa: E402
    IMAGE_KINDS, MEDIA_KINDS, MEDIA_SUFFIXES, STATES, RecordError, dirty_reason, git, git_commit, image_size, load, locked, register_artifact,
    registering, save, wait_for_own_children,
)
from git_attributes import pinned_attributes  # noqa: E402


def fresh_layout(picture):
    """Whether the layout beside PICTURE was written with it, not left from an earlier capture."""
    try:
        return layout_beside(picture).stat().st_mtime > picture.stat().st_mtime - 60
    except OSError:
        return False


def looks_like(path, kind):
    """Whether the file starts as its kind does: a playlist or manifest saved as .webm is no video."""
    if kind == "screenshot":
        return image_size(path) is not None
    with open(path, "rb") as fh:
        head = fh.read(12)
    if kind == "video":
        # WebM/Matroska's EBML header, or an ISO base media (MP4, QuickTime) box.
        return head.startswith(b"\x1a\x45\xdf\xa3") or head[4:8] in (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip", b"pnot", b"uuid")
    return head.startswith((b"PK\x03\x04", b"PK\x05\x06"))


FILTER_ATTRIBUTES = ("filter", "text", "eol", "crlf", "ident", "working-tree-encoding")


def representative_media_paths(repo, snapshot=None):
    """One tracked media path per distinct set of attributes that change how git stores it, and
    every path whose filter is given its name (%f, or a process filter), since that filter may
    store each one differently."""
    top = git(repo, "rev-parse", "--show-toplevel")
    run = snapshot.git if snapshot is not None else lambda *a, **kw: git(top, *a, **kw)
    names = [n for n in run("ls-files", "-z", "--full-name", "--",
                            *[f":(icase,top)*{suffix}" for suffix in MEDIA_SUFFIXES]).split("\0") if n]
    if not names:
        return []
    # check-attr takes path names relative to the working directory, not pathspecs.
    # Names on stdin: a repository with thousands of committed images would exceed ARG_MAX.
    fields = run("check-attr", "-z", "--stdin", "--cached", *FILTER_ATTRIBUTES,
                 stdin="".join(f"{name}\0" for name in names)).split("\0")
    attributes = {}
    for name, attribute, value in zip(fields[0::3], fields[1::3], fields[2::3]):
        attributes.setdefault(name, []).append((attribute, value))
    per_path = path_dependent_filters(repo)
    groups = {}
    for name in names:
        key = tuple(attributes.get(name, ()))
        if dict(key).get("filter") in per_path:
            key += (name,)
        if any(value != "unspecified" for _, value in key):
            groups.setdefault(key, name)
    return list(groups.values())


def path_dependent_filters(repo):
    """Filter drivers that are given the file's path: a clean command using %f, or a long-running
    `process` filter, which receives a pathname with every request. Git LFS's own process filter
    stores a pointer to the content alone, so it is checked once per attribute set like a plain
    filter: a repository with thousands of LFS media files would otherwise run it per file."""
    config = git(repo, "config", "-z", "--get-regexp", r"^filter\..*\.(clean|process)$", ok_codes=(0, 1))
    drivers = set()
    for entry in config.split("\0"):
        key, _, command = entry.partition("\n")
        driver, _, kind = key[len("filter."):].rpartition(".")
        if (kind == "process" and command.split()[:2] != ["git-lfs", "filter-process"]) or "%f" in command:
            drivers.add(driver)
    return drivers


def leftover_advice(repo, top, path, others):
    """What to do with a capture PATH saved inside the checkout: excused for this capture only, it
    makes every later run dirty unless the repository's own .gitignore ignores it. Judged as a
    later run is (dirty_reason: a submodule's own ignores count, local excludes do not); best
    effort, as the capture is already recorded. A tracked file the capture overwrote never gets
    here: the checkout was refused as dirty."""
    if top.resolve() not in path.resolve().parents:
        return None
    try:
        if dirty_reason(repo, others) is None:
            return None
    except RecordError:
        return None
    return f"{path.resolve()} is an untracked file in the checkout; delete it now, or every later run there is dirty"


def main(argv=None):
    wait_for_own_children()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("--kind", choices=MEDIA_KINDS, required=True)
    parser.add_argument("--state", choices=STATES, default="after")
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
            for path in paths:
                if not path.is_file() or path.is_symlink():
                    raise RecordError(f"{path}: not a regular file")
                if MEDIA_SUFFIXES.get(path.suffix.lower()) != args.kind:
                    raise RecordError(f"{path}: not a {args.kind} file "
                                      f"({', '.join(s for s, k in MEDIA_SUFFIXES.items() if k == args.kind)})")
                if not looks_like(path, args.kind):
                    raise RecordError(f"{path}: its content is not a {args.kind} of that format")
            # A browser tool may save the capture inside the checkout; the capture itself is not a change.
            pin = "base" if args.state == "before" else "head"
            if pin not in record["meta"]:
                raise RecordError("no base is pinned; a before capture needs record.py init --base "
                                  "<the commit before the feature> in a new output directory")
            layouts = {path: layout_beside(path) for path in paths if args.kind in IMAGE_KINDS and fresh_layout(path)}
            commit, reason = git_commit(repo), dirty_reason(repo, [*paths, *layouts.values()])
            if commit != record["meta"][pin] or reason:
                raise RecordError(f"{repo} is at {commit[:12]}{f' ({reason})' if reason else ''}, "
                                  f"not a clean checkout of the pinned {pin}")
            # Compared by content, so a copy of a committed mock or fixture image is refused wherever it is.
            # --full-tree: meta.repo may be a package inside a monorepo; mocks live anywhere in it.
            # Both pinned trees, whichever the checkout is: a before capture's base lacks a mock the
            # change committed, and an after capture's head lacks one the change deleted.
            pins = {record["meta"]["head"], record["meta"].get("base")} - {None}
            committed = {entry.split()[2] for tree in {"HEAD", *pins} for entry in
                         git(repo, "ls-tree", "-r", "-z", "--full-tree", tree).split("\0")
                         if len(entry.split()) > 2 and entry.split()[1] == "blob"}
            hashes = [{blob} for blob in
                      git(repo, "hash-object", "--no-filters", "--", *[str(p.resolve()) for p in paths]).split()]
            # Filtered files (Git LFS, text normalization) are stored as other blobs than the bytes a
            # checkout writes. Use each pin's own attributes: base may not know a filter or media
            # path that head added. Attribute snapshots never change the user's index or checkout.
            top = git(repo, "rev-parse", "--show-toplevel")
            for tree in {commit, *pins}:
                with pinned_attributes(repo, tree) as attributes:
                    for path_spec in representative_media_paths(repo, attributes):
                        filtered = attributes.git("hash-object", f"--path={path_spec}", "--",
                                                  *[str(p.resolve()) for p in paths]).split()
                        for known, blob in zip(hashes, filtered):
                            known.add(blob)
            for path, blobs in zip(paths, hashes):
                if blobs & committed:
                    raise RecordError(f"{path}: the same bytes are committed to the repository; a picture "
                                      "in the repository is not a capture of the running feature")
                age = time.time() - path.stat().st_mtime
                if age < -1:
                    raise RecordError(f"{path}: modified {-age:.0f}s in the future; check the clock and capture it again")
                if age > args.max_age:
                    raise RecordError(f"{path}: modified {age:.0f}s ago, more than --max-age {args.max_age:g}; "
                                      "capture it again")
            with registering(args.out, record) as allocator:
                entries = []
                for path in paths:
                    entries.append(register_artifact(args.out, record, path, args.kind, allocator=allocator, commit=commit,
                                                     manual=True, note=args.note))
                    if path in layouts:
                        entries.append(register_artifact(args.out, record, checked_layout(layouts[path]), "layout", allocator=allocator,
                                                         commit=commit, manual=True, describes=entries[-1]["id"]))
                save(args.out, record)
            for entry in entries:
                print(f"{entry['id']} {entry['kind']} {entry['path']} sha256:{entry['sha256'][:12]}")
            for path in paths:
                advice = leftover_advice(repo, Path(top), path, [p for p in paths if p != path])
                if advice:
                    print(f"warning: {advice}", file=sys.stderr)
    except RecordError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return exc.code
    except OSError as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
