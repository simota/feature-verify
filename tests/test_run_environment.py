"""Separate checkouts must be able to run real services at the same time.

The integration harness waits at a barrier with both HTTP servers listening;
serial execution or connecting to the other checkout cannot pass these tests.
"""
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

import test_pipeline as fixtures
import run_environment


class Environments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_fresh_namespaces_preserve_canonical_checkout_identity(self):
        checkout = self.root / "日本語 app"
        checkout.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(checkout, target_is_directory=True)
        parent = dict(os.environ)
        with run_environment.isolated_environment(checkout) as first:
            with run_environment.isolated_environment(alias) as second:
                self.assertEqual(first.env["FEATURE_VERIFY_CHECKOUT_ID"], second.env["FEATURE_VERIFY_CHECKOUT_ID"])
                self.assertNotEqual(first.namespace, second.namespace)
                self.assertRegex(first.namespace, r"^vs_[a-f0-9]+_[a-f0-9]+$")
                self.assertLessEqual(len(first.namespace), 63)
                paths = []
                for instance in (first, second):
                    env = instance.env
                    self.assertEqual(env["COMPOSE_PROJECT_NAME"], instance.namespace)
                    self.assertEqual(env["FEATURE_VERIFY_NAMESPACE"], instance.namespace)
                    runtime = Path(env["FEATURE_VERIFY_RUNTIME_DIR"])
                    paths.append(runtime)
                    for key in ("TMPDIR", "TMP", "TEMP", "FEATURE_VERIFY_BROWSER_PROFILE_DIR"):
                        path = Path(env[key])
                        self.assertTrue(path.is_dir(), key)
                        self.assertIn(runtime, path.parents)
                    self.assertNotIn("PORT", env)
                self.assertNotEqual(paths[0], paths[1])
        self.assertTrue(all(not path.exists() for path in paths))
        self.assertEqual(parent, dict(os.environ), "isolation changed the recorder's own environment")

    def test_named_ports_are_unique_and_invalid_or_duplicate_names_are_refused(self):
        with run_environment.isolated_environment(self.root, ["web", "API"]) as instance:
            self.assertNotEqual(instance.env["FEATURE_VERIFY_PORT_WEB"], instance.env["FEATURE_VERIFY_PORT_API"])
            for name in ("WEB", "API"):
                port = int(instance.env["FEATURE_VERIFY_PORT_" + name])
                self.assertEqual(instance.env["FEATURE_VERIFY_URL_" + name], f"http://127.0.0.1:{port}")
                # A selected port is ready for the actual application to bind.
                with socket.socket() as server:
                    server.bind(("127.0.0.1", port))
        for names in (["web", "WEB"], [""], ["a-b"], ["1web"], ["../web"], ["a" * 33]):
            with self.subTest(names=names), self.assertRaises(fixtures.vrecord.RecordError):
                with run_environment.isolated_environment(self.root, names):
                    self.fail("invalid port names reached execution")

    def test_an_unwritable_runtime_root_is_refused_with_the_setting_to_change(self):
        with mock.patch.object(run_environment.tempfile, "mkdtemp",
                               side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertRaisesRegex(fixtures.vrecord.RecordError,
                                        r"is not writable \(Operation not permitted\); set FEATURE_VERIFY_STATE_DIR"):
                with run_environment.isolated_environment(self.root):
                    self.fail("an unwritable runtime root reached execution")

    def test_a_refused_local_bind_is_refused_with_its_cause(self):
        with mock.patch.object(run_environment.socket.socket, "bind",
                               side_effect=PermissionError(1, "Operation not permitted")):
            with self.assertRaisesRegex(fixtures.vrecord.RecordError,
                                        r"refuses to bind a local port on 127\.0\.0\.1 \(Operation not permitted\)"):
                with run_environment.isolated_environment(self.root, ["web"]):
                    self.fail("a refused bind reached execution")

    def test_an_unbound_but_leased_port_cannot_be_allocated_again(self):
        with run_environment.isolated_environment(self.root, ["web"]) as first:
            port = int(first.env["FEATURE_VERIFY_PORT_WEB"])
            candidate = socket.socket()
            candidate.bind(("127.0.0.1", port))
            ordinary_candidate = run_environment._candidate_socket
            choices = iter([candidate])

            def next_candidate():
                return next(choices, None) or ordinary_candidate()

            with mock.patch.object(run_environment, "_candidate_socket", side_effect=next_candidate):
                with run_environment.isolated_environment(self.root, ["web"]) as second:
                    self.assertNotEqual(port, int(second.env["FEATURE_VERIFY_PORT_WEB"]))

    def test_failure_releases_the_lease_without_unlinking_its_lock_file(self):
        lock = None
        with self.assertRaisesRegex(RuntimeError, "harness failed"):
            with run_environment.isolated_environment(self.root, ["web"]) as instance:
                runtime = Path(instance.env["FEATURE_VERIFY_RUNTIME_DIR"])
                port = int(instance.env["FEATURE_VERIFY_PORT_WEB"])
                lock = run_environment.PORT_LEASE_ROOT / f"port-{port}.lock"
                inode = lock.stat().st_ino
                with lock.open("rb") as other:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                raise RuntimeError("harness failed")
        self.assertFalse(runtime.exists())
        self.assertEqual(lock.stat().st_ino, inode)
        with lock.open("rb") as other:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_owned_parent_variables_do_not_leak_into_a_new_command(self):
        old = {"FEATURE_VERIFY_RUN_TOKEN": "old-token", "FEATURE_VERIFY_USE_CASE": "UC-999",
               "FEATURE_VERIFY_DEMO": "1", "FEATURE_VERIFY_NAMESPACE": "old-environment",
               "FEATURE_VERIFY_PORT_OLD": "1", "FEATURE_VERIFY_URL_OLD": "http://example.invalid",
               "FEATURE_VERIFY_CUSTOM_FIXTURE": "keep", "PORT": "1234"}
        with mock.patch.dict(os.environ, old):
            env = run_environment.child_environment({"FEATURE_VERIFY_RUN_TOKEN": "new-token"})
        self.assertEqual(env["FEATURE_VERIFY_RUN_TOKEN"], "new-token")
        self.assertEqual(env["CI"], "1")
        self.assertEqual(env["PORT"], "1234")
        self.assertEqual(env["FEATURE_VERIFY_CUSTOM_FIXTURE"], "keep")
        for key in old.keys() - {"FEATURE_VERIFY_RUN_TOKEN", "FEATURE_VERIFY_CUSTOM_FIXTURE", "PORT"}:
            self.assertNotIn(key, env)

    def test_inherited_lease_survives_the_recorder_closing_its_copy(self):
        child = None
        try:
            with run_environment.isolated_environment(self.root, ["web"]) as instance:
                port = int(instance.env["FEATURE_VERIFY_PORT_WEB"])
                child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                                         stdin=subprocess.PIPE, pass_fds=instance.pass_fds)
            lock = run_environment.PORT_LEASE_ROOT / f"port-{port}.lock"
            with lock.open("rb") as other:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                child.communicate(timeout=5)
                self.assertEqual(child.returncode, 0)
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            if child is not None and child.poll() is None:
                child.kill()
                child.communicate(timeout=5)


