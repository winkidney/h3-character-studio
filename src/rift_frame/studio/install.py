"""Local model references and atomic, verified runtime pack installation."""
import contextlib
import functools
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import core, setup
from ..workflow import COMFY_REVISION, NODE_REVISION
from .messages import Notice
from .web_tools import STALE_STAGING, remove_tree

RELEASE = "v0.14.1"
RELEASE_ASSETS = f"https://github.com/SlassGear/rift-frame/releases/download/{RELEASE}/"
# Public mirrors that pass GitHub release files on, tried before GitHub itself, which is slow or blocked in China.
GITHUB_MIRRORS = ("https://edgeone.gh-proxy.com/", "https://hk.gh-proxy.com/")
RUNTIME_SOURCES = (*(mirror + RELEASE_ASSETS for mirror in GITHUB_MIRRORS), RELEASE_ASSETS)
# A mirror that stays below this many bytes per second for this many seconds gives way to the next source.
SLOW_RATE, SLOW_WINDOW = 512 * 1024, 20
MODELSCOPE = "https://modelscope.cn/models"
# Tried in this order for every file, unless the user names an address of their own.
MODEL_SOURCES = (MODELSCOPE, "https://hf-mirror.com", "https://huggingface.co")
# A source that was delivering gets this many more tries after a dropped connection before the next one takes over.
SOURCE_RETRIES = 2
CHUNK_CAP = 1536 * 1024**2
BLOCK = 4 * 1024**2
# Small enough that a trickling connection still notices a cancelled setup and its own speed.
NETWORK_BLOCK = 64 * 1024
# Seconds between tries when Windows refuses a file; a virus scan usually lets go within a few of them.
DENIED_WAITS = (0.5, 1, 2, 3, 4)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def platform_id():
    if platform.machine().lower() not in ("amd64", "x86_64") or platform.system() not in ("Linux", "Windows"):
        raise ValueError("This preview supports Linux and Windows x64")
    return platform.system().lower() + "-x64-cu130"


def runtime_name():
    return f"h3-runtime-{RELEASE}-{platform_id()}"


def interpreter(root):
    return root / "python" / ("python.exe" if os.name == "nt" else "bin/python3")


def fingerprint(path):
    info = path.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def check_stop(cancelled):
    if cancelled():
        raise InterruptedError("Installation stopped")


def when_allowed(action, folder, home, cancelled):
    """Run `action`, waiting while the system refuses a file inside `folder`; security software does this to
    freshly unpacked programs, briefly while it scans them or for good. A lasting refusal names the folder to trust."""
    for wait in (*DENIED_WAITS, None):
        try:
            return action()
        except PermissionError as error:
            # Other refusals are not about unpacking, e.g. an offline bundle that cannot be read. Without a file
            # name the write had already begun, and a streamed archive cannot go back to its start.
            if not error.filename or not Path(error.filename).is_relative_to(folder):
                raise
            if wait is None:
                raise Notice("setup.denied", str(error), {"file": Path(error.filename).name, "folder": str(home)}) from error
        until = time.monotonic() + wait
        while (left := until - time.monotonic()) > 0:
            check_stop(cancelled)
            time.sleep(min(left, 0.2))


@contextlib.contextmanager
def staging(prefix, parent):
    """A private folder for unpacking beside its destination. Files that stay locked must not hide why the unpacking
    failed, so a folder that cannot be removed is left for a later install."""
    cutoff = time.time() - STALE_STAGING
    for old in parent.glob(prefix + "*"):
        with contextlib.suppress(OSError):
            if old.is_dir() and old.stat().st_mtime < cutoff:
                remove_tree(old, attempts=1)
    folder = Path(tempfile.mkdtemp(prefix=prefix, dir=parent))
    try:
        yield folder
    finally:
        remove_tree(folder)


class Meter:
    """Byte progress for one setup step, throttled so the UI poll sees rate and ETA."""

    def __init__(self, emit, key, total, *, step=1, steps=1, values=None, done=0):
        self.emit, self.key, self.total = emit, key, max(int(total), 0)
        self.step, self.steps, self.values = step, steps, dict(values or {})
        self.done, self.rate = min(int(done), self.total), 0.0
        self.mark, self.mark_done, self.last = time.monotonic(), self.done, 0.0
        self.send(force=True)

    def rewind(self, done, resumed=0):
        """Go back to `done` for another try; the `resumed` bytes it counts again are not download speed."""
        self.done, self.mark, self.mark_done = done, time.monotonic(), done + resumed

    def stage(self, key, **values):
        self.key, self.values = key, {**self.values, **values}
        self.send(force=True)

    def add(self, count):
        self.done = min(self.done + count, self.total) if self.total else self.done + count
        self.send(force=bool(self.total) and self.done >= self.total)

    def send(self, force=False):
        now = time.monotonic()
        if not force and now - self.last < 0.25:
            return
        if now - self.mark >= 1:
            sample = (self.done - self.mark_done) / (now - self.mark)
            # Smooth across seconds so a stalled block does not zero the ETA.
            self.rate = sample if not self.rate else self.rate * 0.6 + sample * 0.4
            self.mark, self.mark_done = now, self.done
        self.last = now
        percent = self.done * 100 // self.total if self.total else 0
        self.emit({"key": self.key, "values": {**self.values, "percent": percent},
                   "bytes_done": self.done, "bytes_total": self.total, "rate": round(self.rate),
                   "step": self.step, "steps": self.steps})


