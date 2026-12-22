"""H3 rendered by a hosted API with the user's own key, instead of local weights.

Two services answer to the same small interface: MiniMax's own V2 API takes the pictures inside the request and
pins both ends of a loop; ModelScope's API-Inference takes one first frame, and only as a public modelscope.cn
address, so the picture is published in a temporary repository of the key's account until the clip is finished.

A request costs the user money or credits. It is sent once: job.json records the attempt before the request leaves,
and a task whose answer was lost is reported as unknown rather than sent again.
"""
import base64
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .. import core
from .install import ffmpeg_tools, read_json
from .messages import Notice, Progress

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NATIVE_FPS = 24
MAX_REPLY = 1024**2
MAX_VIDEO = 512 * 1024**2
POLL_SECONDS = 6
# Hosted queues can be long; past this the task stays checkable instead of failing.
WAIT_LIMIT = 2 * 60 * 60
# How long the service may be unreachable while a task runs.
SILENCE_LIMIT = 10 * 60
NETWORK = (OSError, http.client.HTTPException)


class Refused(ValueError):
    """The service answered that it did not take the request, so nothing is running there."""

    def __init__(self, status, message):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # urllib would repeat the key to the new address


_opener = urllib.request.build_opener(_NoRedirect)


def error_text(body):
    try:
        data = json.loads(body)
    except ValueError:
        return body.decode("utf-8", "replace")[:300]
    if isinstance(data, dict):
        for key in ("error", "errors"):
            if isinstance(data.get(key), dict) and data[key].get("message"):
                return str(data[key]["message"])[:300]
        return str(data.get("Message") or data.get("message") or "no reason given")[:300]
    return "no reason given"


def call(method, url, key, body=None, *, headers=None, timeout=60):
    request = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                              **(headers or {})})
    try:
        with _opener.open(request, timeout=timeout) as response:
            reply = response.read(MAX_REPLY + 1)
    except urllib.error.HTTPError as error:
        with error:
            raise Refused(error.code, error_text(error.read(MAX_REPLY))) from None
    if len(reply) > MAX_REPLY:
        raise ValueError("The H3 service sent an oversized answer")
    data = json.loads(reply)
    if not isinstance(data, dict):
        raise ValueError("The H3 service sent an unexpected answer")
    return data


class MiniMax:
    anchor_end = True
    publishes_pictures = False
    durations = tuple(range(4, 16))
    prompt_limit = 7000
    model = "MiniMax-H3"

    def __init__(self, base):
        self.base = base

    def body(self, settings, prompt, seconds, seed, picture):
        roles = ["first_frame"] + (["last_frame"] if settings.get("anchor_end", True) else [])
        return dict(model=self.model, resolution="768P", duration=seconds, ratio="adaptive", generate_audio=False,
                    content=[dict(type="text", text=prompt)] + [
                        dict(type="image_url", image_url=dict(url=picture), role=role) for role in roles])

    def picture(self, key, png, state, save):
        return "data:image/png;base64," + base64.b64encode(png).decode("ascii")

    def submit(self, key, body):
        return call("POST", self.base + "/v2/video_generation", key, body).get("task_id")

    def poll(self, key, task_id):
        reply = call("GET", self.base + "/v2/query/video_generation/" + urllib.parse.quote(task_id, safe=""), key)
        task = reply.get("task") or {}
        status = {"succeeded": "done", "failed": "failed", "cancelled": "failed"}.get(task.get("status"), "running")
        return status, (task.get("content") or {}).get("url"), (task.get("error") or {}).get("message")

    def clean(self, key, state):
        pass


