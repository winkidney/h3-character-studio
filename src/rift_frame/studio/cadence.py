"""Fewer frames, held longer: the pass after palette post-processing that gives a clip its stepped pixel-art beat.

A project has global settings (off, 12 frames per second, normal speed). A take group (one row of the export card)
may override single fields, and a finished version may carry its own frame list instead of the sampled one. Finished
files never change: previews play the frame numbers and times worked out here, and export writes them (`Exporter`).
The pass only drops, repeats and reorders frames the clip has; it never draws one.
"""
from fractions import Fraction
from functools import lru_cache
from math import isqrt
from pathlib import Path
import json
import re
import shutil

import numpy as np
from PIL import Image

from .. import core
from . import workspace_ops as ops
from .messages import Notice
from .pixels import finish_manifest, read_png

FIELDS = {"enabled": False, "speed": 1, "fps": 12}
LIMITS = {"speed": (.1, 4), "fps": (1, 60)}
MAX_STEPS = 1024
PAINT_FILE = re.compile(r"[0-9a-f]{32}/\d{5}\.png")
DIGEST = re.compile(r"[0-9a-f]{64}")


# ---------------------------------------------------------------- settings

def field(name, value):
    if name == "enabled":
        if type(value) is not bool:
            raise ValueError("Turn frame thinning on or off")
        return value
    if name not in LIMITS:
        raise ValueError("Unknown frame thinning setting")
    low, high = LIMITS[name]
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low:g} and {high:g}")
    value = round(value, 2)
    return int(value) if value == int(value) else value


def steps(value, count, *, sizes=()):
    """A custom frame list: `[{index, duration}]`, durations in exact seconds at normal speed. With `sizes`, frames
    repaired in the timing editor keep `paint`: the picture that stands in for the frame at one size."""
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_STEPS:
        raise ValueError(f"Give 1–{MAX_STEPS} frames")
    rows = []
    for row in value:
        index, duration = row["index"], Fraction(str(row["duration"]))
        if type(index) is not int or not 0 <= index < count:
            raise ValueError(f"Frame numbers go from 0 to {count - 1}")
        if not Fraction(1, 1000) <= duration <= 60:
            raise ValueError("Frame durations must be 1 ms to 60 seconds")
        rows.append({"index": index, "duration": str(duration)})
        paint = row.get("paint") if sizes else None
        if paint:
            if not (paint["size"] in sizes and PAINT_FILE.fullmatch(paint["file"]) and DIGEST.fullmatch(paint["sha256"])
                    and isinstance(paint["colour"], str) and len(paint["colour"]) <= 80):
                raise ValueError("Invalid repaired frame")
            rows[-1]["paint"] = {key: paint[key] for key in ("size", "file", "sha256", "colour")}
    return rows


def settings(value):
    """Stored settings with every field present."""
    value = value or {}
    return {**FIELDS, **{key: value[key] for key in FIELDS if key in value},
            "overrides": value.get("overrides", {}), "edits": value.get("edits", {}),
            # Take groups that `store` switched on, with what they had before; not part of a shared project.
            "auto": value.get("auto", {})}


def shared(value, *, groups=(), renders=None):
    """What a shared project carries, cleaned: overrides of `groups` (the part before the direction) and the frame
    lists of `renders`, the finished versions that travel with it."""
    if value is not None and not isinstance(value, dict):
        raise ValueError("Invalid frame thinning settings")
    value, renders = settings(value), {row["id"]: row for row in renders or ()}
    return {**{key: field(key, value[key]) for key in FIELDS},
            "overrides": {group: {key: field(key, row) for key, row in own.items()}
                          for group, own in value["overrides"].items() if group.split("/")[0] in groups},
            "edits": {id: steps(row, renders[id]["frame_count"], sizes=[v["size"] for v in renders[id]["variants"]]) for id, row in value["edits"].items() if id in renders}}


def set_global(p, changes):
    changes = {key: field(key, row) for key, row in changes.items()}
    with p.lock:
        p.set("cadence", {**settings(p.get("cadence")), **changes})


