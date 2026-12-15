"""Project side of palette post-processing: settings, source frames, previews, cached frames, export and profiles.

Finished renders are never rewritten. The canvas reads post-processed copies from `post-cache/` and export writes
post-processed variants into its own staging folder.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import uuid

import numpy as np
from PIL import Image

from ... import core
from .. import pixels
from ..aw.core import export_frames
from ..install import read_json
from . import engine as pp

MAX_SAMPLES = 32
MAX_SPRITES = 24
PREVIEW_BATCHES = 4
MEMBER_TOP = 48
SHADE_STEP = 0.025  # OKLab cell of one shade in the mapping view, about ΔE 2.5
PROFILE_ID = re.compile(r"u-[0-9a-f]{16}")
BATCH = re.compile(r"r-[0-9a-f]{32}")
PREVIEW_NAME = re.compile(r"\d{1,3}-(post|diff)\.png")
_lock = threading.Lock()
_writes = threading.Lock()  # settings writes compare and set under this lock
_palettes = {}
_mappers = {}
_building = {}  # basis -> lock, so parallel reads of one project extract its palette once
_previews = {}  # project root -> newest preview generation


class NotAFrame(ValueError):
    """The path is not a finished sprite frame: a caller error, not a post-processing failure."""


class Superseded(ValueError):
    """A newer preview of the same project started; this one stopped early."""


def defaults():
    return {"enabled": False, "profile": pp.auto_profile(), "profile_id": "auto", "samples": [], "palette": None,
            "digest": None, "output": None}


def settings(p):
    value = p.get("postprocess")
    if not isinstance(value, dict):
        return defaults()
    return {**defaults(), **value}


def clean(p, value):
    """Validate settings sent by the UI; the palette is always recomputed here, never trusted."""
    if not isinstance(value, dict):
        raise ValueError("Invalid post-processing settings")
    if type(value.get("enabled", False)) is not bool:
        raise ValueError("Post-processing must be on or off")
    profile_id = value.get("profile_id")
    if profile_id is not None and (not isinstance(profile_id, str) or len(profile_id) > 40):
        raise ValueError("Invalid post-processing profile")
    samples = value.get("samples", [])
    if not isinstance(samples, list) or len(samples) > MAX_SAMPLES:
        raise ValueError(f"Choose at most {MAX_SAMPLES} palette samples")
    for path in samples:
        p.asset_path(path)
    return {"enabled": value.get("enabled", False), "profile": pp.normalize(value.get("profile", pp.auto_profile())),
            "profile_id": profile_id, "samples": list(dict.fromkeys(samples)), "palette": None, "digest": None,
            "output": None}


# ---------------------------------------------------------------- samples

def default_samples(p):
    """The selected design's direction masters; without masters (imported clips only), each clip's first frame."""
    out = []
    for id in p.get("masters").values():
        try:
            out.append(p.artifact(id, "image")["path"])
        except ValueError:
            continue
    if not out:
        out = [source["frames"][0]["path"] for source in p.items("source") if source.get("frames")][-8:]
    return out


def frame_rows(render, size=None):
    variants = render.get("variants") or []
    variant = next((v for v in variants if v["size"] == size), None) if size else None
    variant = variant or next((v for v in variants if v["size"] == 128), None) or (variants[0] if variants else None)
    return variant


def sprite_paths(p):
    """A few finished sprite frames per clip: accents that only show at sprite size are looked for there."""
    paths = []
    for render in reversed(p.items("render")):
        variant = frame_rows(render)
        if not variant or not variant["frames"]:
            continue
        frames = variant["frames"]
        for row in dict.fromkeys((frames[0]["path"], frames[len(frames) // 2]["path"])):
            paths.append(row)
        if len(paths) >= MAX_SPRITES:
            break
    return paths[:MAX_SPRITES]


def read_rgba(p, path):
    return np.asarray(pixels.read_png(core.contained(p.root, path)).convert("RGBA"))


def _file_key(p, paths):
    rows = []
    for path in paths:
        stat = core.contained(p.root, path).stat()
        rows.append([path, stat.st_size, stat.st_mtime_ns])
    return rows


def basis(p, value):
    """Everything the resolved palette depends on."""
    profile = value["profile"]
    samples = value["samples"] or default_samples(p)
    sprites = sprite_paths(p)
    body = {"v": pp.VERSION, "palette": profile["palette"],
            "mapping": {k: profile["mapping"][k] for k in ("lightness_weight", "outline_lightness", "merge_threshold",
                                                                  "accent_radius")},
            "samples": _file_key(p, samples), "sprites": _file_key(p, sprites)}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(), samples, sprites


def resolve(p, value):
    """Palette state for these settings, from memory when nothing it depends on changed."""
    key, samples, sprites = basis(p, value)
    with _lock:
        hit = _palettes.get(key)
    if hit:
        return hit
    if not samples:
        raise ValueError("Approve a direction master or choose palette samples first")
    with _lock:
        gate = _building.setdefault(key, threading.Lock())
    with gate:
        try:
            with _lock:
                hit = _palettes.get(key)
            return hit or _extract(p, value, key, samples, sprites)
        finally:
            with _lock:
                _building.pop(key, None)


def _extract(p, value, key, samples, sprites):
    state = pp.extract([read_rgba(p, path) for path in samples], value["profile"],
                       sprites=[read_rgba(p, path) for path in sprites] or None)
    for accent in state["accents"]:
        where = accent.get("where")
        if where:
            group = samples if where["set"] == "samples" else sprites
            accent["where"] = {"path": group[where["frame"]], "x": where["x"], "y": where["y"]}
    state["basis"] = key
    with _lock:
        if len(_palettes) > 16:
            _palettes.clear()
        _palettes[key] = state
    return state


def mapper(value, palette):
    # The whole palette entry list matters (accent flags decide protection), not only the colour digest.
    key = hashlib.sha256(json.dumps([palette["sha256"], palette["colors"], value["profile"]], sort_keys=True)
                         .encode()).hexdigest()
    with _lock:
        hit = _mappers.get(key)
    if hit is None:
        hit = pp.Mapper(value["profile"], palette)
        with _lock:
            if len(_mappers) > 16:
                _mappers.clear()
            _mappers[key] = hit
    return hit


def shared(value):
    """Settings carried by a shared project: samples and the resolved palette are rebuilt on the receiving side."""
    if not isinstance(value, dict) or type(value.get("enabled", False)) is not bool:
        raise ValueError("Invalid post-processing settings")
    profile_id = value.get("profile_id")
    return {**defaults(), "enabled": value.get("enabled", False), "profile": pp.normalize(value.get("profile", {})),
            "profile_id": profile_id if isinstance(profile_id, str) and len(profile_id) <= 40 else None}


def ready(p):
    """Saved settings with a resolved palette. A shared project arrives without one and resolves it on first use.
    That can happen in a background read (`post.asset`) while the user saves new settings, so the resolved palette
    is only written if the settings are still the ones it was resolved for."""
    value = settings(p)
    if value["enabled"] and not value["palette"]:
        value = save(p, value, expect=value)
    return value


def save(p, value, expect=None):
    """Persist cleaned settings with their resolved palette and output digest. With `expect`, write only while the
    stored settings still equal it (otherwise return what is stored now)."""
    value = clean(p, value)
    try:
        palette = resolve(p, value)
    except (ValueError, OSError):
        if value["enabled"]:
            raise
        palette = None  # turning it off must always work; the palette is rebuilt when it is turned on again
    value["palette"] = palette
    m = mapper(value, palette) if palette else None
    value["digest"], value["output"] = (m.digest, m.used) if m else (None, None)
    with _writes:
        if expect is not None and settings(p) != expect:
            return settings(p)
        p.set("postprocess", value)
        prune_cache(p, value["digest"] if value["enabled"] else None)
    return value


def state(p, value=None):
    """Settings plus everything the dialog shows. `value` previews unsaved settings."""
    current = settings(p) if value is None else clean(p, value)
    out = {"settings": current, "default_samples": default_samples(p), "sprites": sprite_paths(p)}
    try:
        palette = resolve(p, current)
    except (ValueError, OSError) as error:  # a missing or unreadable sample must not lock the dialog
        out["palette"], out["issue"] = None, str(error)
        return out
    m = mapper(current, palette)
    out["palette"], out["digest"], out["output"] = palette, m.digest, m.used
    return out


# ---------------------------------------------------------------- source frames

def render_inputs(p, render):
    """Original-resolution frames the sprites were sampled from, and the crop; None when they cannot be found
    or the pixel step moved pixels after sampling (then only the palette mapping runs)."""
    options = render.get("options") or {}
    if any(key in options for key in ("foot_contact", "tail_sway", "motion_regions")):
        return None
    try:
        source = p.artifact(render["source"], "source")
        crop = pixels.validate_options(source, options)[0]
    except (KeyError, ValueError):
        return None
    paths = render.get("inputs")
    if not paths:
        run = p.root / "runs" / render["id"]
        for name in ("edge-repair/repaired.json", "foreground/recovered.json"):
            if (run / name).is_file():
                paths = [row["path"] for row in read_json(run / name)["frames"]]
                break
        else:
            if source["mode"] == "rgba":
                paths = [row["path"] for row in source["frames"]]
            else:
                limit = options.get("max_edge_fit_error")
                found = [r for r in p.items("recovery") if r.get("source") == source["id"]
                         and r.get("max_edge_fit_error") == limit]
                paths = [row["path"] for row in found[-1]["frames"]] if found else None
    if not paths or len(paths) != len(source["frames"]):
        return None
    try:
        files = [core.contained(p.root, path) for path in paths]
    except ValueError:
        return None
    if not all(path.is_file() for path in files):
        return None
    return {"paths": files, "crop": tuple(crop)}


def apply_rows(p, render, rows, m, *, inputs=None, cache=None, stop=None):
    """Post-process sprite frame rows; returns (frames, changed masks). `cache` keeps the source index maps
    between calls (export reuses them for every size); `stop()` true ends early with Superseded."""
    if inputs is None:
        inputs = render_inputs(p, render)
    out, masks = [], []
    keep = cache is not None
    cache = {} if cache is None else cache
    for i, row in enumerate(rows):
        if stop and stop():
            raise Superseded("A newer preview replaced this one")
        frame = read_rgba(p, row["path"])
        if row.get("sha256") and hashlib.sha256(core.contained(p.root, row["path"]).read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("Export frame was modified")
        sidx = None
        if inputs and m.protects():
            index = row.get("source_index", i)
            if 0 <= index < len(inputs["paths"]):
                if index not in cache:
                    if not keep:
                        cache.clear()  # frames come in order; one source frame is enough
                    source = np.asarray(pixels.read_png(inputs["paths"][index]).convert("RGBA"))
                    cache[index] = m.source_index(source, inputs["crop"])
                sidx = cache[index]
        result, changed = m.apply(frame, sidx=sidx)
        out.append(result)
        masks.append(changed)
    return out, masks


# ---------------------------------------------------------------- canvas frames

def _render_for(p, path):
    parts = Path(path).parts
    if len(parts) < 5 or parts[0] != "runs" or not path.endswith(".png"):
        raise NotAFrame("Only finished sprite frames can be post-processed")
    try:
        render = p.artifact(parts[1], "render")
    except ValueError:  # e.g. a version deleted while its frame was still being asked for
        raise NotAFrame("This finished version is not in the project") from None
    for variant in render["variants"]:
        for row in variant["frames"]:
            if row["path"] == path:
                return render, variant, row
    raise NotAFrame("Only finished sprite frames can be post-processed")


def cached_frame(p, path):
    """Path of the post-processed copy of one finished sprite frame (built on first use)."""
    value = ready(p)  # raises when the palette cannot be resolved; `Tool.frame` then shows the finished frame
    if not value["enabled"]:
        return p.asset_path(path)
    render, variant, row = _render_for(p, path)
    m = mapper(value, value["palette"])
    target = p.root / "post-cache" / m.digest / render["id"] / str(variant["size"]) / Path(path).name
    if not target.is_file():
        [frame], _ = apply_rows(p, render, [row], m)
        for attempt in range(2):
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as stream:
                    Image.fromarray(frame, "RGBA").save(stream, format="PNG")
                os.replace(stream.name, target)
                break
            except FileNotFoundError:  # a settings change pruned the folder mid-write; the next request rebuilds it
                if attempt:
                    raise
    return str(target)


def prune_cache(p, keep):
    root = p.root / "post-cache"
    if root.is_dir():
        for child in root.iterdir():
            if child.name != keep and not child.is_symlink():
                shutil.rmtree(child, ignore_errors=True)


# ---------------------------------------------------------------- dialog previews

def _diff(original, result, changed):
    """Grey original with recoloured pixels in pink and restored accents in cyan."""
    grey = original[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114])
    out = np.zeros_like(original)
    out[..., :3] = (grey * 0.45 + 120)[..., None].astype(np.uint8)
    out[..., 3] = original[..., 3]
    moved = (np.abs(original[..., :3].astype(int) - result[..., :3]).sum(-1) > 0) & (original[..., 3] > 0)
    out[moved, :3] = (255, 60, 170)
    out[changed, :3] = (40, 220, 240)
    return out


def _highlight(original, result, spec):
    """Dimmed frame with the asked pixels bright: `from`/`range` picks original colours in a rule's range,
    `output` picks the pixels that end up as one palette colour (shown in their final colour)."""
    if spec.get("output"):
        base = result
        hit = np.all(result[..., :3] == pp.parse_hex(spec["output"]), -1) & (result[..., 3] > 0)
    else:
        base = original
        lab = pp.oklab(original[..., :3].reshape(-1, 3)).reshape(original.shape[:2] + (3,))
        target = pp.oklab(np.array([pp.parse_hex(spec["from"])]))[0]
        rng = pp._number(spec.get("range", 0), pp.RULE_RANGE, "range")
        hit = (pp.delta(lab, target) <= rng) & (original[..., 3] > 0)
    out = base.copy()
    out[..., :3] = (out[..., :3] * 0.3 + 40).astype(np.uint8)
    out[hit, :3] = base[hit, :3]
    out[hit & ~np.roll(hit, 1, 0)] = (255, 230, 0, 255)
    return out, int(hit.sum())


def members(m, originals, top=MEMBER_TOP):
    """For each output colour, the clip's source colours that map to it, as shades: source colours within about
    ΔE 2.5 form one shade, shown by its most used colour (`[rgb, share, colours]`, largest first). Pixels restored
    by accent protection are not counted: this is the colour mapping itself."""
    solid = [o[..., :3][o[..., 3] > 0] for o in originals]
    pixels_ = np.concatenate(solid) if solid else np.zeros((0, 3), np.uint8)
    if not len(pixels_):
        return {}
    uniq, counts = np.unique(pp.keys(pixels_), return_counts=True)
    rgb = pp.unkey(uniq)
    out = m.index(rgb)
    lab = pp.oklab(rgb)
    cell = np.round(lab / SHADE_STEP).astype(np.int64)
    total = float(counts.sum())
    result = {}
    for o in np.unique(out):
        sel = np.flatnonzero(out == o)
        _, shade = np.unique(cell[sel], axis=0, return_inverse=True)
        shade = shade.ravel()
        weight = np.bincount(shade, weights=counts[sel])
        lead = {}
        for j, s in zip(sel[np.argsort(-counts[sel], kind="stable")], shade[np.argsort(-counts[sel], kind="stable")]):
            lead.setdefault(int(s), j)  # the most used colour stands for its shade
        size = np.bincount(shade)
        # A remap of a shade needs a range that reaches all its colours from the one that stands for it.
        spread = np.zeros(len(weight))
        np.maximum.at(spread, shade, pp.delta(lab[sel], lab[[lead[int(s)] for s in shade]]))
        order = np.argsort(-weight, kind="stable")
        result[m.output[o]] = {"colors": int(len(sel)), "shades": int(len(weight)),
                               "share": round(float(counts[sel].sum()) / total, 5),
                               "top": [[pp.hexc(rgb[lead[int(s)]]), round(float(weight[s]) / total, 5), int(size[s]),
                                        float(min(pp.RULE_RANGE[1], max(1.0, np.ceil(spread[s] * 2 + 0.01) / 2)))]
                                       for s in order[:top]]}
    return result


def preview(p, home, args):
    """Post-process one clip with unsaved settings into a scratch folder; returns file names per frame."""
    value = clean(p, args.get("settings"))
    render = p.artifact(args.get("render"), "render")
    variant = frame_rows(render, args.get("size"))
    if not variant:
        raise ValueError("This version has no sprite frames")
    # Slider drags start previews faster than they finish: only the newest one per project keeps going. The
    # generation is taken on arrival, so an older request still extracting its palette cannot outrank a newer one.
    key = str(p.root)
    with _lock:
        generation = _previews[key] = _previews.get(key, 0) + 1
    stop = lambda: _previews.get(key) != generation  # noqa: E731
    palette = resolve(p, value)
    if stop():
        raise Superseded("A newer preview replaced this one")
    m = mapper(value, palette)
    rows = variant["frames"]
    inputs = render_inputs(p, render)
    frames, masks = apply_rows(p, render, rows, m, inputs=inputs, stop=stop)
    root = Path(home) / "post-preview"
    root.mkdir(parents=True, exist_ok=True)
    batch = "r-" + uuid.uuid4().hex
    folder = root / batch
    folder.mkdir()
    spec = args.get("highlight")
    names, counts, originals = [], [], []
    for i, (row, frame, changed) in enumerate(zip(rows, frames, masks)):
        original = read_rgba(p, row["path"])
        originals.append(original)
        Image.fromarray(frame, "RGBA").save(folder / f"{i}-post.png")
        if isinstance(spec, dict) and (spec.get("from") or spec.get("output")):
            marked, count = _highlight(original, frame, spec)
            counts.append(count)
        else:
            marked = _diff(original, frame, changed)
        Image.fromarray(marked, "RGBA").save(folder / f"{i}-diff.png")
        names.append({"original": row["path"], "post": f"{i}-post.png", "diff": f"{i}-diff.png",
                      "changed": int(changed.sum())})
    batches = sorted((d for d in root.iterdir() if d.is_dir() and BATCH.fullmatch(d.name)), key=lambda d: d.stat().st_mtime)
    for old in batches[:-PREVIEW_BATCHES]:
        shutil.rmtree(old, ignore_errors=True)
    return {"batch": batch, "frames": names, "size": variant["size"], "protected": inputs is not None,
            "digest": m.digest, "output": m.used, "palette": palette, "highlighted": counts or None,
            "members": members(m, originals)}


def preview_file(home, batch, name):
    if not isinstance(batch, str) or not BATCH.fullmatch(batch) or not isinstance(name, str) or not PREVIEW_NAME.fullmatch(name):
        raise ValueError("Unknown post-processing preview")
    path = Path(home) / "post-preview" / batch / name
    if not path.is_file():
        raise ValueError("Unknown post-processing preview")
    return str(path)


def colours(p, args):
    """Unique colours of one clip's sprite frames, for the range list beside a rule slider."""
    render = p.artifact(args.get("render"), "render")
    variant = frame_rows(render, args.get("size"))
    if not variant:
        raise ValueError("This version has no sprite frames")
    return pp.colour_table([read_rgba(p, row["path"]) for row in variant["frames"]])


