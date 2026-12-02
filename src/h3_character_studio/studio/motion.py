"""Editable H3 recipes and the boundary between project images and submitted inputs."""
import math
import re

from .. import core, reference
from . import pixels, runtime
from .aw import chroma
from .install import read_json
from .messages import Notice


def draft(data):
    action, direction = data.get("action"), data.get("direction")
    if action not in runtime.ACTIONS or direction not in runtime.DIRECTIONS:
        raise ValueError("Choose an H3 action and direction")
    prompt = data.get("prompt", "")
    if not isinstance(prompt, str) or len(prompt) > 16000:
        raise ValueError("Enter an H3 prompt of at most 16,000 characters")
    mode = data.get("prompt_mode", "studio")
    if mode not in ("studio", "verbatim"):
        raise ValueError("Unknown H3 prompt mode")
    seed = str(data.get("seed", "41"))
    if not seed.isascii() or not seed.isdecimal() or len(seed) > 20 or int(seed) >= 2**64:
        raise ValueError("Seed must be an unsigned 64-bit integer")
    background = data.get("background") or "auto"
    if background == "neutral":
        background = "#808080"
    if not isinstance(background, str) or (background != "auto" and not re.fullmatch(r"#[\da-fA-F]{6}", background, re.ASCII)):
        raise ValueError("Use Automatic or a background color in #RRGGBB")
    auto_pixels = data.get("auto_pixels", True)
    if type(auto_pixels) is not bool:
        raise ValueError("Invalid automatic export option")
    refs = {key: data.get(key, "") for key in ("view_id", "identity_id")}
    if any(not isinstance(value, str) for value in refs.values()):
        raise ValueError("Choose reference images from the current project")
    settings = runtime.action_settings({"allow_upscale": False, **data})
    return dict(action=action, direction=direction, prompt=prompt, prompt_mode=mode, seed=seed,
                background=background.lower(), auto_pixels=auto_pixels, **refs, **settings)


def checked_reference(p, image_id):
    if not image_id:
        return None
    image = p.artifact(image_id, "image")
    return {k: image[k] for k in ("id", "path", "sha256")}


def editable_draft(data):
    """Save incomplete card inputs without treating them as executable recipes."""
    result = draft({"action": data.get("action"), "direction": data.get("direction")})
    for key, default in result.items():
        if key not in data or key == "mid_guide_frame":
            continue
        value = data[key]
        if type(default) in (int, float):
            valid = value is None or (type(value) in (int, float) and math.isfinite(value))
        else:
            valid = type(value) is type(default) and (not isinstance(value, str) or len(value) <= 16000)
        if not valid:
            raise ValueError("Invalid editable action field")
        result[key] = value
    return result


def compile_take(p, data):
    edit = draft(data)
    action, direction = edit["action"], edit["direction"]
    master_id = p.get("masters").get(direction)
    if not master_id:
        raise Notice("error.masterRequired", "Confirm an approved master for the requested direction")
    master = p.artifact(master_id, "image")
    # Use the original upload of an approved direction, not the normalized
    # sprite, unless the user explicitly picks another direction image.
    view = checked_reference(p, edit["view_id"] or master["provenance"].get("source")) or master
    identity = checked_reference(p, edit["identity_id"])
    if identity and identity["sha256"] == view["sha256"]:
        raise Notice("h3.sameReference", "The two image references must be different")
    background = None if edit["background"] == "auto" else edit["background"]
    if edit["prompt_mode"] == "verbatim":
        runtime.generation_prompt(edit, background)
    if action == "custom" and not edit["prompt"].strip():
        raise Notice("error.actionPrompt", "Describe the custom motion before generating")
    name = data.get("name") or runtime.ACTIONS[action]
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 80:
        raise Notice("error.actionName", "Give the motion a name of at most 80 characters")
    spec = dict(label=name + " · " + direction, name=name, action=action, direction=direction,
                prompt=edit["prompt"], prompt_mode=edit["prompt_mode"], seed=edit["seed"], background=background,
                settings=runtime.action_settings(edit), generation_reference=view, master=master,
                auto_pixels=edit["auto_pixels"], poses=[])
    for key in ("action_id", "prompt_profile", "loop"):
        if key in data:
            spec[key] = data[key]
    if identity:
        spec["identity_reference"] = identity
    return spec


def node(p, data, *, editing=False):
    from .project import assert_id

    name = data.get("name")
    if not isinstance(name, str) or (not editing and not name.strip()) or len(name) > 80:
        raise Notice("error.actionName", "Give the motion a name of at most 80 characters")
    directions = data.get("directions")
    if (not isinstance(directions, list) or not directions or len(directions) > 8
            or any(not isinstance(d, str) or d not in runtime.DIRECTIONS for d in directions)
            or len(set(directions)) != len(directions)):
        raise ValueError("Select one or more distinct directions")
    read = editable_draft if editing else draft
    common = read({**data["common"], "direction": directions[0], "view_id": ""})
    common.pop("direction")
    common.pop("view_id")
    loop = data.get("loop", True)
    if type(loop) is not bool:
        raise ValueError("Invalid loop option")
    profile = data.get("prompt_profile")
    if profile not in (None, "whale-girl"):
        raise ValueError("Unknown animation prompt profile")
    if common["identity_id"]:
        checked_reference(p, common["identity_id"])
    overrides = data.get("overrides", {})
    if not isinstance(overrides, dict) or set(overrides) - set(runtime.DIRECTIONS):
        raise ValueError("Invalid direction overrides")
    cleaned = {}
    for direction, override in overrides.items():
        if not isinstance(override, dict) or set(override) - {"prompt", "seed", "view_id"}:
            raise ValueError("Only the prompt, seed and reference can be overridden by direction")
        read = editable_draft if editing or direction not in directions else draft
        value = read({**common, "direction": direction, **override})
        if value["view_id"]:
            checked_reference(p, value["view_id"])
        cleaned[direction] = {key: value[key] for key in override}
    use_identity = data.get("use_identity", True)
    if type(use_identity) is not bool:
        raise ValueError("Invalid global design reference option")
    return dict(id=assert_id(data["id"]), name=name.strip(), directions=directions, common=common,
                loop=loop, overrides=cleaned, use_identity=use_identity, prompt_profile=profile)