class ModelScope:
    anchor_end = False
    publishes_pictures = True
    durations = (3, 5, 10)
    prompt_limit = None
    model = "MiniMax/MiniMax-H3"
    base = "https://api-inference.modelscope.cn"
    hub = "https://www.modelscope.cn"
    prefix = "rift-frame-ref-"

    def body(self, settings, prompt, seconds, seed, picture):
        return dict(model=self.model, prompt=prompt, size=f"{settings['width']}x{settings['height']}", duration=seconds,
                    steps=settings["steps"], seed=seed % 2**31, media=[dict(type="image", url=picture)])

    def hub_call(self, method, path, key, body=None):
        reply = call(method, self.hub + path, key, body, headers={"Cookie": "m_session_id=" + key})
        if reply.get("Success") is False:
            raise Refused(reply.get("Code"), str(reply.get("Message"))[:300])
        return reply.get("Data") or {}

    def picture(self, key, png, state, save):
        """Publish the picture; the service fetches it without the key, so a private repository does not work."""
        owner = self.hub_call("POST", "/api/v1/login", key, {"AccessToken": key}).get("Username")
        if not owner:
            raise ValueError("ModelScope did not name the account of this key")
        name = self.prefix + uuid.uuid4().hex[:16]
        # Recorded first, so a repository whose creation was not confirmed is still removed.
        state["repository"] = f"{owner}/{name}"
        save()
        self.hub_call("POST", "/api/v1/models", key, dict(Path=owner, Name=name, Visibility=5, License="Apache-2.0"))
        self.hub_call("POST", f"/api/v1/repos/models/{owner}/{name}/commit/master", key, dict(
            commit_message="Temporary reference picture", actions=[dict(
                action="create", path="reference.png", type="normal", size=len(png), sha256="", encoding="base64",
                content=base64.b64encode(png).decode("ascii"))]))
        return f"{self.hub}/models/{owner}/{name}/resolve/master/reference.png"

    def submit(self, key, body):
        return call("POST", self.base + "/v1/videos/generations", key, body).get("task_id")

    def poll(self, key, task_id):
        reply = call("GET", self.base + "/v1/tasks/" + urllib.parse.quote(task_id, safe=""), key,
                     headers={"X-ModelScope-Task-Type": "video_generation"})
        status = {"SUCCEED": "done", "FAILED": "failed"}.get(reply.get("task_status"), "running")
        return status, (reply.get("outputs") or {}).get("url"), (reply.get("errors") or {}).get("message")

    def clean(self, key, state):
        repository = state.get("repository")
        if not repository:
            return
        if not repository.partition("/")[2].startswith(self.prefix):
            raise ValueError("Refusing to delete a repository Studio did not create")
        try:
            self.hub_call("DELETE", "/api/v1/models/" + repository, key)
        except Refused as error:
            if error.status != 404:
                raise
        state["repository"] = None


PROVIDERS = {
    "minimax": MiniMax("https://api.minimax.cn"),
    "minimax-global": MiniMax("https://api.minimax.io"),
    "modelscope": ModelScope(),
}


class ApiKeys:
    """The user's keys, in a file only this account can read. They are never part of the state sent to the UI."""

    def __init__(self, home):
        self.path = Path(home) / "api-keys.json"

    def stored(self):
        try:
            data = read_json(self.path)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, provider):
        return self.stored().get(provider) or None

    def set(self, provider, key):
        if provider not in PROVIDERS:
            raise ValueError("Choose a listed H3 service")
        if not isinstance(key, str) or len(key) > 4096:
            raise ValueError("Enter an API key")
        key = key.strip()
        if not key.isascii() or any(not char.isprintable() or char.isspace() for char in key):
            raise Notice("api.keyInvalid", "An API key has no spaces or special characters")
        data = {name: value for name, value in self.stored().items() if name != provider}
        if key:
            data[provider] = key
        part = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex[:8]}.part")
        try:
            with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as stream:
                json.dump(data, stream)
            part.replace(self.path)
        finally:
            part.unlink(missing_ok=True)


def seconds_for(provider, frames):
    """Services sell whole seconds: the shortest offered length that covers the frames asked for."""
    needed = math.ceil(frames / NATIVE_FPS)
    return next((s for s in PROVIDERS[provider].durations if s >= needed), PROVIDERS[provider].durations[-1])


def unsupported(provider, spec):
    """The input of a frozen take this service cannot take, or None. It is named, never dropped silently."""
    for key in ("motion_control", "reference_video", "poses", "identity_reference"):
        if spec.get(key):
            return key
    if spec["settings"].get("anchor_end", True) and not PROVIDERS[provider].anchor_end:
        return "anchor_end"
    return None


def timed_prompt(prompt, frames, seconds):
    """Move the prompt's last-frame mark to the end of the length the service really renders."""
    return prompt.replace(f"aligns with the {frames / NATIVE_FPS:.2f}-second mark of the target video.",
                          f"aligns with the {seconds:.2f}-second mark of the target video.")