SERVER_PROBE = textwrap.dedent('''\
    import json, os, sys, tempfile, threading, time
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from pathlib import Path
    import socket
    from urllib.request import urlopen

    barrier, name = Path(sys.argv[1]), sys.argv[2]
    namespace = os.environ["FEATURE_VERIFY_NAMESPACE"]
    status = Path("status.txt").read_text().strip()
    env = {key: value for key, value in os.environ.items()
           if key.startswith("FEATURE_VERIFY_") or key in ("COMPOSE_PROJECT_NAME", "TMPDIR", "TMP", "TEMP")}
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"namespace": namespace, "status": status}).encode())
        def log_message(self, *args):
            pass
    server = HTTPServer((os.environ["FEATURE_VERIFY_HOST"], int(os.environ["FEATURE_VERIFY_PORT_WEB"])), Handler)
    db = socket.socket()
    db.bind((os.environ["FEATURE_VERIFY_HOST"], int(os.environ["FEATURE_VERIFY_PORT_DB"])))
    db.listen()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    profile = Path(os.environ["FEATURE_VERIFY_BROWSER_PROFILE_DIR"])
    (profile / "owner").write_text(namespace)
    with tempfile.NamedTemporaryFile() as temporary:
        state = {"env": env, "temporary": temporary.name, "status": status}
        (barrier / (name + ".json")).write_text(json.dumps(state))
        deadline = time.monotonic() + 12
        while not (barrier / "release").exists():
            if time.monotonic() >= deadline:
                raise RuntimeError("the other checkout never reached the barrier")
            time.sleep(0.02)
        with urlopen(os.environ["FEATURE_VERIFY_URL_WEB"], timeout=2) as response:
            state["response"] = json.load(response)
        state["profile_owner"] = (profile / "owner").read_text()
        Path("out").mkdir(exist_ok=True)
        Path("out/state.json").write_text(json.dumps(state))
    server.shutdown()
    server.server_close()
    db.close()
''')