def override(p, groups, changes):
    """Set fields for take groups; None, or the global value, makes a field follow the global setting again.
    `changes` None resets all of them."""
    with p.lock:
        known = {ops.take_group(row, p.get("action_nodes") or []) for row in p.items("source")}
        if not isinstance(groups, list) or not groups or not all(group in known for group in groups):
            raise ValueError("Choose animations of this project")
        value = settings(p.get("cadence"))
        for group in groups:
            own = {} if changes is None else dict(value["overrides"].get(group, {}))
            for key, row in (changes or {}).items():
                own.pop(key, None)
                if row is not None and field(key, row) != value[key]:
                    own[key] = field(key, row)
            if changes is None or "enabled" in changes:
                value["auto"].pop(group, None)
            put_override(value, group, own)
        p.set("cadence", value)


def put_override(value, group, own):
    value["overrides"].pop(group, None)
    if own:
        value["overrides"][group] = own


def edit(p, render, frames=None, source=None):
    """Give a finished version its own frame list, copy the one of version `source`, or remove it.
    A list is meant to be seen, so a clip for which the pass is off gets it turned on."""
    with p.lock:
        record, value = p.visible("render", render), settings(p.get("cadence"))
        if source is not None:
            if source not in value["edits"]:
                raise ValueError("That version has no custom frames")
            # Without its repaired pixels: they were drawn over the pictures of that version.
            frames = value["edits"][source]
        store(p, record, None if frames is None else steps(frames, record["frame_count"]))


def store(p, record, rows):
    """Callers hold `p.lock`: the app answers several requests at once, and each one rewrites all settings."""
    value, render = settings(p.get("cadence")), record["id"]
    if rows is not None:
        value["edits"][render] = rows
        group = ops.render_group(record, {record["source"]: p.artifact(record["source"], "source")}, p.get("action_nodes") or [])
        own = value["overrides"].get(group, {})
        if not {**value, **own}["enabled"]:
            value["auto"][group] = own.get("enabled")
            put_override(value, group, {**own, "enabled": True})
    else:
        value["edits"].pop(render, None)
        release(p, value)
    p.set("cadence", value)
    used, folder = {row["paint"]["file"].split("/")[0] for row in rows or () if "paint" in row}, paint_root(p, render)
    for old in folder.iterdir() if folder.is_dir() else ():
        if old.name not in used:
            shutil.rmtree(old, ignore_errors=True)


def release(p, value):
    """Switch the pass back for take groups that were only on for frame lists, once none of their versions has one."""
    if not value["auto"]:
        return
    sources, nodes = {row["id"]: row for row in p.items("source")}, p.get("action_nodes") or []
    held = {ops.render_group(row, sources, nodes) for row in p.items("render") if row["id"] in value["edits"]}
    for group in value["auto"].keys() - held:
        before, own = value["auto"].pop(group), dict(value["overrides"].get(group, {}))
        own.pop("enabled", None)
        put_override(value, group, own if before is None else {**own, "enabled": before})


def paint_root(p, render):
    """Repaired pictures live with the version, so deleting it removes them."""
    return p.owned("assets", render) / "cadence"


def painted_path(render, paint):
    return f"assets/{render}/cadence/{paint['file']}"


def painted_file(root, render, paint):
    file = core.contained(root, painted_path(render, paint))
    if not file.is_file() or core.digest(file) != paint["sha256"]:
        raise Notice("cadence.paintChanged", "A repaired frame is missing or changed on disk; edit the clip's frames again, "
                     "or clear its custom frames")
    return file


def colour(post):
    """Which palette post-processing a picture carries: repaired pixels were drawn on those colours."""
    return post.get("digest") or "" if post and post.get("enabled") else ""


def regroup(p, before):
    """Clips outlive the motion they came from; what was set for it stays with them, as its finishing recipe does."""
    with p.lock:
        value, after = settings(p.get("cadence")), p.get("action_nodes") or []
        gone = {row["id"] for row in before or []} - {row["id"] for row in after}
        held = {group: own for group, own in value["overrides"].items() if group.split("/")[0] in gone}
        if not held:
            return
        for source in p.items("source"):
            old, new = ops.take_group(source, before), ops.take_group(source, after)
            if held.get(old):
                value["overrides"][new] = held[old]
                if old in value["auto"]:
                    value["auto"][new] = value["auto"][old]
        for key in ("overrides", "auto"):
            value[key] = {group: row for group, row in value[key].items() if group not in held}
        p.set("cadence", value)


# ---------------------------------------------------------------- timing

