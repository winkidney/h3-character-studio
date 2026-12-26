"""One project library over packaged examples, Slassgear's static publication and the user's own saved cases."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

from PIL import Image

from .. import core
from . import cadence, canvas, install, presets, project, shares
from .messages import Notice
from .web_tools import STALE_STAGING, remove_tree


ORIGIN = "https://slassgear.com"
INDEX = "/studio/library/index.json"
SCHEMA = "h3studio.project-library"
MAX_INDEX = 1024**2
MAX_PREVIEW = 8 * 1024**2
RECHECK = 6 * 3600
PARTS = shares.PARTS
FACETS = ("theme", "motion")
MAX_FACETS = 64
MAX_PLACED = 1024
MAX_MINE = 500
MAX_SHARE_JSON = 64 * 1024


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


def facet_name(value):
    # A later site may name its filters in more languages; this client shows these two.
    if not isinstance(value, dict):
        raise ValueError("Invalid project library filter name")
    return shares.localized({locale: value.get(locale) for locale in ("en", "zh-CN")}, 60)


def parse_facets(index):
    """The site's filters sit beside the entries, so regrouping needs no new revision. A bad block only loses the grouping."""
    try:
        facets = {}
        for kind in FACETS:
            rows = index["facets"][kind]
            if not isinstance(rows, list) or len(rows) > MAX_FACETS:
                raise ValueError("Invalid project library filters")
            facets[kind] = [{"id": shares.object_id(row["id"]), "name": facet_name(row["name"])} for row in rows]
            # `all` and `other` are the app's own: no filter, and the shelf for entries without a theme.
            if len({row["id"] for row in facets[kind]} - {"all", "other"}) != len(rows):
                raise ValueError("Project library filters are not unique")
        known = {kind: [row["id"] for row in facets[kind]] for kind in FACETS}
        placement = {}
        rows = index.get("placement", {})
        if len(rows) > MAX_PLACED:
            raise ValueError("Too many placed entries")
        # Built-in entries are placed by the same ids, so a placement need not match a published entry.
        for ident, row in rows.items():
            # A placement the client cannot follow drops only that entry's grouping.
            if not isinstance(row, dict):
                continue
            theme, motions = row.get("theme"), row.get("motion", [])
            if not isinstance(ident, str) or shares.ID.fullmatch(ident) is None or (theme is not None and theme not in known["theme"]) or not isinstance(motions, list) \
                    or any(value not in known["motion"] for value in motions):
                continue
            placement[ident] = {"theme": theme, "motion": [value for value in known["motion"] if value in motions]}
        return {**facets, "placement": placement}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def use_basic_motions(store, locale):
    """Swap a template's own motions for walk, run and a breathing idle, keeping its character words and finishing."""
    draft = store.get("canvas_draft")
    recipe = next(iter(draft.get("recipes", {}).values()), None)
    work = presets.basic_motion_workspace(store, locale, global_prompt=store.get("global_prompt"), recipe=recipe)
    # The template's export sizes and formats are part of its finishing, not of its motions.
    kept = {key: draft[key] for key in ("export_sizes", "export_options") if key in draft}
    work["canvas_draft"] = canvas.workspace(store, {**work["canvas_draft"], **kept}, work["action_nodes"])
    groups = {row["id"] for row in work["action_nodes"]}
    store.save_workspace({**work, "pixel_draft": {}})
    store.set("cadence", cadence.shared(store.get("cadence"), groups=groups))


def read_share(path):
    """Check a .h3share.zip as the site does before publishing it; its parts are checked again when a project is made."""
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        names = {row.filename: row for row in members}
        if len(names) != len(members):
            raise ValueError("Repeated files in the share")
        if "share.json" not in names or names["share.json"].file_size > MAX_SHARE_JSON:
            raise ValueError("Not a Studio share")
        envelope = json.loads(archive.read("share.json"))
        if (envelope.get("schema"), envelope.get("version")) != (shares.SCHEMA, shares.VERSION):
            raise ValueError("Unsupported Studio share format")
        raw = envelope["entry"]
        entry = {"id": shares.object_id(raw["id"]), "revision": shares.revision(raw["revision"]),
                 "name": shares.localized(raw["name"], 120), "summary": shares.localized(raw["summary"], 360, blank=True),
                 "author": shares.credit(raw["author"], 120), "license": shares.credit(raw["license"], 120),
                 "min_studio": raw["min_studio"]}
        version_key(entry["min_studio"])
        expected = {"share.json"}
        for kind, suffix in PARTS.items():
            if kind == "definition" or kind in raw:
                item = raw[kind]
                limit = MAX_PREVIEW if kind == "preview" else shares.MAX_ARCHIVE
                if type(item.get("size")) is not int or not 0 < item["size"] <= limit:
                    raise ValueError("Invalid share part size")
                entry[kind] = {"size": item["size"], "sha256": shares.digest_value(item["sha256"])}
                name = f"{kind}.{suffix}"
                expected.add(name)
                if name not in names or names[name].file_size != item["size"]:
                    raise ValueError(f"{name} does not match the share")
        if set(names) != expected:
            raise ValueError("Unexpected files in the share")
    return entry


