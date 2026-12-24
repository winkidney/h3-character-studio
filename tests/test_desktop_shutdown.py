import asyncio
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock
import urllib.request

from rift_frame import core, generation
from comfy_plugin import plugin
from rift_frame.studio.messages import Notice
from rift_frame.studio import install, runtime, worker


REPO = Path(__file__).resolve().parents[1]
TREE_FIXTURE = r'''
import os, pathlib, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer

if sys.argv[1] == "server":
    class Ping(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"running")
        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Ping)
    pathlib.Path(sys.argv[2]).write_text(str(server.server_port))
    server.serve_forever()
elif sys.argv[1] == "middle":
    child = subprocess.Popen([sys.executable, __file__, "server", sys.argv[2]], stdin=subprocess.DEVNULL)
    child.wait()
else:
    from rift_frame.studio.process_tree import OwnedTree
    tree = OwnedTree()
    child = subprocess.Popen([sys.executable, __file__, "middle", sys.argv[2]], stdin=subprocess.DEVNULL)
    try:
        sys.stdin.readline()
        tree.arm_deadline()
        if sys.argv[1] == "hang":
            time.sleep(60)
    finally:
        tree.reap()
'''


def poll(predicate, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(.04)
    return bool(predicate())


class WorkerShutdownTest(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(self.sandbox.cleanup)
        self.root = Path(self.sandbox.name)
        self.studio = worker.Studio(self.root / "studio", REPO / "examples/desktop")
        self.addCleanup(self.studio.close)

    def test_a_failed_download_is_a_translated_notice_that_names_the_reason(self):
        self.studio.models.select(self.root)
        with mock.patch.object(install.setup, "models", return_value=[dict(
                id="new", repo="a/b", revision="rev", file="new.bin", subdir="vae", size=3, sha256="0" * 64)]), \
                mock.patch.object(install.urllib.request, "urlopen", side_effect=ConnectionRefusedError("refused")):
            for method in ("models.download", "tela.install"):
                with self.subTest(method), self.assertRaises(Notice) as raised:
                    self.studio.handle(method, {})
                self.assertEqual(raised.exception.key, "setup.network")
                self.assertIn("refused", raised.exception.values["detail"])

    def test_close_releases_all_open_project_databases(self):
        stores = []
        for name in ("first", "second"):
            folder = self.root / name
            folder.mkdir()
            stores.append(self.studio.open(folder, create=True))
        self.studio.close()
        for store in stores:
            with self.assertRaisesRegex(sqlite3.ProgrammingError, "closed database"):
                store.get("id")

    def test_idle_or_queued_without_running_does_not_prompt(self):
        first = self.root / "first"
        first.mkdir()
        project = self.studio.open(first, create=True)
        project.set("paused", True)
        job = self.studio.start_job(project, "pixels", {"label": "waiting"})
        self.assertEqual(self.studio.prepare_exit(), {"busy": False})
        self.assertFalse(self.studio.admit("h3.enqueue"))
        self.studio.abort_exit()
        self.assertEqual(project.job(job)["state"], "queued")
        self.assertEqual(self.studio.prepare_exit(), {"busy": False})

    def test_running_in_another_project_and_active_setup_are_reported(self):
        first, second = self.root / "first", self.root / "second"
        first.mkdir()
        second.mkdir()
        started, finish = threading.Event(), threading.Event()

        def render(_, task):
            started.set()
            finish.wait(8)
            if self.studio.stop.is_set():
                raise InterruptedError("Stopped while closing")
            return {"label": task["spec"]["label"]}

        with mock.patch.object(self.studio, "execute", side_effect=render):
            try:
                original = self.studio.open(first, create=True)
                job = self.studio.start_job(original, "pixels", {"label": "rendering"})
                self.assertTrue(started.wait(5))
                new = self.studio.open(second, create=True)
                new.set("paused", True)
                waiting = self.studio.start_job(new, "pixels", {"label": "still queued"})
                self.assertEqual(self.studio.prepare_exit(), {"busy": True})
                self.studio.abort_exit()
                self.assertTrue(self.studio.admit("models.select"))
                finish.set()
                self.assertTrue(poll(lambda: original.job(job)["state"] == "done"))
                self.assertEqual(self.studio.prepare_exit(), {"busy": True})
                self.studio.request_finished("models.select")
                self.studio.abort_exit()
                self.assertTrue(poll(lambda: not self.studio.running_job))
                self.assertEqual(self.studio.prepare_exit(), {"busy": False})
                self.assertEqual(new.job(waiting)["state"], "queued")
            finally:
                finish.set()

    def test_legacy_native_marker_does_not_strand_new_queue(self):
        instance = "e" * 32
        core.write_json(self.studio.runtime.state_file, dict(native_open=True, instance=instance,
            base=str(self.studio.home / "comfy" / instance), url="http://127.0.0.1:14981"))
        with mock.patch.object(runtime, "identity", return_value=None):
            reopened = runtime.Runtime(self.studio.home, self.root, self.studio.models, self.studio.pack)
        self.assertFalse(reopened.native_active())
        self.assertEqual(reopened.state()["instance"], instance)

    def test_legacy_timeout_is_not_confirmation_of_exit(self):
        old = {"url":"http://127.0.0.1:14981", "instance":"old"}
        with mock.patch.object(runtime.generation, "request", side_effect=urllib.error.URLError(TimeoutError())):
            self.assertFalse(runtime.confirmed_stopped(old))
        with mock.patch.object(runtime.generation, "request", side_effect=urllib.error.URLError(ConnectionRefusedError())):
            self.assertTrue(runtime.confirmed_stopped(old))

    def test_legacy_close_recognizes_winsock_refusal(self):
        instance = "e" * 32
        service = self.studio.runtime
        core.write_json(service.state_file, dict(native_open=True, instance=instance, key="old-test-key",
            base=str(self.studio.home / "comfy" / instance), url="http://127.0.0.1:14981"))
        self.addCleanup(service.state_file.unlink, missing_ok=True)
        closed = False

        def request(_, endpoint, *args, **kwargs):
            nonlocal closed
            if endpoint == "/h3-studio/shutdown":
                closed = True
                return {"closing": True}
            self.assertEqual(endpoint, "/h3-studio/identity")
            if closed:
                if kwargs["timeout"] < 1:
                    raise urllib.error.URLError(TimeoutError())
                raise urllib.error.URLError(OSError(10061, "WSAECONNREFUSED"))
            return {"instance": instance, "mode": "native"}

        with mock.patch.object(runtime.generation, "request", side_effect=request):
            self.assertTrue(service.close(studio_exit=True))
        self.assertFalse(service.state()["native_open"])
        self.assertFalse(service.state()["legacy_shutdown_failed"])

    def test_legacy_refusal_uses_the_platform_socket_error(self):
        # A bound, non-listening loopback port cannot be claimed by another
        # test process while urllib performs its real connect.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            old = {"url": f"http://127.0.0.1:{sock.getsockname()[1]}", "instance": "old"}
            self.assertTrue(runtime.confirmed_stopped(old))

    def test_new_provider_submission_waits_for_abort_or_commit(self):
        for keep_working in (True, False):
            with self.subTest(keep_working=keep_working):
                reached, submitted, interrupted = (threading.Event() for _ in range(3))

                def submit():
                    try:
                        reached.set()
                        with self.studio.submission_gate():
                            submitted.set()
                    except InterruptedError:
                        interrupted.set()

                self.studio.prepare_exit()
                operation = threading.Thread(target=submit, daemon=True)
                operation.start()
                self.assertTrue(reached.wait(2))
                self.assertFalse(submitted.wait(.08))
                if keep_working:
                    self.studio.abort_exit()
                    self.assertTrue(submitted.wait(2))
                else:
                    self.studio.close()
                    self.assertTrue(interrupted.wait(2))
                    self.assertFalse(submitted.is_set())
                operation.join(timeout=2)

    def test_close_during_h3_input_verification_does_not_send_or_record_attempt(self):
        attempt = self.root / "attempt"
        attempt.mkdir()
        for name in ("master.png", "prompt.txt", "workflow.api.json"):
            (attempt / name).write_bytes(b"{}")
        checksum = core.digest(attempt / "master.png")
        state = dict(status="prepared", submission_attempts=0, client_id="client", run_id="run",
                     url="http://127.0.0.1:20202", master_sha256=checksum, prompt_sha256=checksum, graph_sha256=checksum)
        core.write_json(attempt / "job.json", state)
        verifying, continue_hashing = threading.Event(), threading.Event()
        original_digest = core.digest

        def digest(file):
            if file.name == "master.png":
                verifying.set()
                continue_hashing.wait(3)
            return original_digest(file)

        errors = []

        def submit():
            try:
                generation.submit(attempt, send_gate=self.studio.submission_gate)
            except Exception as error:
                errors.append(error)

        with mock.patch.object(core, "digest", side_effect=digest), mock.patch.object(generation.http.client, "HTTPConnection") as client:
            operation = threading.Thread(target=submit, daemon=True)
            operation.start()
            try:
                self.assertTrue(verifying.wait(2))
                self.studio.prepare_exit()
                self.studio.close()
            finally:
                continue_hashing.set()
                operation.join(timeout=3)
            self.assertEqual(len(errors), 1)
            self.assertIsInstance(errors[0], InterruptedError)
            self.assertEqual(install.read_json(attempt / "job.json")["submission_attempts"], 0)
            client.return_value.request.assert_not_called()

    def test_model_resume_partial_survives_shutdown(self):
        path = self.root / "candidate.pth"
        data = b"existing"
        partial = path.with_suffix('.pth.part')
        partial.write_bytes(data)
        with self.assertRaises(InterruptedError):
            install.download("https://example.invalid/file", path, 999, "a" * 64, cancelled=lambda: True)
        self.assertEqual(partial.read_bytes(), data)
        self.assertFalse(path.exists())


class BridgeShutdownTest(unittest.IsolatedAsyncioTestCase):
    async def test_busy_barrier_preserves_mode_on_abort_and_requires_key_for_force(self):
        handlers = {}
        routes = SimpleNamespace(get=lambda path: lambda handler: handlers.update({path: handler}),
                                 post=lambda path: lambda handler: handlers.update({path: handler}))
        web = SimpleNamespace(middleware=lambda handler: handler,
                              json_response=lambda body, status=200: (status, body))
        queued = []
        server = SimpleNamespace(routes=routes, app=SimpleNamespace(middlewares=[]),
                                 prompt_queue=SimpleNamespace(get_current_queue=lambda: (queued, [])))
        with mock.patch.dict(sys.modules, {"aiohttp": SimpleNamespace(web=web)}):
            plugin("bridge").install_bridge(server, "id", "key")

        async def command(path, **body):
            async def payload():
                return body
            return await handlers['/h3-studio/' + path](SimpleNamespace(json=payload))

        async def accepted(_):
            return 200, {}

        native_prompt = SimpleNamespace(method="POST", path="/prompt", headers={})
        studio_prompt = SimpleNamespace(method="POST", path="/prompt", headers={"X-H3-Studio-Key": "key"})
        gate = server.app.middlewares[0]
        self.assertEqual((await command("mode", key="key", mode="native"))[0], 200)
        queued.append((1, "busy"))
        self.assertEqual((await command("exit-admission", key="wrong", pending=True, revision=1))[0], 403)
        self.assertEqual(await command("exit-admission", key="key", pending=True, revision=2), (200,{"busy": True}))
        self.assertEqual((await gate(native_prompt, accepted))[0], 409)
        await command("exit-admission", key="key", pending=False, revision=3)
        await command("exit-admission", key="key", pending=True, revision=2)
        self.assertEqual((await gate(native_prompt, accepted))[0], 200)
        queued.clear()
        self.assertEqual((await command("mode", key="key", mode="studio"))[0], 200)
        await command("exit-admission", key="key", pending=True, revision=4)
        self.assertEqual((await gate(studio_prompt, accepted))[0], 200)
        queued.append((1, "busy"))
        self.assertEqual((await command("shutdown", key="key"))[0], 409)
        self.assertEqual((await command("shutdown", key="wrong", studio_exit=True))[0], 403)
        with mock.patch.object(asyncio.get_running_loop(), "call_later") as timer:
            self.assertEqual(await command("shutdown", key="key", studio_exit=True), (200,{"closing": True}))
            timer.assert_called_once()
        self.assertEqual((await gate(studio_prompt, accepted))[0], 409)


class ProcessTreeTest(unittest.TestCase):
    def test_eof_and_deadline_close_descendant_listener_but_not_external_listener(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "tree.py"
            script.write_text(TREE_FIXTURE, encoding="utf-8")
            env = {**os.environ, "PYTHONPATH": str(REPO / "src")}

            def spawn(mode, port_file, owned):
                return subprocess.Popen([sys.executable, script, mode, port_file], env=env, stdin=subprocess.PIPE,
                                        start_new_session=(owned and os.name != "nt"))

            def running(port):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}", timeout=.25) as reply:
                        return reply.read() == b"running"
                except OSError:
                    return False

            def port_from(file):
                self.assertTrue(poll(lambda: file.exists() and file.stat().st_size > 0, seconds=7))
                return int(file.read_text())

            outside = root / "outside"
            external = spawn("server", outside, False)
            try:
                external_port = port_from(outside)
                for mode in ("eof", "hang"):
                    with self.subTest(mode=mode):
                        port_file = root / mode
                        owner = spawn(mode, port_file, True)
                        try:
                            port = port_from(port_file)
                            self.assertTrue(running(port))
                            begin = time.monotonic()
                            owner.stdin.close()
                            owner.wait(timeout=14)
                            self.assertTrue(poll(lambda: not running(port)))
                            self.assertLess(time.monotonic() - begin, 15)
                            self.assertTrue(running(external_port))
                        finally:
                            if owner.poll() is None:
                                if os.name == "nt":
                                    owner.kill()
                                else:
                                    import signal
                                    os.killpg(owner.pid, signal.SIGKILL)
                                owner.wait(timeout=3)
                            owner.stdin.close()
            finally:
                external.kill()
                external.wait(timeout=3)
                external.stdin.close()


if __name__ == '__main__':
    unittest.main()
