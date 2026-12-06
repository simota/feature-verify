"""Apply a pinned tree's Git attributes without changing the caller's index or files."""
import contextlib
import os
from pathlib import Path, PurePosixPath
import subprocess
import tempfile

from vrecord import GIT_ISOLATION, RecordError, git, git_bytes


class AttributeSnapshot:
    def __init__(self, repo, directory):
        self.top = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
        git_dir = git(repo, "rev-parse", "--absolute-git-dir")
        self.directory = Path(directory)
        self.work = self.directory / "work"
        self.work.mkdir()
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env["GIT_INDEX_FILE"] = str(self.directory / "index")
        # Git substitutes %f in filter commands before the shell reads their quotes. Keep the
        # original directory in an environment value, so even a directory named %f stays literal.
        self.env["FEATURE_VERIFY_FILTER_CWD"] = str(self.top)
        # Ordinary discovery leaves GIT_DIR unset at a .git directory, but exports it for a
        # linked or explicitly configured worktree. Preserve that distinction for filters.
        source_dir = git(self.top, "rev-parse", "--git-dir")
        explicit_worktree = git(self.top, "config", "--get-regexp", r"^core\.worktree$", ok_codes=(0, 1))
        self.env["FEATURE_VERIFY_FILTER_GIT_DIR"] = source_dir if source_dir != ".git" or explicit_worktree else ""
        # Git 2.30 understands single-quoted key=value entries. Restore just the usual isolation
        # options: the snapshot's -c filter wrappers must not become a nested git's configuration.
        config_values = [GIT_ISOLATION[i + 1] for i, value in enumerate(GIT_ISOLATION) if value == "-c"]
        self.env["FEATURE_VERIFY_FILTER_CONFIG"] = " ".join("'" + value.replace("'", "'\\''") + "'"
                                                       for value in config_values)
        self.command = ["git", *GIT_ISOLATION, "-C", str(self.work),
                        f"--git-dir={git_dir}", f"--work-tree={self.work}"]
        config = git(repo, "config", "-z", "--get-regexp", r"^filter\..*\.(clean|smudge|process)$",
                     ok_codes=(0, 1))
        for entry in config.split("\0"):
            key, _, command = entry.partition("\n")
            if command:
                # Git exports our explicit worktree/index and command-line configuration into
                # its filter children. Restore the normal Git context too: merely changing cwd
                # would leave `git ls-files` and `git rev-parse` pointing at this snapshot.
                restore = ('cd "$FEATURE_VERIFY_FILTER_CWD" && '
                           'unset GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR && '
                           'if [ -n "$FEATURE_VERIFY_FILTER_GIT_DIR" ]; then '
                           'GIT_DIR=$FEATURE_VERIFY_FILTER_GIT_DIR; export GIT_DIR; else unset GIT_DIR; fi && '
                           'GIT_CONFIG_PARAMETERS=$FEATURE_VERIFY_FILTER_CONFIG && export GIT_CONFIG_PARAMETERS && '
                           'unset FEATURE_VERIFY_FILTER_CWD FEATURE_VERIFY_FILTER_GIT_DIR FEATURE_VERIFY_FILTER_CONFIG && ')
                # Relative filter programs and their Git commands still use the original checkout.
                # Only attribute selection is pinned; local filter configuration/programs are
                # trusted as they are for ordinary git checkout/hash-object operations.
                self.command.extend(("-c", f"{key}={restore}{{\n{command}\n}}"))

    def bytes(self, *args, stdin=None):
        try:
            result = subprocess.run([*self.command, *args], input=stdin, capture_output=True, env=self.env)
        except OSError as exc:
            raise RecordError(f"cannot run git with pinned attributes: {exc}", code=2) from exc
        if result.returncode:
            raise RecordError(f"git {' '.join(args)} failed with pinned attributes: "
                              f"{result.stderr.decode(errors='replace').strip()}", code=2)
        return result.stdout

    def git(self, *args, stdin=None):
        output = self.bytes(*args, stdin=stdin.encode("utf-8", "surrogateescape") if stdin is not None else None)
        text = output.decode("utf-8", "surrogateescape")
        return text if "-z" in args else text.rstrip("\n")


@contextlib.contextmanager
def attribute_directory(repo):
    """Keep snapshot files out of the checkout a filter may inspect with git ls-files."""
    top = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
    candidates = [top.parent]
    problem = None
    try:
        candidates.insert(0, Path(tempfile.gettempdir()).resolve())
    except (OSError, RuntimeError) as exc:
        problem = exc
    for parent in dict.fromkeys(candidates):
        # gettempdir() can fall back to cwd when system temp paths are unavailable. Resolve
        # before creating anything, including when TMPDIR is a symlink into this checkout.
        if parent == top or top in parent.parents:
            continue
        try:
            temporary = tempfile.TemporaryDirectory(prefix="feature-verify-attributes-", dir=parent)
        except OSError as exc:
            problem = exc
            continue
        with temporary as directory:
            yield directory
        return
    raise RecordError(f"{top}: cannot create attribute snapshot outside the checkout"
                      + (f" ({problem})" if problem is not None else ""), code=2)


@contextlib.contextmanager
def pinned_attributes(repo, ref):
    """An isolated index and attribute-only working tree at REF (Git 2.30 compatible).

    Some conversion commands do not load index attributes, so materialize every regular
    .gitattributes too. The private index prevents a missing/deleted attribute file from
    falling back to the live index. No other repository files are copied or checked out.
    """
    attributes = Path(git(repo, "rev-parse", "--git-path", "info/attributes"))
    attributes = attributes if attributes.is_absolute() else Path(repo) / attributes
    if attributes.is_file() and any(line.strip() and not line.lstrip().startswith("#")
                                    for line in attributes.read_text(errors="replace").splitlines()):
        raise RecordError(f"{attributes} sets attributes outside the repository")
    with attribute_directory(repo) as directory:
        snapshot = AttributeSnapshot(repo, directory)
        snapshot.git("read-tree", "--no-sparse-checkout", ref)
        symlinks = []
        for entry in git(repo, "ls-tree", "-r", "-z", "--full-tree", ref).split("\0"):
            info, _, name = entry.partition("\t")
            if PurePosixPath(name).name != ".gitattributes":
                continue
            mode, kind, oid = info.split()
            if kind != "blob" or mode not in ("100644", "100755"):
                # Git never follows a working-tree .gitattributes symlink. Do not let its
                # target text turn into attribute rules through the private index fallback.
                symlinks.append(name)
                continue
            relative = PurePosixPath(name)
            if relative.is_absolute() or any(part in ("..", ".git") for part in relative.parts):
                raise RecordError(f"{name}: unsafe attribute path at {ref}")
            path = snapshot.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(git_bytes(repo, "cat-file", "blob", oid))
        if symlinks:
            snapshot.git("update-index", "--force-remove", "-z", "--stdin",
                         stdin="".join(f"{name}\0" for name in symlinks))
        yield snapshot