def compile_node(p, action, *, pixel_options=None):
    identity = (action["common"]["identity_id"] or p.get("identity")) if action["use_identity"] else ""
    takes = []
    common = action["common"]
    bounds = {}
    for direction, id in p.get("masters").items():
        master = p.artifact(id, "image")
        view = checked_reference(p, action["overrides"].get(direction, {}).get("view_id") or
                                 master["provenance"].get("source")) or master
        path = core.contained(p.root, view["path"])
        if core.digest(path) != view["sha256"]:
            raise ValueError("The recorded direction reference has changed")
        with pixels.read_png(path) as image:
            if box := reference.subject_bounds(image):
                bounds[direction] = box
    layout = reference.shared_motion_layout(bounds.values(), common["width"], common["height"],
                                            upscale=common["allow_upscale"])
    for direction in action["directions"]:
        spec = compile_take(p, {**action["common"], **action["overrides"].get(direction, {}),
                               "direction": direction, "identity_id": identity or "",
                               "name": action["name"], "action_id": action["id"], "loop": action["loop"],
                               "prompt_profile": action["prompt_profile"]})
        if not spec["background"] or spec["auto_pixels"]:
            master = core.contained(p.root, spec["master"]["path"])
            with pixels.read_png(master) as image:
                rgba = image.convert("RGBA")
                if not spec["background"]:
                    spec["background"] = runtime.safe_background(rgba, prefer_green=True)
                elif key := chroma.configured_key(spec["background"]):
                    try:
                        chroma.validate_palette(chroma.master_colors(rgba), key)
                    except chroma.ChromaError as error:
                        if error.code != "background_palette_conflict":
                            raise
                        raise Notice("error.chromaConflict", f"{direction}: {error}") from error
        spec["final_prompt"] = runtime.generation_prompt(spec, spec["background"])
        if direction in bounds:
            spec["reference_layout"] = {**layout, "source_bounds": bounds[direction]}
        if spec["auto_pixels"]:
            spec["pixel_options"] = pixel_options if pixel_options is not None else pixels.options_from_draft(
                "toonout", {}, loop=action["loop"])
        takes.append(spec)
    return takes


def editor_image(p, reference, name):
    if not reference:
        return ""
    images = p.items("image")
    existing = next((img for img in images if img["path"] == reference["path"] and img["sha256"] == reference["sha256"]), None)
    if existing:
        return existing["id"]
    path = core.contained(p.root, reference["path"])
    if core.digest(path) != reference["sha256"]:
        raise ValueError("The recorded H3 input has changed")
    return p.import_png(path, name=name, provenance={"provider": "motion-reference"})["id"]


def from_take(p, spec, *, attempt=None):
    direction, action = spec["direction"], spec["action"]
    if spec["label"].startswith("Tail idle ·"):
        action = "idle-tail"
    background = spec.get("background")
    prompt, mode = spec["prompt"], spec.get("prompt_mode", "studio")
    if attempt and (attempt / "job.json").is_file():
        receipt = read_json(attempt / "job.json")
        saved = core.contained(attempt, "prompt.txt")
        if core.digest(saved) != receipt["prompt_sha256"]:
            raise ValueError("The recorded H3 prompt has changed")
        prompt, mode = saved.read_bytes().decode("utf-8"), "verbatim"
        background = receipt["background"]
    elif background and mode == "studio":
        prompt, mode = runtime.generation_prompt(spec, background), "verbatim"
    view = editor_image(p, spec.get("generation_reference", spec["master"]), direction + " · H3 source")
    identity = editor_image(p, spec.get("identity_reference"), "H3 character design")
    edit = draft(dict(**spec["settings"], action=action, direction=direction, prompt=prompt, prompt_mode=mode,
                      seed=spec["seed"], background=background, view_id=view, identity_id=identity,
                      auto_pixels=spec.get("auto_pixels", True)))
    omitted = set(spec["settings"].get("extra_guide_frames", [])) | {row["frame"] for row in spec.get("poses", [])}
    if spec["settings"].get("mid_guide_frame", -1) != -1:
        omitted.add(spec["settings"]["mid_guide_frame"])
    return {"draft": edit, "omitted_guides": len(omitted), "loop": spec.get("loop", True),
            "name": spec.get("name") or runtime.ACTIONS.get(action, spec["label"])}
