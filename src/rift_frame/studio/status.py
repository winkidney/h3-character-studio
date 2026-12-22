"""What a data folder is busy with, read without its lock so it also works while the app or a command runs."""
import json
from pathlib import Path
import sqlite3

from . import home_lock
from .install import read_json
from .project import FINISHED_STATES


def recent(home):
    try:
        rows = read_json(Path(home) / "recent.json")
    except (OSError, ValueError):
        return []
    return [row for row in rows if isinstance(row, str)] if isinstance(rows, list) else []


def peek(root):
    """Name and open tasks of a project, or None when the folder holds none that can be read."""
    file = Path(root) / "studio.sqlite"
    if not file.is_file():
        return None
    try:
        db = sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            profile = {key: json.loads(data) for key, data in
                       db.execute("SELECT key,data FROM project WHERE key IN ('id','name','paused')")}
            marks = ",".join("?" for _ in FINISHED_STATES)
            jobs = [dict(row) for row in db.execute(
                "SELECT id,kind,state,detail,created,json_extract(spec,'$.label') AS label "
                f"FROM job WHERE state NOT IN ({marks}) ORDER BY created",
                FINISHED_STATES)]
            counts = {row["state"]: row["total"] for row in
                      db.execute("SELECT state,COUNT(*) AS total FROM job GROUP BY state")}
        finally:
            db.close()
    except (sqlite3.Error, ValueError):
        return None
    return {"root": str(root), **profile, "tasks": jobs, "task_counts": counts}


def job_kind(root, id):
    """The kind of one task, before a worker for its project is started."""
    file = Path(root) / "studio.sqlite"
    try:
        db = sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            rows = db.execute("SELECT kind FROM job WHERE id LIKE ? LIMIT 2", (id + "%",)).fetchall()
        finally:
            db.close()
    except sqlite3.Error:
        return None
    return rows[0][0] if len(rows) == 1 else None


def report(home, project=None):
    owner = home_lock.holder(home)
    roots = [str(project)] if project else recent(home)[:1]
    found = peek(roots[0]) if roots else None
    return {"home": str(home), "in_use": owner is not None, "used_by": owner or None, "project": found}
