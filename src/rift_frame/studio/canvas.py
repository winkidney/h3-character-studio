"""Persistence for editable canvas settings, separate from immutable job inputs."""
import json
import re

from .project import EXPORT_FORMATS, assert_id
from .pixels import DEFAULT_SIZES, SIZES, validate_sizes


def with_action_recipe(project, actions, recipe):
    return workspace(project, {"recipes": {node["id"]: recipe for node in actions},
                               "export_sizes": recipe.get("sizes", list(DEFAULT_SIZES))}, actions)


# A take group: an action or source id, plus the direction for walk and run.
TAKE_GROUP = re.compile(r"r-[0-9a-f]{32}(?:/(?:N|NE|E|SE|S|SW|W|NW))?")


def export_options(value):
    if (not isinstance(value, dict) or not isinstance(value.get("formats"), list)
            or any(f not in EXPORT_FORMATS for f in value["formats"])
            or any(type(value.get(k)) is not bool for k in ("zip", "metadata"))
            or type(value.get("original", False)) is not bool):
        raise ValueError("Invalid export formats")
    # Options saved before the original-size export have no "original" key.
    return {"formats": list(dict.fromkeys(value["formats"])), "zip": value["zip"], "metadata": value["metadata"],
            "original": value.get("original", False)}


def present(project, id, kind):
    """The artifact, or None once it was deleted: a draft in the window can still name it."""
    return project.artifact(id, kind) if project.has(assert_id(id)) else None


def workspace(project, data, actions):
    if not isinstance(data, dict) or len(json.dumps(data, allow_nan=False)) > 256 * 1024:
        raise ValueError("Invalid canvas workspace draft")
    allowed = {action["id"] for action in actions}
    recipes = data.get("recipes", {})
    inputs = data.get("inputs", {})
    # No export_sizes means the export follows the sizes the chosen versions were processed at.
    sizes = data.get("export_sizes")
    ids = data.get("export_ids", [])
    skip = data.get("export_skip", [])
    if not isinstance(recipes, dict) or not isinstance(inputs, dict) or len(inputs) > 2048:
        raise ValueError("Invalid branch settings")
    reusable = {"loop", "finish", "stabilize", "edge", "repair", "pivot", "regions", "sizes"}
    if any(not isinstance(row, dict) or row.keys() - reusable for row in recipes.values()):
        raise ValueError("An action recipe cannot contain settings for a specific source")
    kept = {}
    for id, row in recipes.items():
        if any(type(value) is not bool for key, value in row.items() if key in {"loop", "finish", "stabilize"}) or any(
                not isinstance(value, str) for key, value in row.items() if key in {"edge", "pivot", "regions"}):
            raise ValueError("Invalid editable finishing recipe")
        if "repair" in row and (not isinstance(row["repair"], dict)
                or any(not isinstance(value, str) for value in row["repair"].values())):
            raise ValueError("Invalid editable edge repair settings")
        if "sizes" in row:
            row = {**row, "sizes": list(validate_sizes(row["sizes"]))}
        if id not in allowed:
            try:
                source = project.artifact(assert_id(id), "source")
            except ValueError:
                continue
            if source.get("provenance", {}).get("action_id") in allowed:
                continue
        kept[id] = row
    bindings = {}
    hidden = project.hidden()
    for branch, source_id in inputs.items():
        source = present(project, source_id, "source")
        if source is None or source_id in hidden["source"]:
            # A pin on a removed or deleted version is dropped: the branch follows the newest version still shown.
            continue
        action_id = source.get("provenance", {}).get("action_id")
        if branch == action_id and branch not in allowed:
            # A removed action does not remove the raw footage or its saved selection.
            branch = source_id
        own = action_id if action_id in allowed else source.get("provenance", {}).get("branch") or source_id
        if branch != own:
            raise ValueError("The raw version does not belong to this branch")
        bindings[branch] = source_id
    if (sizes is not None and (not isinstance(sizes, list) or len(sizes) > len(SIZES))
            or not isinstance(ids, list) or len(ids) > 2048):
        raise ValueError("Invalid export selection")
    shown = []
    for id in ids:
        render = present(project, id, "render")
        if render and id not in hidden["render"] and render.get("source") not in hidden["source"]:
            shown.append(id)
    ids = shown
    if (not isinstance(skip, list) or len(skip) > 2048
            or any(not isinstance(group, str) or not TAKE_GROUP.fullmatch(group) for group in skip)):
        raise ValueError("Invalid export selection")
    # export_ids pins one finished version per take group; export_skip leaves take groups out.
    saved = dict(recipes=kept, inputs=bindings, export_ids=list(dict.fromkeys(ids)))
    if sizes is not None:
        saved["export_sizes"] = list(validate_sizes(sizes, allow_empty=True))
    if skip:
        saved["export_skip"] = list(dict.fromkeys(skip))
    if "export_options" in data:
        saved["export_options"] = export_options(data["export_options"])
    return saved
