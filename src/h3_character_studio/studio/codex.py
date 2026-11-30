"""Pinned Codex app-server adapter. Trust only completed images from our turn."""
import base64
from contextlib import nullcontext
import io
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit

from PIL import Image

from ..core import digest, replace_bytes, write_json
from .messages import Notice

VERSION = "0.170.0"
MAX_EVENT = 64 * 1024 * 1024
MAX_PNG = 36 * 1024 * 1024


def save_image(item, generated, target):
    """Decode into a PNG under our project. Don't follow arbitrary savedPath values."""
    if item.get("type") != "imageGeneration" or item.get("status") != "completed":
        return None
    data = None
    if isinstance(item.get("savedPath"), str):
        try:
            root = generated.resolve(strict=True)
            path = Path(item["savedPath"]).resolve(strict=True)
            if path.is_relative_to(root) and path.is_file() and path.stat().st_size <= MAX_PNG:
                data = path.read_bytes()
        except OSError:
            pass  # Older/ephemeral results may only exist in the inline field.
    if data is None and isinstance(item.get("result"), str) and len(item["result"]) <= MAX_EVENT:
        data = base64.b64decode(item["result"], validate=True)
    if not data or len(data) > MAX_PNG:
        raise ValueError("Codex completed an image without an accessible PNG. Use the pinned CLI or import a PNG.")
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG" or max(image.size) > 4096 or min(image.size) < 64:
            raise ValueError("ImageGen returned an unsupported PNG size or format")
        image.verify()
    replace_bytes(target, data)
    return dict(item=item["id"], generation_id=item.get("generationId"),
                revised_prompt=item.get("revisedPrompt"), sha256=digest(target), path=target.name)


