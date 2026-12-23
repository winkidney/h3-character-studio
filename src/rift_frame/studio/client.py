"""Starts the Studio worker for one command and talks to it, as desktop/main.cjs does for the app.

The worker runs in its own session with the same options, so projects, tasks and clean-up behave alike. If this
process is killed the worker sees its stdin close and stops its services by itself.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from . import resources
from .messages import Notice

NT = os.name == "nt"
STARTUP_FAILED = 3


class RequestError(ValueError):
    """The worker refused a request for a reason that has no message key."""


def report(**body):
    """One progress line. stdout stays reserved for the single result document."""
    print(json.dumps(body, ensure_ascii=False), file=sys.stderr, flush=True)


def environment(source):
    env = {key: value for key, value in os.environ.items()
           if key not in ("PYTHONHOME", "PYTHONSTARTUP", "VIRTUAL_ENV", "CONDA_PREFIX")}
    return dict(env, PYTHONPATH=str(source), PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONIOENCODING="utf-8")


def arguments(found, home, command, *, project=None, queue="none", h3=False):
    # -P: `-m` would otherwise import from the data folder, which is the working directory.
    args = [sys.executable, "-s", "-B", "-u", "-P", "-m", "rift_frame.studio.worker", "--owned-process-tree",
            "--home", str(home), "--sample", str(found.sample), "--presets", str(found.presets), "--cli-command", command,
            "--queue", queue]
    # The same overrides the desktop app reads, for tests and development.
    for kind in ("matting", "cadence"):
        tool = os.environ.get(f"RIFT_FRAME_{kind.upper()}_TOOL") or found.tools and found.tools / kind
        if tool and (Path(tool) / "studio-manifest.json").is_file():
            args += [f"--{kind}-tool", str(tool)]
    for name, option in (("RIFT_FRAME_MATTING_URL", "--matting-url"), ("RIFT_FRAME_CADENCE_URL", "--cadence-url"), ("RIFT_FRAME_UPDATE_URL", "--update-url")):
        if os.environ.get(name):
            args += [option, os.environ[name]]
    if os.environ.get("RIFT_FRAME_NO_ONLINE_LIBRARY") == "1":
        args.append("--no-online-library")
    if found.pin:
        args += ["--runtime-pin", str(found.pin)]
    else:
        # A wheel carries no runtime pin. Its data folder stands in for the checkout, so a runtime chosen with
        # `setup runtime` or installed by the desktop app is found.
        args += ["--dev-root", str(found.checkout or home)]
        if os.environ.get("RIFT_FRAME_DEV_RUNTIME"):
            args += ["--dev-runtime", os.environ["RIFT_FRAME_DEV_RUNTIME"]]
    if found.checkout:
        args.append("--strict-params")
    if project:
        args += ["--open", str(project)]
    if not h3:
        args.append("--no-prepare-h3")
    return args


class Worker:
    def __init__(self, home, command, **options):
        self.home, found = Path(home), resources.locate()
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            self.log = (self.home / "worker.log").open("ab")
        except OSError as error:
            from .home_lock import unusable
            raise unusable(self.home, error) from error
        self.logged = self.log.tell()
        self.changed = threading.Condition()
        self.replies, self.next, self.failure = {}, 0, None
        self.ready = self.ended = self.closing = False
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if NT else {
            "start_new_session": True}
        try:
            self.process = subprocess.Popen(arguments(found, self.home, command, **options), cwd=self.home,
                                            env=environment(found.source), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.log, encoding="utf-8", **flags)
        except OSError as error:
            self.log.close()
            raise Notice("startup.failed", f"Rift Frame could not start: {error}") from error
        self.reader = threading.Thread(target=self.read, name="worker-replies", daemon=True)
        self.reader.start()
        try:
            self.until(lambda: self.ready or self.ended)
        except BaseException:
            self.close()
            raise
        if not self.ready:
            self.close()
            raise self.startup_error()

    def read(self):
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            with self.changed:
                if message.get("event") == "ready":
                    self.ready = True
                elif message.get("event") == "startup_failed":
                    self.failure = message
                elif "id" in message:
                    self.replies[message["id"]] = message
                self.changed.notify_all()
        with self.changed:
            self.ended = True
            self.changed.notify_all()

    def until(self, done, timeout=None):
        """Wait in short steps: a signal cannot interrupt a longer wait on Windows."""
        end = None if timeout is None else time.monotonic() + timeout
        with self.changed:
            while not done():
                if end is not None and time.monotonic() >= end:
                    return False
                self.changed.wait(.2)
        return True

    def log_tail(self):
        with (self.home / "worker.log").open("rb") as stream:
            stream.seek(self.logged)
            return "\n".join(stream.read().decode("utf-8", "replace").splitlines()[-12:])[-1500:]

    def startup_error(self):
        if self.failure and self.failure["key"] != "startup.failed":
            return Notice(self.failure["key"], self.failure["detail"], self.failure["values"])
        detail = (self.failure or {}).get("detail") or f"exit code {self.process.returncode}"
        return Notice("startup.failed", f"Rift Frame could not start: {detail}",
                      {"log": str(self.home / "worker.log"), "log_tail": self.log_tail()})

    def send(self, method, params):
        self.next += 1
        try:
            self.process.stdin.write(json.dumps({"id": self.next, "method": method, "params": params}) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError):
            pass  # The reader notices that the worker is gone and `result` says so.
        return self.next

    def result(self, id):
        with self.changed:
            message = self.replies.pop(id, None)
        if message is None:
            self.process.wait()
            raise Notice("cli.workerStopped", "The Rift Frame worker stopped unexpectedly",
                         {"log": str(self.home / "worker.log"), "log_tail": self.log_tail()})
        if "error" not in message:
            return message["result"]
        notice = message.get("notice")
        if notice:
            raise Notice(notice["key"], message["error"], notice.get("values"))
        raise RequestError(message["error"])

    def call(self, method, params=None, *, watch=None, cancel=None):
        """`watch(state)` picks the progress to print meanwhile; `cancel` is the request that stops this one."""
        id = self.send(method, params or {})
        answered = lambda: id in self.replies or self.ended  # noqa: E731
        shown = None
        try:
            while not self.until(answered, None if watch is None else 1):
                progress = watch(self.call("state"))
                if progress and progress != shown:
                    report(progress=progress)
                    shown = progress
        except KeyboardInterrupt:
            if cancel:
                self.closing = True
                self.send(cancel, {})
                self.until(answered, 10)
            raise
        return self.result(id)

    def kill(self):
        try:
            self.process.kill() if NT else os.killpg(self.process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def close(self):
        """Let the worker stop its services; it kills its own process group last, so its exit code says nothing."""
        self.closing = True
        try:
            self.process.stdin.write('{"method":"shutdown.commit"}\n')
        except (OSError, ValueError):
            pass
        try:
            self.process.stdin.close()
        except OSError:
            pass
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.kill()
            self.process.wait()
        self.reader.join(timeout=5)
        self.process.stdout.close()
        self.log.close()


def interruptible(worker):
    """Ctrl+C or a stop request cancels the command; a second one stops waiting for a tidy exit."""
    def stop(_signal, _frame):
        current = worker()
        if current and current.closing:
            current.kill()
        else:
            raise KeyboardInterrupt
    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), stop)