def pick(p, args):
    render = p.artifact(args.get("render"), "render")
    variant = frame_rows(render, args.get("size"))
    frame, x, y = args.get("frame"), args.get("x"), args.get("y")
    if not variant or any(type(v) is not int for v in (frame, x, y)) or not 0 <= frame < len(variant["frames"]):
        raise ValueError("Pick a pixel inside the sprite")
    image = read_rgba(p, variant["frames"][frame]["path"])
    if not (0 <= y < image.shape[0] and 0 <= x < image.shape[1]) or image[y, x, 3] == 0:
        return None
    return pp.hexc(image[y, x, :3])


# ---------------------------------------------------------------- export

class Exporter:
    """Post-processed variants for `Project.export`, plus palette files at the export root."""

    def __init__(self, p, value):
        self.p, self.value = p, value
        self.palette = value["palette"]
        self.mapper = mapper(value, self.palette)
        self.inputs = {}
        self.sources = (None, {})  # render id and its source index maps, shared by every size

    def variant(self, render, variant, directory):
        """Write a complete post-processed variant folder and return its manifest path."""
        path = core.contained(self.p.root, variant["manifest"])
        manifest = read_json(path)
        if render["id"] not in self.inputs:
            self.inputs[render["id"]] = render_inputs(self.p, render)
        rows = [{"path": pixels.relative(self.p.root, core.contained(path.parent, f["path"])),
                 "source_index": f.get("source_index", i), "sha256": f["sha256"]} for i, f in enumerate(manifest["frames"])]
        if self.sources[0] != render["id"]:
            self.sources = (render["id"], {})
        frames, _ = apply_rows(self.p, render, rows, self.mapper, inputs=self.inputs[render["id"]], cache=self.sources[1])
        report = dict(sources=[f.get("source") for f in manifest["frames"]],
                      durations_ms=[f["duration_ms"] for f in manifest["frames"]], pivot=manifest["pivot"],
                      loop=manifest["loop"], effective_source_size=manifest["effective_source_size"],
                      motion_processing=manifest.get("motion_processing", {}),
                      color_processing=manifest.get("color_processing", "preserve"),
                      palette_rgb=[list(pp.parse_hex(c)) for c in self.mapper.used])
        directory.mkdir(parents=True)
        export_frames([Image.fromarray(f, "RGBA") for f in frames], report, directory)
        timing = ("source_index", "source_pts", "source_sha256", "pts", "duration")
        times = [{k: f[k] for k in timing if k in f} for f in manifest["frames"]]
        pixels.finish_manifest(directory, times, {"postprocess": {"version": pp.VERSION, "digest": self.mapper.digest,
                                                                  "accent_protection": self.inputs[render["id"]] is not None}})
        return directory / "animation.json"

    def files(self):
        profile = self.value["profile"]
        name = profile["name"]
        colors = self.mapper.used
        return {"palette.gpl": pp.gpl(name, colors).encode(),
                "palette.hex": ("".join(c.lstrip("#") + "\n" for c in colors)).encode(),
                "postprocess-profile.json": json.dumps(profile, ensure_ascii=False, indent=2).encode()}

    def summary(self):
        return {"version": pp.VERSION, "profile": self.value["profile"]["name"], "colors": len(self.mapper.used),
                "palette": "palette.hex", "gimp_palette": "palette.gpl", "settings": "postprocess-profile.json"}


