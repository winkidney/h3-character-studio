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

import numpy as np
from PIL import Image

from .. import core
from . import workspace_ops as ops
from .messages import Notice
from .pixels import finish_manifest, read_png

FIELDS = {"enabled": False, "speed": 1, "fps": 12}
LIMITS = {"speed": (.1, 4), "fps": (1, 60)}
MAX_STEPS = 1024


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


def steps(value, count):
    """A custom frame list: `[{index, duration}]`, durations in exact seconds at normal speed."""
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
    return rows


def settings(value):
    """Stored settings with every field present."""
    value = value or {}
    return {**FIELDS, **{key: value[key] for key in FIELDS if key in value},
            "overrides": value.get("overrides", {}), "edits": value.get("edits", {})}


def shared(value, *, groups=(), renders=None):
    """What a shared project carries, cleaned: overrides of `groups` (the part before the direction) and the frame
    lists of `renders`, a map of finished version id to frame count."""
    if value is not None and not isinstance(value, dict):
        raise ValueError("Invalid frame thinning settings")
    value, renders = settings(value), renders or {}
    return {**{key: field(key, value[key]) for key in FIELDS},
            "overrides": {group: {key: field(key, row) for key, row in own.items()}
                          for group, own in value["overrides"].items() if group.split("/")[0] in groups},
            "edits": {id: steps(row, renders[id]) for id, row in value["edits"].items() if id in renders}}


def set_global(p, changes):
    value = settings(p.get("cadence"))
    p.set("cadence", {**value, **{key: field(key, row) for key, row in changes.items()}})


def override(p, groups, changes):
    """Set fields for take groups; None, or the global value, makes a field follow the global setting again.
    `changes` None resets all of them."""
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
        value["overrides"].pop(group, None)
        if own:
            value["overrides"][group] = own
    p.set("cadence", value)


def edit(p, render, frames=None, source=None):
    """Give a finished version its own frame list, copy the one of version `source`, or remove it.
    A list is meant to be seen, so a clip for which the pass is off gets it turned on."""
    record, value = p.visible("render", render), settings(p.get("cadence"))
    if source is not None:
        if source not in value["edits"]:
            raise ValueError("That version has no custom frames")
        frames = value["edits"][source]
    if frames is None:
        value["edits"].pop(render, None)
    else:
        value["edits"][render] = steps(frames, record["frame_count"])
        group = ops.render_group(record, {record["source"]: p.artifact(record["source"], "source")}, p.get("action_nodes") or [])
        own = value["overrides"].get(group, {})
        if not {**value, **own}["enabled"]:
            value["overrides"][group] = {**own, "enabled": True}
    p.set("cadence", value)


def regroup(p, before):
    """Clips outlive the motion they came from; what was set for it stays with them, as its finishing recipe does."""
    value, after = settings(p.get("cadence")), p.get("action_nodes") or []
    gone = {row["id"] for row in before or []} - {row["id"] for row in after}
    held = {group: own for group, own in value["overrides"].items() if group.split("/")[0] in gone}
    if not held:
        return
    for source in p.items("source"):
        own = held.get(ops.take_group(source, before))
        if own:
            value["overrides"][ops.take_group(source, after)] = own
    value["overrides"] = {group: own for group, own in value["overrides"].items() if group not in held}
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


def resolve(render, group, value):
    """Everything about one finished version: its own fields, the values in force and, when on, the frames to play."""
    own, custom = value["overrides"].get(group, {}), value["edits"].get(render["id"])
    used = {key: own.get(key, value[key]) for key in FIELDS}
    row = {"group": group, **used, "own": own, "custom": len(custom) if custom else 0, "frames": None}
    if used["enabled"]:
        row["frames"] = timing(tuple(frame["duration"] for frame in render["variants"][0]["frames"]), used["fps"], used["speed"],
                               tuple((step["index"], step["duration"]) for step in custom) if custom else None)
    return row


def describe(snapshot):
    """Add `cadence` to a project snapshot and to each finished version in it, for the app and the command line."""
    value = snapshot["cadence"] = settings(snapshot.get("cadence"))
    sources = {row["id"]: row for row in snapshot["sources"]}
    groups = {}
    for render in snapshot["renders"]:
        render["cadence"] = resolve(render, ops.render_group(render, sources, snapshot["action_nodes"] or []), value)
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
        self.rows = {row["id"]: row["cadence"] for row in snapshot["renders"]}

    def summary(self, render):
        """The entry in `character.json`, or None when the clip is exported whole."""
        row = self.rows[render["id"]]
        return {"fps": None if row["custom"] else row["fps"], "speed": row["speed"], "custom_frames": bool(row["custom"]),
                "source_frames": render["frame_count"], "frames": len(row["frames"])} if row["enabled"] else None

    def variant(self, render, path, directory):
        """Write the thinned copy of the variant folder whose manifest is `path`; return the new manifest's path."""
        summary = self.summary(render)
        return write(Path(path), self.rows[render["id"]]["frames"], summary, Path(directory)) if summary else path


def write(path, rows, summary, directory):
    """Like `export_frames`, but a frame shown several times takes one place in the atlas."""
    manifest = json.loads(path.read_text(encoding="utf-8"))
    images = {}
    for index, *_ in rows:
        if index not in images:
            entry = manifest["frames"][index]
            file = core.contained(path.parent, entry["path"])
            if core.digest(file) != entry["sha256"]:
                raise Notice("error.exportFileChanged", "A finished frame or atlas changed on disk after processing; "
                             "process the clip again before exporting")
            images[index] = read_png(file).convert("RGBA")
    width, height = manifest["size"]
    columns = min(8, len(images))
    places = {index: ((i % columns) * (width + 2) + 1, (i // columns) * (height + 2) + 1) for i, index in enumerate(images)}
    atlas = Image.new("RGBA", (columns * (width + 2), -(-len(images) // columns) * (height + 2)))
    for index, place in places.items():
        atlas.paste(images[index], place)
    (directory / "frames").mkdir(parents=True)
    entries = []
    for i, (index, duration, pts, ms) in enumerate(rows):
        name = f"frames/{i:05}.png"
        (directory / name).write_bytes(core.canonical_png(images[index]))
        entries.append({**manifest["frames"][index], "path": name, "sha256": core.digest(directory / name),
                        "region": [*places[index], width, height], "duration_ms": ms, "duration": duration, "pts": pts})
    (directory / "atlas.png").write_bytes(core.canonical_png(atlas))
    first, *rest = (images[index] for index, *_ in rows)
    first.save(directory / "preview.webp", format="WEBP", save_all=True, append_images=rest, duration=[row[3] for row in rows],
               loop=0 if manifest["loop"] else 1, lossless=True, exact=True)
    core.write_json(directory / "animation.json", {**manifest, "atlas": "atlas.png", "frames": entries, "cadence": summary})
    finish_manifest(directory, [])
    return directory / "animation.json"
