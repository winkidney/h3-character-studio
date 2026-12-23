"""Delete tasks, raw clips and finished versions for good: their records and their files.

Folders move to `trash/` before the records go, so a crash leaves either everything or nothing: `resume` puts the files
back when the records are still there and finishes the removal when they are not.
"""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import shutil
import time

from .. import core
from .install import read_json
from .messages import Notice

FINISHED = ("done", "failed", "cancelled", "interrupted")
OWNED = re.compile(r"(assets|runs)/(r-[0-9a-f]{32})/")
PLAN = "plan.json"


@dataclass
class Plan:
    tasks: set = field(default_factory=set)
    sources: set = field(default_factory=set)
    renders: set = field(default_factory=set)
    recoveries: set = field(default_factory=set)
    folders: dict = field(default_factory=dict)  # (group, id) -> children something that stays still points at

    @property
    def artifacts(self):
        return self.sources | self.renders | self.recoveries

    def children(self, root):
        for (group, id), kept in sorted(self.folders.items()):
            folder = root / group / id
            if folder.is_dir():
                yield from (child for child in sorted(folder.iterdir()) if child.name not in kept)

    def summary(self, root):
        return dict(tasks=len(self.tasks), sources=len(self.sources), renders=len(self.renders),
                    bytes=sum(size(child) for child in self.children(root)))


def size(path):
    if path.is_symlink() or path.is_file():
        return path.lstat().st_size
    return sum(size(child) for child in path.iterdir())


def owners(paths):
    return {match.groups() for path in paths if isinstance(path, str) and (match := OWNED.match(path))}


def source_paths(source):
    return [row["path"] for row in source.get("frames", ())]


def render_paths(render):
    rows = [row["path"] for variant in render.get("variants", ()) for row in variant.get("frames", ())]
    return [*rows, *(variant.get("manifest") for variant in render.get("variants", ())), *(render.get("inputs") or ())]


def plan(p, *, tasks=(), sources=(), renders=(), failed=False):
    """Everything that goes with the named items. Raises when a task still running or waiting needs one of them."""
    result = Plan()
    with p.lock:
        jobs = {row["id"]: dict(row) for row in p.db.execute(
            """SELECT id, kind, state, json_extract(spec,'$.label') AS label,
               CASE kind WHEN 'pixels' THEN json_extract(spec,'$.source.id') END AS source FROM job""")}
        known = {kind: {row["id"]: row for row in p.items(kind)} for kind in ("source", "render", "recovery")}
        for name, ids, rows in (("tasks", tasks, jobs), ("sources", sources, known["source"]), ("renders", renders, known["render"])):
            if missing := set(ids) - rows.keys():
                raise Notice("take.gone", f"No longer in the project: {', '.join(sorted(missing))}")
            getattr(result, name).update(ids)
        if failed:
            result.tasks.update(id for id, job in jobs.items() if job["state"] == "failed")
        # A finished task and what it made share one id.
        result.sources |= result.tasks & known["source"].keys()
        result.renders |= result.tasks & known["render"].keys()
        result.renders |= {id for id, row in known["render"].items() if row.get("source") in result.sources}
        result.tasks |= {id for id, job in jobs.items()
                         if id in result.sources or id in result.renders or job["source"] in result.sources}
        for id in sorted(result.tasks):
            job = jobs[id]
            if job["state"] == "unknown":
                raise Notice("take.unknown", "Nobody knows yet whether this task finished; abandon it first", {"task": job["label"]})
            if job["state"] not in FINISHED:
                raise Notice("take.busy", "A task that is waiting or running still needs this; cancel it first", {"task": job["label"]})

        live = {id for id in jobs.keys() | known["source"].keys() | known["render"].keys()
                if id not in result.tasks | result.sources | result.renders}
        folders = {(group, id) for group in ("assets", "runs") for id in result.tasks | result.sources | result.renders}
        mentioned = [path for id in result.sources for path in source_paths(known["source"][id])]
        mentioned += [path for id in result.renders for path in render_paths(known["render"][id])]
        # A folder can outlive its task because another version used its matte; it goes with the last one that does.
        folders |= {owner for owner in owners(mentioned) if owner[1] not in live}
        staying = [row for id, row in known["render"].items() if id not in result.renders]
        touched = {known["render"][id].get("source") for id in result.renders}
        for id, record in known["recovery"].items():
            homes = owners(source_paths(record))
            if record.get("source") not in result.sources:
                orphaned = record.get("source") in touched and not any(owner[1] in live for owner in homes)
                if not homes & folders and not orphaned:
                    continue
                source = record.get("source")
                if any(job["source"] == source and job["state"] not in FINISHED for job in jobs.values()):
                    continue
                # Versions made before their inputs were recorded find the matte through this record.
                if any(row.get("source") == source and (not row.get("inputs") or owners(row["inputs"]) & homes) for row in staying):
                    continue
            result.recoveries.add(id)
            folders |= {owner for owner in homes if owner[1] not in live}
        for group, id in folders:
            if (p.root / group / id).exists():
                p.owned(group, id)  # refuses a link that leads out of the project
                result.folders[group, id] = referenced(p, f"{group}/{id}/", result)
    return result


