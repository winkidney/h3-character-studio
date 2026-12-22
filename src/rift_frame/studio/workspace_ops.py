"""Edits and choices a project's draft goes through before the worker sees it.

The desktop app makes these on its unsaved draft (desktop/ui/canvas-model.ts and action-model.ts), so it needs them in
the renderer; the command line makes them here. Both read tests/fixtures/workspace-cases.json, which fails when one
side changes alone. Everything takes and returns plain project-state values, as `state` reports them.
"""
import copy
import re

from .messages import Notice
from .pixels import DEFAULT_SIZES, SIZES
from .project import uid
from .references import follow_project  # noqa: F401 - the desktop app has the same rule in action-model.ts

DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
DIRECTIONAL = ("walk", "run")
MAX_ACTIONS = 32
EXPORT_OPTIONS = {"formats": ["frames", "atlas", "webp"], "zip": False, "metadata": True, "original": False}
NAMES = {
    "en": {"walk": "Walk", "run": "Run", "idle-breathe": "Breathing idle", "idle-look": "Curious idle",
           "idle-tail": "Tail idle", "dance": "Short dance", "custom": "Custom motion", "copy": "{name} (copy)",
           "video": "Motion from video"},
    "zh-CN": {"walk": "行走", "run": "跑步", "idle-breathe": "呼吸待机", "idle-look": "环顾待机",
              "idle-tail": "尾摆待机", "dance": "短舞步", "custom": "自定义动作", "copy": "{name}（副本）",
              "video": "参考视频动作"},
}
FROM_VIDEO_PROMPT = ("The character performs the movement of the reference motion in full, keeping their own outfit, "
                     "proportions and props.")


