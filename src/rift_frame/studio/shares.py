"""Portable Studio projects. A definition ZIP and optional result ZIP contain data, never a database or runnable graph."""
from contextlib import contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import zipfile

from PIL import Image

from .. import core
from ..motion_ref import fit
from . import cadence, canvas, install, motion, pixels, project, reference_motion, references, runtime
from . import postprocess
from .messages import Notice


SCHEMA = "h3studio.project-share"
VERSION = 1
MAX_ARCHIVE = 2 * 1024**3
PARTS = {"definition": "zip", "results": "zip", "preview": "webp"}
MAX_MEMBERS = 20_000
MAX_MANIFEST = 16 * 1024**2
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
DIGEST = re.compile(r"[a-f0-9]{64}")
EXAMPLE_COVER_DIRECTIONS = ("S", "SE", "SW")
PROJECT_FIELDS = ("name", "draft", "positions", "canvas_positions", "selected", "masters", "references",
                  "identity", "masters_by_design", "preset", "action_nodes", "global_prompt",
                  "saved_templates", "canvas_draft", "pixel_draft", "postprocess", "cadence")
IMAGE_ORIGIN = ("provider", "preset", "asset_role", "direction", "design", "source", "source_sha256", "framing")
SOURCE_ORIGIN = ("provider", "direction", "action", "action_id", "branch", "name", "loop", "background",
                 "derived_from", "tool", "master", "shared_recipe")
RECIPE_FIELDS = ("label", "name", "action", "direction", "seed", "background", "settings", "auto_pixels",
                 "pixel_options", "loop", "master", "generation_reference", "identity_reference",
                 "prompt_version", "prompt_fields", "legacy_full_body", "reference_layout", "poses")


def pick(data, fields):
    return {key: data[key] for key in fields if key in data}


def object_id(value):
    if not isinstance(value, str) or ID.fullmatch(value) is None:
        raise ValueError("Use a lowercase project library ID with letters, numbers and hyphens")
    return value


def revision(value):
    if type(value) is not int or not 1 <= value <= 1_000_000:
        raise ValueError("A share needs a positive revision")
    return value


def localized(value, limit, *, blank=False):
    if isinstance(value, str):
        value = {"en": value, "zh-CN": value}
    if not isinstance(value, dict) or set(value) != {"en", "zh-CN"} or any(
        not isinstance(v, str) or len(v.strip()) > limit or (not blank and not v.strip()) for v in value.values()
    ):
        raise ValueError("Invalid localized project library text")
    return {key: text.strip() for key, text in value.items()}


