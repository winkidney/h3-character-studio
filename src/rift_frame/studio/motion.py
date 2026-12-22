"""Editable H3 recipes and the boundary between project images and submitted inputs."""
import math
import re

from .. import core, prompts, reference
from ..motion_ref.graphs import REF2VA_SAMPLING
from . import pixels, reference_motion, references, runtime
from .aw import chroma
from .install import read_json
from .messages import Notice

DIRECTIONAL_ACTIONS = ("walk", "run")
MAX_LAYER = 16000
MAX_LEGACY = 65536


def prompt_layer(value, *, direction=False):
    allowed = {*prompts.FIELDS, prompts.DIRECTION_DETAIL} if direction else set(prompts.FIELDS)
    if (not isinstance(value, dict) or set(value) - allowed
            or any(not isinstance(text, str) for text in value.values())
            or sum(map(len, value.values())) > MAX_LAYER):
        raise Notice("prompt.layerInvalid", "Use supported H3 parts and at most 16,000 characters per layer")
    return {key: text.strip() for key, text in value.items() if text.strip()}


def legacy_text(value):
    if not isinstance(value, str) or len(value) > MAX_LEGACY:
        raise ValueError("Invalid archived H3 prompt")
    return value


def authored_layer(data, legacy, mode, *, direction=False):
    parts = prompt_layer(data.get("prompt_layer", {}), direction=direction)
    archived = legacy_text(data.get("legacy_prompt", ""))
    whole = data.get("legacy_full_body", False)
    if type(whole) is not bool:
        raise ValueError("Invalid migrated prompt marker")
    if legacy.strip():
        if mode == "verbatim":
            archived = legacy
        else:
            parts = prompt_layer({**parts, "detailed_description": legacy}, direction=direction)
            whole = True
    return parts, archived, whole and bool(parts.get("detailed_description"))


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
    # An empty seed means "recommended": the take uses the built-in seed of its motion and direction.
    seed = str(data.get("seed", "41"))
    if seed and (not seed.isascii() or not seed.isdecimal() or len(seed) > 20 or int(seed) >= 2**64):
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
    if image_id in p.hidden()["image"]:
        raise Notice("error.imageRemoved", "This reference image was removed; restore it or choose another one")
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
                prompt=edit["prompt"], prompt_mode=edit["prompt_mode"],
                seed=edit["seed"] or prompts.default_seed(action, direction), background=background,
                settings=runtime.action_settings(edit), generation_reference=view, master=master,
                auto_pixels=edit["auto_pixels"], poses=[])
    for key in ("action_id", "loop"):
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
    if (not isinstance(directions, list) or len(directions) > 8
            or any(not isinstance(d, str) or d not in runtime.DIRECTIONS for d in directions)
            or len(set(directions)) != len(directions)):
        raise ValueError("Select one or more distinct directions")
    masters = p.get("masters")
    source_common = data["common"]
    directional = source_common.get("action") in DIRECTIONAL_ACTIONS
    legacy = "prompt_layer" not in data
    if not directional and len(directions) > 1:
        if not legacy:
            raise ValueError("An independent motion has one reference direction")
        valid = [d for d in directions if d in masters]
        directions = ["S" if "S" in valid else (valid or directions)[0]]
    if not directions and masters:
        directions = [next(iter(masters))]
    if not directions and not editing:
        raise ValueError("Select an approved direction")
    read = editable_draft if editing else draft
    common = read({**source_common, "direction": directions[0] if directions else "S", "view_id": ""})
    shared_layer, archived, whole = authored_layer(data, common.pop("prompt"), common.pop("prompt_mode"))
    common.pop("direction")
    common.pop("view_id")
    loop = data.get("loop", True)
    if type(loop) is not bool:
        raise ValueError("Invalid loop option")
    # Character profiles were removed with the v2 motion text. Older projects
    # may still store "whale-girl"; looks now live in the character layer.
    if data.get("prompt_profile") not in (None, "whale-girl"):
        raise ValueError("Unknown animation prompt profile")
    if common["identity_id"]:
        checked_reference(p, common["identity_id"])
    overrides = data.get("overrides", {})
    if not isinstance(overrides, dict) or set(overrides) - set(runtime.DIRECTIONS):
        raise ValueError("Invalid direction overrides")
    cleaned = {}
    for direction, override in overrides.items():
        if not isinstance(override, dict) or set(override) - {"prompt", "prompt_layer", "legacy_prompt", "legacy_full_body", "seed", "view_id"}:
            raise ValueError("Invalid direction override")
        if not directional and not legacy:
            raise ValueError("Independent motions do not have direction overrides")
        read = editable_draft if editing or direction not in directions else draft
        value = read({**common, "direction": direction, **override})
        if value["view_id"]:
            checked_reference(p, value["view_id"])
        layer, raw, full = authored_layer(override, value["prompt"], source_common.get("prompt_mode", "studio"), direction=directional)
        fields = {key: value[key] for key in ("seed", "view_id") if key in override}
        if layer:
            fields["prompt_layer"] = layer
        if raw:
            fields["legacy_prompt"] = raw
        if directional and full:
            fields["legacy_full_body"] = True
        if fields:
            cleaned[direction] = fields
    view_id = data.get("view_id", "")
    if not directional and legacy:
        selected = cleaned.get(directions[0], {}) if directions else {}
        shared_layer = {**shared_layer, **selected.get("prompt_layer", {})}
        archived = selected.get("legacy_prompt", archived)
        view_id = selected.get("view_id") or source_common.get("view_id") or view_id
        if "seed" in selected:
            common["seed"] = selected["seed"]
        cleaned = {}
    if not isinstance(view_id, str) or (directional and view_id):
        raise ValueError("Invalid independent motion reference")
    if view_id:
        checked_reference(p, view_id)
    use_identity = data.get("use_identity", True)
    if type(use_identity) is not bool:
        raise ValueError("Invalid global design reference option")
    result = dict(id=assert_id(data["id"]), name=name.strip(), directions=directions, common=common,
                  loop=loop, overrides=cleaned, use_identity=use_identity,
                  view_id=view_id, prompt_layer=prompt_layer(shared_layer))
    if source := motion_source(p, data.get("motion_source"), directional, editing):
        result["motion_source"] = source
    if archived:
        result["legacy_prompt"] = archived
    if directional and whole:
        result["legacy_full_body"] = True
    return result