def retitle(old, text, locale, limit, *, blank=False):
    """Text typed in one language replaces that one; a case named the same in both keeps them the same."""
    if text is None:
        return old
    if not old or old["en"] == old["zh-CN"] or locale not in old:
        return shares.localized(text, limit, blank=blank)
    return shares.localized({**old, locale: text}, limit, blank=blank)


class Mine:
    """Cases the user keeps on this computer: saved from their own projects or imported from a share."""

    def __init__(self, root):
        self.root = Path(root)
        self.cache = None  # (folder stamp, generation, rows): the state poll asks for these every second
        self.generation = 0
        self.recover()

    def changed(self):
        self.generation += 1
        self.cache = None

    def recover(self):
        """Put back a case whose update stopped between its two renames, then clear what saves and deletes left."""
        # The app and the command line may share this folder, and the other may be saving now: its two renames come
        # within moments of each other, and a save takes far less than STALE_STAGING.
        now = time.time()
        try:
            leftovers = [(path, now - path.stat().st_mtime) for path in self.root.iterdir()
                         if path.name.startswith((".case-", ".removed-"))]
        except OSError:
            return
        for folder, age in leftovers:
            old = folder / "old"
            try:
                ident = install.read_json(old / "entry.json")["id"]
                if age > 60 and not self.folder(ident).exists():
                    old.rename(self.folder(ident))
            except (OSError, ValueError, TypeError, KeyError):
                pass
            if age > STALE_STAGING:
                remove_tree(folder, attempts=1)

    def move(self, source, target):
        # Security software holds a freshly written file for a moment, mostly on Windows.
        install.when_allowed(lambda: source.rename(target), self.root, self.root, lambda: False)

    def folder(self, ident):
        return self.root / project.assert_id(ident)

    def read(self, ident):
        folder = self.folder(ident)
        row = install.read_json(folder / "entry.json")
        if row["id"] != ident:
            raise ValueError("Invalid saved case")
        return row

    def rows(self):
        generation = self.generation
        try:
            stamp = self.root.stat().st_mtime_ns
        except OSError:
            return []
        if self.cache and self.cache[:2] == (stamp, generation):
            return self.cache[2]
        result = []
        try:
            folders = sorted(self.root.iterdir())
        except OSError:
            return result
        for folder in folders:
            try:
                row = self.read(folder.name)
                version_key(row["min_studio"])
                if not isinstance(row["updated"], (int, float)):
                    raise ValueError("Invalid saved case")
                if all((folder / f"{kind}.{PARTS[kind]}").stat().st_size == row[kind]["size"] for kind in PARTS if kind in row):
                    result.append(row)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                continue  # a half-written or foreign folder is not a case
        result.sort(key=lambda row: row["updated"], reverse=True)
        # A rename while this list was read leaves the root's stamp as it was; the generation tells.
        if generation == self.generation:
            self.cache = stamp, generation, result
        return result

    def part(self, row, kind):
        if kind not in row:
            raise Notice("library.unavailable", "This case has no such part")
        return self.folder(row["id"]) / f"{kind}.{PARTS[kind]}"

    @contextmanager
    def staging(self, ident):
        """A case appears whole or not at all; a replaced case is swapped in after the new copy is complete."""
        self.root.mkdir(parents=True, exist_ok=True)
        temp = Path(tempfile.mkdtemp(prefix=".case-", dir=self.root))
        try:
            stage = temp / "case"
            stage.mkdir()
            yield stage
            target, old = self.folder(ident), temp / "old"
            if target.exists():
                self.move(target, old)
            try:
                self.move(stage, target)
            except BaseException:
                if old.exists() and not target.exists():
                    old.rename(target)
                raise
            self.changed()
        finally:
            # Left behind when it cannot be removed now; `recover` clears it at the next start.
            remove_tree(temp)

    def write(self, stage, row):
        core.write_json(stage / "entry.json", row)

    def check_room(self, replace):
        if not replace and len(self.rows()) >= MAX_MINE:
            raise Notice("library.mineFull", f"Keep at most {MAX_MINE} saved cases; delete some first")

    def save(self, store, info, recipe_for, *, traits=None, cancelled):
        replace = info.get("replace")
        previous = self.read(replace) if replace else None
        if previous and previous.get("project") != store.get("id"):
            raise Notice("library.unavailable", "Only a case saved from this project can be replaced")
        self.check_room(replace)
        ident = replace or project.uid()
        now, locale = time.time(), info.get("locale", "en")
        name = retitle(previous and previous["name"], info.get("name") or (None if previous else store.get("name")), locale, 120)
        summary = retitle(previous and previous["summary"], info.get("summary", None if previous else ""), locale, 360, blank=True)
        # Pictures that came from someone else's template stay marked as such in projects made from this case.
        borrowed = sorted(row["id"] for row in store.items("image") if row.get("provenance", {}).get("template") is True)
        with self.staging(ident) as stage:
            records = shares.pack(store, stage, {"example": info.get("example") is True, "include_video": True,
                                                 **({"export_options": info["export_options"]} if "export_options" in info else {})},
                                  recipe_for, cancelled=cancelled)
            row = {"id": ident, "origin": "project", "project": store.get("id"), "name": name, "summary": summary,
                   "template": {"images": borrowed, "traits": traits if isinstance(traits, str) else None},
                   "min_studio": install.RELEASE.lstrip("v"), "created": previous["created"] if previous else now,
                   "updated": now, **records}
            self.write(stage, row)
            install.check_stop(cancelled)
        return row

    def import_share(self, path, *, cancelled):
        entry = read_share(path)
        if version_key(install.RELEASE) < version_key(entry["min_studio"]):
            raise Notice("library.incompatible", "This project needs a newer Studio")
        for row in self.rows():
            if row["origin"] == "import" and row.get("source") == {"id": entry["id"], "revision": entry["revision"]} \
                    and row["definition"]["sha256"] == entry["definition"]["sha256"]:
                raise Notice("library.mineExists", "This share is already in My cases", {"name": row["name"]["en"]})
        self.check_room(None)
        ident, now = project.uid(), time.time()
        with self.staging(ident) as stage, zipfile.ZipFile(path) as archive:
            for kind, suffix in PARTS.items():
                if kind not in entry:
                    continue
                target, digest, size = stage / f"{kind}.{suffix}", hashlib.sha256(), 0
                with archive.open(f"{kind}.{suffix}") as source, target.open("xb") as output:
                    while block := source.read(1024 * 1024):
                        install.check_stop(cancelled)
                        size += len(block)
                        if size > entry[kind]["size"]:
                            raise ValueError("A share part is longer than declared")
                        digest.update(block)
                        output.write(block)
                if size != entry[kind]["size"] or digest.hexdigest() != entry[kind]["sha256"]:
                    raise Notice("library.corrupt", "The share does not match its checksums")
                if kind == "preview":
                    check_preview(target)
            check_payload(stage, entry)
            row = {"id": ident, "origin": "import", "source": {"id": entry["id"], "revision": entry["revision"]},
                   "name": entry["name"], "summary": entry["summary"], "author": entry["author"], "license": entry["license"],
                   "min_studio": entry["min_studio"], "created": now, "updated": now,
                   **{kind: entry[kind] for kind in PARTS if kind in entry}}
            self.write(stage, row)
        return row

    def rename(self, ident, name=None, summary=None, *, locale="en"):
        row = self.read(ident)
        row.update(name=retitle(row["name"], name, locale, 120), summary=retitle(row["summary"], summary, locale, 360, blank=True),
                   updated=time.time())
        core.write_json(self.folder(ident) / "entry.json", row)
        self.changed()
        return row

    def remove(self, ident):
        folder = self.folder(ident)
        self.read(ident)
        # Move aside first, so a case is never left half-deleted under its own name.
        temp = Path(tempfile.mkdtemp(prefix=".removed-", dir=self.root))
        try:
            self.move(folder, temp / "case")
            self.changed()
        finally:
            remove_tree(temp)


