"""Web pages opened in a window of their own: the matting workshop (SG-02) and the timing editor (SG-06). They are
versioned and updated apart from Studio (docs/desktop.md,
section 抠图工坊与节拍台接口).

The website publishes ``studio-manifest.json`` beside ``<tool>-web-<version>.zip``.
Studio keeps verified copies under ``<home>/tools/<tool>/<version>/`` and opens the
newest one whose protocol it speaks. Copies come from the website, the copy shipped
with the app, or an offline bundle's ``<tool>/`` folder.
"""
from concurrent.futures import Future
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile
import zlib

from .messages import Notice

try:
    from lzma import LZMAError
except ImportError:
    LZMAError = RuntimeError  # zipfile reports an unavailable codec as RuntimeError.



@dataclass(frozen=True)
class Kind:
    folder: str
    protocol: str

    @property
    def url(self):
        return f"https://slassgear.com/apps/{self.folder}/studio-manifest.json"

    @property
    def schema(self):
        return f"h3studio.{self.folder}-tool"


MATTING = Kind("matting", "h3studio.matting/1")
CADENCE = Kind("cadence", "h3studio.cadence/1")
MAX_MANIFEST = 64 * 1024
MAX_ZIP = 64 * 1024**2
MAX_UNPACKED = 256 * 1024**2
MAX_FILES = 2000
RECHECK = 6 * 3600
VERSION = re.compile(r"^(\d{1,4})\.(\d{1,4})\.(\d{1,6})$")
ZIP_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.zip$")
STAGING = ".staging-"
STALE_STAGING = 3600


def version_key(version):
    match = VERSION.fullmatch(version) if isinstance(version, str) else None
    if not match:
        raise ValueError(f"Invalid tool version: {version!r}")
    return tuple(int(part) for part in match.groups())


def validate(manifest, kind):
    """Return the manifest if Studio can use it; raise Notice otherwise."""
    if not (isinstance(manifest, dict) and manifest.get("schema") == kind.schema and manifest.get("schema_version") == 1
            and isinstance(manifest.get("name"), str) and 0 < len(manifest["name"]) <= 80
            and isinstance(manifest.get("zip"), str) and ZIP_NAME.fullmatch(manifest["zip"])
            and type(manifest.get("size")) is int and 0 < manifest["size"] <= MAX_ZIP
            and re.fullmatch(r"[0-9a-f]{64}", str(manifest.get("sha256", "")))
            and manifest.get("entry", "index.html") == "index.html"):
        raise Notice("matting.badManifest", "The workshop manifest is not valid")
    try:
        version_key(manifest.get("version"))
    except ValueError as error:
        raise Notice("matting.badManifest", str(error)) from error
    if manifest.get("protocol") != kind.protocol:
        raise Notice("matting.protocol", f"This workshop speaks {manifest.get('protocol')}; update Studio to use it",
                     {"protocol": str(manifest.get("protocol"))[:40]})
    return manifest


