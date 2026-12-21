"""Hand raw frames to an external matting tool and take its transparent frames back.

The exchange format is the PNG sequence ZIP used by the matting workshop
(chroma-key-workbench-web): ``frames/*.png`` plus ``animation.json`` with
``version``, ``size``, ``loop`` and ``frames[{path, duration_ms}]``. Any tool that
returns the same number of frames at the original size can be used.
"""
from fractions import Fraction
import json
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
import zipfile

import numpy as np
from PIL import Image

from . import intake, pixels
from .messages import Notice
from .project import uid

MAX_FRAMES = 2000
MAX_BYTES = 4 * 1024**3
INHERITED = ("action", "action_id", "name", "loop", "master", "sample", "sample_id", "background", "branch")


def durations_ms(frames):
    """Integer milliseconds whose running sum never drifts from the exact rational timeline."""
    ends, total = [], Fraction(0)
    for frame in frames:
        total += Fraction(frame["duration"])
        ends.append(round(total * 1000))
    return [b - a for a, b in zip([0, *ends], ends)]


def export_frames(root, source, folder):
    """Write ``<label>-<direction>-for-matting-<time>.zip`` into ``folder``; return its path."""
    folder = Path(folder).resolve(strict=True)
    files = pixels.verified(root, source["frames"])
    name = re.sub(r"[^\w-]+", "-", f'{source["label"]}-{source["direction"]}', flags=re.UNICODE).strip("-")[:60] or "clip"
    target = folder / f"{name}-for-matting-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    partial = target.with_name(target.name + ".part")
    timing = durations_ms(source["frames"])
    manifest = dict(version=1, size=list(source["size"]), loop=source["provenance"].get("loop", True),
                    frames=[dict(path=f"frames/{i:05d}.png", duration_ms=ms) for i, ms in enumerate(timing)])
    origin = dict(schema="h3studio.matting-source", schema_version=1, source=source["id"],
                  label=source["label"], direction=source["direction"],
                  frames=[dict(path=f"frames/{i:05d}.png", sha256=row["sha256"]) for i, row in enumerate(source["frames"])])
    try:
        with zipfile.ZipFile(partial, "x", zipfile.ZIP_STORED) as bundle:
            for i, file in enumerate(files):
                bundle.write(file, f"frames/{i:05d}.png")
            bundle.writestr("animation.json", json.dumps(manifest, indent=2))
            bundle.writestr("h3studio.json", json.dumps(origin, indent=2, ensure_ascii=False))
        partial.replace(target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return str(target)


def natural(name):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def ordered(names, manifest_text, base):
    """Frame order: the tool's animation.json when present, otherwise natural file-name order."""
    if manifest_text is not None:
        try:
            manifest = json.loads(manifest_text)
            listed = [str(PurePosixPath(base) / row["path"]) if base else row["path"] for row in manifest["frames"]]
        except (ValueError, KeyError, TypeError) as error:
            raise Notice("matte.badManifest", f"animation.json cannot be read: {error}") from error
        missing = [path for path in listed if path not in names]
        if missing:
            raise Notice("matte.badManifest", f"animation.json lists a missing frame: {missing[0]}")
        return listed
    pngs = [n for n in names if n.lower().endswith(".png")]
    framed = [n for n in pngs if "/frames/" in "/" + n]
    return sorted(framed or pngs, key=natural)


def collect(path, work):
    """Return frame files (copied into ``work`` for ZIPs) plus optional Studio origin info."""
    path = Path(path).expanduser().resolve(strict=True)
    if path.is_dir():
        names = {p.relative_to(path).as_posix(): p for p in path.rglob("*") if p.is_file()}
        manifest = next((n for n in sorted(names, key=len) if PurePosixPath(n).name == "animation.json"), None)
        base = str(PurePosixPath(manifest).parent) if manifest and PurePosixPath(manifest).parent != PurePosixPath(".") else ""
        order = ordered(names, names[manifest].read_text(encoding="utf-8") if manifest else None, base)
        info = next((n for n in names if PurePosixPath(n).name == "h3studio.json"), None)
        return [names[n] for n in order], json.loads(names[info].read_text(encoding="utf-8")) if info else None
    if not zipfile.is_zipfile(path):
        raise Notice("matte.unsupported", "Choose the PNG sequence ZIP or the folder exported by the matting tool")
    with zipfile.ZipFile(path) as bundle:
        entries = {i.filename: i for i in bundle.infolist() if not i.is_dir()}
        if len(entries) > MAX_FRAMES + 16 or sum(i.file_size for i in entries.values()) > MAX_BYTES:
            raise Notice("matte.tooLarge", "The ZIP is larger than a matting result can be")
        for name in entries:
            pure = PurePosixPath(name)
            if pure.is_absolute() or ".." in pure.parts or "\\" in name:
                raise Notice("matte.unsupported", f"Unsafe path in ZIP: {name}")
        manifest = next((n for n in sorted(entries, key=len) if PurePosixPath(n).name == "animation.json"), None)
        base = str(PurePosixPath(manifest).parent) if manifest and PurePosixPath(manifest).parent != PurePosixPath(".") else ""
        order = ordered(entries, bundle.read(manifest).decode("utf-8") if manifest else None, base)
        files = []
        for i, name in enumerate(order):
            out = Path(work) / f"{i:05d}.png"
            out.write_bytes(bundle.read(entries[name]))
            files.append(out)
        info = next((n for n in entries if PurePosixPath(n).name == "h3studio.json"), None)
        return files, json.loads(bundle.read(info)) if info else None


def check_frames(source, files):
    if len(files) != len(source["frames"]):
        raise Notice("matte.countMismatch", f"Expected {len(source['frames'])} frames, found {len(files)}",
                     {"expected": len(source["frames"]), "found": len(files)})
    opaque = empty = 0
    for file in files:
        with Image.open(file) as image:
            if image.format != "PNG":
                raise Notice("matte.unsupported", f"{file.name} is not a PNG")
            if list(image.size) != list(source["size"]):
                raise Notice("matte.sizeMismatch", f"{file.name} is {image.size[0]}×{image.size[1]}",
                             {"expected": "×".join(map(str, source["size"])), "found": f"{image.size[0]}×{image.size[1]}"})
            alpha = image.convert("RGBA").getchannel("A").getextrema()
        opaque += alpha[0] == 255
        empty += alpha[1] == 0
    # A result that is fully opaque or fully empty is a failed matte, not a cut-out.
    if opaque == len(files) or empty == len(files):
        raise Notice("matte.noTransparency", "The frames have no usable transparency. Export transparent PNGs from the tool.")


def import_frames(p, source, path, tool=None):
    """Create a new raw version of ``source`` from externally matted frames."""
    tool = tool if isinstance(tool, dict) else {}
    tool = {key: str(tool[key])[:80] for key in ("name", "version") if tool.get(key)} or {"name": "external"}
    with tempfile.TemporaryDirectory(prefix=".matte-import-", dir=p.root) as work:
        files, origin = collect(path, work)
        if origin and origin.get("source") not in (None, source["id"]):
            raise Notice("matte.otherSource", "These frames were exported from a different raw clip")
        check_frames(source, files)
        normalized, cleaned = [], []
        for i, file in enumerate(files):
            # Tools may write palette or grey PNGs; Studio's RGBA pipeline needs 8-bit RGBA.
            with Image.open(file) as image:
                rgba = np.asarray(image.convert("RGBA")).copy()
            residue = intake.edge_residue(rgba[..., 3] >= 128)
            if residue.any():
                rgba[residue] = 0
                cleaned.append(i)
            out = Path(work) / f"rgba-{i:05d}.png"
            Image.fromarray(rgba).save(out, "PNG")
            normalized.append(out)
        inherited = {key: source["provenance"][key] for key in INHERITED if key in source["provenance"]}
        if "action_id" not in inherited:
            inherited["branch"] = source["provenance"].get("branch") or source["id"]
        provenance = dict(inherited, provider="external-matte", derived_from=source["id"], tool=tool)
        if cleaned:
            provenance["cleaned_edge_frames"] = cleaned
        entry = uid()
        record = pixels.ingest(p.root, p.owned("assets", entry), normalized, label=source["label"],
                               direction=source["direction"], mode="rgba",
                               durations=[row["duration"] for row in source["frames"]], provenance=provenance)
    return p.put("source", record, entry)