class Codex:
    def __init__(self, home, executable=None, *, scratch=None):
        self.home = Path(home).resolve()
        self.scratch = Path(scratch or self.home / "scratch").resolve()
        self.executable = str(executable or shutil.which("codex") or "")
        self.proc = None
        self.lock = threading.RLock()
        self.requests = {}
        self.events = queue.Queue()
        self.next_id = 0
        self.generation = threading.Lock()
        self.start_lock = threading.Lock()
        self.stopping = threading.Event()

    def version(self):
        if not self.executable:
            raise ValueError("Codex CLI not found. Open Settings for the supported version.")
        actual = subprocess.check_output([self.executable, "--version"], text=True, timeout=12,
                                         stderr=subprocess.DEVNULL).strip()
        if actual != "codex-cli " + VERSION:
            raise ValueError(f"Install Codex CLI {VERSION}. Detected {actual[:80]}.")
        return VERSION

    def start(self):
        with self.start_lock:
            if self.stopping.is_set():
                raise InterruptedError("Studio is exiting")
            if self.proc and self.proc.poll() is None:
                return
            self.version()
            if self.stopping.is_set():
                raise InterruptedError("Studio is exiting")
            scratch = self.scratch
            scratch.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, CODEX_HOME=str(self.home))
            # The image backend does not need developer credentials or shell tools.
            for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CODEX_MANAGED_BY_NPM"):
                env.pop(key, None)
            self.events = queue.Queue()
            self.proc = subprocess.Popen([
                self.executable, "app-server", "--stdio", "--enable", "image_generation", "--disable", "shell_tool",
                "--disable", "unified_exec", "-c", 'web_search="disabled"',
            ], cwd=scratch, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            threading.Thread(target=self._read, args=(self.proc, self.events), daemon=True).start()
            try:
                self.call("initialize", {"clientInfo": {"name": "h3_character_studio", "title": "H3 Character Studio",
                                                       "version": "0.2.0"}})
                self._send({"method": "initialized", "params": {}})
            except Exception:
                self.close()
                raise

    def _send(self, value, send_gate=None):
        line = json.dumps(value, ensure_ascii=False).encode() + b"\n"
        with (send_gate or nullcontext)():
            with self.lock:
                if not self.proc or self.proc.poll() is not None:
                    raise ConnectionError("Codex app-server disconnected")
                self.proc.stdin.write(line)
                self.proc.stdin.flush()

    def _read(self, proc, events):
        try:
            while line := proc.stdout.readline(MAX_EVENT + 1):
                if len(line) > MAX_EVENT:
                    proc.terminate()
                    break
                msg = json.loads(line)
                if "id" in msg and "method" in msg:
                    # Interactive approvals or external tool calls are not supported.
                    self._send({"id": msg["id"], "error": {"code": -32601, "message": "Unavailable in Studio"}})
                elif "id" in msg:
                    with self.lock:
                        target = self.requests.get(msg["id"])
                    if target:
                        target.put(msg)
                elif msg.get("method") in ("item/completed", "turn/completed", "error"):
                    events.put(msg)
        except (OSError, ValueError):
            pass
        finally:
            if proc.poll() is None:
                proc.terminate()
            with self.lock:
                if self.proc == proc:
                    for target in self.requests.values():
                        target.put({"error": {"message": "Codex app-server disconnected"}})
            events.put({"method": "disconnected"})

    def call(self, method, params, timeout=30, *, send_gate=None):
        target = queue.Queue()
        with self.lock:
            self.next_id += 1
            key = self.next_id
            self.requests[key] = target
        try:
            self._send({"id": key, "method": method, "params": params}, send_gate=send_gate)
            try:
                msg = target.get(timeout=timeout)
            except queue.Empty:
                raise TimeoutError(f"Codex {method} timed out") from None
            if "error" in msg:
                # Error details from account/transport calls can contain sensitive values.
                raise ValueError(f"Codex {method} failed. Check sign-in, network and CLI version.")
            return msg["result"]
        finally:
            with self.lock:
                self.requests.pop(key, None)

    def status(self):
        self.start()
        account = self.call("account/read", {"refreshToken": False}).get("account") or {}
        return {"version": VERSION, "signed_in": account.get("type") in ("chatgpt", "chatgptAuthTokens")}

    def login(self):
        self.start()
        url = self.call("account/login/start", {"type": "chatgpt"}).get("authUrl", "")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in ("auth.openai.com", "chatgpt.com", "auth0.openai.com"):
            raise ValueError("Codex returned an unexpected login URL")
        return url

    def generate(self, prompt, references, output, *, cancelled=lambda: False, seconds=600, send_gate=None):
        with self.generation:
            if not self.status()["signed_in"]:
                raise Notice("error.codexSignIn", "Sign in to ChatGPT in Settings before running ImageGen")
            output = Path(output).resolve()
            output.mkdir(parents=True, exist_ok=True)
            working = self.scratch
            while not self.events.empty():
                self.events.get_nowait()
            thread = self.call("thread/start", {"cwd": str(working), "sandbox": "read-only", "approvalPolicy": "never",
                                                "ephemeral": True})["thread"]["id"]
            instruction = ("You are the H3 Character Studio image provider. Call the built-in image_gen tool exactly "
                           "once for the artwork below. Do not run commands, browse, write code, or substitute a "
                           "description for an image. When a reference is attached it is a design reference.\n\n")
            if cancelled():
                raise InterruptedError("ImageGen cancelled before submission")
            turn = self.call("turn/start", {"threadId": thread, "input": [
                {"type": "text", "text": instruction + prompt},
                *({"type": "localImage", "path": str(Path(path).resolve(strict=True))} for path in references),
            ]}, send_gate=send_gate)["turn"]["id"]
            write_json(output / "intent.json", {"thread": thread, "turn": turn, "prompt": prompt, "cli": VERSION})
            deadline = time.monotonic() + seconds
            results = []
            while True:
                if cancelled() or time.monotonic() >= deadline:
                    try:
                        self.call("turn/interrupt", {"threadId": thread, "turnId": turn}, timeout=10)
                    finally:
                        self.close()
                    raise TimeoutError("ImageGen cancelled or timed out")
                try:
                    msg = self.events.get(timeout=0.25)
                except queue.Empty:
                    continue
                params = msg.get("params", {})
                if msg.get("method") == "disconnected":
                    raise ConnectionError("Codex stopped before completing the image turn")
                if params.get("threadId") != thread:
                    continue
                if msg["method"] == "item/completed" and params.get("turnId") == turn:
                    record = save_image(params.get("item", {}), self.home / "generated_images" / thread,
                                        output / f"image-{len(results) + 1}.png")
                    if record:
                        results.append(record)
                if msg["method"] == "turn/completed" and params.get("turn", {}).get("id") == turn:
                    if params["turn"].get("status") != "completed" or not results:
                        raise ValueError("Codex did not complete an ImageGen image. Check account access or import PNG.")
                    receipt = dict(backend="codex-cli-imagegen", cli=VERSION, thread=thread, turn=turn,
                                   prompt=prompt, images=results)
                    write_json(output / "images.json", receipt)
                    return receipt

    def close(self, *, timeout=5):
        with self.lock:
            proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)

    def shutdown(self):
        self.stopping.set()
        self.close(timeout=1)