def free_space(path):
    path = Path(path).absolute()
    while not path.exists() and path.parent != path:
        path = path.parent
    return shutil.disk_usage(path).free


def is_modelscope(endpoint):
    return urllib.parse.urlsplit(endpoint).hostname in ("modelscope.cn", "www.modelscope.cn")


def model_url(endpoint, item):
    base = endpoint.rstrip("/")
    if not is_modelscope(base):
        return f'{base}/{item["repo"]}/resolve/{item["revision"]}/{item["file"]}'
    # ModelScope mirrors the same repositories under its own commit ids; the pinned size and
    # SHA-256 still decide what gets installed, so a changed upstream file fails instead of landing.
    return f'{base}/{item.get("modelscope_repo", item["repo"])}/resolve/master/{item["file"]}'


class SourceFault(ValueError):
    """The download source answered with something other than the pinned file."""


class WrongContent(SourceFault):
    """All bytes arrived, but they are not the pinned file."""


class TooSlow(SourceFault):
    def __init__(self, rate):
        super().__init__(f"Download source sends only {rate / 1024:.0f} KB/s")
        self.rate = rate


def github_sources(url):
    return (*(mirror + url for mirror in GITHUB_MIRRORS), url)


def fetch_model(sources, item, path, progress, *, cancelled, meter):
    fetch_file([model_url(endpoint, item) for endpoint in sources], path, item["size"], item["sha256"], progress,
               cancelled=cancelled, meter=meter)


def fetch_file(urls, path, size, sha, progress, *, cancelled, meter, leave_slow=False):
    """Download one file from the first of `urls` that delivers it. The next one continues the same partial file.

    Only faults of a source move on; a cancelled setup, a full disk or an unwritable folder stop right away.
    With `leave_slow` a slow source gives way too; when no other one delivers, the fastest of them finishes the file."""
    part, start, failures, slow = part_of(path), meter.done, [], []
    leave_slow = leave_slow and len(urls) > 1
    for url in urls:
        tries = 0
        while True:
            before = part.stat().st_size if part.exists() else 0
            meter.rewind(start, before)
            try:
                return download(url, path, size, sha, progress, cancelled=cancelled, meter=meter, leave_slow=leave_slow)
            except TooSlow as error:
                fault = error
                slow.append((error.rate, url))
                break
            except (urllib.error.URLError, SourceFault) as error:
                fault = error
            if isinstance(fault, WrongContent):
                # Resuming it could never succeed. The wrong bytes may predate this source, so it gets a clean try.
                part.unlink(missing_ok=True)
                fault = WrongContent(f"The downloaded file is not the pinned version: {path.name}")
                again = before > 0
            else:
                again = part.exists() and part.stat().st_size > before
            if not again or tries == SOURCE_RETRIES:
                break
            tries += 1
        failures.append((url, fault))
    if slow:
        meter.rewind(start)
        return fetch_file([url for _, url in sorted(slow, reverse=True)], path, size, sha, progress,
                          cancelled=cancelled, meter=meter)
    raise all_failed(failures)


def all_failed(failures):
    """One error for the sources that were tried, as (url, error) pairs."""
    fault = failures[-1][1]
    if len(failures) == 1:
        return fault if isinstance(fault, urllib.error.URLError) else urllib.error.URLError(fault)
    return urllib.error.URLError("; ".join(f"{urllib.parse.urlsplit(url).hostname}: {network_detail(error)}"
                                           for url, error in failures))


def network_detail(error):
    """What went wrong, without urllib's "<urlopen error ...>" wrapping but with the status of an HTTP error."""
    return str(error if isinstance(error, urllib.error.HTTPError) else getattr(error, "reason", error))


def part_of(path):
    return path.with_name(path.name + ".part")


def mirror_url(value, *, slash=False):
    """Mirrors only change where pinned bytes come from, so any HTTPS origin is allowed."""
    if value is None or value == "":
        return None
    parsed = urllib.parse.urlsplit(str(value).strip())
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Use an https:// address without credentials, query or fragment")
    text = urllib.parse.urlunsplit(parsed)
    return text if not slash or text.endswith("/") else text + "/"


class Sources:
    def __init__(self, home):
        self.path = Path(home) / "download-sources.json"

    def get(self):
        stored = read_json(self.path) if self.path.exists() else {}
        models = stored.get("models") or None
        if models and "schema_version" not in stored and is_modelscope(models):
            # Up to 0.12.0 ModelScope was a preset with a fallback, not an address the user insists on.
            models = None
        return {"models": models, "runtime": stored.get("runtime") or None,
                "default_models": list(MODEL_SOURCES), "default_runtime": list(RUNTIME_SOURCES)}

    def set(self, models=None, runtime=None):
        value = {"models": mirror_url(models), "runtime": mirror_url(runtime, slash=True)}
        if any(value.values()):
            core.write_json(self.path, {"schema_version": 2, **value})
        else:
            self.path.unlink(missing_ok=True)
        return self.get()

    def models(self):
        """Where weights come from, in order. An address the user set is the only one."""
        custom = self.get()["models"]
        return (custom.rstrip("/"),) if custom else MODEL_SOURCES

    def runtime(self):
        """Folders with the runtime pack, in order. An address the user set is the only one."""
        custom = self.get()["runtime"]
        return (custom,) if custom else RUNTIME_SOURCES