def motion_source(p, value, directional, editing):
    """Text cards carry no source. A source pointing at a removed reference falls back to text while editing."""
    refs = {row["id"] for row in reference_motion.entries(p)}
    if editing and isinstance(value, dict) and value.get("ref") not in refs:
        return None
    source = reference_motion.source(value, refs)
    if source and directional:
        raise ValueError("Walk and run cards keep the text motion source")
    return source


def lift_character_parts(global_layer, nodes):
    """Move project-wide parts other than the character traits onto each card.

    The character layer now only holds traits. A part moves onto a card only
    where the card has not written it, so every final prompt stays identical.
    Returns None when nothing moves or a card would exceed its size limit.
    """
    extra = {key: text for key, text in global_layer.items() if key != "retention_analysis"}
    if not extra:
        return None
    lifted = []
    for row in nodes:
        layer = {**{k: v for k, v in extra.items() if k not in row["prompt_layer"]}, **row["prompt_layer"]}
        if sum(map(len, layer.values())) > MAX_LAYER:
            return None
        lifted.append({**row, "prompt_layer": layer})
    return {k: v for k, v in global_layer.items() if k == "retention_analysis"}, lifted


def prompt_context(action, direction, global_layer):
    common = action["common"]
    override = action["overrides"].get(direction, {}) if common["action"] in DIRECTIONAL_ACTIONS else {}
    delta = override.get("prompt_layer", {})
    layers = (("global", global_layer), ("action", action["prompt_layer"]), ("direction", delta))
    whole = (override if delta.get("detailed_description") else action).get("legacy_full_body", False)
    parts = prompts.motion_parts(common["action"], direction, layers=layers, default_direction_detail=not whole)
    return override, parts, {key: text for _, layer in layers for key, text in layer.items()}, whole


