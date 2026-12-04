"""Verified model references and atomic, relocatable runtime pack installation."""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import tarfile
import tempfile
import urllib.request

from .. import core, setup
from ..workflow import COMFY_REVISION, NODE_REVISION
from .messages import Notice

RELEASE = "v0.2.0-rc.1"
RELEASE_ASSETS = f"https://github.com/winkidney/h3-character-studio/releases/download/{RELEASE}/"
CHUNK_CAP = 1536 * 1024**2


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
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def check_stop(cancelled):
    if cancelled():
        raise InterruptedError("Installation stopped")


def download(url, path, size, sha, progress=lambda _: None, *, cancelled=lambda: False):
    """Resume only the caller's .part file. A bad download cannot replace a good file."""
    check_stop(cancelled)
    if path.exists():
        if path.stat().st_size == size and core.digest(path, cancelled=cancelled) == sha:
            return
        raise ValueError(f"Existing file does not match the pinned manifest: {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    if part.is_symlink():
        raise ValueError("Choose a destination without symlinked partial files")
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        raise ValueError(f"Partial file exceeds the expected size: {part.name}")
    if offset < size:
        needed = size - offset
        if shutil.disk_usage(path.parent).free < needed + 32 * 1024**2:
            raise ValueError(f"Not enough space for {path.name}")
        req = urllib.request.Request(url, headers={"Range": f"bytes={offset}-"} if offset else {})
        with urllib.request.urlopen(req, timeout=60) as response:
            status = response.status
            if offset and (status != 206 or response.headers.get("Content-Range") != f"bytes {offset}-{size-1}/{size}"):
                raise ValueError("Download source did not honor the resume range. Keep the partial or move it to start again.")
            with part.open("ab") as stream:
                while block := response.read(4 * 1024**2):
                    check_stop(cancelled)
                    if offset + len(block) > size:
                        raise ValueError("Download exceeded its declared size")
                    stream.write(block)
                    offset += len(block)
                    progress({"key": "progress.download", "values": {"file": path.name, "percent": offset * 100 // size}})
    if part.stat().st_size != size or core.digest(part, cancelled=cancelled) != sha:
        raise ValueError(f"Download failed its SHA-256 check. Partial kept: {part.name}")
    if path.exists():
        raise FileExistsError(f"Destination appeared during download: {path.name}")
    check_stop(cancelled)
    part.replace(path)


class Models:
    def __init__(self, home):
        self.home = Path(home)
        self.path = self.home / "models.json"

    def stored(self):
        return read_json(self.path) if self.path.exists() else {"root": str(setup.model_root()), "files": {}}

    def inspect(self, root=None, *, stored=None):
        if stored is None:
            stored = self.stored()
        root = Path(root or stored["root"]).expanduser().resolve()
        rows = []
        for model in setup.models():
            current = stored["files"].get(model["id"], {})
            path = setup.model_path(root, model)
            status = "missing"
            try:
                if path.is_file():
                    resolved = path.resolve(strict=True)
                    identity = fingerprint(path)
                    status = "size-mismatch" if identity[2] != model["size"] else "unverified"
                    if (status == "unverified" and str(path) == current.get("path") and identity == current.get("identity")
                            and current.get("resolved") == str(resolved) and current.get("sha256") == model["sha256"]):
                        status = "verified"
            except (FileNotFoundError, NotADirectoryError):
                pass
            except OSError:
                status = "unreadable"
            rows.append(dict(id=model["id"], path=str(path), size=model["size"], status=status))
        return dict(root=str(root), files=rows, ready=all(row["status"] == "verified" for row in rows))

    def select(self, root):
        folder = Path(root).expanduser().resolve(strict=True)
        if not folder.is_dir():
            raise ValueError("Choose a folder containing the model weights")
        if folder != Path(self.stored()["root"]).resolve():
            core.write_json(self.path, dict(root=str(folder), files={}))
        return self.inspect()

    def register(self, root, *, cancelled=lambda: False, on_verify=lambda count, total: None):
        check_stop(cancelled)
        stored = self.stored()
        summary = self.inspect(root, stored=stored)
        old = stored["files"]
        total = len(summary["files"])
        checked = sum(item["status"] == "verified" for item in summary["files"])
        files = {}
        for model, item in zip(setup.models(), summary["files"]):
            if item["status"] == "verified":
                files[item["id"]] = old[item["id"]]
            elif item["status"] == "unverified":
                on_verify(checked, total)
                path = Path(item["path"])
                before = fingerprint(path)
                resolved = path.resolve(strict=True)
                sha = core.digest(path, cancelled=cancelled)
                if sha != model["sha256"] or fingerprint(path) != before or path.resolve() != resolved:
                    raise ValueError(f"Model changed or failed SHA-256: {path.name}")
                files[item["id"]] = dict(path=str(path), resolved=str(resolved), sha256=sha, identity=before)
                checked += 1
        check_stop(cancelled)
        core.write_json(self.path, dict(root=summary["root"], files=files))
        return self.inspect()

    def obtain(self, progress, *, cancelled=lambda: False):
        summary = self.inspect()
        root = Path(summary["root"])
        by_id = {m["id"]: m for m in setup.models()}
        # Verify present files before fetching any bytes. Never replace invalid files.
        self.register(root, cancelled=cancelled)
        missing = self.inspect()["files"]
        if any(item["status"] not in ("missing", "verified") for item in missing):
            raise ValueError("Fix the mismatched local model before downloading missing weights")
        for row in missing:
            if row["status"] == "missing":
                item = by_id[row["id"]]
                url = f'https://huggingface.co/{item["repo"]}/resolve/{item["revision"]}/{item["file"]}'
                download(url, setup.model_path(root, item), item["size"], item["sha256"], progress, cancelled=cancelled)
        return self.register(root, cancelled=cancelled)

    def paths(self):
        stored = self.stored()
        if not self.inspect(stored=stored)["ready"]:
            raise Notice("error.modelsRequired", "Import and verify the four pinned weights in Settings")
        return stored["files"]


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

    def ready(self):
        receipt = self.root / "installed.json"
        try:
            return (bool(self.manifest_sha256) and receipt.is_file() and interpreter(self.root).is_file()
                    and (self.root / "sources/comfy/main.py").is_file()
                    and (self.root / "sources/birefnet/birefnet/models/birefnet.py").is_file()
                    and read_json(receipt).get("manifest_sha256") == self.manifest_sha256)
        except (OSError, ValueError, AttributeError):
            return False

    def install(self, manifest_path=None, progress=lambda _: None, *, cancelled=lambda: False):
        check_stop(cancelled)
        if not self.manifest_sha256:
            raise ValueError("This build does not pin an official runtime release manifest")
        if self.ready():
            return {"ready": True}
        if self.root.exists():
            raise ValueError("Incomplete runtime directory exists. Move it aside before importing again.")
        if manifest_path is None:
            cache = self.home / "downloads" / runtime_name()
            url = RELEASE_ASSETS + runtime_name() + ".json"
            with urllib.request.urlopen(url, timeout=30) as response:
                content = response.read(128 * 1024 + 1)
        else:
            manifest_path = Path(manifest_path).resolve(strict=True)
            if manifest_path.stat().st_size > 128 * 1024:
                raise ValueError("Runtime manifest is too large")
            content, cache = manifest_path.read_bytes(), manifest_path.parent
        import hashlib
        if len(content) > 128 * 1024 or hashlib.sha256(content).hexdigest() != self.manifest_sha256:
            raise ValueError("Runtime manifest does not match this Studio build's pinned Release SHA-256")
        manifest = json.loads(content)
        parts = parse_pack(manifest)
        self.root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".h3-runtime-", dir=self.root.parent) as working:
            staging = Path(working)
            target = staging / "install"
            target.mkdir()
            # Concatenating into a private file decouples extraction from download retries.
            archive = staging / "pack.tar.gz"
            with archive.open("wb") as assembled:
                for row in parts:
                    part = cache / row["name"]
                    if manifest_path is None:
                        download(RELEASE_ASSETS + row["name"], part, row["size"], row["sha256"], progress, cancelled=cancelled)
                    with part.open("rb") as stream:
                        hasher = hashlib.sha256()
                        size = 0
                        while block := stream.read(4 * 1024**2):
                            check_stop(cancelled)
                            size += len(block)
                            if size > row["size"]:
                                raise ValueError("Runtime part exceeded the expected size")
                            hasher.update(block)
                            assembled.write(block)
                        if size != row["size"] or hasher.hexdigest() != row["sha256"]:
                            raise ValueError(f"Invalid or incomplete runtime part: {part.name}")
            progress({"key": "progress.extract"})
            with tarfile.open(archive, "r:gz") as tar:
                total, count = 0, 0
                for member in tar:
                    check_stop(cancelled)
                    total, count = total + member.size, count + 1
                    if total > 24 * 1024**3 or count > 200_000:
                        raise ValueError("Runtime archive exceeds the extraction limit")
                    tar.extract(member, path=target, filter="data")
            if not (interpreter(target).is_file() and (target / "sources/comfy/main.py").is_file()
                    and (target / "sources/birefnet/birefnet/models/birefnet.py").is_file()):
                raise ValueError("Runtime pack is incomplete")
            core.write_json(target / "installed.json", {"manifest_sha256": self.manifest_sha256, "manifest": manifest})
            check_stop(cancelled)
            target.replace(self.root)
        return {"ready": self.ready()}