def exporter(p):
    value = ready(p)
    return Exporter(p, value) if value["enabled"] else None


# ---------------------------------------------------------------- profile library

class Profiles:
    """User profiles shared by every project on this computer."""

    def __init__(self, home):
        self.root = Path(home) / "postprocess-profiles"

    def list(self):
        rows = [{"id": "auto", "name": "auto", "builtin": True, "profile": pp.auto_profile()}]
        if self.root.is_dir():
            for path in sorted(self.root.glob("u-*.json")):
                if PROFILE_ID.fullmatch(path.stem):
                    try:
                        rows.append({"id": path.stem, "name": "", "builtin": False, "profile": self.read(path)})
                    except (OSError, ValueError):
                        continue
                    rows[-1]["name"] = rows[-1]["profile"]["name"]
        return rows

    @staticmethod
    def read(path):
        return pp.read_profile(path)

    def save(self, profile, id=None):
        profile = pp.normalize(profile)
        if id in (None, "auto"):
            id = "u-" + uuid.uuid4().hex[:16]
        elif not isinstance(id, str) or not PROFILE_ID.fullmatch(id):
            raise ValueError("Unknown post-processing profile")
        core.write_json(self.root / f"{id}.json", profile)
        return id

    def delete(self, id):
        if not isinstance(id, str) or not PROFILE_ID.fullmatch(id):
            raise ValueError("Built-in profiles cannot be deleted")
        (self.root / f"{id}.json").unlink(missing_ok=True)

    def import_file(self, path):
        return self.save(self.read(path))

    @staticmethod
    def export_file(profile, path):
        path = Path(path)  # exactly what the save dialog returned
        core.write_json(path, {"format": pp.PROFILE_FORMAT, "schema": pp.SCHEMA,
                               "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "profile": pp.normalize(profile)})
        return str(path)