def prepare_node_take(p, action, direction, context):
    """Freeze one take's prompt using the same inputs for live preview and admission."""
    override, parts, authored, whole = context
    common = action["common"]
    if override.get("legacy_prompt") or action.get("legacy_prompt"):
        raise Notice("prompt.legacyBlocked", "Review the archived prompt before starting a new generation")
    if not action["name"]:
        raise Notice("error.actionName", "Give the motion a name of at most 80 characters")
    identity = (common["identity_id"] or p.get("identity")) if action["use_identity"] else ""
    inputs = {}
    if source := action.get("motion_source"):
        # The reference caps the length at what it covers; the card may ask for less (long takes need more VRAM).
        # Reference video generation also needs its turbo sampling.
        inputs, frames = reference_motion.take_inputs(p, source, direction)
        common = {**common, "frames": min(common["frames"], frames)}
        if source["kind"] == "video":
            if not identity:
                raise Notice("motionRef.videoNeedsDesign", "Reference video generation needs the character design reference")
            common.update(REF2VA_SAMPLING)
    spec = compile_take(p, {**common, "seed": override.get("seed") or common["seed"],
                           "view_id": override.get("view_id", action["view_id"]),
                           "prompt": authored.get("detailed_description", ""),
                           "direction": direction, "identity_id": identity or "",
                           "name": action["name"], "action_id": action["id"], "loop": action["loop"]})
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
    spec.update(inputs)
    spec["prompt_fields"] = authored
    spec["prompt_version"] = prompts.PROMPT_VERSION
    if whole:
        spec["legacy_full_body"] = True
    spec["final_prompt"] = render_prompt(spec, parts)
    return spec


def render_prompt(spec, parts):
    settings = spec["settings"]
    return prompts.motion_prompt(spec["action"], spec["direction"], spec["background"],
                                 frames=settings["frames"], anchor_end=settings.get("anchor_end", True),
                                 with_identity=bool(spec.get("identity_reference")), parts=parts,
                                 motion_video=bool(spec.get("reference_video")))


def preview_node(p, data, direction, global_layer):
    action = node(p, data, editing=True)
    if direction not in runtime.DIRECTIONS or (action["directions"] and direction not in action["directions"]):
        raise ValueError("Choose a selected direction to preview")
    context = prompt_context(action, direction, global_layer)
    result = {"parts": context[1]}
    try:
        # Generating raw footage uses the same prompt and background. Auto
        # processing can separately reject a manually forced color key.
        action["common"]["auto_pixels"] = False
        spec = prepare_node_take(p, action, direction, context)
    except ValueError as error:
        result["issue"] = {"key": getattr(error, "key", "prompt.previewInvalid"), "detail": str(error)[:650]}
    else:
        result.update(prompt=spec["final_prompt"], background=spec["background"], seed=spec["seed"],
                      with_identity=bool(spec.get("identity_reference")))
    return result


def compile_node(p, action, *, pixel_options=None, global_layer=None):
    if "prompt_layer" not in action:
        action = node(p, action)
    if global_layer is None:
        global_layer = p.get("global_prompt")
    takes = [prepare_node_take(p, action, d, prompt_context(action, d, global_layer)) for d in action["directions"]]
    common = action["common"]
    bounds, keep_size, fitted = {}, [], set()
    for direction, id in p.get("masters").items():
        master = p.artifact(id, "image")
        override_id = (action["overrides"].get(direction, {}).get("view_id") if common["action"] in DIRECTIONAL_ACTIONS
                       else action["view_id"] if direction in action["directions"] else "")
        view = checked_reference(p, override_id or master["provenance"].get("source")) or master
        if p.artifact(view["id"], "image").get("fit") == "canvas":
            fitted.add(direction)
        path = core.contained(p.root, view["path"])
        if not path.is_file() or core.digest(path) != view["sha256"]:
            # Every direction feeds the shared layout, so one edited file blocks all of them.
            raise Notice("error.actionReferenceChanged" if override_id else "error.directionReferenceChanged",
                         f"The recorded {direction} reference has changed: {view['path']}",
                         {"direction": direction})
        with pixels.read_png(path) as image:
            if box := reference.subject_bounds(image):
                bounds[direction] = box
                if direction not in fitted:
                    keep_size.append(box)
    layout = reference.shared_motion_layout(bounds.values(), common["width"], common["height"],
                                            upscale=common["allow_upscale"], keep_size=keep_size)
    for spec in takes:
        direction = spec["direction"]
        if direction in fitted:
            spec["reference_fit"] = "canvas"
        if direction in bounds:
            spec["reference_layout"] = {**layout, "source_bounds": bounds[direction]}
        elif direction in fitted:
            # Without a cut-out figure there is no layout; the whole picture is enlarged instead.
            spec["settings"]["allow_upscale"] = True
        if spec["auto_pixels"]:
            spec["pixel_options"] = pixel_options if pixel_options is not None else pixels.options_from_draft(
                "toonout", {}, loop=action["loop"])
    return takes