def check_preview(path):
    with Image.open(path) as image:
        if image.format != "WEBP" or max(image.size) > 1024:
            raise ValueError("Invalid library preview")
        image.verify()


def check_payload(folder, entry):
    for kind in ("definition", "results"):
        if kind not in entry:
            continue
        with zipfile.ZipFile(folder / f"{kind}.zip") as payload:
            info = payload.getinfo("manifest.json")
            if info.file_size > shares.MAX_MANIFEST:
                raise ValueError("A share manifest is too large")
            manifest = json.loads(payload.read("manifest.json"))
        if (manifest.get("schema"), manifest.get("version"), manifest.get("kind")) != (shares.SCHEMA, shares.VERSION, kind):
            raise ValueError("Invalid Studio project payload")
        if kind == "results" and manifest.get("definition_sha256") != entry["definition"]["sha256"]:
            raise ValueError("Example results belong to another definition")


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
        self.facets = None
        self.mine = Mine(self.root / "mine")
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
            self.facets = parse_facets(cached["index"])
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
            published = json.loads(raw)
            rows = parse_index(published)
            facets = parse_facets(published)
            with self.lock:
                for row in rows:
                    key = row["id"], row["revision"]
                    previous = self.entries.get(key) or self.downloads.get(key, (None, False))[0]
                    if previous and previous != row:
                        raise ValueError("A published project revision changed in place")
                index = {"schema": SCHEMA, "version": 1, "entries": rows}
                if facets:
                    index.update(facets={kind: facets[kind] for kind in FACETS}, placement=facets["placement"])
                checked = time.time()
                core.write_json(self.catalog, {"checked": checked, "index": index})
                self.entries = {(row["id"], row["revision"]): row for row in rows}
                self.facets = facets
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
        request = urllib.request.Request(url, headers={"User-Agent": "RiftFrame", "Accept-Encoding": "identity"})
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
                check_preview(part)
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
            facets = self.facets
        release = version_key(install.RELEASE)
        mine = [{**shares.pick(row, ("id", "origin", "name", "summary", "author", "license", "source", "project", "created",
                                     "updated", "min_studio")),
                 "compatible": release >= version_key(row["min_studio"]), "example": "results" in row, "preview": "preview" in row,
                 "template_bytes": row["definition"]["size"], "example_bytes": row.get("results", {}).get("size", 0)}
                for row in self.mine.rows()]
        return {"items": [{"id": ident, "versions": sorted(rows, key=lambda r: r["revision"], reverse=True)}
                          for ident, rows in cards.items()], "status": self.status, "progress": self.progress,
                "facets": facets, "mine": mine}

    def online(self, ident, revision):
        key = shares.object_id(ident), shares.revision(revision)
        with self.lock:
            row = self.entries.get(key) or self.downloads.get(key, (None, False))[0]
        if not row:
            raise Notice("library.unavailable", "This project revision is not available")
        return row

    def preview(self, ident, revision, mine=False):
        if mine:
            return self.mine.part(self.mine.read(ident), "preview")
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

    def build(self, row, target, definition, results, *, locale, example, basic, own, origin, cancelled):
        self.progress = {"key": "library.preparing"}
        name = row["name"].get(locale, row["name"]["en"])
        with shares.staged_project(target, locale=locale, name=name) as store:
            shares.populate(store, definition, results, definition_sha=row["definition"]["sha256"], own=own, cancelled=cancelled)
            if basic and not example:
                use_basic_motions(store, locale)
            if origin:
                store.set("library_origin", {**origin, "example": example, "definition_sha256": row["definition"]["sha256"],
                                             "results_sha256": row.get("results", {}).get("sha256") if example else None})
            install.check_stop(cancelled)

    def instantiate_mine(self, ident, target, *, locale, example, basic=False, stop):
        row = self.mine.read(ident)
        if version_key(install.RELEASE) < version_key(row["min_studio"]):
            raise Notice("library.incompatible", "This project needs a newer Studio")
        if example and "results" not in row:
            raise Notice("library.unavailable", "This project has no example results")
        try:
            with self.operation(stop, "library.preparing") as cancelled:
                definition = self.mine.part(row, "definition")
                results = self.mine.part(row, "results") if example else None
                for path, kind in ((definition, "definition"), (results, "results")):
                    if path and core.digest(path, cancelled=cancelled) != row[kind]["sha256"]:
                        raise Notice("library.corrupt", "This saved case changed on disk")
                # An imported share keeps where it came from, so exporting it again proposes the next revision.
                origin = row["source"] if row["origin"] == "import" else None
                self.build(row, target, definition, results, locale=locale, example=example, basic=basic,
                           own=row.get("template", {"images": [], "traits": None}) if row["origin"] == "project" else None,
                           origin=origin, cancelled=cancelled)
        except Notice:
            raise
        except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as error:
            raise Notice("library.corrupt", f"Invalid saved case: {error}") from error

    def instantiate(self, row, target, *, locale, example, basic=False, stop):
        if version_key(install.RELEASE) < version_key(row["min_studio"]):
            raise Notice("library.incompatible", "This project needs a newer Studio")
        if example and "results" not in row:
            raise Notice("library.unavailable", "This project has no example results")
        try:
            with self.operation(stop, "library.preparing") as cancelled:
                definition = self.fetch("definition", row, cancelled=cancelled)
                results = self.fetch("results", row, cancelled=cancelled) if example else None
                self.build(row, target, definition, results, locale=locale, example=example, basic=basic, own=None,
                           origin={"id": row["id"], "revision": row["revision"]}, cancelled=cancelled)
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