def credit(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError("Give the public author and license for this share")
    return value.strip()


def asset_name(value):
    """Only Studio-owned relative media paths are portable, with Windows-safe spelling."""
    if not isinstance(value, str) or len(value) > 450 or "\\" in value:
        raise ValueError("Invalid project media path")
    path = PurePosixPath(value)
    if (value != path.as_posix() or len(path.parts) < 3 or path.parts[0] not in ("assets", "runs")
            or any(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]*", p) is None or p.endswith(".")
                   or re.fullmatch(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", p.split(".")[0], re.I) for p in path.parts)
            or (path.suffix not in (".png", ".webp", *reference_motion.VIDEO_SUFFIXES)
                and path.name not in ("animation.json", "raw.json"))):
        raise ValueError("Invalid project media path")
    project.assert_id(path.parts[1])
    return value


def digest_value(value):
    if not isinstance(value, str) or DIGEST.fullmatch(value) is None:
        raise ValueError("Invalid project library checksum")
    return value


def media(root, name, expected=None):
    path = core.contained(root, asset_name(name))
    sha = core.digest(path)
    if expected is not None and sha != digest_value(expected):
        raise ValueError(f"Project media changed: {path.name}")
    return path, sha


def shared_image(row):
    if row.get("fit") not in (None, *references.FITS):
        raise ValueError("Invalid image fit")
    return {**pick(row, ("id", "label", "path", "size", "sha256", "fit")),
            "provenance": pick(row.get("provenance", {}), IMAGE_ORIGIN)}


def freeze_recipe(spec, prompt):
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Cannot share a generation without its recorded final prompt")
    result = pick(spec, RECIPE_FIELDS)
    for key in ("master", "generation_reference", "identity_reference"):
        if key in result:
            result[key] = shared_image(result[key])
    if result.get("poses"):
        result["poses"] = [pick(pose, ("frame", "path", "sha256")) for pose in result["poses"]]
    return {**result, "prompt": prompt, "final_prompt": prompt, "prompt_mode": "verbatim"}


def render_files(root, variant):
    manifest_path, sha = media(root, variant["manifest"], variant["sha256"])
    if manifest_path.stat().st_size > MAX_MANIFEST:
        raise ValueError("A sprite manifest is too large")
    manifest = install.read_json(manifest_path)
    base = PurePosixPath(variant["manifest"]).parent
    local = lambda name: (base / name).as_posix()  # noqa: E731
    rows = manifest["frames"]
    if (variant["atlas"] != local(manifest["atlas"]) or variant["preview"] != local("preview.webp")
            or [frame["path"] for frame in variant["frames"]] != [local(row["path"]) for row in rows]):
        raise ValueError("A render does not match its sprite manifest")
    return {variant["manifest"]: sha, variant["atlas"]: manifest["atlas_sha256"],
            variant["preview"]: manifest["preview_sha256"], **{local(row["path"]): row["sha256"] for row in rows}}


def definition_files(data):
    files = {row["path"]: row["sha256"] for row in data["images"]}
    for row in data.get("motions", ()):
        if row["clip"]:
            files[row["clip"]["path"]] = row["clip"]["sha256"]
        for item in (row.get("preview") or {}).values():
            files[item["path"]] = item["sha256"]
        if row["motion"]:
            files[row["motion"]["poses"]["path"]] = row["motion"]["poses"]["sha256"]
            for item in row["motion"]["previews"].values():
                files[item["path"]] = item["sha256"]
    return files


MOTION_FIELDS = ("id", "name", "view", "scope", "area", "start", "end", "speed", "subject_box", "probe", "approved")
MOTION_RECORD = ("id", "poses", "frames", "canvas", "window", "area", "issues", "issue_count", "scopes")


def shared_motions(store, snapshot, include_video):
    """Reference motions travel as their read poses. The source clip, often someone else's video, only on request."""
    def file(path):
        return {"path": path, "sha256": media(store.root, path)[1]}
    rows = []
    for row in snapshot.get("reference_motions", []):
        shared = {**pick(row, MOTION_FIELDS), "clip": None, "preview": None, "motion": None}
        if include_video and row["clip"]:
            shared["clip"] = pick(row["clip"], ("id", "path", "sha256"))
            shared["preview"] = {key: file(path) for key, path in (row["preview"] or {}).items()}
        if row["motion"]:
            record = store.artifact(row["motion"], "motion")
            shared["motion"] = {**pick(record, MOTION_RECORD),
                                "previews": {key: file(path) for key, path in record["previews"].items()}}
        rows.append(shared)
    return rows


def restore_motions(store, rows):
    entries = []
    for row in rows:
        entry = reference_motion.shared_entry(pick(row, MOTION_FIELDS))
        clip = row.get("clip")
        if clip:
            media(store.root, clip["path"], clip["sha256"])
            store.put("motion-clip", {**pick(clip, ("path", "sha256")), "label": entry["name"]}, project.assert_id(clip["id"]))
            entry["clip"] = pick(clip, ("id", "path", "sha256"))
            entry["preview"] = {key: item["path"] for key, item in (row.get("preview") or {}).items()}
        if row.get("motion"):
            record = row["motion"]
            media(store.root, record["poses"]["path"], record["poses"]["sha256"])
            poses = install.read_json(store.root / record["poses"]["path"])
            store.put("motion", {**pick(record, MOTION_RECORD), "reference_motion": entry["id"],
                                 "scopes": fit.usable_scopes(poses),
                                 "previews": {key: item["path"] for key, item in record["previews"].items()}},
                      project.assert_id(record["id"]))
            entry["motion"] = record["id"]
        entry["approved"] = entry["approved"] and bool(entry["motion"])
        entries.append(entry)
    if len(entries) > reference_motion.MAX_ENTRIES or len({row["id"] for row in entries}) != len(entries):
        raise ValueError("Invalid shared reference motions")
    store.set(reference_motion.KEY, entries)


def result_files(root, data):
    files = {}
    for source in data["sources"]:
        origin = source.get("provenance", {})
        for row in source["frames"]:
            files[row["path"]] = row["sha256"]
        if master := origin.get("master"):
            files[master["path"]] = master["sha256"]
        if recipe := origin.get("shared_recipe"):
            for key in ("master", "generation_reference", "identity_reference"):
                if row := recipe.get(key):
                    files[row["path"]] = row["sha256"]
            for row in recipe.get("poses", ()):
                files[row["path"]] = row["sha256"]
    for render in data["renders"]:
        for variant in render["variants"]:
            files.update(render_files(root, variant))
    for render, steps in (data.get("cadence") or {}).get("edits", {}).items():
        files.update({cadence.painted_path(render, row["paint"]): row["paint"]["sha256"] for row in steps if row.get("paint")})
    return files


def definition(snapshot, store=None, *, include_video=False):
    workspace = pick(snapshot, PROJECT_FIELDS)
    active = {node["id"] for node in workspace["action_nodes"]}
    draft = workspace["canvas_draft"]
    workspace["canvas_draft"] = {"recipes": {k: v for k, v in draft.get("recipes", {}).items() if k in active}}
    if "export_sizes" in draft:
        workspace["canvas_draft"]["export_sizes"] = draft["export_sizes"]
    if "export_options" in draft:
        workspace["canvas_draft"]["export_options"] = canvas.export_options(draft["export_options"])
    workspace["pixel_draft"] = {k: v for k, v in workspace["pixel_draft"].items() if k in active}
    if workspace.get("postprocess"):
        workspace["postprocess"] = postprocess.shared(workspace["postprocess"])
    workspace["cadence"] = cadence.shared(workspace.get("cadence"), groups=active)
    result = {"workspace": workspace, "images": [shared_image(row) for row in snapshot["images"]]}
    if store is not None and snapshot.get("reference_motions"):
        result["motions"] = shared_motions(store, snapshot, include_video)
    return result


def sample_result(store, snapshot, recipe_for):
    draft = snapshot["canvas_draft"]
    sources = {source["id"]: source for source in snapshot["sources"]}
    active = {node["id"]: node["common"]["action"] for node in snapshot["action_nodes"]}
    bound, explicit = draft.get("inputs", {}), set(draft.get("export_ids", ()))
    skipped = set(draft.get("export_skip", ()))
    chosen = {}
    # Same choice as export: the pinned finished version of each take group, else the newest.
    ordered = sorted(snapshot["renders"], key=lambda row: ((row.get("version") or {}).get("created", 0), row["id"]))
    for render in ordered:
        source = sources[render["source"]]
        action = source["provenance"].get("action_id")
        branch = action if action in active else source["provenance"].get("branch") or source["id"]
        key = branch, render["direction"] if active.get(action) in motion.DIRECTIONAL_ACTIONS else None
        if (branch if key[1] is None else f"{branch}/{key[1]}") in skipped:
            continue
        rank = render["id"] in explicit
        if key not in chosen or rank >= chosen[key][0]:
            chosen[key] = rank, render
    if not chosen:
        raise Notice("library.noResults", "Make a finished version before sharing an example")
    renders = [dict(row) for _, row in chosen.values()]
    included = {}

    def include(ident):
        if ident in included:
            return
        # A removed original still travels with a shown clip derived from it.
        row = sources.get(ident) or store.artifact(ident, "source")
        origin = pick(row.get("provenance", {}), SOURCE_ORIGIN)
        if origin.get("master"):
            origin["master"] = shared_image(origin["master"])
        if origin.get("tool"):
            origin["tool"] = pick(origin["tool"], ("name", "version"))
        included[ident] = {**pick(row, ("id", "size", "label", "direction", "mode", "frames", "version", "schema_version")),
                           "provenance": origin}
        if source := origin.get("derived_from"):
            try:
                include(source)
            except ValueError:
                if store.has(source):
                    raise
                del origin["derived_from"]  # the original was deleted; the clip has its own frames
        if recipe := recipe_for(store, row):
            origin["shared_recipe"] = recipe

    for row in renders:
        include(row["source"])
    draft = {**draft, "inputs": {k: v for k, v in bound.items() if v in included},
             "recipes": {k: v for k, v in draft.get("recipes", {}).items() if k in active or k in included},
             "export_ids": [row["id"] for row in renders if row["id"] in explicit]}
    return {"sources": list(included.values()), "renders": renders, "canvas_draft": draft,
            "cadence": cadence.shared(snapshot.get("cadence"), groups=take_owners(included.values(), active),
                                      renders=renders),
            "pixel_draft": {k: v for k, v in snapshot["pixel_draft"].items() if k in active or k in included}}


def take_owners(sources, actions):
    """What a take group of these clips can be named after: a motion, or the clip's own branch."""
    return {*actions, *(source["provenance"].get("branch") or source["id"] for source in sources)}


def descriptor(path):
    return {"size": path.stat().st_size, "sha256": core.digest(path)}


def write_part(dest, kind, payload, root, files, *, cancelled):
    if len(files) + 1 > MAX_MEMBERS:
        raise ValueError("Too many files in this project share")
    total = 0
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
        for name, sha in sorted(files.items()):
            install.check_stop(cancelled)
            path, _ = media(root, name, sha)
            total += path.stat().st_size
            if total > MAX_ARCHIVE:
                raise ValueError("The project share is too large")
            archive.write(path, name, compress_type=zipfile.ZIP_STORED if path.suffix == ".webp" else zipfile.ZIP_DEFLATED)
        body = json.dumps({"schema": SCHEMA, "version": VERSION, "kind": kind, "files": files, **payload},
                          ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(body) > MAX_MANIFEST or total + len(body) > MAX_ARCHIVE:
            raise ValueError("The project share is too large")
        archive.writestr("manifest.json", body)
    if dest.stat().st_size > MAX_ARCHIVE:
        raise ValueError("The compressed project share is too large")


def pack(store, stage, info, recipe_for, *, cancelled=lambda: False):
    """Write definition.zip, results.zip when asked and preview.webp into `stage`; return the records of those written."""
    example = info.get("example") is True
    snapshot = store.snapshot()
    if "export_options" in info:
        snapshot["canvas_draft"] = {**snapshot["canvas_draft"], "export_options": canvas.export_options(info["export_options"])}
    base = definition(snapshot, store, include_video=info.get("include_video") is True)
    result = sample_result(store, snapshot, recipe_for) if example else None
    stage = Path(stage)
    records = {}
    model = stage / "definition.zip"
    base_files = definition_files(base)
    write_part(model, "definition", base, store.root, base_files, cancelled=cancelled)
    records["definition"] = descriptor(model)
    cover = None
    if result:
        clips = stage / "results.zip"
        result["definition_sha256"] = records["definition"]["sha256"]
        files = result_files(store.root, result)
        if any(files.get(name, sha) != sha for name, sha in base_files.items()):
            raise ValueError("The example references different definition images")
        write_part(clips, "results", result, store.root, {k: v for k, v in files.items() if k not in base_files},
                   cancelled=cancelled)
        records["results"] = descriptor(clips)
        cover = next((render for direction in EXAMPLE_COVER_DIRECTIONS for render in result["renders"]
                      if render["direction"] == direction), None)
    preview = stage / "preview.webp"
    if cover:
        variant = cover["variants"][0]
        path, _ = media(store.root, variant["preview"], files[variant["preview"]])
        if path.stat().st_size > 8 * 1024**2:
            with Image.open(path) as image:
                image.convert("RGBA").save(preview, "WEBP", lossless=True)
        else:
            shutil.copyfile(path, preview)
    else:
        image_id = (snapshot["masters"].get("S") if example else
                    snapshot["identity"] or next(iter(snapshot["masters"].values()), None))
        if image_id:
            row = store.artifact(image_id, "image")
            with pixels.read_png(media(store.root, row["path"], row["sha256"])[0]) as image:
                image.thumbnail((384, 384), Image.Resampling.NEAREST)
                image.convert("RGBA").save(preview, "WEBP", lossless=True)
    if preview.exists():
        records["preview"] = descriptor(preview)
    return records


def export_share(store, folder, info, recipe_for, *, cancelled=lambda: False):
    ident, rev = object_id(info["id"]), revision(info["revision"])
    entry = {"id": ident, "revision": rev, "name": localized(info.get("name") or store.get("name"), 120),
             "summary": localized(info.get("summary", ""), 360, blank=True),
             "author": credit(info.get("author"), 120), "license": credit(info.get("license"), 120),
             "min_studio": install.RELEASE.lstrip("v")}
    folder = Path(folder).resolve(strict=True)
    dest = folder / f"{ident}-r{rev}.h3share.zip"
    if dest.exists():
        raise Notice("library.exists", "That share already exists. Choose a new revision or destination")
    with tempfile.TemporaryDirectory(prefix=".studio-share-", dir=folder) as temp:
        stage = Path(temp)
        entry.update(pack(store, stage, info, recipe_for, cancelled=cancelled))
        packed = stage / "share.zip"
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_STORED) as archive:
            archive.writestr("share.json", json.dumps({"schema": SCHEMA, "version": VERSION, "entry": entry},
                                                     ensure_ascii=False, allow_nan=False))
            for kind in PARTS:
                if kind in entry:
                    install.check_stop(cancelled)
                    archive.write(stage / f"{kind}.{PARTS[kind]}", f"{kind}.{PARTS[kind]}")
        install.check_stop(cancelled)
        with dest.open("xb") as target:
            try:
                with packed.open("rb") as src:
                    shutil.copyfileobj(src, target)
            except BaseException:
                target.close()
                dest.unlink(missing_ok=True)
                raise
    return str(dest)


def unpack_part(path, kind, dest, *, cancelled):
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        names = {row.filename: row for row in members}
        if (len(members) > MAX_MEMBERS or len({name.casefold() for name in names}) != len(members)
                or sum(row.file_size for row in members) > MAX_ARCHIVE or "manifest.json" not in names
                or names["manifest.json"].file_size > MAX_MANIFEST):
            raise ValueError("Invalid project share archive")
        data = json.loads(archive.read("manifest.json"))
        if (data.get("schema"), data.get("version"), data.get("kind")) != (SCHEMA, VERSION, kind):
            raise ValueError("Unsupported project share format")
        files = data["files"]
        if set(names) != {"manifest.json", *files}:
            raise ValueError("Unexpected files in the project share")
        for name, sha in files.items():
            install.check_stop(cancelled)
            target = dest / asset_name(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as src, target.open("xb") as output:
                shutil.copyfileobj(src, output)
            media(dest, name, sha)
    return data


def populate(store, definition_path, result_path=None, *, definition_sha=None, own=None, cancelled=lambda: False):
    """Build a fresh project from media and validated records. Do not import jobs or execute workflows.

    `own` is for a case the user saved from their own project: its pictures are their character, not a template's,
    except the `images` that project had taken from one, whose description `traits` still is."""
    base = unpack_part(definition_path, "definition", store.root, cancelled=cancelled)
    if base["files"] != definition_files(base):
        raise ValueError("The definition's images do not match its manifest")
    settings = pick(base["workspace"], PROJECT_FIELDS)
    for row in base["images"]:
        image = shared_image(row)
        with pixels.read_png(media(store.root, row["path"], row["sha256"])[0]) as read:
            if "size" in row and list(read.size) != row["size"]:
                raise ValueError("Project image dimensions changed")
        if own is None or row["id"] in own["images"]:
            image["provenance"]["template"] = True  # not the user's own; never shared on, see IMAGE_ORIGIN
        store.put("image", image, project.assert_id(row["id"]))
    known_images = {row["id"] for row in base["images"]}
    for value in (settings["identity"], settings["selected"], *settings["masters"].values(), *settings["references"]):
        if value is not None and value not in known_images:
            raise ValueError("A project reference is missing from the share")
    if set(settings["masters"]) - set(runtime.DIRECTIONS):
        raise ValueError("Unknown project direction")
    if settings.get("postprocess") is not None:
        settings["postprocess"] = postprocess.shared(settings["postprocess"])
    settings["cadence"] = cadence.shared(settings.get("cadence"), groups={row["id"] for row in settings["action_nodes"]})
    store.save_workspace(settings)
    # Before the cards: a card's motion source must find its reference to survive validation.
    restore_motions(store, base.get("motions", []))
    actions = [motion.node(store, row, editing=True) for row in settings["action_nodes"]]
    if len(actions) > 32 or len({row["id"] for row in actions}) != len(actions):
        raise ValueError("Invalid shared action cards")
    if result_path:
        result = unpack_part(result_path, "results", store.root, cancelled=cancelled)
        if result["definition_sha256"] != definition_sha:
            raise ValueError("The example belongs to a different template")
        files = result_files(store.root, result)
        if result["files"] != {k: v for k, v in files.items() if k not in base["files"]} or any(
            files.get(name, sha) != sha for name, sha in base["files"].items()
        ):
            raise ValueError("The example's media do not match its manifest")
        for source in result["sources"]:
            if source["direction"] not in runtime.DIRECTIONS or source["mode"] not in ("rgba", "toonout"):
                raise ValueError("Unknown shared source type")
            origin = pick(source.get("provenance", {}), SOURCE_ORIGIN)
            frames = source["frames"]
            timing = pixels.timeline(len(frames), durations=[row["duration"] for row in frames])
            if any(row["pts"] != time["pts"] for row, time in zip(frames, timing, strict=True)):
                raise ValueError("Invalid shared source timing")
            store.put("source", {**pick(source, ("label", "size", "direction", "mode", "frames", "schema_version")),
                                 "provenance": origin}, project.assert_id(source["id"]))
        for render in result["renders"]:
            source = store.artifact(render["source"], "source")
            pixels.validate_options(source, render["options"])
            pixels.validate_sizes([variant["size"] for variant in render["variants"]])
            store.put("render", pick(render, ("schema_version", "label", "direction", "source", "frame_count",
                                             "options", "variants", "finishing", "visual_approval")),
                      project.assert_id(render["id"]))
        settings["canvas_draft"], settings["pixel_draft"] = result["canvas_draft"], result["pixel_draft"]
        if "cadence" in result:
            store.set("cadence", cadence.shared(result["cadence"], groups=take_owners(result["sources"], {row["id"] for row in actions}),
                                                renders=result["renders"]))
    store.save_workspace({"action_nodes": actions, "global_prompt": motion.prompt_layer(settings["global_prompt"]),
                          "template_traits": settings["global_prompt"].get("retention_analysis") if own is None else own["traits"],
                          "canvas_draft": canvas.workspace(store, settings["canvas_draft"], actions),
                          "pixel_draft": settings["pixel_draft"]})


@contextmanager
def staged_project(target, *, locale, name):
    """Publish a constructed project only after its records and all media have been created."""
    target = Path(target)
    if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
        raise Notice("error.emptyFolder", "Choose an empty folder for a new Studio project")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".studio-create-", dir=target.parent) as temp:
        stage = Path(temp) / "project"
        stage.mkdir()
        store = project.Project(stage, create=True, name=name, locale=locale)
        try:
            yield store
        finally:
            store.close()
        if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
            raise Notice("error.emptyFolder", "The new project destination is no longer empty")
        if target.exists() and os.name == "nt":
            target.rmdir()
            try:
                stage.rename(target)
            except OSError:
                target.mkdir(exist_ok=True)
                raise
        else:
            stage.rename(target)