def editor_image(p, reference, name):
    if not reference:
        return ""
    images = p.items("image")
    existing = next((img for img in images if img["path"] == reference["path"] and img["sha256"] == reference["sha256"]), None)
    if existing:
        if existing["id"] in p.hidden()["image"]:
            p.hide("image", [existing["id"]], False)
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
    # Only a picture the project does not use now is pinned, so the new motion follows later changes of the references.
    images = {row["id"]: row for row in p.items("image")}
    sent, design = spec.get("generation_reference", spec["master"]), spec.get("identity_reference")
    current = references.original(images, p.get("masters").get(direction))
    view = "" if current and current["sha256"] == sent["sha256"] else editor_image(p, sent, direction + " · H3 source")
    current = images.get(p.get("identity"))
    identity = "" if design and current and current["sha256"] == design["sha256"] else editor_image(
        p, design, "Character design for H3")
    edit = draft(dict(**spec["settings"], action=action, direction=direction, prompt_mode=mode,
                      seed=spec["seed"], background=background, view_id=view, identity_id=identity,
                      auto_pixels=spec.get("auto_pixels", True)))
    edit["prompt"] = prompt
    authored = dict(spec.get("prompt_fields", {}))
    whole = spec.get("legacy_full_body", False)
    if "prompt_fields" not in spec and spec.get("prompt_mode", "studio") == "studio" and spec["prompt"].strip():
        authored["detailed_description"] = spec["prompt"].strip()
        whole = action in DIRECTIONAL_ACTIONS
    project_layer = p.get("global_prompt")
    inherited = {key for key, value in authored.items() if project_layer.get(key) == value
                 and not (whole and key == "detailed_description")}
    authored = {key: value for key, value in authored.items() if key not in inherited}
    parts = prompts.motion_parts(action, direction, layers=(("global", project_layer), ("action", authored)),
                                 default_direction_detail=not whole)
    # A frozen prompt is editable only if this project can reproduce it
    # byte for byte using the recorded references and supported slots.
    raw = ""
    fits_layer = sum(len(value) for key, value in authored.items() if key != prompts.DIRECTION_DETAIL) <= MAX_LAYER
    if mode == "verbatim" and (not fits_layer or not background
            or render_prompt({**spec, "action": action, "background": background}, parts) != prompt):
        authored, raw = {}, prompt
        whole = False
    omitted = set(spec["settings"].get("extra_guide_frames", [])) | {row["frame"] for row in spec.get("poses", [])}
    if spec["settings"].get("mid_guide_frame", -1) != -1:
        omitted.add(spec["settings"]["mid_guide_frame"])
    detail = authored.pop(prompts.DIRECTION_DETAIL, "")
    return {"draft": edit, "prompt_layer": authored, "direction_detail": detail, "legacy_prompt": raw,
            "legacy_full_body": whole,
            "use_identity": bool(design), "own_references": bool(view or identity),
            "omitted_guides": len(omitted), "loop": spec.get("loop", True),
            "name": spec.get("name") or runtime.ACTIONS.get(action, spec["label"])}