def natural_key(path):
    """frame2 before frame10, as the desktop app orders the frames chosen for an import."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.casefold()) for part in re.split(r"(\d+)", str(path)) if part]


# ---------------------------------------------------------------- draft

def canvas_draft(saved):
    sizes = saved.get("export_sizes")
    # Before 0.6.1 the worker saved the default sizes into every project, so that value cannot mean a choice.
    legacy = sizes is not None and len(sizes) == len(DEFAULT_SIZES) and set(sizes) == set(DEFAULT_SIZES)
    draft = {"recipes": saved.get("recipes", {}), "inputs": saved.get("inputs", {}),
             "export_ids": saved.get("export_ids", []), "export_skip": saved.get("export_skip", [])}
    if sizes is not None and not legacy:
        draft["export_sizes"] = sizes
    if saved.get("export_options"):
        draft["export_options"] = saved["export_options"]
    return draft


def workspace(project):
    """The draft `project.save` and `h3.enqueueNodes` take, unchanged from what is saved."""
    return copy.deepcopy({"name": project["name"], "action_nodes": project["action_nodes"],
                          "global_prompt": project["global_prompt"], "pixel_draft": project["pixel_draft"],
                          "canvas_draft": canvas_draft(project["canvas_draft"])})


# ---------------------------------------------------------------- versions

def newest_first(rows):
    """By creation time, then id, newest first."""
    return sorted(rows, key=lambda row: ((row.get("version") or {}).get("created", 0), row["id"]), reverse=True)


def branch_for(source, actions):
    origin = source["provenance"]
    action = origin.get("action_id")
    if action and any(row["id"] == action for row in actions):
        return action
    return origin.get("branch") or source["id"]


def take_group(source, actions):
    action = next((row for row in actions if row["id"] == source["provenance"].get("action_id")), None)
    if action is None:
        return source["provenance"].get("branch") or source["id"]
    return f'{action["id"]}/{source["direction"]}' if action["common"]["action"] in DIRECTIONAL else action["id"]


def branch_sources(project, actions):
    branches = {action["id"]: [] for action in actions}
    for source in project["sources"]:
        branches.setdefault(branch_for(source, actions), []).append(source)
    return {branch: newest_first(rows) for branch, rows in branches.items()}


def raw_choice(branch, sources, inputs):
    """The raw version a branch works on: the pinned one, or its newest."""
    pinned = next((source for source in sources if source["id"] == inputs.get(branch)), None)
    return pinned or (sources[0] if sources else None), pinned is not None


def pixel_settings(project, draft, source):
    """What processing this raw clip uses: the motion's shared recipe with the clip's own settings over it."""
    actions = draft["action_nodes"]
    branch = branch_for(source, actions)
    action = next((row for row in actions if row["id"] == branch), None)
    loop = source["provenance"].get("loop")
    return {"loop": loop if loop is not None else (action["loop"] if action else True),
            **draft["canvas_draft"]["recipes"].get(branch, {}), **draft["pixel_draft"].get(source["id"], {})}


def suggested_edge(failure, highest):
    """Next hundredth above the worst pixel, or None when even the highest limit cannot clear it."""
    if not failure or failure["fit_error"] >= highest:
        return None
    return f'{min(highest, int(failure["fit_error"] * 100) / 100 + .01):.2f}'


# ---------------------------------------------------------------- export

def render_group(render, sources, actions):
    source = sources.get(render["source"])
    return take_group(source, actions) if source else render["source"]


def export_picks(project, actions, draft):
    """One finished version per take group: the pinned one, or the newest."""
    sources = {source["id"]: source for source in project["sources"]}
    pins, skip, groups = set(draft["export_ids"]), set(draft["export_skip"]), {}
    for render in newest_first(project["renders"]):
        row = groups.setdefault(render_group(render, sources, actions), {"latest": render, "pinned": None, "count": 0})
        row["count"] += 1
        if row["pinned"] is None and render["id"] in pins:
            row["pinned"] = render
    return [{"group": group, "render": row["pinned"] or row["latest"], "pinned": row["pinned"] is not None,
             "skipped": group in skip, "count": row["count"]} for group, row in groups.items()]


def export_sizes(draft, chosen):
    """The chosen sizes, or else every size all chosen versions were processed at."""
    if "export_sizes" in draft:
        return draft["export_sizes"]
    if not chosen:
        return list(DEFAULT_SIZES)
    return [size for size in SIZES if all(any(v["size"] == size for v in r["variants"]) for r in chosen)]


ACTIVE = ("queued", "running", "cancelling", "reconcile", "unknown")


def export_freshness(project, actions, draft, pick):
    """Why an unpinned pick is older than the newest work on its take group, as a message key, or None."""
    if pick["pinned"]:
        return None
    sources = [source for source in project["sources"] if take_group(source, actions) == pick["group"]]
    ids = {source["id"] for source in sources}
    after = pick["render"]["version"]["created"]
    # A raw version pinned on purpose: only work on it is news, not newer raw clips.
    pinned = next((id for id in draft["inputs"].values() if id in ids), None)
    newer = sorted((job for job in project["jobs"] if job["kind"] == "pixels" and job.get("source")
                    and (job["source"] == pinned if pinned else job["source"] in ids)
                    and job["id"] != pick["render"]["id"] and job["created"] > after),
                   key=lambda job: job["created"], reverse=True)
    if newer:
        state = newer[0]["state"]
        if state in ACTIVE:
            return "export.staleRunning"
        if state == "failed":
            return "export.staleFailed"
        if state in ("cancelled", "interrupted"):
            return "export.staleCancelled"
    if pinned:
        return None
    latest = max(sources, key=lambda s: s["version"]["created"], default=None)
    if (latest and latest["id"] != pick["render"]["source"] and latest["version"]["created"] > after
            and not any(job["kind"] == "pixels" and job.get("source") == latest["id"] for job in project["jobs"])):
        return "export.staleUnprocessed"
    return None


def pin_render(draft, project, actions, group, id):
    """Pin one finished version for its take group, or follow the newest again (id None)."""
    sources = {source["id"]: source for source in project["sources"]}
    in_group = {r["id"] for r in project["renders"] if render_group(r, sources, actions) == group}
    return {**draft, "export_ids": [*(pin for pin in draft["export_ids"] if pin not in in_group), *([id] if id else [])]}


# ---------------------------------------------------------------- motions

def ready_directions(project):
    return [d for d in DIRECTIONS if project["masters"].get(d)]


def require_room(project, draft):
    if not ready_directions(project):
        raise Notice("board.needReference", "Import a direction image before adding a motion")
    if len(draft["action_nodes"]) >= MAX_ACTIONS:
        raise Notice("board.motionLimit", "A project holds at most 32 motions", {"max": MAX_ACTIONS})


def new_action(project, defaults, kind, *, locale="en", template=None, source=None, preferred="S", id=None):
    """A motion card as the desktop app creates it. `source` is a reference motion driving it."""
    names, ready = NAMES[locale], ready_directions(project)
    if template:
        preferred = template["direction"]
    common = {k: v for k, v in defaults.items() if k not in ("direction", "view_id", "prompt", "prompt_mode")}
    common.update(template["settings"] if template else {}, action=kind)
    if source and source["kind"] == "skeleton":
        common["anchor_end"] = False
    node = {"id": id or uid(), "name": template["name"][locale] if template else names[kind],
            "directions": ready if kind in DIRECTIONAL else [preferred if preferred in ready else ready[0]],
            "common": common, "loop": template.get("loop", True) if template else True, "use_identity": True,
            "view_id": "", "prompt_layer": template["prompt_layer"] if template else {}, "overrides": {}}
    if source:
        node.update(motion_source=source, name=names["video"],
                    prompt_layer={"detailed_description": FROM_VIDEO_PROMPT})
    return node


def copy_action(node, *, locale="en", id=None):
    return {**copy.deepcopy(node), "id": id or uid(), "name": NAMES[locale]["copy"].replace("{name}", node["name"])[:80]}


def add_action(draft, node, *, copied_from=None):
    canvas = draft["canvas_draft"]
    recipe = canvas["recipes"].get(copied_from) if copied_from else (
        {"edge": "0.08"} if node["common"]["action"] == "run" else None)
    return {**draft, "action_nodes": [*draft["action_nodes"], node],
            "canvas_draft": {**canvas, "recipes": {**canvas["recipes"], node["id"]: recipe}} if recipe else canvas}


def drop_action(draft, project, id):
    """Remove a motion; clips it made stay, each keeping the finishing recipe and the pinned raw version."""
    canvas = draft["canvas_draft"]
    inputs = {k: v for k, v in canvas["inputs"].items() if k != id}
    recipes = {k: v for k, v in canvas["recipes"].items() if k != id}
    if pinned := canvas["inputs"].get(id):
        inputs[pinned] = pinned
    if recipe := canvas["recipes"].get(id):
        for source in branch_sources(project, draft["action_nodes"]).get(id, []):
            recipes[source["id"]] = recipe
    return {**draft, "action_nodes": [row for row in draft["action_nodes"] if row["id"] != id],
            "canvas_draft": {**canvas, "inputs": inputs, "recipes": recipes}}


def action_from_recipe(recipe, *, id=None):
    """An editable motion card from `h3.recipe`: the settings of one finished take."""
    edit = recipe["draft"]
    direction, view_id = edit["direction"], edit["view_id"]
    common = {k: v for k, v in edit.items() if k not in ("direction", "view_id", "prompt", "prompt_mode")}
    directional = common["action"] in DIRECTIONAL
    delta = {**({"view_id": view_id} if view_id else {}),
             **({"prompt_layer": {"direction_detail": recipe["direction_detail"]}} if recipe["direction_detail"] else {})}
    node = {"id": id or uid(), "name": recipe["name"], "directions": [direction], "common": common,
            "loop": recipe["loop"], "use_identity": recipe["use_identity"], "view_id": "" if directional else view_id,
            "prompt_layer": recipe["prompt_layer"], "overrides": {direction: delta} if directional else {}}
    if recipe["legacy_prompt"]:
        node["legacy_prompt"] = recipe["legacy_prompt"]
    if recipe["legacy_full_body"]:
        node["legacy_full_body"] = True
    return node


def own_references(node):
    """Pictures this motion uses instead of the project's."""
    pins = [node["view_id"], node["common"]["identity_id"] if node["use_identity"] else "",
            *(row.get("view_id") for row in node["overrides"].values())]
    return list(dict.fromkeys(id for id in pins if id))


def with_motion_source(node, source, limit=None):
    """`source` None returns to the text motion; `limit` is the longest H3 length the new source covers."""
    old, common = node.get("motion_source"), dict(node["common"])
    # A skeleton ends wherever the clip ends; pinning the last frame to the start pose would fight it.
    if source and source["kind"] == "skeleton" and (old or {}).get("kind") != "skeleton":
        common["anchor_end"] = False
    # A new reference starts at the longest length it covers; shorten it afterwards when VRAM is tight.
    if limit and ((source or {}).get("ref") != (old or {}).get("ref") or common["frames"] > limit):
        common["frames"] = limit
    result = {**node, "common": common}
    result.pop("motion_source", None)
    return {**result, "motion_source": source} if source else result
