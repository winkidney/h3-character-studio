"""Lossless source, exact timeline and the pinned AW foreground/resize path."""
from fractions import Fraction
import json
import math
from pathlib import Path
import shutil

import numpy as np
from PIL import Image, UnidentifiedImageError

from ..core import contained, digest, write_json
from . import locomotion, stabilize, tail_sway
from .aw import chroma, dark_edges, direct, motion_constraints, sample
from .aw.core import export_frames
from .messages import Notice, Progress

DEFAULT_SIZES = (128, 256)
SIZES = (64, *DEFAULT_SIZES)
MAX_FRAMES = 260
MAX_PNG = 36 * 1024 * 1024
DEFAULT_EDGE_FINISH = {"toonout": True, "rgba": False}


def validate_sizes(sizes, *, allow_empty=False):
    if (not isinstance(sizes, (list, tuple)) or (not sizes and not allow_empty)
            or any(type(size) is not int or size not in SIZES for size in sizes)):
        raise ValueError("Choose 64 px, 128 px or 256 px sprite sizes")
    return tuple(sorted(set(sizes)))


def options_from_draft(mode, settings, *, loop=True):
    """Translate card fields to the same options for manual and chained processing."""
    if not isinstance(settings, dict):
        raise ValueError("Invalid pixel settings")
    def text(field):
        value = settings.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"Invalid pixel setting: {field}")
        return value.strip()

    options = dict(loop=settings.get("loop", loop))
    if "sizes" in settings:
        options["sizes"] = settings["sizes"]
    sizes = validate_sizes(options.get("sizes", DEFAULT_SIZES))
    if type(options["loop"]) is not bool:
        raise ValueError("Loop must be on or off")
    for field, key in (("start", "start"), ("stop", "stop")):
        if text(field):
            options[key] = int(text(field))
    for field, key in (("crop", "crop"), ("pivot", "pivot"), ("durations", "durations_ms")):
        if text(field):
            options[key] = [int(value) for value in text(field).split(",")]
    validate_pivot(options.get("pivot", [128, 240]), sizes)
    if regions := text("regions"):
        motion_constraints.parse_regions(regions, sizes)
        options["motion_regions"] = regions
    if "finish" in settings:
        options["edge_finish"] = settings["finish"]
    if "stabilize" in settings:
        options["stabilize"] = settings["stabilize"]
    if mode == "toonout":
        if "edge" in settings:
            options["max_edge_fit_error"] = float(text("edge"))
        if options.get("edge_finish", DEFAULT_EDGE_FINISH[mode]) and "repair" in settings:
            if not isinstance(settings["repair"], dict) or any(not isinstance(value, str) for value in settings["repair"].values()):
                raise ValueError("Invalid dark-edge settings")
            options["dark_edge_repair"] = {key: float(value) for key, value in settings["repair"].items()}
            # Integer thresholds must not silently round fractional inputs.
            for key, value in options["dark_edge_repair"].items():
                if dark_edges.CONTROLS.get(key, {}).get("integer") and value.is_integer():
                    options["dark_edge_repair"][key] = int(value)
    return freeze_options({"mode": mode}, options, new_job=True)


def validate_pivot(pivot, sizes=DEFAULT_SIZES):
    step = 4 if 64 in sizes else 2
    if len(pivot) != 2 or any(type(p) is not int or not 0 <= p < 256 or p % step for p in pivot):
        if step == 4:
            raise ValueError("Use pivot x,y multiples of four on the 256 px canvas to align 64 px exactly")
        raise ValueError("Use an even pivot x,y on the 256 px canvas so 128 px is exactly aligned")


