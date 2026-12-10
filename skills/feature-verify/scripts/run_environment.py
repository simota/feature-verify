"""Private runtime resources for one capture, shared by all its repetitions.

Port leases coordinate feature-verify processes on this host and user, including
independent clones and worktrees. The application must consume the supplied
ports and namespace. An unrelated process can still take a port between the
probe closing and the application's bind; fail startup instead of reusing it.
"""
import contextlib
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import tempfile

from vrecord import RecordError


HOST = "127.0.0.1"
# Do not derive these from TMPDIR: different checkouts may inherit different
# temporary directories, but their port leases must use one host-wide registry.
# Restricted hosts can explicitly choose an existing shared directory; all
# parallel captures on that host/user must use the same setting.
STATE_ROOT = Path(os.environ.get("FEATURE_VERIFY_STATE_DIR", "/tmp"))
PORT_LEASE_ROOT = STATE_ROOT / f"feature-verify-ports-{os.getuid()}"
RUNTIME_ROOT = STATE_ROOT
PORT_ATTEMPTS = 128
PORT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
OWNED_ENV = frozenset({
    "FEATURE_VERIFY_NAMESPACE", "FEATURE_VERIFY_CHECKOUT_ID", "FEATURE_VERIFY_RUNTIME_DIR",
    "FEATURE_VERIFY_BROWSER_PROFILE_DIR", "FEATURE_VERIFY_HOST", "FEATURE_VERIFY_RUN_TOKEN",
    "FEATURE_VERIFY_USE_CASE", "FEATURE_VERIFY_DEMO",
})
OWNED_PREFIXES = ("FEATURE_VERIFY_PORT_", "FEATURE_VERIFY_URL_")


@dataclass(frozen=True)
class RunEnvironment:
    namespace: str
    env: dict
    metadata: dict
    pass_fds: tuple = ()


def normalize_port_names(port_names):
    """Validate CLI service names before allocating any runtime resources."""
    if isinstance(port_names, str):
        raise RecordError("--port names must be supplied separately")
    normalized = []
    for name in port_names:
        if not isinstance(name, str) or PORT_NAME.fullmatch(name) is None:
            raise RecordError("--port names must start with an ASCII letter and contain only "
                              "letters, digits or underscores (at most 32 characters)")
        canonical = name.upper()
        if canonical in normalized:
            raise RecordError(f"--port {name}: duplicate service name (case-insensitive)")
        normalized.append(canonical)
    return tuple(normalized)


def child_environment(extra_env=None):
    """Do not let a previous capture's context or scenario token leak into a run.

    Unknown FEATURE_VERIFY_* variables remain available for application extensions;
    only recorder-owned names and its dynamic port/origin names are replaced.
    """
    environment = {key: value for key, value in os.environ.items()
                   if key not in OWNED_ENV and not key.startswith(OWNED_PREFIXES)}
    environment["CI"] = "1"
    environment.update(extra_env or {})
    return environment


def _private_owned(info, directory=False):
    expected_type = stat.S_ISDIR if directory else stat.S_ISREG
    return (expected_type(info.st_mode) and info.st_uid == os.getuid()
            and not (stat.S_IMODE(info.st_mode) & 0o077)
            and (directory or info.st_nlink == 1))


def _open_lease_root():
    """Open the private directory itself; never follow its final symlink."""
    root = Path(PORT_LEASE_ROOT)
    try:
        try:
            root.mkdir(mode=0o700)
        except FileExistsError:
            pass
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise RecordError(f"cannot open port lease directory {root}: {exc}") from exc
    if not _private_owned(os.fstat(fd), directory=True):
        os.close(fd)
        raise RecordError(f"{root}: port lease directory must be private and owned by this user")
    return fd


def _open_port_lock(root_fd, port):
    """Relative open keeps a replaced directory path from redirecting the lease."""
    name = f"port-{port}.lock"
    try:
        fd = os.open(name, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600, dir_fd=root_fd)
    except OSError as exc:
        raise RecordError(f"cannot open port lease {name}: {exc}") from exc
    if not _private_owned(os.fstat(fd)):
        os.close(fd)
        raise RecordError(f"{name}: port lease must be a private regular file owned by this user")
    return fd