def copy_verified(source, target, size, sha, meter, *, cancelled=lambda: False):
    """Copy through a private .part and keep it only when every byte matches the lock."""
    check_stop(cancelled)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    if part.is_symlink():
        raise ValueError("Choose a destination without symlinked partial files")
    hasher, copied = hashlib.sha256(), 0
    try:
        with Path(source).open("rb") as stream, part.open("wb") as out:
            while block := stream.read(BLOCK):
                check_stop(cancelled)
                copied += len(block)
                if copied > size:
                    raise ValueError(f"Bundle file is larger than its pinned size: {Path(source).name}")
                hasher.update(block)
                out.write(block)
                meter.add(len(block))
        if copied != size or hasher.hexdigest() != sha:
            raise ValueError(f"Bundle file failed its SHA-256 check: {Path(source).name}")
        if target.exists():
            raise FileExistsError(f"Destination appeared during import: {target.name}")
        part.replace(target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def hash_verified(path, size, sha, meter, *, cancelled=lambda: False):
    hasher, read = hashlib.sha256(), 0
    with Path(path).open("rb") as stream:
        while block := stream.read(BLOCK):
            check_stop(cancelled)
            read += len(block)
            hasher.update(block)
            meter.add(len(block))
    if read != size or hasher.hexdigest() != sha:
        raise ValueError(f"Bundle file failed its SHA-256 check: {Path(path).name}")


def from_source(action):
    """Run a network step. A dropped connection is a URLError, never mistaken for a local file error."""
    try:
        return action()
    except urllib.error.URLError:
        raise
    except (OSError, http.client.HTTPException) as error:
        raise urllib.error.URLError(error) from error


def download(url, path, size, sha, progress=lambda _: None, *, cancelled=lambda: False, meter=None,
             leave_slow=False):
    """Resume only the caller's .part file. A bad download cannot replace a good file."""
    check_stop(cancelled)
    if path.exists():
        if path.stat().st_size == size and core.digest(path, cancelled=cancelled) == sha:
            if meter:
                meter.add(size)
            return
        raise ValueError(f"Existing file does not match the pinned manifest: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    part = part_of(path)
    if part.is_symlink():
        raise ValueError("Choose a destination without symlinked partial files")
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        raise ValueError(f"Partial file exceeds the expected size: {part.name}")
    if meter:
        meter.stage("progress.download", file=path.name)
        meter.add(offset)
    if offset < size:
        needed = size - offset
        if shutil.disk_usage(path.parent).free < needed + 32 * 1024**2:
            raise ValueError(f"Not enough space for {path.name}")
        req = urllib.request.Request(url, headers={"Range": f"bytes={offset}-"} if offset else {})
        with from_source(lambda: urllib.request.urlopen(req, timeout=SLOW_WINDOW if leave_slow else 60)) as response:
            status = response.status
            if offset and (status != 206 or response.headers.get("Content-Range") != f"bytes {offset}-{size-1}/{size}"):
                raise SourceFault("Download source did not honor the resume range. Keep the partial or move it to start again.")
            if "text/html" in (response.headers.get("Content-Type") or ""):
                # A sign-in or error page; its text must not end up inside the partial file.
                raise SourceFault(f"Download source sent a web page instead of {path.name}")
            length = response.headers.get("Content-Length")
            if not offset and length and int(length) != size:
                raise SourceFault(f"Download source has another version of {path.name}: {length} bytes, expected {size}")
            with part.open("ab") as stream:
                mark, received = time.monotonic(), 0
                while block := from_source(lambda: response.read(NETWORK_BLOCK)):
                    check_stop(cancelled)
                    if offset + len(block) > size:
                        raise SourceFault("Download exceeded its declared size")
                    stream.write(block)
                    offset += len(block)
                    received += len(block)
                    if leave_slow and offset < size and (elapsed := time.monotonic() - mark) >= SLOW_WINDOW:
                        if received < SLOW_RATE * elapsed:
                            raise TooSlow(received / elapsed)
                        mark, received = time.monotonic(), 0
                    if meter:
                        meter.add(len(block))
                    else:
                        progress({"key": "progress.download", "values": {"file": path.name, "percent": offset * 100 // size}})
        if offset < size:
            raise urllib.error.URLError(f"Connection closed after {offset} of {size} bytes")
    if meter:
        meter.stage("progress.verifyDownload", file=path.name)
    if part.stat().st_size != size or core.digest(part, cancelled=cancelled) != sha:
        raise WrongContent(f"Download failed its SHA-256 check. Partial kept: {part.name}")
    if path.exists():
        raise FileExistsError(f"Destination appeared during download: {path.name}")
    check_stop(cancelled)
    part.replace(path)


class Models:
    def __init__(self, home):
        self.home = Path(home)
        self.path = self.home / "models.json"

    def stored(self):
        return read_json(self.path) if self.path.exists() else {"root": str(setup.model_root())}

    def inspect(self):
        stored = self.stored()
        selected = Path(stored.get("selected_root") or stored["root"]).expanduser().absolute()
        readable = True
        try:
            root = selected.resolve()
        except (OSError, RuntimeError):
            root = selected
            readable = False
        rows = []
        for model in setup.models():
            path = setup.model_path(root, model)
            status = "missing" if readable else "unreadable"
            try:
                if readable:
                    status = "found" if stat.S_ISREG(path.stat().st_mode) else "unreadable"
            except (FileNotFoundError, NotADirectoryError):
                pass
            except (OSError, RuntimeError):
                status = "unreadable"
            rows.append(dict(id=model["id"], path=str(path), status=status, size=model["size"]))
        missing = sum(row["size"] for row in rows if row["status"] == "missing")
        try:
            free = free_space(root)
        except OSError:
            free = None
        return dict(root=str(root), selected_root=str(selected), files=rows, missing_bytes=missing, free_bytes=free,
                    ready=all(row["status"] == "found" for row in rows))

    def select(self, root):
        selected = Path(root).expanduser().absolute()
        folder = selected.resolve(strict=True)
        if not folder.is_dir():
            raise ValueError("Choose a folder containing the model weights")
        extra = {k: v for k, v in self.stored().items() if k == "reference_files"}
        core.write_json(self.path, dict(root=str(folder), selected_root=str(selected), **extra))
        return self.inspect()

    def groups(self):
        """Optional weights for reference motion and reference video, found by size, never downloaded silently."""
        stored = self.stored()
        root = Path(stored.get("selected_root") or stored["root"]).expanduser()
        chosen = stored.get("reference_files", {})
        result = {}
        for group, rows in setup.reference_models().items():
            files = []
            for model in rows:
                path = Path(chosen.get(model["id"]) or setup.model_path(root, model)).expanduser()
                try:
                    info = path.stat()
                    status = "found" if stat.S_ISREG(info.st_mode) and info.st_size == model["size"] else "mismatch"
                except (FileNotFoundError, NotADirectoryError):
                    status = "missing"
                except OSError:
                    status = "unreadable"
                files.append(dict(id=model["id"], path=str(path), status=status, size=model["size"],
                                  subdir=model["subdir"], optional=model.get("optional", False),
                                  chosen=model["id"] in chosen))
            result[group] = dict(files=files, ready=all(f["status"] == "found" for f in files if not f["optional"]))
        return result

    def choose_file(self, model_id, path):
        """Reference an existing weight in place, e.g. one another tool keeps outside the model folder."""
        rows = {m["id"]: m for group in setup.reference_models().values() for m in group}
        if model_id not in rows:
            raise ValueError("Unknown optional model")
        stored = self.stored()
        chosen = dict(stored.get("reference_files", {}))
        if path:
            file = Path(path).expanduser().absolute()
            if not file.is_file() or file.stat().st_size != rows[model_id]["size"]:
                raise Notice("models.wrongFile", "This file is not the expected model (size differs)")
            chosen[model_id] = str(file)
        else:
            chosen.pop(model_id, None)
        core.write_json(self.path, {**stored, "reference_files": chosen})
        return self.groups()

    def obtain_group(self, group, progress, *, cancelled=lambda: False, sources=MODEL_SOURCES):
        """Download the missing files of one optional group into the selected model folder."""
        groups = self.groups()
        if group not in groups:
            raise ValueError("Unknown optional model group")
        by_id = {m["id"]: m for m in setup.reference_models()[group]}
        files = [row for row in groups[group]["files"] if row["status"] != "found"]
        if any(row["status"] != "missing" for row in files):
            raise Notice("models.wrongFile", "A model file exists but is not the expected one; move it or choose the right file")
        needed = sum(row["size"] for row in files)
        free = free_space(Path(files[0]["path"]).parent if files else self.home)
        if files and free is not None and free < needed:
            raise Notice("setup.noSpace", "Not enough free space in the model folder for the missing weights")
        meter = Meter(progress, "progress.prepareDownload", needed)
        for row in files:
            item = by_id[row["id"]]
            fetch_model(sources, item, Path(row["path"]), progress, cancelled=cancelled, meter=meter)
        return self.groups()

    def optional_paths(self):
        """Found optional weights, keyed like paths(); missing ones simply stay unavailable."""
        found = {}
        for group in self.groups().values():
            for row in group["files"]:
                if row["status"] == "found":
                    found[row["id"]] = dict(path=row["path"], identity=fingerprint(Path(row["path"])), subdir=row["subdir"])
        return found

    def obtain(self, progress, *, cancelled=lambda: False, sources=MODEL_SOURCES, step=1, steps=1):
        check_stop(cancelled)
        by_id = {m["id"]: m for m in setup.models()}
        summary = self.inspect()
        files = summary["files"]
        if any(item["status"] == "unreadable" for item in files):
            raise ValueError("Fix unreadable model paths before downloading missing weights")
        if summary["free_bytes"] is not None and summary["free_bytes"] < summary["missing_bytes"]:
            raise Notice("setup.noSpace", "Not enough free space in the model folder for the missing weights")
        meter = Meter(progress, "progress.prepareDownload", summary["missing_bytes"], step=step, steps=steps)
        for row in files:
            if row["status"] == "missing":
                item = by_id[row["id"]]
                fetch_model(sources, item, Path(row["path"]), progress, cancelled=cancelled, meter=meter)
        return self.inspect()

    def paths(self):
        summary = self.inspect()
        if not summary["ready"]:
            raise Notice("error.modelsRequired", "Choose a folder containing the four model weights in Settings")
        # File metadata only distinguishes cache entries and runtime model sets.
        return {row["id"]: dict(path=row["path"], identity=fingerprint(Path(row["path"]))) for row in summary["files"]}


def parse_pack(manifest):
    prefix = runtime_name()
    if not isinstance(manifest, dict) or any(manifest.get(key) != value for key, value in {
        "schema_version": 1, "release": RELEASE, "platform": platform_id(), "comfy": COMFY_REVISION,
        "birefnet": NODE_REVISION,
    }.items()):
        raise ValueError("Wrong runtime pack version or platform")
    parts = manifest.get("parts")
    if not isinstance(parts, list) or not 1 <= len(parts) <= 16:
        raise ValueError("Invalid runtime pack parts")
    for i, row in enumerate(parts, 1):
        if (row.get("name") != f"{prefix}.tar.gz.part{i:02d}" or type(row.get("size")) is not int
                or not 1 <= row["size"] <= CHUNK_CAP or not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256")))):
            raise ValueError("Invalid runtime pack part metadata")
    return parts


class RuntimePack:
    def __init__(self, home, manifest_sha256=None):
        self.home = Path(home)
        self.root = self.home / "runtimes" / runtime_name()
        self.manifest_sha256 = manifest_sha256

    def ready(self, *, development=False):
        if not self.manifest_sha256 and not development:
            return False
        receipt = self.root / "installed.json"
        try:
            if not (receipt.is_file() and interpreter(self.root).is_file()
                    and (self.root / "sources/comfy/main.py").is_file()
                    and (self.root / "sources/birefnet/birefnet/models/birefnet.py").is_file()):
                return False
            info = read_json(receipt)
            if self.manifest_sha256:
                return info.get("manifest_sha256") == self.manifest_sha256
            if development and re.fullmatch(r"[0-9a-f]{64}", str(info.get("manifest_sha256"))):
                parse_pack(info.get("manifest"))
                return True
        except (OSError, ValueError, AttributeError, TypeError):
            return False
        return False

    def manifest(self, manifest_path=None, sources=RUNTIME_SOURCES):
        """Return the pinned manifest and its parts from the first source that has it or an offline folder."""
        if not self.manifest_sha256:
            raise ValueError("This build does not pin an official runtime release manifest")
        if manifest_path is None:
            failures = []
            for base in sources:
                url = base + runtime_name() + ".json"
                try:
                    with from_source(lambda: urllib.request.urlopen(url, timeout=30)) as response:
                        content = from_source(lambda: response.read(128 * 1024 + 1))
                    return self.checked(content)
                except (urllib.error.URLError, ValueError) as error:
                    failures.append((url, error))
            if len(failures) == 1:
                raise failures[0][1]
            raise all_failed(failures)
        else:
            manifest_path = Path(manifest_path).resolve(strict=True)
            if manifest_path.stat().st_size > 128 * 1024:
                raise ValueError("Runtime manifest is too large")
            return self.checked(manifest_path.read_bytes())

    def checked(self, content):
        if len(content) > 128 * 1024 or hashlib.sha256(content).hexdigest() != self.manifest_sha256:
            raise ValueError("Runtime manifest does not match this Studio build's pinned Release SHA-256")
        manifest = json.loads(content)
        return manifest, parse_pack(manifest)

    def install(self, manifest_path=None, progress=lambda _: None, *, cancelled=lambda: False,
                sources=RUNTIME_SOURCES, step=1, steps=1):
        check_stop(cancelled)
        if not self.manifest_sha256:
            raise ValueError("This build does not pin an official runtime release manifest")
        if self.ready():
            return {"ready": True}
        if self.root.exists():
            raise ValueError("Incomplete runtime directory exists. Move it aside before importing again.")
        manifest, parts = self.manifest(manifest_path, sources)
        total = sum(row["size"] for row in parts)
        downloaded = manifest_path is None
        cache = self.home / "downloads" / runtime_name() if downloaded else Path(manifest_path).resolve().parent
        if downloaded:
            meter = Meter(progress, "progress.prepareDownload", total, step=step, steps=steps)
            for row in parts:
                fetch_file([base + row["name"] for base in sources], cache / row["name"], row["size"], row["sha256"],
                           progress, cancelled=cancelled, meter=meter, leave_slow=True)
        else:
            for row in parts:
                part = cache / row["name"]
                if not part.is_file() or part.stat().st_size != row["size"]:
                    raise ValueError(f"Invalid or incomplete runtime part: {row['name']}")
        self.root.parent.mkdir(parents=True, exist_ok=True)
        if free_space(self.root.parent) < 2 * total + 256 * 1024**2:
            raise Notice("setup.noSpace", "Not enough free space to extract the runtime pack")
        with staging(".h3-runtime-", self.root.parent) as working:
            target = working / "install"
            target.mkdir()
            meter = Meter(progress, "progress.extract", total, step=step, steps=steps)
            # Parts stream straight into the extractor, so no assembled copy of the pack hits the disk.
            stream = PartStream(cache, parts, meter, cancelled)
            try:
                with tarfile.open(fileobj=stream, mode="r|gz") as tar:
                    size, count = 0, 0
                    for member in tar:
                        check_stop(cancelled)
                        size, count = size + member.size, count + 1
                        if size > 24 * 1024**3 or count > 200_000:
                            raise ValueError("Runtime archive exceeds the extraction limit")
                        when_allowed(lambda: tar.extract(member, path=target, filter="data"),
                                     working, self.home, cancelled)
                stream.finish()
            except (InterruptedError, Notice):
                raise
            except Exception as error:
                # A damaged part usually surfaces as a gzip or tar error first; report the part instead.
                bad = stream.damaged()
                if bad:
                    raise ValueError(f"Invalid or incomplete runtime part: {bad}") from error
                raise
            finally:
                stream.close()  # Windows cannot remove a part that is still open
            if not (interpreter(target).is_file() and (target / "sources/comfy/main.py").is_file()
                    and (target / "sources/birefnet/birefnet/models/birefnet.py").is_file()):
                raise ValueError("Runtime pack is incomplete")
            core.write_json(target / "installed.json", {"manifest_sha256": self.manifest_sha256, "manifest": manifest})
            check_stop(cancelled)
            when_allowed(lambda: target.replace(self.root), working, self.home, cancelled)
        if downloaded:
            # Only Studio's own download cache is removed; offline folders belong to the user.
            shutil.rmtree(cache, ignore_errors=True)
        return {"ready": self.ready()}


ENGINES = ("comfyui", "tela", "api")
API_PROVIDERS = ("minimax", "minimax-global", "modelscope")
VRAM_BUDGETS = ("auto", "3gb", "4gb", "6gb", "8gb", "10gb", "12gb", "16gb", "24gb")
# tela keeps DiT weights in host memory sized from physical RAM; a lower limit streams the rest from disk.
RAM_BUDGETS = {"auto": None, "16gb": 16384, "8gb": 8192}


class EngineChoice:
    """Which engine renders H3 clips. ToonOut and native ComfyUI always use the H3 runtime pack."""

    def __init__(self, home):
        self.path = Path(home) / "engine.json"

    def get(self):
        stored = read_json(self.path) if self.path.exists() else {}
        engine = stored.get("engine") if stored.get("engine") in ENGINES else "comfyui"
        budget = stored.get("vram_budget") if stored.get("vram_budget") in VRAM_BUDGETS else "auto"
        # Sparse attention is faster but no longer follows ComfyUI's dense attention, so it is opt-in.
        # Limits default to auto, the fastest choice; tela sizes itself from free VRAM and, above 20 GiB of RAM, from
        # this machine's memory (smaller machines get the 8 GB plan, see tela.auto_host_ram).
        ram = stored.get("ram_budget") if stored.get("ram_budget") in RAM_BUDGETS else "auto"
        return {"engine": engine, "vram_budget": budget, "ram_budget": ram, "spark": stored.get("spark") is True,
                "api_provider": stored.get("api_provider") if stored.get("api_provider") in API_PROVIDERS else "minimax",
                # ModelScope only reads public pictures; nothing is published before the user agreed to that.
                "api_publish": stored.get("api_publish") is True}

    def set(self, engine=None, vram_budget=None, spark=None, ram_budget=None, api_provider=None, api_publish=None):
        value = self.get()
        if engine is not None:
            if engine not in ENGINES:
                raise ValueError("Choose a listed H3 engine")
            value["engine"] = engine
        if vram_budget is not None:
            if vram_budget not in VRAM_BUDGETS:
                raise ValueError("Choose a listed VRAM limit")
            value["vram_budget"] = vram_budget
        if ram_budget is not None:
            if ram_budget not in RAM_BUDGETS:
                raise ValueError("Choose a listed memory limit")
            value["ram_budget"] = ram_budget
        if spark is not None:
            if type(spark) is not bool:
                raise ValueError("Spark must be on or off")
            value["spark"] = spark
        if api_provider is not None:
            if api_provider not in API_PROVIDERS:
                raise ValueError("Choose a listed H3 service")
            value["api_provider"] = api_provider
        if api_publish is not None:
            if type(api_publish) is not bool:
                raise ValueError("Publishing pictures must be on or off")
            value["api_publish"] = api_publish
        core.write_json(self.path, value)
        return value


def tela_lock():
    return read_json(setup.DATA / "tela.lock.json")


def tela_asset():
    lock = tela_lock()
    key = platform_id().rsplit("-", 1)[0]
    return lock, lock["assets"][key]


def rtx20_asset():
    """Our build of the tela library for RTX 20-series cards, which official releases leave out."""
    lock = tela_lock()["rtx20"]
    return lock, lock["assets"][platform_id().rsplit("-", 1)[0]]


def ffmpeg_asset():
    lock = tela_lock()["ffmpeg"]
    return lock, lock["assets"][platform_id().rsplit("-", 1)[0]]


def ffmpeg_tools():
    suffix = ".exe" if os.name == "nt" else ""
    return ("ffmpeg" + suffix, "ffprobe" + suffix)


def find_gpu():
    fixed = os.environ.get("RIFT_FRAME_TELA_GPU")
    if fixed is None:
        return driver_gpu()
    cc, _, name = fixed.partition(" ")
    return dict(name=name, cc=round(float(cc) * 10)) if name else None


@functools.cache
def driver_gpu():
    try:
        result = subprocess.run([sys.executable, "-m", "rift_frame.studio.tela_worker", "--gpu"],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=20,
                                env=dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(Path(__file__).resolve().parents[2])),
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(result.stdout.splitlines()[-1])["gpu"]
    except (OSError, subprocess.SubprocessError, ValueError, LookupError):
        return None


class TelaPack:
    """The pinned tela release archive and the FFmpeg tools it runs, unpacked once into the Studio home.

    tela reads the first, last and pose pictures by running ffprobe and ffmpeg found on PATH, and its releases ship
    neither; Studio therefore pins an LGPL FFmpeg build and puts it first on the tela worker's PATH.
    RIFT_FRAME_TELA_ENGINE may point at an unpacked release for development; it is used as is, with FFmpeg from PATH
    unless the pinned tools are installed.

    Official releases have no code for RTX 20-series cards. There the official package is unpacked into a folder of
    its own and its tela library replaced by our build from the same source (.github/workflows/tela-rtx20.yml).
    """

    def __init__(self, home):
        self.home = Path(home)
        lock, self.asset = tela_asset()
        self.version = lock["version"]
        self.base = f"https://github.com/{lock['repo']}/releases/download/{self.version}/"
        self.library_lock, self.library_asset = rtx20_asset()
        self.gpu_lock, self.gpu_found = threading.Lock(), None
        self.tools_lock, self.tools_asset = ffmpeg_asset()
        self.tools_root = self.home / "engines" / f"ffmpeg-{self.tools_lock['version']}"
        override = os.environ.get("RIFT_FRAME_TELA_ENGINE")
        self.override = Path(override).expanduser().resolve() if override else None

    def gpu(self):
        """The GPU tela would use, or None. Asked once, in a child process: a broken driver must not take Studio down.

        RIFT_FRAME_TELA_GPU="7.5 NVIDIA GeForce RTX 2060" stands in for the driver's answer in tests.
        """
        with self.gpu_lock:
            if self.gpu_found is None:
                self.gpu_found = (find_gpu(),)
            return self.gpu_found[0]

    def build(self):
        from . import tela
        return "official" if self.override else tela.gpu_build(self.gpu())

    @property
    def beta(self):
        return self.build() == "rtx20"

    @property
    def root(self):
        return self.home / "engines" / (f"tela-{self.version}" + ("-rtx20" if self.beta else ""))

    def issue(self):
        """Why tela cannot run on this computer's GPU, or None."""
        return None if self.build() else {"key": "engine.telaGpu", "values": {"gpu": self.gpu()["name"]}}

    def location(self):
        return self.override or self.root

    def engine_ready(self):
        root = self.location()
        try:
            from . import tela
            tela.library_path(root)
            if self.override:
                return True
            info = read_json(root / "installed.json")
            library = self.library_asset["sha256"] if self.beta else None
            return (info.get("sha256") == self.asset["sha256"] and info.get("version") == self.version
                    and info.get("library_sha256") == library)
        except (OSError, ValueError):
            return False

    def tools_dir(self):
        """The folder with the pinned ffmpeg and ffprobe, or None when they are not installed."""
        try:
            info = read_json(self.tools_root / "installed.json")
        except (OSError, ValueError):
            return None
        folder = self.tools_root / str(info.get("bin", ""))
        if info.get("sha256") != self.tools_asset["sha256"] or not all((folder / name).is_file() for name in ffmpeg_tools()):
            return None
        return folder

    def tools_ready(self):
        if self.tools_dir():
            return True
        return bool(self.override and shutil.which("ffmpeg") and shutil.which("ffprobe"))

    def ready(self):
        return not self.issue() and self.engine_ready() and self.tools_ready()

    def complete(self):
        """Nothing is left to install; on a GPU tela cannot use, only the FFmpeg tools count."""
        return self.tools_ready() and bool(self.issue() or self.engine_ready())

    def engine_size(self):
        return self.asset["size"] + (self.library_asset["size"] if self.beta else 0)

    def missing_size(self):
        engine = 0 if self.issue() or self.engine_ready() else self.engine_size()
        return engine + (0 if self.tools_ready() else self.tools_asset["size"])

    def status(self):
        engine, tools, issue = self.engine_ready(), self.tools_ready(), self.issue()
        gpu = None if self.override else self.gpu()
        return dict(ready=engine and tools and not issue, gpu=gpu and gpu["name"], beta=self.beta, issue=issue,
                    engine_ready=engine, tools_ready=tools, version=self.version,
                    archive=self.asset["name"], size=self.missing_size(), path=str(self.location()),
                    development=bool(self.override))

    def install(self, archive=None, progress=lambda _: None, *, cancelled=lambda: False, step=1, steps=1,
                tools_archive=None, library_archive=None):
        """Install what is missing from the releases (archive=None) or local copies of the pinned archives,
        e.g. an offline bundle. An install made before FFmpeg was pinned only gains the tools."""
        check_stop(cancelled)
        issue = self.issue()
        if issue and archive is None:
            raise Notice(issue["key"], f"tela does not support {issue['values']['gpu']}", issue["values"])
        if self.complete():
            return self.status()
        # A bundle still brings the FFmpeg tools to a computer whose GPU tela cannot use.
        if not issue and not self.engine_ready():
            if self.override:
                raise ValueError("RIFT_FRAME_TELA_ENGINE points at a folder without the tela library")
            self.install_engine(archive, progress, cancelled, step, steps, library_archive)
        if not self.tools_ready():
            self.install_tools(tools_archive, progress, cancelled, step, steps)
        return self.status()

    def fetch(self, url, archive, asset, progress, cancelled, step, steps):
        name, size, sha = asset["name"], asset["size"], asset["sha256"]
        if archive is None:
            archive = self.home / "downloads" / name
            meter = Meter(progress, "progress.prepareDownload", size, step=step, steps=steps)
            fetch_file(github_sources(url + name), archive, size, sha, progress, cancelled=cancelled, meter=meter,
                       leave_slow=True)
        else:
            archive = Path(archive).resolve(strict=True)
            meter = Meter(progress, "progress.verifyBundle", size, step=step, steps=steps)
            meter.stage("progress.verifyBundle", file=archive.name)
            hash_verified(archive, size, sha, meter, cancelled=cancelled)
        return archive

    def unpack_into(self, archive, root, size, progress, cancelled, step, steps, check, receipt):
        """Unpack beside `root`, check the result, write its receipt and only then move it into place."""
        root.parent.mkdir(parents=True, exist_ok=True)
        if free_space(root.parent) < 3 * size:
            raise Notice("setup.noSpace", "Not enough free space to unpack the tela engine")
        if root.exists():
            # An earlier unpack that never got its receipt; it was never used.
            shutil.rmtree(root)
        with staging(".tela-", root.parent) as working:
            target = working / "install"
            target.mkdir()
            meter = Meter(progress, "progress.extract", size, step=step, steps=steps)
            unpack(archive, target, self.home, cancelled)
            meter.add(size)
            # Releases unpack either flat or inside one top-level folder.
            entries = [e for e in target.iterdir()]
            top = entries[0] if len(entries) == 1 and entries[0].is_dir() else target
            check(top)
            core.write_json(top / "installed.json", receipt)
            check_stop(cancelled)
            when_allowed(lambda: top.replace(root), working, self.home, cancelled)
        if archive.parent == self.home / "downloads":
            archive.unlink(missing_ok=True)

    def install_engine(self, archive, progress, cancelled, step, steps, library_archive=None):
        from . import tela
        receipt, library = {"version": self.version, "sha256": self.asset["sha256"], "archive": self.asset["name"]}, None
        if self.beta:
            library = self.fetch(self.library_lock["base"], library_archive, self.library_asset, progress, cancelled,
                                 step, steps)
            receipt.update(library_sha256=self.library_asset["sha256"], library_archive=self.library_asset["name"])
        archive = self.fetch(self.base, archive, self.asset, progress, cancelled, step, steps)

        def check(top):
            target = tela.library_path(top)
            if library:
                import zipfile
                with zipfile.ZipFile(library) as pack:
                    for name, path in ((f"{target.parent.name}/{target.name}", target), ("BUILD.txt", top / "BUILD-rtx20.txt")):
                        when_allowed(lambda: path.write_bytes(pack.read(name)), path, self.home, cancelled)

        self.unpack_into(archive, self.root, self.asset["size"], progress, cancelled, step, steps, check, receipt)
        if library and library.parent == self.home / "downloads":
            library.unlink(missing_ok=True)

    def install_tools(self, archive, progress, cancelled, step, steps):
        archive = self.fetch(self.tools_lock["base"], archive, self.tools_asset, progress, cancelled, step, steps)

        def check(top):
            if not all((top / "bin" / name).is_file() for name in ffmpeg_tools()):
                raise ValueError("The FFmpeg archive has no bin/ffmpeg and bin/ffprobe")

        self.unpack_into(archive, self.tools_root, self.tools_asset["size"], progress, cancelled, step, steps, check,
                         {"version": self.tools_lock["version"], "sha256": self.tools_asset["sha256"],
                          "archive": self.tools_asset["name"], "bin": "bin"})


def unpack(archive, target, home, cancelled):
    archive = Path(archive)
    if archive.name.endswith(".zip"):
        import zipfile
        with zipfile.ZipFile(archive) as bundle:
            total = 0
            for member in bundle.infolist():
                check_stop(cancelled)
                path = Path(member.filename)
                if path.is_absolute() or ".." in path.parts or ":" in member.filename:
                    raise ValueError("The tela archive contains an unsafe path")
                total += member.file_size
                if total > 8 * 1024**3:
                    raise ValueError("The tela archive exceeds the extraction limit")
                when_allowed(lambda: bundle.extract(member, target), target, home, cancelled)
        return
    with tarfile.open(archive, mode="r:*") as tar:
        total = 0
        for member in tar:
            check_stop(cancelled)
            total += member.size
            if total > 8 * 1024**3:
                raise ValueError("The tela archive exceeds the extraction limit")
            when_allowed(lambda: tar.extract(member, path=target, filter="data"), target, home, cancelled)


class PartStream(io.RawIOBase):
    """Read runtime parts as one stream and check each part's SHA-256 as it ends."""

    def __init__(self, folder, parts, meter, cancelled):
        self.folder, self.parts, self.meter, self.cancelled = Path(folder), parts, meter, cancelled
        self.index, self.file, self.hasher, self.read_bytes = 0, None, None, 0

    def readable(self):
        return True

    def open_next(self):
        if self.index >= len(self.parts):
            return False
        self.file = (self.folder / self.parts[self.index]["name"]).open("rb")
        self.hasher, self.read_bytes = hashlib.sha256(), 0
        return True

    def close_current(self):
        row = self.parts[self.index]
        self.file.close()
        self.file = None
        if self.read_bytes != row["size"] or self.hasher.hexdigest() != row["sha256"]:
            raise ValueError(f"Invalid or incomplete runtime part: {row['name']}")
        self.index += 1

    def readinto(self, buffer):
        check_stop(self.cancelled)
        while True:
            if self.file is None and not self.open_next():
                return 0
            count = self.file.readinto(buffer)
            if count:
                self.read_bytes += count
                if self.read_bytes > self.parts[self.index]["size"]:
                    raise ValueError(f"Invalid or incomplete runtime part: {self.parts[self.index]['name']}")
                self.hasher.update(memoryview(buffer)[:count])
                self.meter.add(count)
                return count
            self.close_current()

    def finish(self):
        """Hash any bytes the extractor did not need, such as tar padding after the last member."""
        while self.readinto(bytearray(BLOCK)):
            pass

    def damaged(self):
        try:
            self.finish()
        except ValueError as error:
            return str(error).rsplit(": ", 1)[-1]
        except OSError:
            return self.parts[self.index]["name"] if self.index < len(self.parts) else None
        return None

    def close(self):
        if self.file:
            self.file.close()
            self.file = None
        super().close()