def freeze_options(source, options, *, new_job=False):
    if not isinstance(options, dict):
        raise ValueError("Pixel options must be an object")
    options = dict(options)
    if "sizes" in options:
        options["sizes"] = list(validate_sizes(options["sizes"]))
    mode = source.get("mode")
    if mode == "toonout":
        options["max_edge_fit_error"] = chroma.edge_fit_limit(
            options.get("max_edge_fit_error", chroma.DEFAULT_MAX_EDGE_FIT_ERROR))
    elif "max_edge_fit_error" in options:
        raise ValueError("Maximum edge fit error only applies to ToonOut sources")
    # Only newly enqueued work picks up a changed default. Older requests,
    # retries and bundled recipes without this key stay on nearest neighbor.
    use_box = options.get("edge_finish", new_job and DEFAULT_EDGE_FINISH.get(mode, False))
    if type(use_box) is not bool:
        raise ValueError("Edge finishing must be on or off")
    options["edge_finish"] = use_box
    if use_box and mode == "toonout":
        options["dark_edge_repair"] = dark_edges.parameters(options.get("dark_edge_repair"))
    elif "dark_edge_repair" in options:
        raise ValueError("Dark edge settings require edge finishing on a ToonOut source")
    if type(options.get("stabilize", False)) is not bool:
        raise ValueError("Flicker reduction must be on or off")
    if not options.get("stabilize"):
        options.pop("stabilize", None)
    return options


def hex_color(rgb):
    return "#" + "".join(f"{int(c):02X}" for c in rgb)


def raisable(details, worst):
    """Whether a higher edge fit limit can clear an ambiguous edge; reports before the flag judge by the worst error."""
    flag = details.get("raisable")
    if type(flag) is bool:
        return flag
    return worst > details.get("max_edge_fit_error", chroma.DEFAULT_MAX_EDGE_FIT_ERROR)


def failure_notice(report, tool, fallback):
    """Turn a foreground worker report into a Studio notice the user can act on."""
    code, details = report.get("error_code"), report.get("details") or {}
    worst = 0.0
    values = {"tool": tool}
    if type(report.get("frame")) is int:
        values["frame"] = report["frame"] + 1
    if code == "background_palette_conflict":
        values["background"] = hex_color(details.get("background_rgb", [0, 0, 0]))
        values["colors"] = [hex_color(c) for c in details.get("conflict_colors", [])[:12]]
    elif code == "background_changed":
        values["observed"] = hex_color(details["observed_rgb"]) if details.get("observed_rgb") else "?"
    elif code == "edge_recovery_ambiguous":
        errors = [p["fit_error"] for p in details.get("pixels", []) if type(p.get("fit_error")) in (int, float)]
        worst = max(errors, default=0.0)
        values.update(count=details.get("uncertain_count", len(errors)), error=f"{worst:.3f}",
                      limit=f'{details.get("max_edge_fit_error", chroma.DEFAULT_MAX_EDGE_FIT_ERROR):g}',
                      # Round up to the next hundredth so the suggested limit clears every reported pixel.
                      suggest=f"{min(chroma.MAX_EDGE_FIT_ERROR, math.floor(worst * 100) / 100 + .01):.2f}")
    if code == "edge_recovery_ambiguous" and not raisable(details, worst):
        # Detached pixels, such as the faded tip of a blade trail, fail at any limit.
        key = "foreground.edgeDetached"
        for name in ("error", "limit", "suggest"):
            values.pop(name)
    elif code == "edge_recovery_ambiguous" and worst >= chroma.MAX_EDGE_FIT_ERROR:
        # No limit clears these pixels, so do not suggest raising it.
        key = "foreground.edgeBeyondMax"
        values["max"] = f"{chroma.MAX_EDGE_FIT_ERROR:g}"
    elif code in chroma.ERROR_CODES:
        key = "foreground." + code
    elif code == "worker_crashed":
        key = "foreground.crashed"
    else:
        key = "foreground.frameFailed" if "frame" in values else "foreground.failed"
    return Notice(key, report.get("error") or fallback, values)