def _candidate_socket():
    """Keep the OS-selected port bound until every requested lease is acquired."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((HOST, 0))
    except PermissionError as exc:
        probe.close()
        raise RecordError(f"this host refuses to bind a local port on {HOST} ({exc.strerror}); "
                          "run the capture where local services may listen, or without --port") from exc
    except BaseException:
        probe.close()
        raise
    return probe


@contextlib.contextmanager
def _leased_ports(names, namespace):
    if not names:
        yield {}, ()
        return
    root_fd = _open_lease_root()
    descriptors, probes, ports = [], [], {}
    try:
        for name in names:
            for _ in range(PORT_ATTEMPTS):
                probe = _candidate_socket()
                fd = None
                try:
                    port = probe.getsockname()[1]
                    fd = _open_port_lock(root_fd, port)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        os.close(fd)
                        fd = None
                        probe.close()
                        continue
                    # Diagnostic only: ownership is the held flock, not stale file contents.
                    payload = json.dumps({"namespace": namespace, "pid": os.getpid()}).encode("ascii")
                    os.ftruncate(fd, 0)
                    os.pwrite(fd, payload, 0)
                    descriptors.append(fd)
                    probes.append(probe)
                    ports[name] = port
                    break
                except BaseException:
                    if fd is not None:
                        os.close(fd)
                    probe.close()
                    raise
            else:
                raise RecordError(f"cannot lease a free port for {name} after {PORT_ATTEMPTS} attempts")
        for probe in probes:
            probe.close()
        probes.clear()
        yield ports, tuple(descriptors)
    finally:
        for probe in probes:
            probe.close()
        for fd in descriptors:
            os.close(fd)
        os.close(root_fd)
        # Never unlink lock files: waiters must keep locking the same inode.
        # Close instead of LOCK_UN: a running child inherits these descriptors,
        # keeping its leases when the recorder itself is killed with SIGKILL.


@contextlib.contextmanager
def isolated_environment(checkout, port_names=()):
    """Yield fresh runtime names/paths and retain port leases until capture ends."""
    names = normalize_port_names(port_names)
    checkout = Path(checkout).resolve()
    if not Path(RUNTIME_ROOT).is_absolute() or not Path(PORT_LEASE_ROOT).is_absolute():
        raise RecordError("FEATURE_VERIFY_STATE_DIR must be an absolute shared directory; use the same "
                          "value for all parallel captures on this host")
    if not Path(RUNTIME_ROOT).is_dir():
        raise RecordError(f"runtime root {RUNTIME_ROOT} is not a directory; create a shared directory "
                          "outside the checkout and set FEATURE_VERIFY_STATE_DIR to its absolute path "
                          "for all parallel captures on this host")
    runtime_parent = Path(RUNTIME_ROOT).resolve()
    if runtime_parent == checkout or checkout in runtime_parent.parents:
        raise RecordError(f"runtime directory root {runtime_parent} is inside checkout {checkout}; "
                          "set FEATURE_VERIFY_STATE_DIR to a shared directory outside the checkout")
    checkout_id = hashlib.sha256(os.fsencode(str(checkout))).hexdigest()[:12]
    namespace = f"vs_{checkout_id}_{secrets.token_hex(8)}"
    try:
        holder = tempfile.TemporaryDirectory(prefix=f"{namespace}_", dir=runtime_parent)
    except PermissionError as exc:
        raise RecordError(f"runtime root {runtime_parent} is not writable ({exc.strerror}); set "
                          "FEATURE_VERIFY_STATE_DIR to a writable absolute directory outside the checkout, "
                          "the same for all parallel captures on this host") from exc
    with holder as temporary:
        runtime = Path(temporary).resolve()
        temporary_files = runtime / "tmp"
        profile = runtime / "browser-profile"
        temporary_files.mkdir(mode=0o700)
        profile.mkdir(mode=0o700)
        with _leased_ports(names, namespace) as (ports, descriptors):
            environment = {
                "FEATURE_VERIFY_NAMESPACE": namespace,
                "FEATURE_VERIFY_CHECKOUT_ID": checkout_id,
                "FEATURE_VERIFY_RUNTIME_DIR": str(runtime),
                "FEATURE_VERIFY_BROWSER_PROFILE_DIR": str(profile),
                "FEATURE_VERIFY_HOST": HOST,
                "TMPDIR": str(temporary_files), "TMP": str(temporary_files), "TEMP": str(temporary_files),
                "COMPOSE_PROJECT_NAME": namespace,
            }
            for name, port in ports.items():
                environment[f"FEATURE_VERIFY_PORT_{name}"] = str(port)
                environment[f"FEATURE_VERIFY_URL_{name}"] = f"http://{HOST}:{port}"
            metadata = {"namespace": namespace, "checkout_id": checkout_id, "host": HOST,
                        "ports": dict(ports), "runtime_dir": str(runtime),
                        "browser_profile_dir": str(profile)}
            yield RunEnvironment(namespace, environment, metadata, descriptors)
