"""Which reference pictures a project really uses, and what still points at earlier ones.

A motion can pin its own picture, a task keeps the pictures it was started with, and a template brings a whole character.
Each outlives a change of the project's references, so the app and the command line name what is left.
"""
from .. import reference

DIRECTIONAL = ("walk", "run")
FITS = ("canvas", "original")
NEAR = .95  # a figure this close to the canvas's usual height is not worth a question


def template_picture(image):
    origin = image["provenance"]
    return origin.get("template") is True or origin.get("provider") == "studio-preset"


def original(images, id):
    """The picture as imported; a direction master is only its normalized copy."""
    image = images.get(id)
    return images.get(image["provenance"].get("source"), image) if image else None


def pinned(node, direction):
    override = node["overrides"].get(direction, {}) if node["common"]["action"] in DIRECTIONAL else node
    return override.get("view_id") or ""


def in_use(images, project, node, direction):
    """Digests of the direction picture and the design a new take of this motion would send, None without a direction."""
    if direction not in project["masters"]:
        return None
    view = images.get(pinned(node, direction)) or original(images, project["masters"][direction])
    design = images.get(node["common"].get("identity_id") or project["identity"]) if node.get("use_identity", True) else None
    return (view or {}).get("sha256"), (design or {}).get("sha256"), (view or {}).get("fit") == "canvas"


RESTARTABLE = ("queued", "failed", "cancelled", "interrupted")


def mark_outdated(snapshot, images):
    """Flag generation tasks that would run, or run again, with other pictures than the project uses now."""
    images = {row["id"]: row for row in images}
    nodes = {node["id"]: node for node in snapshot["action_nodes"] or []}
    for job in snapshot["jobs"]:
        sent, node = job.pop("references", None), nodes.get(job.get("action_id"))
        if sent and node and job["state"] in RESTARTABLE and job["direction"] in node["directions"]:
            job["outdated"] = in_use(images, snapshot, node, job["direction"]) != tuple(sent)


def small(height, standard):
    return height < NEAR * standard


def direction_views(images, project, node):
    """The picture of every project direction as this motion would send it; all of them share one figure height."""
    chosen = node["common"]["action"] in DIRECTIONAL
    return {d: view for d, id in project["masters"].items()
            if (view := images.get(pinned(node, d) if chosen or d in node["directions"] else "") or original(images, id))}


def first_frame(images, project, node, sizes):
    """The figure height in this motion's first frames, the canvas's usual one, and the directions that hold it down.
    desktop/ui/action-model.ts works out the same for unsaved edits."""
    common = node["common"]
    width, height = common["width"], common["height"]
    views = {d: view for d, view in direction_views(images, project, node).items() if sizes.get(view["id"])}
    if not views or type(width) is not int or type(height) is not int or min(width, height) < 1:
        return None
    boxes = {d: (0, 0, *sizes[view["id"]]) for d, view in views.items()}
    standard = reference.shared_motion_layout(boxes.values(), width, height, upscale=True)["figure_height"]
    kept = {} if common["allow_upscale"] else {d: box for d, box in boxes.items() if views[d].get("fit") != "canvas"}
    used = reference.shared_motion_layout(boxes.values(), width, height, keep_size=kept.values())["figure_height"]
    return {"height": used, "standard": standard, "small": [d for d, box in kept.items() if small(box[3], standard)]}


def template_left(snapshot, traits):
    """Cells that still show the template's character, and its description while nobody rewrote it."""
    images = {row["id"]: row for row in snapshot["images"]}
    shown = {"design": snapshot["identity"], **snapshot["masters"]}
    cells = [cell for cell, id in shown.items() if (image := original(images, id)) and template_picture(image)]
    kept = bool(traits) and snapshot["global_prompt"].get("retention_analysis") == traits
    return {"cells": cells, "traits": traits if kept else ""} if cells or kept else None


def without_template(p, workspace, traits):
    """The workspace and references once the template's character is gone; motions keep their settings."""
    images = {row["id"]: row for row in p.items("image")}
    gone = {id for id, image in images.items() if template_picture(image)}
    prompt = dict(workspace["global_prompt"])
    if traits and prompt.get("retention_analysis") == traits:
        del prompt["retention_analysis"]
    identity = p.get("identity")
    return {**workspace, "global_prompt": prompt, "identity": None if identity in gone else identity,
            "masters": {d: id for d, id in p.get("masters").items() if (original(images, id) or {}).get("id") not in gone},
            "action_nodes": [follow_project(node, gone) for node in workspace["action_nodes"]]}


def follow_project(node, images=None):
    """Drop the motion's own pictures (only those in `images`, when given), so it uses the project's again.
    desktop/ui/action-model.ts does the same to unsaved edits."""
    def free(row, key):
        return {**row, key: ""} if row.get(key) and (images is None or row[key] in images) else row
    overrides = {}
    for direction, row in node["overrides"].items():
        row = {k: v for k, v in free(row, "view_id").items() if k != "view_id" or v}
        if row:
            overrides[direction] = row
    return {**free(node, "view_id"), "common": free(node["common"], "identity_id"), "overrides": overrides}