@lru_cache(maxsize=4096)
def timing(durations, fps, speed, custom=None):
    """`((index, duration, pts, milliseconds), ...)` to play. `durations` are the clip's own, in exact seconds.

    The clip is read every 1/fps seconds and each reading stays that long, the last one until the clip ends; speed
    then stretches the result. A clip already that slow keeps its own frames and times."""
    if custom is not None:
        rows = [(index, Fraction(duration)) for index, duration in custom]
    else:
        own = [Fraction(duration) for duration in durations]
        step = 1 / Fraction(str(fps))
        if min(own) >= step:
            rows = list(enumerate(own))
        else:
            rows, index, end, total, at = [], 0, own[0], sum(own), Fraction(0)
            while at < total:
                while end <= at:
                    index += 1
                    end += own[index]
                held = min(step, total - at)
                if rows and rows[-1][0] == index:
                    rows[-1] = (index, rows[-1][1] + held)
                else:
                    rows.append((index, held))
                at += step
    out, at = [], Fraction(0)
    for index, duration in rows:
        duration /= Fraction(str(speed))
        # Rounded sums, not rounded parts, so the milliseconds never drift from the exact length.
        ms = round((at + duration) * 1000) - round(at * 1000)
        out.append((index, str(duration), str(at), max(1, ms)))
        at += duration
    return tuple(out)


def resolve(render, group, value, colours=""):
    """Everything about one finished version: its own fields, the values in force and, when on, the frames to play.
    A repaired frame carries a fifth item, `{size, path}` of the picture that replaces it."""
    own, custom = value["overrides"].get(group, {}), value["edits"].get(render["id"])
    used = {key: own.get(key, value[key]) for key in FIELDS}
    paints = [step["paint"] for step in custom or () if "paint" in step]
    row = {"group": group, **used, "own": own, "custom": len(custom) if custom else 0, "frames": None,
           "painted": {"size": paints[0]["size"], "frames": len({paint["file"] for paint in paints}),
                       "old_colours": any(paint["colour"] != colours for paint in paints)} if paints else None}
    if used["enabled"]:
        row["frames"] = timing(tuple(frame["duration"] for frame in render["variants"][0]["frames"]), used["fps"], used["speed"],
                               tuple((step["index"], step["duration"]) for step in custom) if custom else None)
        if paints:
            row["frames"] = tuple((*played, {"size": step["paint"]["size"], "path": painted_path(render["id"], step["paint"])})
                                  if "paint" in step else played for played, step in zip(row["frames"], custom, strict=True))
    return row


def resolved(p, render):
    snapshot = p.snapshot()
    describe(snapshot)
    return next(row["cadence"] for row in snapshot["renders"] if row["id"] == render)


def describe(snapshot):
    """Add `cadence` to a project snapshot and to each finished version in it, for the app and the command line."""
    value = snapshot["cadence"] = settings(snapshot.get("cadence"))
    del value["auto"]  # only `store` and `release` need it
    sources = {row["id"]: row for row in snapshot["sources"]}
    groups, colours = {}, colour(snapshot.get("postprocess"))
    for render in snapshot["renders"]:
        render["cadence"] = resolve(render, ops.render_group(render, sources, snapshot["action_nodes"] or []), value, colours)
        groups.setdefault(render["cadence"]["group"], []).append(render)
    for rows in groups.values():
        edited = [row for row in ops.newest_first(rows) if row["cadence"]["custom"]]
        for render in rows:
            # A new version starts without the frame list of an earlier one; the user may take it over.
            render["cadence"]["reuse"] = None if render["cadence"]["custom"] else next(
                (row["id"] for row in edited if row["frame_count"] == render["frame_count"]), None)


# ---------------------------------------------------------------- how much changes

