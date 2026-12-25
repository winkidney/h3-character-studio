"""Project-local SQLite and self-contained, relative artifact references."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import threading
import time
import uuid
import zipfile

from PIL import Image

from .. import core, reference, workflow
from .install import read_json
from .messages import Notice
from .aw.chroma import DEFAULT_MAX_EDGE_FIT_ERROR
from . import pixels, references, takes
from .pixels import DEFAULT_SIZES, SIZES, freeze_options, read_png, relative, validate_sizes

EXPORT_FORMATS = ("frames", "atlas", "webp")
# Kinds the user can remove from view. Removal only hides them: ids stay referenced by runs, shares and caches.
HIDEABLE = ("source", "render", "image")
FINISHED_STATES = ("done", "failed", "cancelled", "interrupted")
# An H3 task whose ComfyUI instance is gone can never be confirmed; the user may stop waiting for it.
ABANDON = "UPDATE job SET state='cancelled', detail='Abandoned without the original result: ' || detail WHERE state='unknown'"

TEMPLATES = read_json(workflow.DATA / "desktop-templates.json")
TEMPLATES_ZH = read_json(workflow.DATA / "desktop-templates.zh-CN.json")
EDITABLE = {"title", "style", "role", "silhouette", "outfit", "colors", "notes"}
DRAFT_FIELDS = EDITABLE - {"title"}


def built_in_templates(locale):
    return TEMPLATES_ZH if locale == "zh-CN" else TEMPLATES


def uid():
    return "r-" + uuid.uuid4().hex


def assert_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"r-[0-9a-f]{32}", value):
        raise ValueError("Invalid Studio identifier")
    return value


class Project:
    def __init__(self, root, *, create=False, name="Untitled character", locale="en"):
        self.root = Path(root).resolve(strict=True)
        self.file = self.root / "studio.sqlite"
        if self.file.is_symlink():
            raise ValueError("Studio project database must belong to its project folder")
        if create and (self.file.exists() or any(self.root.iterdir())):
            raise Notice("error.emptyFolder", "Choose an empty folder for a new Studio project")
        if not create and not self.file.is_file():
            raise Notice("error.notProject", "This folder does not contain a Studio project")
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.file, timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        if create:
            with self.transaction() as db:
                db.executescript('''
                    CREATE TABLE project(key TEXT PRIMARY KEY, data TEXT NOT NULL);
                    CREATE TABLE artifact(id TEXT PRIMARY KEY, kind TEXT NOT NULL, created REAL NOT NULL, data TEXT NOT NULL);
                    CREATE TABLE job(id TEXT PRIMARY KEY, kind TEXT NOT NULL, created REAL NOT NULL, spec TEXT NOT NULL,
                        state TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', result TEXT, retry_of TEXT);
                    PRAGMA user_version=1;
                ''')
                for key, data in {"id": uid(), "name": name.strip() or "Untitled character", "draft": built_in_templates(locale)[0],
                                  "paused": False, "positions": {}, "selected": None, "masters": {},
                                  "references": [], "saved_templates": []}.items():
                    db.execute("INSERT INTO project VALUES (?,?)", (key, json.dumps(data)))
        if self.db.execute("PRAGMA user_version").fetchone()[0] != 1:
            self.db.close()
            raise ValueError("Unsupported Studio project version")
        with self.transaction() as db:
            db.executemany("INSERT OR IGNORE INTO project VALUES (?,?)", (
                ("branches", "[]"), ("masters_by_design", "{}"), ("identity", json.dumps(self.get("selected"))),
                ("preset", "null"), ("library_origin", "null"), ("action_nodes", "null"), ("pixel_draft", "{}"),
                ("canvas_draft", "{}"), ("canvas_positions", "{}"), ("global_prompt", "{}"),
                ("action_migration_archive", "{}"), ("postprocess", "null"), ("reference_motions", "[]"),
                ("template_traits", "null"), ("cadence", "null"),
                ("hidden", json.dumps({kind: [] for kind in HIDEABLE})),
            ))
            if not any(row["name"] == "archived" for row in db.execute("PRAGMA table_info(job)")):
                # A removed task record stays for retries and receipts; it only leaves the task list and counts.
                db.execute("ALTER TABLE job ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
            db.execute("CREATE INDEX IF NOT EXISTS job_newest ON job(created DESC,id DESC)")
            # The task list and failure count look up each task's retries on every refresh.
            db.execute("CREATE INDEX IF NOT EXISTS job_retry ON job(retry_of)")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='version'").fetchone():
                db.execute("""CREATE TABLE version(id TEXT PRIMARY KEY, scope TEXT NOT NULL,
                              number INTEGER NOT NULL, created REAL NOT NULL, UNIQUE(scope, number))""")
                self.backfill_versions(db)

    @staticmethod
    def add_version(db, id, scope, created):
        db.execute("""INSERT OR IGNORE INTO version SELECT ?,?,COALESCE(MAX(number),0)+1,?
                   FROM version WHERE scope=?""", (id, scope, created, scope))

    @staticmethod
    def version_scope(kind, spec):
        if kind in ("pixels", "render"):
            source = spec.get("source", "unknown")
            return "pixels:" + str(source.get("id") if isinstance(source, dict) else source)
        if kind in ("h3", "source"):
            origin = spec.get("provenance", spec)
            return "take:" + str(origin.get("action_id") or origin.get("action") or spec.get("label", "Imported")) + ":" + str(spec.get("direction", ""))
        return None

    def backfill_versions(self, db):
        rows = db.execute("""SELECT id,kind,spec AS data,created FROM job WHERE kind IN ('h3','pixels')
                             UNION ALL
                             SELECT id,kind,data,created FROM artifact WHERE kind IN ('source','render')
                               AND id NOT IN (SELECT id FROM job)
                             ORDER BY created,id""")
        for row in rows:
            self.add_version(db, row["id"], self.version_scope(row["kind"], json.loads(row["data"])), row["created"])

    def owned(self, group, id):
        assert_id(id)
        if group not in ("assets", "runs"):
            raise ValueError("Invalid managed directory")
        path = self.root / group / id
        if path.resolve() != path:
            raise ValueError("Managed project paths cannot be symlinked")
        return path

    def owned_trash(self):
        path = self.root / "trash" / uid()
        if path.resolve() != path:
            raise ValueError("Managed project paths cannot be symlinked")
        return path

    @contextmanager
    def transaction(self):
        with self.lock, self.db:
            yield self.db

    def close(self):
        with self.lock:
            self.db.close()

    def get(self, key):
        with self.lock:
            row = self.db.execute("SELECT data FROM project WHERE key=?", (key,)).fetchone()
        if row is None:
            raise ValueError("Project data is incomplete")
        return json.loads(row[0])

    def set(self, key, value):
        with self.transaction() as db:
            db.execute("UPDATE project SET data=? WHERE key=?", (json.dumps(value), key))

    @staticmethod
    def store_workspace(db, workspace):
        db.executemany("UPDATE project SET data=? WHERE key=?",
                       ((json.dumps(value), key) for key, value in workspace.items()))

    def save_workspace(self, workspace):
        with self.transaction() as db:
            self.store_workspace(db, workspace)

    def artifact(self, id, kind=None):
        with self.lock:
            row = self.db.execute("SELECT kind,data FROM artifact WHERE id=?", (id,)).fetchone()
        if row is None or (kind and row["kind"] != kind):
            raise ValueError("This artifact is not in the current project")
        return json.loads(row["data"])

    def has(self, id):
        with self.lock:
            return self.db.execute("SELECT 1 FROM artifact WHERE id=?", (id,)).fetchone() is not None

    def put(self, kind, record, id=None):
        id = id or uid()
        record = {**record, "id": id}
        with self.transaction() as db:
            created = time.time()
            db.execute("INSERT OR IGNORE INTO artifact VALUES (?,?,?,?)", (id, kind, created, json.dumps(record)))
            scope = self.version_scope(kind, record)
            if scope is not None:
                self.add_version(db, id, scope, created)
            return self.artifact(id, kind)

    def cache_recovery(self, key, record):
        """Refresh a recovery index without rewriting any run or receipt."""
        entry = {**record, "id": key}
        with self.transaction() as db:
            db.execute("INSERT INTO artifact VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                       "created=excluded.created,data=excluded.data WHERE artifact.kind='recovery'",
                       (key, "recovery", time.time(), json.dumps(entry)))
            return self.artifact(key, "recovery")

    def items(self, kind):
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute("SELECT data FROM artifact WHERE kind=? ORDER BY created", (kind,))]

    def import_png(self, path, *, name=None, provenance=None):
        source = Path(path).resolve(strict=True)
        image_id = uid()
        directory = self.owned("assets", image_id)
        directory.mkdir(parents=True, exist_ok=False)
        path = directory / "original.png"
        shutil.copyfile(source, path)
        with read_png(path) as image:
            size = list(image.size)
        return self.put("image", dict(path=relative(self.root, path), sha256=core.digest(path), label=name or source.stem,
                                      size=size, provenance=provenance or {"provider": "imported-png"}), image_id)

    def accept_master(self, artifact_id, direction, *, preserve_canvas=False):
        asset = self.artifact(artifact_id, "image")
        scope = self.get("selected")
        if asset["provenance"].get("direction") and (asset["provenance"].get("design") != scope
                or asset["provenance"]["direction"] != direction):
            raise ValueError("Approve a candidate for this design version and direction")
        for letter, master in self.get("masters").items():
            if letter != direction and self.artifact(master, "image")["provenance"].get("source_sha256") == asset["sha256"]:
                raise Notice("master.sameSource", "Use a different source image for each direction",
                             {"direction": direction, "other": letter})
        original = core.contained(self.root, asset["path"])
        if core.digest(original) != asset["sha256"]:
            raise ValueError("Direction master input no longer matches its recorded PNG")
        image = read_png(original).convert("RGBA")
        alpha = image.getchannel("A").point(lambda a: 255 if a >= 128 else 0)
        box = alpha.getbbox()
        size = {"width": image.width, "height": image.height}
        if box is None:
            raise Notice("master.empty", "Direction masters need a visible figure", size)
        if alpha.getextrema() != (0, 255):
            raise Notice("master.opaque", "Direction masters need real transparency", size)
        if preserve_canvas and (image.width != image.height or image.width < 128
                or image.getchannel("A").tobytes() != alpha.tobytes()
                or box[0] == 0 or box[1] == 0 or box[2] == image.width or box[3] == image.height):
            raise ValueError("A preframed master must be square, hard-alpha, and clear of the canvas edges")
        entry = uid()
        destination = self.owned("assets", entry)
        destination.mkdir(parents=True)
        output = destination / "master.png"
        if preserve_canvas:
            # A locked native frame already has its feet registered. A
            # silhouette-centre here would shift poses with an offset tail.
            shutil.copyfile(original, output)
        else:
            image.putalpha(alpha)
            clipped = image.crop(box)
            padded = Image.new("RGBA", (clipped.width + 4, clipped.height + 4))
            padded.paste(clipped, (2, 2))
            prepared = destination / "prepared-input.png"
            padded.save(prepared)
            # Wide figures (side-view animals) are fitted by width too, so they keep a clear margin.
            height = reference.master_height(padded.width, padded.height)
            reference.normalize(prepared, output, root_x=padded.width // 2, height=height, ground=720)
        record = self.put("image", dict(path=relative(self.root, output), sha256=core.digest(output), label=direction + " master",
                         provenance={"provider": "approved-master", "source": asset["id"], "direction": direction,
                                     "design": scope, "source_sha256": asset["sha256"],
                                     "framing": "preserved" if preserve_canvas else "normalized"}), entry)
        with self.lock:
            if self.get("selected") != scope:
                raise ValueError("Selected design changed while preparing the master")
            masters = self.get("masters")
            masters[direction] = record["id"]
            self.set("masters", masters)
        return record

    def fit_images(self, ids, fit):
        """Remember how small pictures go into H3's first frame; the imported files stay as they are."""
        if fit not in references.FITS:
            raise ValueError("Choose canvas or original")
        with self.transaction() as db:
            images = {row["id"]: row for row in self.items("image")}
            for id in ids:
                row = {**references.original(images, self.artifact(id, "image")["id"]), "fit": fit}
                db.execute("UPDATE artifact SET data=? WHERE id=?", (json.dumps(row), row["id"]))

    def clear_master(self, direction):
        """Leave a direction without a picture. The imported picture stays in the project."""
        with self.transaction() as db:
            masters = self.get("masters")
            masters.pop(direction, None)
            self.store_workspace(db, {"masters": masters})

    def discard_image(self, id):
        """Take back a picture this request imported but could not use."""
        folder = self.owned("assets", id)
        with self.transaction() as db:
            db.execute("DELETE FROM artifact WHERE id=? AND kind='image'", (id,))
        shutil.rmtree(folder, ignore_errors=True)

    def select_design(self, id):
        self.artifact(id, "image")
        with self.transaction() as db:
            prior = self.get("selected")
            if prior == id:
                return
            scopes = self.get("masters_by_design")
            scopes[prior or "manual"] = self.get("masters")
            values = {"masters_by_design": scopes, "masters": scopes.get(id, {}), "selected": id}
            db.executemany("UPDATE project SET data=? WHERE key=?", ((json.dumps(v), k) for k, v in values.items()))

    def enqueue(self, rows, *, workspace=None):
        result = []
        with self.transaction() as db:
            for kind, spec, prior in rows:
                job_id = uid()
                self.insert_job(db, job_id, kind, spec, prior)
                result.append(job_id)
            if workspace is not None:
                self.store_workspace(db, workspace)
        return result

    def insert_job(self, db, job_id, kind, spec, prior):
        created = time.time()
        db.execute("INSERT INTO job(id,kind,created,spec,state,retry_of) VALUES (?,?,?,?,?,?)",
                   (job_id, kind, created, json.dumps(spec), "queued", prior))
        scope = self.version_scope(kind, spec)
        if scope is not None:
            self.add_version(db, job_id, scope, created)

    @staticmethod
    def decode_job(row):
        return {**dict(row), "spec": json.loads(row["spec"]), "result": json.loads(row["result"]) if row["result"] else None}

    def job(self, id):
        with self.lock:
            row = self.db.execute("SELECT * FROM job WHERE id=?", (id,)).fetchone()
        if not row:
            raise ValueError("Task is not in the current project")
        return self.decode_job(row)

    def recover(self):
        takes.resume(self)
        with self.transaction() as db:
            db.execute("UPDATE job SET state='cancelled', detail='Image generation retired; existing results are retained' "
                       "WHERE kind='image' AND state IN ('queued','running','cancelling','reconcile','unknown','interrupted')")
            db.execute("UPDATE job SET state='reconcile', detail='Checking original ComfyUI task' "
                       "WHERE state='running' AND kind='h3'")
            db.execute("UPDATE job SET state='unknown', detail='Interrupted while cancelling; check original task' "
                       "WHERE state='cancelling' AND kind='h3'")
            db.execute("UPDATE job SET state='interrupted', detail='Studio exited; request a new attempt if needed' "
                       "WHERE state IN ('running','cancelling')")

    def next_job(self, *, can_run=None):
        with self.transaction() as db:
            if self.get("paused"):
                return None
            for row in db.execute("SELECT * FROM job WHERE state IN ('queued','reconcile') ORDER BY "
                                  "(state = 'reconcile') DESC, created, rowid"):
                task = self.decode_job(row)
                if can_run is not None and not can_run(task):
                    continue
                db.execute("UPDATE job SET state='running', detail='' WHERE id=?", (row["id"],))
                return task

    def update(self, id, state, detail="", result=None):
        with self.transaction() as db:
            db.execute("UPDATE job SET state=?,detail=?,result=? WHERE id=?",
                       (state, detail[:700], json.dumps(result) if result is not None else None, id))

    def complete_h3(self, id, source, auto_pixels, *, pixel_options=None):
        source = {**source, "id": assert_id(id)}
        with self.transaction() as db:
            created = time.time()
            db.execute("INSERT OR IGNORE INTO artifact VALUES (?,?,?,?)", (id, "source", created, json.dumps(source)))
            self.add_version(db, id, self.version_scope("source", source), created)
            exists = db.execute("SELECT 1 FROM job WHERE kind='pixels' AND retry_of=?", (id,)).fetchone()
            if auto_pixels and not exists:
                spec = dict(label=source["label"], source=source, options=freeze_options(source, pixel_options or {}))
                self.insert_job(db, uid(), "pixels", spec, id)
            db.execute("UPDATE job SET state='done', detail='', result=? WHERE id=?", (json.dumps({"source": id}), id))

    def progress(self, id, detail):
        with self.transaction() as db:
            db.execute("UPDATE job SET detail=? WHERE id=? AND state='running' AND detail<>?", (detail, id, detail))

    def cancel(self, id):
        with self.transaction() as db:
            db.execute(ABANDON + " AND id=?", (id,))
            db.execute("UPDATE job SET state=CASE WHEN state='running' THEN 'cancelling' ELSE 'cancelled' END,"
                       " detail='Cancellation requested' WHERE id=? AND state IN ('queued','running','reconcile')", (id,))

    @staticmethod
    def task_summary(row, version):
        row = dict(row)
        spec = json.loads(row.pop("spec"))
        result = row.pop("result", None)
        if row["state"] == "failed" and result:
            # A failed job may carry a localized reason; the English detail stays as diagnostics.
            issue = json.loads(result).get("issue")
            if issue:
                row["issue"] = issue
        row["version"] = version
        row["retried"] = bool(row.get("retried"))
        row["label"] = spec.get("label", row["kind"])
        for key in ("action", "direction", "action_id", "name", "reference_motion"):
            if key in spec:
                row[key] = spec[key]
        if row["kind"] == "h3" and "master" in spec:
            row["references"] = [*((spec.get(key) or {}).get("sha256") for key in ("generation_reference", "identity_reference")),
                                 spec.get("reference_fit") == "canvas"]
        if row["kind"] == "pixels" and "source" in spec:
            row["source"] = spec["source"].get("id")
            options = spec.get("options", {})
            row["edge_finish"] = options.get("edge_finish", False)
            row["stabilize"] = options.get("stabilize", False)
            if spec["source"].get("mode") == "toonout":
                row["max_edge_fit_error"] = options.get("max_edge_fit_error", DEFAULT_MAX_EDGE_FIT_ERROR)
        return row

    def task_rows(self, predicate, arguments, limit=""):
        with self.lock:
            rows = self.db.execute("""SELECT job.*, version.number AS version_number, version.created AS version_created,
                """ + self.RETRIED + """ AS retried FROM job LEFT JOIN version ON version.id=job.id WHERE """ + predicate
                + " ORDER BY job.created DESC,job.id DESC " + limit, arguments).fetchall()
        jobs = []
        for raw in rows:
            row = dict(raw)
            number, created = row.pop("version_number"), row.pop("version_created")
            jobs.append(self.task_summary(row, None if number is None else dict(number=number, created=created)))
        references.mark_outdated({**{key: self.get(key) for key in ("action_nodes", "masters", "identity")}, "jobs": jobs},
                                 self.items("image"))
        return jobs

    # A failed task is resolved once a retry of it exists; that retry then speaks for itself.
    RETRIED = "EXISTS(SELECT 1 FROM job AS retry WHERE retry.retry_of=job.id AND retry.kind=job.kind)"
    UNRESOLVED_FAILURE = "job.state='failed' AND NOT " + RETRIED

    def task_page(self, before, *, failed=False):
        id, created = assert_id(before["id"]), before["created"]
        if type(created) not in (int, float) or not 0 <= created <= 1e12:
            raise ValueError("Invalid task history cursor")
        jobs = self.task_rows("(job.created<? OR (job.created=? AND job.id<?)) AND job.archived=0 AND (?=0 OR "
                              + self.UNRESOLVED_FAILURE + ")", (created, created, id, failed), "LIMIT 101")
        return {"jobs": jobs[:100], "more": len(jobs) > 100}

    def task_statuses(self, ids):
        if not isinstance(ids, list) or not 1 <= len(ids) <= 200:
            raise ValueError("Select up to 200 tasks")
        return self.task_rows("job.id IN (" + ",".join("?" for _ in ids) + ")", [assert_id(id) for id in ids])

    def archive_tasks(self, ids=None):
        """Drop finished task records from the list; ``None`` drops every finished one. Results are untouched.

        Named tasks whose outcome is unknown are abandoned first, so a lost H3 submission can leave the list too."""
        finished = ",".join(f"'{state}'" for state in FINISHED_STATES)
        with self.transaction() as db:
            if ids is None:
                db.execute(f"UPDATE job SET archived=1 WHERE state IN ({finished})")
                return
            if not isinstance(ids, list) or not 1 <= len(ids) <= 200:
                raise ValueError("Select up to 200 tasks")
            ids = [assert_id(id) for id in ids]
            marks = ",".join("?" for _ in ids)
            db.execute(ABANDON + f" AND id IN ({marks})", ids)
            db.execute(f"UPDATE job SET archived=1 WHERE state IN ({finished}) AND id IN ({marks})", ids)

    def hidden(self):
        value = self.get("hidden")
        return {kind: set(value.get(kind, ())) for kind in HIDEABLE}

    def images_in_use(self):
        """Images the design, the direction masters, the shared references or an action still point at."""
        with self.lock:
            masters = [*self.get("masters").values()]
            for scope in self.get("masters_by_design").values():
                masters += scope.values()
            used = {self.get("identity"), self.get("selected"), *self.get("references"), *masters}
            for id in masters:
                try:
                    used.add(self.artifact(id, "image")["provenance"].get("source"))
                except ValueError:
                    continue
            for node in self.get("action_nodes") or []:
                used.update((node.get("view_id"), node.get("common", {}).get("identity_id")))
                used.update(row.get("view_id") for row in (node.get("overrides") or {}).values())
        used.discard(None)
        used.discard("")
        return used

    def hide(self, kind, ids, hidden=True):
        """Remove clips, finished versions or imported images from view, or bring them back. Files are kept."""
        if kind not in HIDEABLE or not isinstance(ids, list) or not 1 <= len(ids) <= 2048 or type(hidden) is not bool:
            raise ValueError("Invalid removal")
        ids = list(dict.fromkeys(assert_id(id) for id in ids))
        with self.transaction() as db:
            records = [self.artifact(id, kind) for id in ids]
            if hidden and kind == "image" and set(ids) & self.images_in_use():
                raise Notice("error.imageInUse", "This image is still used by the design, a direction or an action")
            value = self.get("hidden")
            current = value.get(kind, [])
            value[kind] = [*current, *(id for id in ids if id not in current)] if hidden else [
                id for id in current if id not in ids]
            workspace = {"hidden": value}
            if hidden and kind in ("source", "render"):
                # Pins on a removed version fall back to the newest one still shown.
                draft = self.get("canvas_draft")
                gone = set(ids) if kind == "render" else {
                    render["id"] for render in self.items("render") if render.get("source") in ids}
                if kind == "source":
                    draft["inputs"] = {k: v for k, v in draft.get("inputs", {}).items() if v not in ids}
                draft["export_ids"] = [id for id in draft.get("export_ids", []) if id not in gone]
                workspace["canvas_draft"] = draft
            self.store_workspace(db, workspace)
        return records

    def visible(self, kind, id):
        """Raise when the artifact is removed from view, so it cannot be exported or chosen by mistake."""
        record = self.artifact(id, kind)
        hidden = self.hidden()
        if id in hidden[kind] or (kind == "render" and record.get("source") in hidden["source"]):
            raise Notice("error.removedArtifact", "This version was removed; restore it before using it")
        return record

    def removed(self, hidden, versions, sources, renders, images):
        rows = []
        for kind, items in (("source", sources), ("render", renders), ("image", images)):
            for item in items:
                if item["id"] not in hidden[kind] or (kind == "render" and item.get("source") in hidden["source"]):
                    continue
                if kind == "source":
                    path = item["frames"][0]["path"] if item.get("frames") else None
                elif kind == "render":
                    frames = (item.get("variants") or [{}])[0].get("frames") or []
                    path = frames[0]["path"] if frames else None
                else:
                    path = item["path"]
                rows.append({"kind": kind, "id": item["id"], "label": item.get("label", ""),
                             "direction": item.get("direction"), "path": path, "version": versions.get(item["id"]),
                             "renders": sum(r.get("source") == item["id"] for r in renders) if kind == "source" else 0})
        return rows

    def snapshot(self):
        with self.lock:
            profile = {row["key"]: json.loads(row["data"]) for row in self.db.execute(
                "SELECT * FROM project WHERE key != 'action_migration_archive'")}
            versions = {row["id"]: {"number": row["number"], "created": row["created"]}
                        for row in self.db.execute("SELECT id,number,created FROM version")}
            jobs = [self.task_summary(row, versions.get(row["id"])) for row in self.db.execute(
                # `seq` breaks ties in `created` the way `next_job` does, for the queue estimate.
                """SELECT *, rowid AS seq, """ + self.RETRIED + """ AS retried FROM job
                   WHERE state IN ('queued','running','reconcile','cancelling','unknown')
                   OR id IN (SELECT id FROM job WHERE archived=0 ORDER BY created DESC,id DESC LIMIT 200)
                   ORDER BY created DESC,id DESC""")]
            counts = {row["state"]: row["total"] for row in self.db.execute(
                "SELECT state,COUNT(*) AS total FROM job WHERE archived=0 GROUP BY state")}
            # Failures not yet retried or cleared: what still needs the user's attention.
            failed_open = self.db.execute("SELECT COUNT(*) FROM job WHERE archived=0 AND "
                                          + self.UNRESOLVED_FAILURE).fetchone()[0]
            failed_total = self.db.execute("SELECT COUNT(*) FROM job WHERE state='failed'").fetchone()[0]
            hidden = self.hidden()
            sources = [dict(item, version=versions.get(item["id"])) for item in self.items("source")]
            renders = [dict(item, version=versions.get(item["id"])) for item in self.items("render")]
            images = self.items("image")
            removed = self.removed(hidden, versions, sources, renders, images)
            in_use = sorted(self.images_in_use())
        gone = hidden["source"]
        references.mark_outdated({**profile, "jobs": jobs}, images)
        return {**profile, "root": str(self.root), "images": [i for i in images if i["id"] not in hidden["image"]],
                "motions": self.items("motion"), "sources": [s for s in sources if s["id"] not in gone],
                "renders": [r for r in renders if r["id"] not in hidden["render"] and r.get("source") not in gone],
                "removed": removed, "images_in_use": in_use, "jobs": jobs, "job_counts": counts,
                "failed_open": failed_open, "failed_total": failed_total}

    def asset_path(self, name):
        if not isinstance(name, str) or len(name) > 500 or "\\" in name or ":" in name:
            raise ValueError("Invalid artifact URL")
        path = core.contained(self.root, name)
        if (not path.is_relative_to(self.root / "assets") and not path.is_relative_to(self.root / "runs")) or path.suffix not in (".png", ".webp", ".webm"):
            raise ValueError("Only project-owned preview images can be opened")
        return str(path)

    def original_variant(self, render, inputs, scratch, copy_variant, destination, thin):
        """Write the clip's pre-processing frames, cut to its crop, like a size variant; return its character.json row."""
        manifest = read_json(core.contained(self.root, render["variants"][0]["manifest"]))
        rows = manifest["frames"]
        crop = inputs["crop"]
        side = crop[2] - crop[0]
        frames = [read_png(inputs["paths"][row.get("source_index", i)]).convert("RGBA").crop(crop) for i, row in enumerate(rows)]
        report = dict(sources=[row.get("source") for row in rows], durations_ms=[row["duration_ms"] for row in rows],
                      pivot=[value * side // 256 for value in inputs["pivot"]], loop=manifest["loop"],
                      effective_source_size=manifest["effective_source_size"], color_processing="original")
        scratch.mkdir(parents=True)
        pixels.export_frames(frames, report, scratch)
        timing = ("source_index", "source_pts", "source_sha256", "pts", "duration")
        pixels.finish_manifest(scratch, [{k: row[k] for k in timing if k in row} for row in rows], {"crop": list(crop)})
        path = thin(scratch / "animation.json", scratch / "thinned")
        return dict(size=[side, side], crop=list(crop), color_processing="original", **copy_variant(path, destination))

    def export(self, folder, ids, sizes=DEFAULT_SIZES, formats=EXPORT_FORMATS, *, archive=False, metadata=None,
               progress=lambda _: None, cancelled=lambda: False, post=None, cadence=None, original=False):
        """Copy chosen renders into a new folder. ``metadata(render)`` returns each clip's provenance, or None.
        ``post`` is `postprocess.Tool.exporter()` (see that package for the interface): it writes recoloured
        variants that are copied instead of the originals, plus palette files at the export root.
        ``cadence`` is a `cadence.Exporter`: it drops and re-times frames after that, in every size.
        ``original`` adds each clip's transparent frames before pixel processing, cut to the processing crop
        and never recoloured, under ``<clip>/original/``."""
        sizes = validate_sizes(sizes)
        if not isinstance(formats, (list, tuple)) or not formats or any(f not in EXPORT_FORMATS for f in formats):
            raise ValueError("Choose PNG frames, the atlas, the animated WebP or several of them")
        folder = Path(folder).resolve(strict=True)
        if not ids or not folder.is_dir():
            raise ValueError("Select a finished animation and an export folder")
        name = re.sub(r"[^a-zA-Z0-9_-]+", "-", self.get("name")).strip("-")[:50] or "character"
        target = folder / f"{name}-sprites-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
        stage = target.with_name("." + target.name + ".staging")
        stage.mkdir()
        ids = list(dict.fromkeys(ids))
        sums, names = {}, set()

        def copy(entry, output, sha):
            output.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(entry, output)
            if core.digest(output) != sha:
                raise Notice("error.exportFileChanged", "A finished frame or atlas changed on disk after processing; "
                             "process the clip again before exporting")
            if output.suffix == ".png":
                # Project files are stored uncompressed, for the same bytes on every platform. A game wants them small.
                with Image.open(entry) as image:
                    image.save(output, format="PNG", compress_level=9)
                sha = core.digest(output)
            sums[relative(stage, output)] = sha
            return sha

        def copy_variant(path, destination):
            manifest = read_json(path)
            destination.mkdir(parents=True)
            row = dict(pivot=manifest["pivot"], loop=manifest["loop"],
                       durations_ms=[frame.get("duration_ms") for frame in manifest["frames"]])
            if "frames" in formats:
                for frame in manifest["frames"]:
                    frame["sha256"] = copy(core.contained(path.parent, frame["path"]), destination / frame["path"], frame["sha256"])
                row["frames"] = [{**frame, "path": relative(stage, destination / frame["path"])} for frame in manifest["frames"]]
            if "atlas" in formats:
                manifest["atlas_sha256"] = copy(core.contained(path.parent, manifest["atlas"]), destination / manifest["atlas"],
                                                manifest["atlas_sha256"])
                row["atlas"] = relative(stage, destination / manifest["atlas"])
            if "webp" in formats:
                copy(core.contained(path.parent, "preview.webp"), destination / "preview.webp", manifest["preview_sha256"])
                row["preview"] = relative(stage, destination / "preview.webp")
            # Name only files that are there: engines and scripts follow these paths.
            left_out = [name for name in EXPORT_FORMATS if name not in formats]
            top = {"atlas": ("atlas", "atlas_sha256"), "webp": ("preview_sha256", "preview_timebase")}
            each = {"frames": ("path", "sha256"), "atlas": ("region",)}
            dropped, unused = ({key for name in left_out for key in keys.get(name, ())} for keys in (top, each))
            listed = {key: value for key, value in manifest.items() if key not in dropped}
            listed["frames"] = [{key: value for key, value in frame.items() if key not in unused} for frame in manifest["frames"]]
            core.write_json(destination / "animation.json", listed)
            sums[relative(stage, destination / "animation.json")] = core.digest(destination / "animation.json")
            row["manifest"] = relative(stage, destination / "animation.json")
            return row

        try:
            clips = []
            for done, id in enumerate(ids):
                if cancelled():
                    raise InterruptedError("Export cancelled")
                progress({"key": "progress.export", "values": {"count": done, "total": len(ids)}})
                assert_id(id)
                render = self.visible("render", id)
                have = {variant["size"] for variant in render["variants"]}
                missing = next((size for size in sizes if size not in have), None)
                if missing is not None:
                    raise Notice("error.exportNeedsSize", f"{render['label']} has no {missing} × {missing} version; "
                                 "reprocess it at that size or export the sizes it has",
                                 {"size": missing, "label": f'{render["label"]} · {render["direction"]}'})
                inputs = pixels.original_inputs(self, render) if original else None
                if original and inputs is None:
                    raise Notice("error.exportNoOriginal", f"{render['label']} has no frames before pixel processing "
                                 "that match it; export without the original size",
                                 {"label": f'{render["label"]} · {render["direction"]}'})
                clip = {k: render[k] for k in ("id", "label", "direction", "visual_approval")}
                # Readable folder names; the render id breaks ties so two takes never share a folder.
                base = re.sub(r"[^\w-]+", "-", f'{render["label"]}-{render["direction"]}', flags=re.UNICODE).strip("-")[:60] or id
                folder_name = base if base not in names else f"{base}-{id[:6]}"
                names.add(folder_name)
                clip["folder"], clip["variants"] = folder_name, []

                def thin(path, scratch, size=None):
                    return cadence.variant(render, path, scratch, size) if cadence else path

                if cadence and cadence.summary(render):
                    clip["cadence"] = cadence.summary(render)
                for variant in render["variants"]:
                    if type(variant["size"]) is not int or variant["size"] not in SIZES:
                        raise ValueError("Unknown export size")
                    if variant["size"] not in sizes:
                        continue
                    path = core.contained(self.root, variant["manifest"])
                    if core.digest(path) != variant["sha256"]:
                        raise Notice("error.exportModified", f"{render['label']}: a finished file changed on disk "
                                     "after processing; process it again before exporting",
                                     {"label": f'{render["label"]} · {render["direction"]}'})
                    if post:
                        path = post.variant(render, variant, stage / ".post" / folder_name / str(variant["size"]))
                    path = thin(path, stage / ".cadence" / folder_name / str(variant["size"]), variant["size"])
                    clip["variants"].append({"size": variant["size"],
                                             **copy_variant(path, stage / folder_name / str(variant["size"]))})
                if inputs:
                    clip["original"] = self.original_variant(render, inputs, stage / ".original" / folder_name, copy_variant,
                                                             stage / folder_name / "original", thin)
                if metadata:
                    info = metadata(render)
                    if info:
                        core.write_json(stage / folder_name / "metadata.json", info)
                        clip["metadata"] = f"{folder_name}/metadata.json"
                        sums[clip["metadata"]] = core.digest(stage / folder_name / "metadata.json")
                clips.append(clip)
            shutil.rmtree(stage / ".original", ignore_errors=True)
            shutil.rmtree(stage / ".cadence", ignore_errors=True)
            extra = {"original": True} if original else {}
            if post:
                shutil.rmtree(stage / ".post", ignore_errors=True)
                for name, data in post.files().items():
                    (stage / name).write_bytes(data)
                    sums[name] = core.digest(stage / name)
                extra["postprocess"] = post.summary()
            core.write_json(stage / "character.json", dict(schema_version=1, format="h3-studio-character",
                            name=self.get("name"), exported_at=time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                            formats=list(formats), sizes=sorted(sizes), clips=clips, **extra))
            sums["character.json"] = core.digest(stage / "character.json")
            (stage / "SHA256SUMS.txt").write_text("".join(f"{sha}  {path}\n" for path, sha in sorted(sums.items())),
                                                 encoding="utf-8")
            os.replace(stage, target)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        result = {"folder": str(target), "zip": None, "clips": len(ids)}
        if archive:
            progress({"key": "progress.exportZip", "values": {"count": len(ids), "total": len(ids)}})
            zipped = target.with_suffix(".zip")
            partial = zipped.with_name(zipped.name + ".part")
            try:
                # PNG and WebP are already compressed; storing keeps the archive fast and byte-identical.
                with zipfile.ZipFile(partial, "x", zipfile.ZIP_STORED) as bundle:
                    for file in sorted(target.rglob("*")):
                        if file.is_file():
                            bundle.write(file, (Path(target.name) / file.relative_to(target)).as_posix())
                partial.replace(zipped)
            except BaseException:
                partial.unlink(missing_ok=True)
                raise
            result["zip"] = str(zipped)
        return result
