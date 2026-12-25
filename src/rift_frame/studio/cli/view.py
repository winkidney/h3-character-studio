"""Compact descriptions of project content, with absolute paths."""
from .. import references, workspace_ops as ops


def job(row):
    keys = ("id", "kind", "label", "state", "direction", "action_id", "source", "detail", "progress", "eta", "issue", "retry_of", "retried", "outdated")
    return {key: row[key] for key in keys if row.get(key)}


def version(row):
    return (row.get("version") or {}).get("number")


def image(session, row):
    return {"id": row["id"], "label": row["label"], "size": row.get("size"),
            **({"fit": row["fit"]} if row.get("fit") else {}), "path": session.path(row["path"])}


def first_frame(session, node):
    """How tall this motion's character is in H3's first frame; empty while no direction has a measurable picture."""
    p = session.project
    found = references.first_frame({row["id"]: row for row in p["images"]}, p, node, p["figure_sizes"])
    return {"first_frame": {"figure_height": found["height"], "canvas_height": found["standard"], "small": found["small"]}} if found else {}


def source(session, row):
    origin = row["provenance"]
    return {"id": row["id"], "label": row["label"], "direction": row["direction"], "mode": row["mode"],
            "version": version(row), "provider": origin.get("provider"),
            "motion": ops.branch_for(row, session.project["action_nodes"]) if origin.get("action_id") else None,
            "frames": len(row["frames"]), "size": row["size"], "first_frame": session.path(row["frames"][0]["path"])}


def render(session, row):
    return {"id": row["id"], "label": row["label"], "direction": row["direction"], "clip": row["source"],
            "version": version(row), "frames": row.get("frame_count"),
            "variants": [{"size": v["size"], "preview": session.path(v.get("preview"))} for v in row["variants"]]}


def action(session, row, clips=None):
    common = row["common"]
    shown = {"id": row["id"], "name": row["name"], "kind": common["action"], "directions": row["directions"],
             "loop": row["loop"], "settings": {k: v for k, v in common.items() if k != "action"},
             "use_identity": row["use_identity"], "view": row["view_id"] or None, "own_references": ops.own_references(row), "prompt": row["prompt_layer"],
             "overrides": row["overrides"], "motion_source": row.get("motion_source"),
             "recipe": session.project["canvas_draft"].get("recipes", {}).get(row["id"], {})}
    shown.update(first_frame(session, row))
    if row.get("legacy_prompt"):
        shown["archived_prompt"] = row["legacy_prompt"]
    if clips is not None:
        shown["clips"] = [clip["id"] for clip in clips]
    return shown


def motion(session, row):
    records = {record["id"]: record for record in session.project["motions"]}
    found = records.get(row["motion"])
    keys = ("id", "name", "probe", "start", "end", "speed", "view", "scope", "area", "subject_box", "approved")
    return {**{key: row[key] for key in keys}, "video": session.path((row["clip"] or {}).get("path")),
            "preview": {name: session.path(file) for name, file in (row["preview"] or {}).items()},
            "extraction": found and {"frames": found["frames"], "usable_scopes": found.get("scopes"),
                                     "issue_count": found["issue_count"], "issues": found["issues"][:20],
                                     "previews": {k: session.path(v) for k, v in found["previews"].items()}}}


def old_references(session):
    """What keeps using other pictures than the project's references; a new or removed reference does not reach these."""
    p = session.project
    motions = [{"id": row["id"], "name": row["name"]} for row in p["action_nodes"] if ops.own_references(row)]
    tasks = [row["id"] for row in p["jobs"] if row.get("outdated") and row["state"] == "queued"]
    left = p.get("template_left")
    return {**({"motions": motions, "motions_next": "rift-frame action follow-project MOTION"} if motions else {}),
            **({"waiting_tasks": tasks, "tasks_next": "rift-frame queue retry TASK --current-references"} if tasks else {}),
            **({"template_character": left, "template_next": "rift-frame image use-own-character"} if left else {})}


def pick(session, project, draft, row):
    clip = row["render"]
    return {"group": row["group"], "finished": clip["id"], "label": clip["label"], "direction": clip["direction"],
            "pinned": row["pinned"], "skipped": row["skipped"], "versions": row["count"],
            "sizes": [v["size"] for v in clip["variants"]],
            "older_because": ops.export_freshness(project, project["action_nodes"], draft, row)}


def project(session):
    p = session.project
    draft, actions = ops.canvas_draft(p["canvas_draft"]), p["action_nodes"]
    branches = ops.branch_sources(p, actions)
    images = {row["id"]: row for row in p["images"]}
    return {"root": p["root"], "id": p["id"], "name": p["name"], "sample": p["sample"], "queue_paused": p["paused"],
            "character_prompt": p["global_prompt"],
            "design": p["identity"], "directions": {d: {"id": p["masters"][d], "path": session.path(images[p["masters"][d]]["path"])
                                                        if p["masters"][d] in images else None}
                                                    for d in ops.ready_directions(p)},
            "old_references": old_references(session),
            "images": [image(session, row) for row in p["images"]],
            "motions": [action(session, row, branches.get(row["id"], [])) for row in actions],
            "reference_motions": [motion(session, row) for row in p["reference_motions"]],
            "clips": [source(session, row) for row in p["sources"]],
            "finished": [render(session, row) for row in p["renders"]],
            "export": [pick(session, p, draft, row) for row in ops.export_picks(p, actions, draft)],
            "postprocess": {"enabled": bool((p.get("postprocess") or {}).get("enabled")), "issue": p["postprocess_issue"]},
            "cadence": {key: p["cadence"][key] for key in ("enabled", "speed", "fps")},
            "tasks": [job(row) for row in p["jobs"] if row["state"] not in ("done", "cancelled")],
            "task_counts": p["job_counts"],
            "removed": [{k: row[k] for k in ("kind", "id", "label", "direction")} for row in p["removed"]]}