def premultiplied(frame):
    rgba = np.asarray(frame).astype(np.int64)
    alpha = rgba[..., 3:]
    return np.concatenate([(rgba[..., :3] * alpha + 127) // 255, alpha], -1)


def difference(a, b, area):
    """Root mean square over the figure, in hundredths of a colour step. Integers only: the web editor
    (SG-06) has the same function, and tests/fixtures/cadence-cases.json keeps the numbers equal."""
    return isqrt(int(((a - b) ** 2).sum()) * 10000 // area)


def scores(frames, loop=True):
    """For each frame, the change from the frame before it, and the change left between its neighbours without it.
    None at the ends of a clip that does not loop."""
    flat = [premultiplied(frame) for frame in frames]
    count = len(flat)
    area = max(1, sum(int((frame[..., 3] > 0).sum()) for frame in flat) // count)
    rows = []
    for i in range(count):
        before = i - 1 if i or loop else None
        after = (i + 1) % count if i + 1 < count or loop else None
        rows.append({"frame": i, "change": None if before is None else difference(flat[before], flat[i], area),
                     "without": None if before is None or after is None else difference(flat[before], flat[after], area)})
    return rows


def score(p, args):
    render = p.visible("render", args["render"])
    size = args.get("size")
    variant = next((row for row in render["variants"] if size in (None, row["size"])), None)
    if variant is None:
        raise ValueError("This version has no such size")
    frames = [read_png(core.contained(p.root, row["path"])).convert("RGBA") for row in variant["frames"]]
    return {"size": variant["size"], "scores": scores(frames, render["options"].get("loop", True))}


# ---------------------------------------------------------------- export

class Exporter:
    """The hook for `Project.export(cadence=...)`."""

    def __init__(self, p):
        snapshot = p.snapshot()
        describe(snapshot)
        self.root, self.edits = p.root, snapshot["cadence"]["edits"]
        self.rows = {row["id"]: row["cadence"] for row in snapshot["renders"]}

    def summary(self, render):
        """The entry in `character.json`, or None when the clip is exported whole."""
        row = self.rows[render["id"]]
        return {"fps": None if row["custom"] else row["fps"], "speed": row["speed"], "custom_frames": bool(row["custom"]),
                **({"repaired": {"size": row["painted"]["size"], "frames": row["painted"]["frames"]}} if row["painted"] else {}),
                "source_frames": render["frame_count"], "frames": len(row["frames"])} if row["enabled"] else None

    def variant(self, render, path, directory, size=None):
        """Write the thinned copy of the variant folder whose manifest is `path`; return the new manifest's path.
        `size` None stands for the frames before pixel processing, which repaired pixels do not fit."""
        summary = self.summary(render)
        if not summary:
            return path
        paints = [step.get("paint") for step in self.edits.get(render["id"], ())]
        painted = {i: painted_file(self.root, render["id"], paint) for i, paint in enumerate(paints) if paint and paint["size"] == size}
        return write(Path(path), self.rows[render["id"]]["frames"], summary, Path(directory), painted)


def write(path, rows, summary, directory, painted):
    """Like `export_frames`, but a picture shown several times takes one place in the atlas. `painted` maps a step to
    the repaired picture it shows."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    images = {}
    keys = [str(painted[i]) if i in painted else row[0] for i, row in enumerate(rows)]
    for key, (index, *_) in zip(keys, rows, strict=True):
        if key in images:
            continue
        if isinstance(key, str):
            images[key] = read_png(Path(key)).convert("RGBA")
        else:
            entry = manifest["frames"][index]
            file = core.contained(path.parent, entry["path"])
            if core.digest(file) != entry["sha256"]:
                raise Notice("error.exportFileChanged", "A finished frame or atlas changed on disk after processing; "
                             "process the clip again before exporting")
            images[index] = read_png(file).convert("RGBA")
    width, height = manifest["size"]
    columns = min(8, len(images))
    places = {key: ((i % columns) * (width + 2) + 1, (i // columns) * (height + 2) + 1) for i, key in enumerate(images)}
    atlas = Image.new("RGBA", (columns * (width + 2), -(-len(images) // columns) * (height + 2)))
    for key, place in places.items():
        atlas.paste(images[key], place)
    (directory / "frames").mkdir(parents=True)
    entries = []
    for i, (key, (index, duration, pts, ms, *_)) in enumerate(zip(keys, rows, strict=True)):
        name = f"frames/{i:05}.png"
        (directory / name).write_bytes(core.canonical_png(images[key]))
        entries.append({**manifest["frames"][index], "path": name, "sha256": core.digest(directory / name),
                        "region": [*places[key], width, height], "duration_ms": ms, "duration": duration, "pts": pts})
    (directory / "atlas.png").write_bytes(core.canonical_png(atlas))
    first, *rest = (images[key] for key in keys)
    first.save(directory / "preview.webp", format="WEBP", save_all=True, append_images=rest, duration=[row[3] for row in rows],
               loop=0 if manifest["loop"] else 1, lossless=True, exact=True)
    core.write_json(directory / "animation.json", {**manifest, "atlas": "atlas.png", "frames": entries, "cadence": summary})
    finish_manifest(directory, [])
    return directory / "animation.json"