def unpack(data, target):
    """Extract a verified ZIP without trusting any member path."""
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        members = [m for m in bundle.infolist() if not m.is_dir()]
        if len(members) > MAX_FILES or sum(m.file_size for m in members) > MAX_UNPACKED:
            raise Notice("matting.badManifest", "The workshop package is too large")
        for member in members:
            pure = PurePosixPath(member.filename)
            if pure.is_absolute() or not pure.parts or any(p in ("", ".", "..") for p in pure.parts) or "\\" in member.filename:
                raise Notice("matting.badManifest", f"Unsafe path in the workshop package: {member.filename}")
            out = target.joinpath(*pure.parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as src, open(out, "xb") as dst:
                shutil.copyfileobj(src, dst)
    if not (target / "index.html").is_file():
        raise Notice("matting.badManifest", "The workshop package has no index.html")


def remove_tree(path, attempts=5, delay=0.2):
    """Remove a folder, retrying while Windows still holds freshly unpacked files open (antivirus, indexer)."""
    for attempt in range(attempts):
        try:
            shutil.rmtree(path)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if attempt + 1 < attempts:
                time.sleep(delay * (attempt + 1))
    return False


def read_local(path, limit):
    if not stat.S_ISREG(path.stat().st_mode):
        raise Notice("matting.badManifest", f"The workshop entry {path.name} is not a regular file")
    with path.open("rb") as stream:
        return stream.read(limit + 1)


class WebTool:
    def __init__(self, home, bundled=None, *, kind=MATTING, url=None, opener=urllib.request.urlopen):
        self.kind, self.root = kind, Path(home) / "tools" / kind.folder
        self.bundled = Path(bundled) if bundled else None
        self.url, self.opener = url or kind.url, opener
        self.checked = None
        self._update_lock = threading.Lock()
        self._checking = None
        self._install_lock = threading.Lock()

    def installed(self):
        rows = []
        if not self.root.is_dir():
            return rows
        for folder in self.root.iterdir():
            try:
                manifest = json.loads((folder / "tool.json").read_text(encoding="utf-8"))
                validate(manifest, self.kind)
            except (OSError, ValueError):
                continue  # half-written or foreign folders are ignored, never opened
            if folder.name == manifest["version"] and (folder / "index.html").is_file():
                rows.append(dict(manifest, path=str(folder)))
        return sorted(rows, key=lambda row: version_key(row["version"]), reverse=True)

    def current(self):
        rows = self.installed()
        if not rows and self.bundled:
            try:
                self.install_from(self.bundled, origin="bundled")
            except (OSError, ValueError):
                pass
            rows = self.installed()
        return rows[0] if rows else None

    def status(self):
        tool = self.current()
        checked = self.checked
        info = dict(version=tool and tool["version"], origin=tool and tool.get("origin"), url=self.url,
                    checking=self._checking is not None)
        if checked:
            info.update(checked_at=checked["at"], latest=checked.get("latest"), error=checked.get("error"))
        return info

    def install(self, manifest, data, origin):
        validate(manifest, self.kind)
        if len(data) != manifest["size"] or hashlib.sha256(data).hexdigest() != manifest["sha256"]:
            raise Notice("matting.checksum", "The downloaded workshop does not match its manifest")
        target = self.root / manifest["version"]
        # One install at a time: concurrent requests for the bundled copy would otherwise each unpack it, and the
        # losing copy's folder is what Windows keeps open after the winner is in place.
        with self._install_lock:
            if target.is_dir() and (target / "tool.json").is_file():
                return target
            self.root.mkdir(parents=True, exist_ok=True)
            self._remove_stale_staging()
            staging = Path(tempfile.mkdtemp(prefix=STAGING, dir=self.root))
            try:
                try:
                    unpack(data, staging)
                except (zipfile.BadZipFile, EOFError, RuntimeError, zlib.error, LZMAError) as error:
                    raise Notice("matting.badManifest", f"Could not read the workshop archive: {error}") from error
                # tool.json last: a folder without it is never treated as installed.
                (staging / "tool.json").write_text(json.dumps(dict(manifest, origin=origin, installed_at=int(time.time())),
                                                              indent=2, ensure_ascii=False), encoding="utf-8")
                if target.exists():
                    shutil.rmtree(target)
                staging.rename(target)
            finally:
                remove_tree(staging)
        return target

    def _remove_stale_staging(self):
        # Leftovers of installs whose cleanup failed; a recent one may belong to another app instance still installing.
        cutoff = time.time() - STALE_STAGING
        for folder in self.root.glob(STAGING + "*"):
            try:
                if folder.is_dir() and folder.stat().st_mtime < cutoff:
                    remove_tree(folder, attempts=1)
            except OSError:
                pass

    def install_from(self, folder, origin="bundle", *, optional=False):
        """Install from a folder holding studio-manifest.json and its ZIP (app resources or offline bundle)."""
        folder = Path(folder)
        try:
            try:
                data = read_local(folder / "studio-manifest.json", MAX_MANIFEST)
            except (FileNotFoundError, NotADirectoryError):
                if optional:
                    return None
                raise
            if len(data) > MAX_MANIFEST:
                raise Notice("matting.badManifest", "The workshop manifest is too large")
            manifest = validate(json.loads(data), self.kind)
            current = self.installed()
            if current and version_key(current[0]["version"]) >= version_key(manifest["version"]):
                return Path(current[0]["path"])
            return self.install(manifest, read_local(folder / manifest["zip"], manifest["size"]), origin)
        except Notice:
            raise
        except (OSError, ValueError) as error:
            raise Notice("matting.badManifest", f"Could not install the local workshop: {error}") from error

    def read(self, url, limit):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.username or parsed.password:
            raise Notice("matting.badManifest", "The workshop must be downloaded over HTTPS")
        # A generic client name: no user or project details leave the machine.
        request = urllib.request.Request(url, headers={"User-Agent": "RiftFrame"})
        with self.opener(request, timeout=20) as response:
            data = response.read(limit + 1)
        if len(data) > limit:
            raise Notice("matting.badManifest", "The workshop download is larger than allowed")
        return data

    def update(self, *, max_age=None):
        """Fetch the website manifest and install a newer copy. Returns status()."""
        with self._update_lock:
            checking = self._checking
            recent = max_age is not None and self.checked and time.time() - self.checked["at"] < max_age
            start = checking is None and not recent
            if start:
                self._checking = checking = Future()
        if not start:
            if checking is not None:
                checking.result()
            return self.status()
        failure = None
        try:
            self._check_website()
        except BaseException as error:
            failure = error
            raise
        finally:
            with self._update_lock:
                self._checking = None
                if failure is None:
                    checking.set_result(None)
                else:
                    checking.set_exception(failure)
        return self.status()

    def _check_website(self):
        try:
            manifest = validate(json.loads(self.read(self.url, MAX_MANIFEST)), self.kind)
            current = self.current()
            if not current or version_key(manifest["version"]) > version_key(current["version"]):
                self.install(manifest, self.read(urllib.parse.urljoin(self.url, manifest["zip"]), manifest["size"]), "online")
            self.checked = dict(at=time.time(), latest=manifest["version"])
        except Notice as error:
            self.checked = dict(at=time.time(), error=error.key)
            raise
        except (OSError, ValueError) as error:
            self.checked = dict(at=time.time(), error="matting.offline")
            raise Notice("matting.offline", f"Could not reach the workshop update site: {error}") from error
