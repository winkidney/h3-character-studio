"""One project library over packaged examples and Slassgear's static publication."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

from PIL import Image

from .. import core
from . import install, shares
from .messages import Notice


ORIGIN = "https://slassgear.com"
INDEX = "/studio/library/index.json"
SCHEMA = "h3studio.project-library"
MAX_INDEX = 1024**2
MAX_PREVIEW = 8 * 1024**2
RECHECK = 6 * 3600
PARTS = {"definition": "zip", "results": "zip", "preview": "webp"}


def version_key(value):
    match = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-([a-zA-Z0-9.-]{1,32}))?", value or "")
    if not match:
        raise ValueError("Invalid minimum Studio version")
    pre = match[4]
    return (*map(int, match.groups()[:3]), not pre,
            tuple((0, int(p)) if p.isdigit() else (1, p) for p in (pre or "").split(".")))


def blob_path(kind, record):
    return f"/assets/studio/{shares.digest_value(record['sha256'])}.{PARTS[kind]}"


def entry(row):
    result = {"id": shares.object_id(row["id"]), "revision": shares.revision(row["revision"]),
              "name": shares.localized(row["name"], 120), "summary": shares.localized(row["summary"], 360, blank=True),
              "author": shares.credit(row["author"], 120), "license": shares.credit(row["license"], 120),
              "min_studio": row["min_studio"]}
    version_key(result["min_studio"])
    for kind in PARTS:
        if kind == "definition" or kind in row:
            item = row[kind]
            path = blob_path(kind, item)
            if item["path"] != path or type(item["size"]) is not int or not (
                0 < item["size"] <= (MAX_PREVIEW if kind == "preview" else shares.MAX_ARCHIVE)
            ):
                raise ValueError("Invalid project library asset")
            result[kind] = {"path": path, "size": item["size"], "sha256": item["sha256"]}
    return result


def parse_index(index):
    if (index.get("schema"), index.get("version")) != (SCHEMA, 1) or not isinstance(index.get("entries"), list):
        raise ValueError("Unsupported project library index")
    rows = [entry(row) for row in index["entries"]]
    if len(rows) > 256 or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Project library entries are not unique")
    return rows


class NoRedirect(urllib.request.HTTPRedirectHandler):
    # The only production transport is the configured origin, including blobs.
    def redirect_request(self, *args, **kwargs):
        return None


class Library:
    def __init__(self, home, presets, samples, *, opener=None, enabled=True):
        self.root = Path(home) / "project-library"
        self.presets, self.samples = presets, samples
        self.opener = opener or urllib.request.build_opener(NoRedirect()).open
        self.enabled = enabled
        self.catalog = self.root / "index.json"
        self.saved = self.root / "downloads.json"
        self.entries, self.downloads = {}, {}
        self.last_check = 0
        self.status = "idle" if enabled else "offline"
        self.progress = None
        self.cancel = threading.Event()
        self.operation_lock = threading.Lock()
        self.refresh_lock = threading.Lock()
        self.lock = threading.RLock()
        try:
            cached = install.read_json(self.catalog)
            self.entries = {(row["id"], row["revision"]): row for row in parse_index(cached["index"])}
            self.last_check = float(cached["checked"])
            if enabled:
                self.status = "ready"
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        try:
            for item in install.read_json(self.saved):
                row = entry(item["entry"])
                self.downloads[(row["id"], row["revision"])] = (row, item.get("results") is True)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass

    def refresh(self, *, force=False):
        if not self.enabled or not self.refresh_lock.acquire(blocking=False):
            return
        try:
            if not force and self.last_check and time.time() - self.last_check < RECHECK:
                return
            self.status = "refreshing"
            with self.open_url(INDEX) as response:
                raw = response.read(MAX_INDEX + 1)
            if len(raw) > MAX_INDEX:
                raise ValueError("The project library index is too large")
            rows = parse_index(json.loads(raw))
            with self.lock:
                for row in rows:
                    key = row["id"], row["revision"]
                    previous = self.entries.get(key) or self.downloads.get(key, (None, False))[0]
                    if previous and previous != row:
                        raise ValueError("A published project revision changed in place")
                index = {"schema": SCHEMA, "version": 1, "entries": rows}
                checked = time.time()
                core.write_json(self.catalog, {"checked": checked, "index": index})
                self.entries = {(row["id"], row["revision"]): row for row in rows}
                self.last_check = checked
            self.status = "ready"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.status = "offline"
            self.last_check = time.time()
        finally:
            self.refresh_lock.release()

    def open_url(self, path):
        if not self.enabled:
            raise OSError("The online project library is disabled")
        url = ORIGIN + path
        request = urllib.request.Request(url, headers={"User-Agent": "H3CharacterStudio", "Accept-Encoding": "identity"})
        return self.opener(request, timeout=12)

    def local(self, kind, row):
        return self.root / "objects" / Path(blob_path(kind, row[kind])).name

    def present(self, kind, row):
        path = self.local(kind, row)
        try:
            return not path.is_symlink() and path.stat().st_size == row[kind]["size"] and path.is_file()
        except OSError:
            return False

    def fetch(self, kind, row, *, cancelled=lambda: False):
        path = self.local(kind, row)
        blob = row[kind]
        if self.present(kind, row) and core.digest(path, cancelled=cancelled) == blob["sha256"]:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".download-", dir=path.parent) as directory:
            part = Path(directory) / path.name
            received, digest = 0, hashlib.sha256()
            try:
                with self.open_url(blob["path"]) as response, part.open("xb") as stream:
                    while block := response.read(1024 * 1024):
                        install.check_stop(cancelled)
                        received += len(block)
                        if received > blob["size"]:
                            raise ValueError("The project download is larger than declared")
                        digest.update(block)
                        stream.write(block)
                        if kind != "preview":
                            self.progress = {"key": "library.downloading", "bytes_total": blob["size"],
                                             "bytes_done": received}
            except InterruptedError:
                raise
            except OSError as error:
                raise Notice("library.offline", "Could not reach the Slassgear project library") from error
            if received != blob["size"] or digest.hexdigest() != blob["sha256"]:
                raise Notice("library.corrupt", "The project download does not match its published checksum")
            if kind == "preview":
                with Image.open(part) as image:
                    if image.format != "WEBP" or max(image.size) > 1024:
                        raise ValueError("Invalid library preview")
                    image.verify()
            install.check_stop(cancelled)
            part.replace(path)
        return path

    def builtin(self, ident):
        preset = self.presets.entries.get(ident)
        sample = next((row for row in self.samples.entries.values() if row["preset"] == ident), None)
        if not preset:
            return None
        return {"id": ident, "revision": 0, "name": preset["name"], "summary": sample["summary"] if sample else None,
                "location": "builtin", "compatible": True, "preview": bool(preset.get("preview")),
                "authored": preset.get("authored_default", False),
                "template_cached": True, "example_cached": bool(sample), "example": bool(sample),
                "sample_id": sample["id"] if sample else None}

    def state(self):
        cards = {ident: [self.builtin(ident)] for ident in self.presets.entries}
        with self.lock:
            entries = {**{k: saved[0] for k, saved in self.downloads.items()}, **self.entries}
            for key, row in entries.items():
                downloaded = self.downloads.get(key)
                local = bool(downloaded and self.present("definition", row))
                result = bool(downloaded and downloaded[1] and self.present("results", row))
                if key not in self.entries and not local:
                    continue
                cards.setdefault(row["id"], []).append({
                    **shares.pick(row, ("id", "revision", "name", "summary", "min_studio", "author", "license")),
                    "location": "online", "compatible": version_key(install.RELEASE) >= version_key(row["min_studio"]),
                    "authored": True, "example": "results" in row, "listed": key in self.entries,
                    "preview": "preview" in row, "template_cached": local, "example_cached": local and result,
                    "template_bytes": row["definition"]["size"],
                    "example_bytes": row.get("results", {}).get("size", 0),
                })
        return {"items": [{"id": ident, "versions": sorted(rows, key=lambda r: r["revision"], reverse=True)}
                          for ident, rows in cards.items()], "status": self.status, "progress": self.progress}

    def online(self, ident, revision):
        key = shares.object_id(ident), shares.revision(revision)
        with self.lock:
            row = self.entries.get(key) or self.downloads.get(key, (None, False))[0]
        if not row:
            raise Notice("library.unavailable", "This project revision is not available")
        return row

    def preview(self, ident, revision):
        if revision == 0:
            row = self.builtin(ident)
            if not row:
                raise ValueError("Unknown built-in project")
            if row["sample_id"]:
                return self.samples.preview(row["sample_id"])
            return self.presets.asset(ident, "preview")[0]
        row = self.online(ident, revision)
        if "preview" not in row:
            raise ValueError("No project preview")
        return self.fetch("preview", row)

    @contextmanager
    def operation(self, stop, key):
        if not self.operation_lock.acquire(blocking=False):
            raise Notice("library.busy", "Wait for the current project library operation")
        self.cancel.clear()
        self.progress = {"key": key}
        try:
            yield lambda: stop() or self.cancel.is_set()
        except InterruptedError as error:
            raise Notice("library.cancelled", "Project library operation cancelled") from error
        finally:
            self.progress = None
            self.operation_lock.release()

    def instantiate(self, row, target, *, locale, example, stop):
        if version_key(install.RELEASE) < version_key(row["min_studio"]):
            raise Notice("library.incompatible", "This project needs a newer Studio")
        if example and "results" not in row:
            raise Notice("library.unavailable", "This project has no example results")
        try:
            with self.operation(stop, "library.preparing") as cancelled:
                definition = self.fetch("definition", row, cancelled=cancelled)
                results = self.fetch("results", row, cancelled=cancelled) if example else None
                self.progress = {"key": "library.preparing"}
                name = row["name"].get(locale, row["name"]["en"])
                with shares.staged_project(target, locale=locale, name=name) as store:
                    shares.populate(store, definition, results, definition_sha=row["definition"]["sha256"], cancelled=cancelled)
                    store.set("library_origin", {"id": row["id"], "revision": row["revision"], "example": example,
                                                 "definition_sha256": row["definition"]["sha256"],
                                                 "results_sha256": row.get("results", {}).get("sha256") if example else None})
                    install.check_stop(cancelled)
                with self.lock:
                    key = row["id"], row["revision"]
                    current = self.downloads.get(key, (None, False))
                    self.downloads[key] = (row, example or current[1])
                    core.write_json(self.saved, [{"entry": item, "results": has_results}
                                                 for item, has_results in self.downloads.values()])
        except Notice:
            raise
        except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as error:
            raise Notice("library.corrupt", f"Invalid project share: {error}") from error