def referenced(p, prefix, going):
    """The children of a folder that records which stay still point at."""
    kept = set()
    for query, gone in (("SELECT id, data FROM artifact WHERE instr(data, ?)", going.artifacts),
                        ("SELECT id, spec AS data FROM job WHERE instr(spec, ?)", going.tasks),
                        ("SELECT key AS id, data FROM project WHERE instr(data, ?)", ())):
        for row in p.db.execute(query, (prefix,)):
            if row["id"] not in gone:
                kept.update(re.findall(re.escape(prefix) + r'([^/"\\]+)', row["data"]))
    return kept


def delete(p, **wanted):
    trash = p.owned_trash()
    moved = []
    try:
        with p.transaction() as db:
            going = plan(p, **wanted)
            report = going.summary(p.root)
            trash.mkdir(parents=True)
            core.write_json(trash / PLAN, {"ids": sorted(going.tasks | going.sources | going.renders)})
            for child in list(going.children(p.root)):
                target = trash / child.relative_to(p.root)
                target.parent.mkdir(parents=True, exist_ok=True)
                move(child, target)
                moved.append((child, target))
            forget(p, db, going)
    except BaseException:
        for child, target in reversed(moved):
            move(target, child)
        shutil.rmtree(trash, ignore_errors=True)
        drop_empty(trash.parent)
        raise
    for group, id in going.folders:
        drop_empty(p.root / group / id)
    # Whatever cannot be removed now goes when the project is opened next.
    shutil.rmtree(trash, ignore_errors=True)
    drop_empty(trash.parent)
    for render in going.renders:
        for cached in (p.root / "post-cache").glob(f"*/{render}"):
            shutil.rmtree(cached, ignore_errors=True)
    return going, report


def move(source, target):
    for left in (4, 3, 2, 1, 0):
        try:
            return os.rename(source, target)
        except PermissionError as error:
            # Windows refuses while a preview still reads the file, usually for a moment.
            if not left:
                raise Notice("take.filesInUse", f"Another program is using {source}; close it and try again",
                             {"file": str(source)}) from error
            time.sleep(.2)


def drop_empty(folder):
    try:
        folder.rmdir()
    except OSError:
        pass  # missing, or it still holds something another version uses


def forget(p, db, going):
    from . import cadence as thinning  # it needs `project`, which imports this module
    for table, ids in (("job", going.tasks), ("artifact", going.artifacts)):
        db.executemany(f"DELETE FROM {table} WHERE id=?", ((id,) for id in ids))
    # The version numbers stay taken: "v3" never comes to mean another clip.
    hidden, draft, cadence = p.get("hidden"), p.get("canvas_draft"), p.get("cadence")
    gone = going.sources | going.renders
    for key, pick in (("inputs", lambda k, v: v), ("recipes", lambda k, v: k)):
        if key in draft:
            draft[key] = {k: v for k, v in draft[key].items() if pick(k, v) not in gone}
    for key in ("export_ids", "export_skip"):
        if key in draft:
            draft[key] = [value for value in draft[key] if value.split("/")[0] not in gone]
    if cadence:
        cadence = thinning.settings(cadence)
        for key in ("overrides", "edits", "auto"):
            cadence[key] = {k: v for k, v in cadence[key].items() if k not in gone}
        thinning.release(p, cadence)
    p.store_workspace(db, {
        "hidden": {kind: [id for id in ids if id not in gone] for kind, ids in hidden.items()}, "canvas_draft": draft,
        "pixel_draft": {k: v for k, v in p.get("pixel_draft").items() if k not in gone},
        **({"cadence": cadence} if cadence else {})})


def resume(p):
    """Finish, or undo, deletions that Studio did not live to complete."""
    base = p.root / "trash"
    if base.is_symlink() or not base.is_dir():
        return
    for trash in list(base.iterdir()):
        try:
            ids = read_json(trash / PLAN)["ids"]
        except (OSError, ValueError, KeyError, TypeError):
            drop_empty(trash)  # stopped before anything moved
            continue
        with p.lock:
            kept = any(p.db.execute("SELECT 1 FROM job WHERE id=? UNION SELECT 1 FROM artifact WHERE id=?", (id, id)).fetchone()
                       for id in ids)
        if kept:
            for child in trash.glob("*/*/*"):
                target = p.root / child.relative_to(trash)
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.rename(child, target)
        shutil.rmtree(trash, ignore_errors=True)
    drop_empty(base)


def service_files(home, tasks):
    """Copies of these tasks' inputs and frames in the folders of Studio's own ComfyUI runs."""
    comfy = Path(home) / "comfy"
    if comfy.is_symlink() or not comfy.is_dir():
        return
    for base in comfy.iterdir():
        if base.is_symlink():
            continue
        for id in tasks:
            yield from (path for path in (base / "output/rift-frame" / id, base / "output/rift-frame-motion" / id) if path.is_dir())
            yield from (base / "input").glob(f"{id}[-.]*")


def remove_service_files(home, tasks):
    for path in list(service_files(home, tasks)):
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass  # ComfyUI still reads it; only a leftover copy
