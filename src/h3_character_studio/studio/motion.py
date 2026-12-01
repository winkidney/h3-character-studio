"""Editable H3 recipes and the boundary between project images and submitted inputs."""
import re

from .. import core
from . import runtime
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
    spec = dict(label=runtime.ACTIONS[action] + " · " + direction, action=action, direction=direction,
                prompt=edit["prompt"], prompt_mode=edit["prompt_mode"], seed=edit["seed"], background=background,
                settings=runtime.action_settings(edit), generation_reference=view, master=master,
                auto_pixels=edit["auto_pixels"], poses=[])
    if identity:
        spec["identity_reference"] = identity
    return spec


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
    return {"draft": edit, "omitted_guides": len(omitted)}