class CaptureEnvironments(unittest.TestCase):
    setUp = fixtures.Pipeline.setUp

    def start_capture(self, out, checkout, command, *, label="head", level="output", options=(), env=None):
        process = subprocess.Popen(
            [sys.executable, str(fixtures.SCRIPTS / "run_capture.py"), str(out),
             "--level", level, "--label", label, "--cwd", str(checkout), *options,
             "--", *command],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={**os.environ, **(env or {}), "PYTHONDONTWRITEBYTECODE": "1"})

        def stop():
            if process.poll() is None:
                process.terminate()
            try:
                process.communicate(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=8)
        self.addCleanup(stop)
        return process

    def wait_files(self, paths, processes):
        deadline = time.monotonic() + 10
        while not all(path.is_file() for path in paths):
            for process in processes:
                if process.poll() is not None:
                    output, _ = process.communicate(timeout=2)
                    self.fail(f"capture exited before the barrier ({process.returncode}): {output.decode()}")
            if time.monotonic() >= deadline:
                self.fail(f"captures did not reach the barrier: {paths}")
            time.sleep(0.02)

    def output_state(self, out):
        record = fixtures.vrecord.load(out)
        run = record["runs"][-1]
        artifacts = {item["id"]: item for item in record["artifacts"]}
        output = next(artifacts[identifier] for identifier in run["artifacts"]
                      if artifacts[identifier]["kind"] == "output")
        return run, json.loads((out / output["path"]).read_text())

    def parallel_pair(self, checkout, label):
        other_out = self.tmp / ("report-" + label)
        code, text = fixtures.quiet(fixtures.record.main, "init", str(other_out), "--feature", "isolation",
                                   "--repo", str(self.repo if label == "base" else checkout),
                                   "--head", "HEAD", "--base", "HEAD~1")
        self.assertEqual(code, 0, text)
        barrier = self.scratch / ("barrier-" + label)
        barrier.mkdir()
        probe = self.scratch / "servers.py"
        probe.write_text(SERVER_PROBE)
        processes = []
        for name, out, cwd, run_label in (("head", self.out, self.repo, "head"),
                                          ("other", other_out, checkout, label)):
            parent_tmp = self.scratch / (name + "-tmp-" + label)
            parent_tmp.mkdir()
            processes.append(self.start_capture(
                out, cwd, [sys.executable, str(probe), str(barrier), name], label=run_label,
                options=("--port", "web", "--port", "db", "--output", "out/state.json"),
                env={"TMPDIR": str(parent_tmp), "FEATURE_VERIFY_RUN_TOKEN": "stale",
                     "FEATURE_VERIFY_USE_CASE": "UC-999", "FEATURE_VERIFY_DEMO": "1"}))
        try:
            self.wait_files([barrier / "head.json", barrier / "other.json"], processes)
            self.assertTrue(all(process.poll() is None for process in processes))
        finally:
            (barrier / "release").touch()
        for process in processes:
            output, _ = process.communicate(timeout=15)
            self.assertEqual(process.returncode, 0, output.decode())
        results = [self.output_state(out) for out in (self.out, other_out)]
        all_ports = set()
        for (run, state), expected_status in zip(results, ("pass", "fail" if label == "base" else "pass")):
            env = state["env"]
            namespace = env["FEATURE_VERIFY_NAMESPACE"]
            self.assertFalse(run["dirty"])
            self.assertEqual(state["response"], {"namespace": namespace, "status": expected_status})
            self.assertEqual(state["profile_owner"], namespace)
            self.assertEqual(run["environment"]["namespace"], namespace)
            self.assertEqual(run["environment"]["checkout_id"], env["FEATURE_VERIFY_CHECKOUT_ID"])
            self.assertEqual(Path(state["temporary"]).parent, Path(env["TMPDIR"]))
            self.assertFalse(Path(env["FEATURE_VERIFY_RUNTIME_DIR"]).exists())
            for key in ("FEATURE_VERIFY_RUN_TOKEN", "FEATURE_VERIFY_USE_CASE", "FEATURE_VERIFY_DEMO"):
                self.assertNotIn(key, env)
            for name in ("WEB", "DB"):
                port = int(env["FEATURE_VERIFY_PORT_" + name])
                self.assertEqual(run["environment"]["ports"][name], port)
                all_ports.add(port)
        self.assertEqual(len(all_ports), 4)
        for key in ("FEATURE_VERIFY_NAMESPACE", "FEATURE_VERIFY_CHECKOUT_ID", "FEATURE_VERIFY_RUNTIME_DIR",
                    "FEATURE_VERIFY_BROWSER_PROFILE_DIR", "COMPOSE_PROJECT_NAME", "TMPDIR"):
            self.assertNotEqual(results[0][1]["env"][key], results[1][1]["env"][key], key)

    def test_same_named_clones_run_services_in_parallel(self):
        clone = self.tmp / "別の directory" / self.repo.name
        clone.parent.mkdir()
        fixtures.git(self.tmp, "clone", "-q", str(self.repo), str(clone))
        self.parallel_pair(clone, "head")

    def test_head_and_base_worktrees_do_not_cross_connect(self):
        base = self.tmp / "before" / self.repo.name
        base.parent.mkdir()
        fixtures.git(self.repo, "worktree", "add", "-q", "--detach", str(base), "HEAD~1")
        self.parallel_pair(base, "base")

    def test_perf_warmup_and_samples_receive_one_isolated_environment(self):
        probe = self.scratch / "perf-env.py"
        probe.write_text(textwrap.dedent('''\
            import json, os
            from pathlib import Path
            Path("out").mkdir(exist_ok=True)
            with Path("out/environments.jsonl").open("a") as log:
                log.write(json.dumps({key: value for key, value in os.environ.items()
                                      if key.startswith("FEATURE_VERIFY_")}) + "\\n")
        '''))
        process = self.start_capture(self.out, self.repo, [sys.executable, str(probe)], level="perf",
                                     options=("--warmup", "1", "--repeat", "2", "--port", "api"))
        output, _ = process.communicate(timeout=15)
        self.assertEqual(process.returncode, 0, output.decode())
        environments = [json.loads(line) for line in (self.repo / "out/environments.jsonl").read_text().splitlines()]
        self.assertEqual(len(environments), 3)
        self.assertTrue(all(env == environments[0] for env in environments))
        self.assertIn("FEATURE_VERIFY_PORT_API", environments[0])
        run = fixtures.vrecord.load(self.out)["runs"][0]
        self.assertEqual(run["environment"]["namespace"], environments[0]["FEATURE_VERIFY_NAMESPACE"])
        self.assertEqual(len(run["samples"]), 2)
        self.assertFalse(Path(environments[0]["FEATURE_VERIFY_RUNTIME_DIR"]).exists())

    def test_timeout_and_sigterm_release_only_their_own_environment(self):
        for outcome in ("timeout", "sigterm"):
            with self.subTest(outcome=outcome):
                marker = self.scratch / (outcome + ".json")
                script = ("import json,os,socket,time; from pathlib import Path; "
                          "s=socket.socket(); s.bind(('127.0.0.1', int(os.environ['FEATURE_VERIFY_PORT_WEB']))); "
                          f"p=Path({str(marker) + '.part'!r}); p.write_text(json.dumps(dict(os.environ))); "
                          f"p.rename({str(marker)!r}); time.sleep(30)")
                with run_environment.isolated_environment(self.repo, ["web"]) as survivor:
                    options = ("--port", "web", "--timeout", "1") if outcome == "timeout" else ("--port", "web")
                    process = self.start_capture(self.out, self.repo, [sys.executable, "-c", script], options=options)
                    self.wait_files([marker], [process])
                    captured = json.loads(marker.read_text())
                    if outcome == "sigterm":
                        process.send_signal(signal.SIGTERM)
                    output, _ = process.communicate(timeout=10)
                    self.assertEqual(process.returncode, 3 if outcome == "timeout" else 128 + signal.SIGTERM,
                                     output.decode())
                    self.assertFalse(Path(captured["FEATURE_VERIFY_RUNTIME_DIR"]).exists())
                    self.assertTrue(Path(survivor.env["FEATURE_VERIFY_RUNTIME_DIR"]).is_dir())
                    port = int(captured["FEATURE_VERIFY_PORT_WEB"])
                    with socket.socket() as server:
                        server.bind(("127.0.0.1", port))
                    lock = run_environment.PORT_LEASE_ROOT / f"port-{port}.lock"
                    with lock.open("rb") as available:
                        fcntl.flock(available, fcntl.LOCK_EX | fcntl.LOCK_NB)


if __name__ == "__main__":
    unittest.main()