def tools(pack):
    """ffprobe and ffmpeg: the pinned ones Studio installs for tela, else those on PATH in development."""
    folder = pack.tools_dir()
    found = [str(folder / name) if folder else shutil.which(name) for name in reversed(ffmpeg_tools())]
    if not all(found):
        raise Notice("h3Setup.apiToolsMissing", "Download the FFmpeg tools in Settings first")
    return found


def run_tool(command):
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=600, creationflags=FLAGS)
    if result.returncode:
        raise ValueError(f"{Path(command[0]).stem} could not read the H3 video: "
                         + result.stderr.decode("utf-8", "replace")[-400:])
    return result.stdout


def decode(pack, video, target):
    """Every frame of the video as PNG, sealed like the other engines: raw.json is written last."""
    probe, convert = tools(pack)
    info = json.loads(run_tool([probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height,avg_frame_rate", "-of", "json", str(video)]))
    stream = (info.get("streams") or [{}])[0]
    rate = stream.get("avg_frame_rate", "0/0")
    if not all(part.isdecimal() and int(part) for part in rate.split("/")):
        raise ValueError("The H3 video has no frame rate")
    raw = target / "raw"
    if raw.exists():
        shutil.rmtree(raw)  # an interrupted decode; the downloaded video is kept
    raw.mkdir(parents=True)
    run_tool([convert, "-v", "error", "-nostdin", "-i", str(video), "-map", "0:v:0", "-fps_mode", "passthrough",
              "-pix_fmt", "rgb24", "-start_number", "0", str(raw / "%05d.png")])
    frames = [dict(path=f"raw/{path.name}", sha256=core.digest(path), index=index)
              for index, path in enumerate(sorted(raw.glob("*.png")))]
    if len(frames) < 2:
        raise ValueError("The H3 video has no frames")
    core.write_json(target / "raw.json", dict(schema_version=1, fps=rate.removesuffix("/1"), frames=frames,
                                              generation_complete=True, visual_approval="pending"))


def fetch_video(url, path, stopped):
    if urllib.parse.urlsplit(url or "").scheme not in ("https", "http"):
        raise ValueError("The H3 service gave no video address")
    part = path.with_name(path.name + ".part")
    size = 0
    # A signed address: the key is not sent.
    with urllib.request.urlopen(url, timeout=60) as response, part.open("wb") as stream:
        expected = response.headers.get("Content-Length")
        while block := response.read(1024**2):
            stopped()
            size += len(block)
            if size > MAX_VIDEO:
                raise ValueError("The H3 video is too large")
            stream.write(block)
    if not size or (expected and int(expected) != size):
        raise OSError("The H3 video download was cut short")
    part.replace(path)


def follow(service, key, state, video, *, stopped, progress, unknown):
    """Wait for the submitted task and download its video. Returns the service's reason when the task failed."""
    started = heard = time.monotonic()
    while True:
        stopped()
        try:
            status, url, reason = service.poll(key, state["task_id"])
            if status == "failed":
                return reason or "no reason given"
            if status == "done":
                fetch_video(url, video, stopped)
                return None
            heard = time.monotonic()
        except InterruptedError:
            raise  # the user stopped the download; it is an OSError too
        except (*NETWORK, ValueError) as error:
            # A bad key or an unknown task will not fix itself; anything else may.
            if isinstance(error, Refused) and error.status in (401, 403, 404):
                raise unknown(f"The H3 service no longer answers for this task ({error})") from error
            if time.monotonic() - heard > SILENCE_LIMIT:
                raise unknown("Lost the connection to the H3 service; check again later") from error
        now = time.monotonic()
        if now - started > WAIT_LIMIT:
            raise unknown("The H3 service is still working on this task; check again later")
        progress(Progress("progress.apiWait", f"H3 API · waiting {int(now - started)} s", {"seconds": int(now - started)}))
        while time.monotonic() - now < POLL_SECONDS:
            stopped()
            time.sleep(.25)


def request_record(body, png):
    """The request as sent, with the picture named by its digest."""
    text = json.dumps(body, ensure_ascii=False)
    inline = base64.b64encode(png).decode("ascii")
    return json.loads(text.replace(inline, "sha256:" + hashlib.sha256(png).hexdigest()))