def edge_failure(attempt, options):
    """Return numeric context for the UI without exposing report paths."""
    target = attempt / "foreground"
    if target.is_symlink():
        return None
    try:
        report = chroma.read_failure(target)
        if not report or report["error_code"] != "edge_recovery_ambiguous":
            return None
        frame, detail = report["frame"], report["details"]
        point = max(detail.get("pixels", []), key=lambda p: p["fit_error"], default=None)
        if not point or not raisable(detail, point["fit_error"]) or any(type(i) is not int or i < 0 for i in (frame, point["x"], point["y"])):
            return None
        limit = chroma.edge_fit_limit(detail.get("max_edge_fit_error",
            options.get("max_edge_fit_error", chroma.DEFAULT_MAX_EDGE_FIT_ERROR)))
        return dict(frame=frame, x=point["x"], y=point["y"],
                    fit_error=chroma.edge_fit_limit(point["fit_error"]), limit=limit)
    except (OSError, KeyError, TypeError, ValueError):
        return None


def read_png(path):
    path = Path(path)
    if not path.is_file():
        raise Notice("image.missing", f"Image not found: {path.name}", {"name": path.name})
    if path.stat().st_size > MAX_PNG:
        raise Notice("image.fileTooLarge", "Choose a PNG smaller than 36 MiB",
                     {"size": f"{path.stat().st_size / 2**20:.1f}", "limit": MAX_PNG // 2**20})
    try:
        opened = Image.open(path)
    except (UnidentifiedImageError, OSError) as error:
        raise Notice("image.unreadable", f"Cannot read this image: {error}", {"name": path.name}) from error
    with opened as image:
        if image.format != "PNG" or getattr(image, "n_frames", 1) != 1 or max(image.size) > 4096:
            raise Notice("image.unsupported", "Expected one still PNG at most 4096×4096",
                         {"format": image.format or "?", "width": image.width, "height": image.height,
                          "frames": getattr(image, "n_frames", 1)})
        return image.copy()


def relative(root, path):
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()


def timeline(count, *, fps="24", durations=None):
    if not 2 <= count <= MAX_FRAMES:
        raise ValueError(f"Select 2–{MAX_FRAMES} ordered frames")
    if durations is None:
        fps = Fraction(str(fps))
        if not 1 <= fps <= 60:
            raise ValueError("FPS must be between 1 and 60")
        durations = [1 / fps] * count
    else:
        if len(durations) != count:
            raise ValueError("Enter one exact duration in seconds per frame")
        durations = [Fraction(str(d)) for d in durations]
        if any(not Fraction(1, 1000) <= d <= 60 for d in durations):
            raise ValueError("Frame durations must be 1 ms to 60 seconds")
    pts = Fraction(0)
    rows = []
    for d in durations:
        rows.append(dict(pts=str(pts), duration=str(d)))
        pts += d
    return rows


def ingest(root, target, paths, *, label, direction, mode, fps="24", durations=None, expected=None, provenance=None):
    paths = list(map(Path, paths))
    times = timeline(len(paths), fps=fps, durations=durations)
    if mode not in ("rgba", "toonout"):
        raise ValueError("Source mode must be RGBA or ToonOut")
    target = Path(target)
    target.mkdir(parents=True, exist_ok=False)
    rows, size = [], None
    for i, (src, time) in enumerate(zip(paths, times)):
        path = target / f"{i:05d}.png"
        shutil.copyfile(src, path)
        sha = digest(path)
        if expected is not None and sha != expected[i]:
            raise ValueError("Original renderer PNG does not match its manifest")
        image = read_png(path)
        size = size or image.size
        if image.size != size:
            raise ValueError("All original frames must share one canvas")
        if mode == "rgba" and not ("A" in image.getbands() or "transparency" in image.info):
            raise ValueError("Already-cutout sources must include an alpha channel")
        rows.append(dict(**time, path=relative(root, path), sha256=sha, index=i))
    record = dict(schema_version=1, label=label, direction=direction, mode=mode, frames=rows,
                  size=list(size), provenance=provenance or {"provider": "imported-png"})
    write_json(target / "source.json", record)
    return record


def verified(root, rows):
    files = []
    for row in rows:
        path = contained(root, row["path"])
        if digest(path) != row["sha256"]:
            raise ValueError(f"Source integrity check failed: {path.name}")
        files.append(path)
    return files


def regions_and_timing(source, options):
    count = len(source["frames"])
    if type(options.get("start", 0)) is not int or type(options.get("stop", count)) is not int:
        raise ValueError("Loop range requires integer frame indexes")
    start, stop = options.get("start", 0), options.get("stop", count)
    if not 0 <= start < stop - 1 < count:
        raise ValueError("Select a contiguous interval of at least two frames")
    chosen = list(range(start, stop))
    durations = options.get("durations_ms")
    if durations is not None:
        if len(durations) != len(chosen) or any(type(d) is not int or not 1 <= d <= 65535 for d in durations):
            raise ValueError("Duration edits need one integer millisecond value per selected frame")
        values = [Fraction(d, 1000) for d in durations]
    else:
        values = [Fraction(source["frames"][i]["duration"]) for i in chosen]
    regions = motion_constraints.parse_regions(options.get("motion_regions", ""), options.get("sizes", DEFAULT_SIZES))
    return chosen, values, regions


def validate_options(source, options):
    options = freeze_options(source, options)
    sizes = options.get("sizes", DEFAULT_SIZES)
    w, h = source["size"]
    side = min(w, h)
    x, y = (w - side) // 2, (h - side) // 2
    crop = options.get("crop") or [x, y, x + side, y + side]
    if len(crop) != 4 or any(type(i) is not int for i in crop):
        raise ValueError("Crop requires four integers x0,y0,x1,y1")
    x0, y0, x1, y1 = crop
    if not (0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h and x1 - x0 == y1 - y0 >= 256):
        raise ValueError("Use a square crop of at least 256 pixels inside the original canvas")
    pivot = options.get("pivot") or [128, 240]
    validate_pivot(pivot, sizes)
    chosen, durations, regions = regions_and_timing(source, options)
    if type(options.get("loop", True)) is not bool:
        raise ValueError("Loop must be on or off")
    character_motion = [key for key in ("foot_contact", "tail_sway") if key in options]
    if character_motion and (len(character_motion) != 1 or regions is not None):
        raise ValueError("Apply only one native motion constraint at a time")
    if character_motion and 64 in sizes:
        raise ValueError("64 px is not available with native foot contact or tail motion correction")
    if "foot_contact" in options:
        locomotion.validate(options["foot_contact"])
    if "tail_sway" in options and (list(crop) != [0, 0, w, h] or w != h or not source.get("provenance", {}).get("master")):
        raise ValueError("Tail motion needs the approved master on the original square canvas")
    return crop, pivot, chosen, durations, regions


def original_inputs(p, render):
    """Original-resolution frames the sprites were sampled from, the crop and the 256-space pivot; None when they cannot be found
    or the pixel step moved pixels after sampling (then only the palette mapping runs).
    Palette post-processing and the original-size export both read them."""
    options = render.get("options") or {}
    if any(key in options for key in ("foot_contact", "tail_sway", "motion_regions")):
        return None
    try:
        source = p.artifact(render["source"], "source")
        crop, pivot = validate_options(source, options)[:2]
    except (KeyError, ValueError):
        return None
    paths = render.get("inputs")
    if not paths:
        run = p.root / "runs" / render["id"]
        for name in ("edge-repair/repaired.json", "foreground/recovered.json"):
            if (run / name).is_file():
                paths = [row["path"] for row in json.loads((run / name).read_text(encoding="utf-8"))["frames"]]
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
        files = [contained(p.root, path) for path in paths]
    except ValueError:
        return None
    if not all(path.is_file() for path in files):
        return None
    return {"paths": files, "crop": tuple(crop), "pivot": list(pivot)}


def finish_manifest(destination, times, extra=None):
    """Add digests and exact source timing to the manifest `export_frames` wrote."""
    manifest = json.loads((destination / "animation.json").read_text(encoding="utf-8"))
    manifest["atlas_sha256"] = digest(destination / manifest["atlas"])
    manifest["preview_sha256"] = digest(destination / "preview.webp")
    manifest["preview_timebase"] = "integer milliseconds for WebP only"
    for frame, timing in zip(manifest["frames"], times):
        frame.update(timing)
    manifest.update(extra or {})
    write_json(destination / "animation.json", manifest)
    return manifest


def check_silhouette(frame, open_sides):
    """Like the vendored check, but open sides lie on the source canvas edge and may hold pixels."""
    alpha = np.asarray(frame)[..., 3]
    borders = {"top": alpha[0], "bottom": alpha[-1], "left": alpha[:, 0], "right": alpha[:, -1]}
    if not alpha.any() or any(edge.any() for side, edge in borders.items() if side not in open_sides):
        raise ValueError("Empty or clipped target silhouette")


def process(root, target, source, options, *, recovered=None, repaired=None, cancelled=lambda: False, progress=lambda _: None):
    crop, pivot, chosen, durations, regions = validate_options(source, options)
    sizes = validate_sizes(options.get("sizes", DEFAULT_SIZES))
    native_motion = "foot_contact" in options or "tail_sway" in options
    use_box = options.get("edge_finish", False)
    finishing = {"mode": "box-only" if use_box else "nearest"}
    raw = verified(root, source["frames"])
    if source["mode"] == "toonout" and recovered is None:
        raise ValueError("Recover the original-resolution ToonOut foreground first")
    if repaired is not None:
        if not use_box or source["mode"] != "toonout":
            raise ValueError("Dark edge repair requires BOX and an original ToonOut source")
        finishing = repaired["finishing"]
        paths = verified(root, repaired["frames"])
    else:
        paths = raw if recovered is None else verified(root, recovered)
    if options.get("stabilize"):
        finishing = {**finishing, "stabilized": True}
    if len(paths) != len(raw):
        raise ValueError("Recovered sequence does not cover the original")
    target.mkdir(parents=True, exist_ok=False)
    # A crop edge on the canvas edge cuts nothing: H3 never draws past its canvas.
    # Only crop edges inside the canvas can cut the character off.
    w, h = source["size"]
    open_sides = tuple(name for name, edge in (("left", crop[0] == 0), ("top", crop[1] == 0),
                                               ("right", crop[2] == w), ("bottom", crop[3] == h)) if edge)
    # Existing native motion recipes still need the 128 grid when exporting only 256.
    render_sizes = sorted(set(sizes) | ({128} if native_motion else set()))
    by_size = {size: [] for size in render_sizes}
    for i, index in enumerate(chosen):
        if cancelled():
            raise InterruptedError("Pixel processing cancelled")
        image = read_png(paths[index]).convert("RGBA")
        if image.size != tuple(source["size"]):
            raise ValueError("Foreground recovery changed the original canvas")
        if recovered is None and not use_box:
            # Alpha preparation of imported frames, with no color remapping.
            data = np.asarray(image).copy()
            data[..., 3] = (data[..., 3] >= 128).astype(np.uint8) * 255
            data[data[..., 3] == 0, :3] = 0
            image = Image.fromarray(data)
        alpha = image.getchannel("A")
        # Subthreshold source alpha cannot move the visible crop boundary.
        # Preserve it for BOX so it can still contribute inside that crop.
        box = (alpha.point([0] * 128 + [255] * 128) if use_box else alpha).getbbox()
        if not box:
            raise Notice("pixel.emptyFrame", f"Frame {index + 1} is empty", {"frame": index + 1})
        sides = [name for name, hit in (("left", box[0] <= crop[0]), ("top", box[1] <= crop[1]),
                                        ("right", box[2] >= crop[2]), ("bottom", box[3] >= crop[3]))
                 if hit and name not in open_sides]
        if sides:
            raise Notice("pixel.touchesCrop", f"Frame {index + 1} touches the crop boundary ({', '.join(sides)})",
                         {"frame": index + 1, "sides": sides, "crop": list(crop), "box": list(box)})
        for size in render_sizes:
            frame = sample.sample(image, size, crop)[0] if use_box else direct.resize_frame(image, crop, size)
            check_silhouette(frame, open_sides)
            by_size[size].append(frame)
        progress(Progress("progress.resize", f"Resizing {i + 1}/{len(chosen)}", {"count":i + 1, "total":len(chosen)}))
    if options.get("stabilize"):
        by_size = stabilize.stabilize(
            lambda i: read_png(paths[chosen[i]]).convert("RGBA").crop(crop), by_size,
            loop=options.get("loop", True), use_box=use_box, cancelled=cancelled,
            progress=lambda done, total: progress(
                Progress("progress.stabilize", f"Reducing flicker {done}/{total}", {"count": done, "total": total})))
        for frames in by_size.values():
            for frame in frames:
                check_silhouette(frame, open_sides)
    motion = None
    if "foot_contact" in options:
        by_size[128], motion = locomotion.register(by_size[128], options["foot_contact"])
    elif "tail_sway" in options:
        [master] = verified(root, [source["provenance"]["master"]])
        by_size[128], motion = tail_sway.retarget(read_png(master).convert("RGBA"), by_size[128], options["tail_sway"])
    if motion is not None:
        if 256 in sizes:
            by_size[256] = [frame.resize((256, 256), Image.Resampling.NEAREST) for frame in by_size[128]]
        for frame in by_size[128]:
            check_silhouette(frame, open_sides)
    boundaries = [0]
    pts = Fraction(0)
    times = []
    for index, d in zip(chosen, durations):
        times.append(dict(source_index=index, source_pts=source["frames"][index]["pts"],
                          source_sha256=source["frames"][index]["sha256"], pts=str(pts), duration=str(d)))
        pts += d
        boundaries.append(round(pts * 1000))
    preview_ms = [b - a for a, b in zip(boundaries, boundaries[1:])]
    variants = []
    for size in sizes:
        frames = by_size[size]
        destination = target / str(size)
        evidence = None
        if regions:
            frames, evidence = motion_constraints.constrain(frames, regions)
        report = dict(pivot=[p * size // 256 for p in pivot], effective_source_size=source["size"],
                      loop=options.get("loop", True), sources=times, durations_ms=preview_ms,
                      color_processing="rgba-box" if use_box else "preserve",
                      processing={"resize": "box" if use_box else "nearest", "crop": crop, "motion_regions": evidence,
                                  "finishing": finishing},
                      visual_approval="pending")
        if motion is not None:
            report["processing"]["native_motion"] = motion
            report["motion_processing"] = {"native": motion}
            if use_box and size == 256:
                report["processing"].update(resize="nearest", base_sampling="box", derived_from=128)
        export_frames(frames, report, destination)
        manifest = finish_manifest(destination, times)
        variants.append(dict(size=size, manifest=relative(root, destination / "animation.json"),
                             sha256=digest(destination / "animation.json"), pivot=report["pivot"],
                             atlas=relative(root, destination / manifest["atlas"]),
                             preview=relative(root, destination / "preview.webp"),
                             frames=[dict(path=relative(root, destination / item["path"]), **timing)
                                     for item, timing in zip(manifest["frames"], times)]))
    result = dict(schema_version=1, label=source["label"], direction=source["direction"], source=source.get("id"),
                  frame_count=len(chosen), options=options, variants=variants, finishing=finishing, visual_approval="pending",
                  # The original-resolution frames that were sampled, by source index (palette post-processing reads them).
                  inputs=[relative(root, path) for path in paths])
    write_json(target / "result.json", result)
    return result
