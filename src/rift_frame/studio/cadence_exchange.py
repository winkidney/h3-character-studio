"""Hand one finished clip to the timing editor (SG-06) and take its frame list back.

Both ways it is a `.beatcel` project: a ZIP of `cels/*.png` and `beatcel.json` with every original frame, the frames
that play now, and, on the way back, the frames that were repaired. The editor keeps `source` as it is, which is how a
result is matched to its clip. The pictures already carry the palette post-processing, as in previews.
"""
from fractions import Fraction
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import time
import zipfile

from PIL import Image

from .. import core
from . import cadence, project
from .messages import Notice

SCHEMA = "beatcel.project/1"
MAX_BYTES = 1024**3
MAX_JSON = 4 * 1024**2


def refuse(detail):
    return Notice("cadence.badFile", detail)


def variant_of(render, size):
    rows = {row["size"]: row for row in render["variants"]}
    row = rows.get(size) if size is not None else rows.get(128) or render["variants"][0]
    if row is None:
        raise ValueError("This version has no such size")
    return row


def check_size(custom, size):
    """The editor takes one size, and its result replaces the whole frame list, so repairs of another size would be lost."""
    other = next((row["paint"]["size"] for row in custom or () if "paint" in row and row["paint"]["size"] != size), None)
    if other:
        raise Notice("cadence.otherSize", f"This clip has frames repaired at {other} px; edit it at that size, "
                     "or clear its custom frames first", {"size": other})


def export_clip(p, id, size, folder, post=None):
    """Write `<clip>-<size>-<time>.beatcel` into `folder`; return its path."""
    render, folder = p.visible("render", id), Path(folder).resolve(strict=True)
    # Durations at normal speed: the editor changes frames, and the clip's speed still applies afterwards.
    custom = cadence.settings(p.get("cadence"))["edits"].get(id)
    if size is None:
        size = next((row["paint"]["size"] for row in custom or () if "paint" in row), None)
    variant = variant_of(render, size)
    check_size(custom, variant["size"])
    value = cadence.resolved(p, id)
    own = tuple(row["duration"] for row in variant["frames"])
    chosen = tuple((row["index"], row["duration"]) for row in custom) if custom else None
    if custom or value["enabled"]:
        played = cadence.timing(own, value["fps"], 1, chosen)
    else:
        played = cadence.timing(own, 60, 1, tuple(enumerate(own)))
    times = [row[3] for row in cadence.timing(own, 60, 1, tuple(enumerate(own)))]
    with tempfile.TemporaryDirectory(prefix=".cadence-", dir=p.root) as work:
        manifest = Path(post.variant(render, variant, Path(work) / "post") if post else core.contained(p.root, variant["manifest"]))
        rows = json.loads(manifest.read_text(encoding="utf-8"))["frames"]
        files = [core.contained(manifest.parent, row["path"]) for row in rows]
        if any(core.digest(file) != row["sha256"] for file, row in zip(files, rows, strict=True)):
            raise Notice("error.exportFileChanged", "A finished frame changed on disk after processing; process the clip again")
        cels = [{"path": f"cels/{i:05d}.png", "origin": i, "edited": False} for i in range(len(files))]
        painted, steps = {}, []
        for i, row in enumerate(played):
            paint = custom[i].get("paint") if custom else None
            if not paint or paint["size"] != variant["size"]:
                steps.append({"cel": row[0], "ms": row[3]})
                continue
            if paint["file"] not in painted:
                painted[paint["file"]] = len(cels)
                cels.append({"path": f"cels/{len(cels):05d}.png", "origin": row[0], "edited": True})
                files.append(cadence.painted_file(p.root, id, paint))
            steps.append({"cel": painted[paint["file"]], "ms": row[3]})
        info = {"schema": SCHEMA, "name": f'{render["label"]} {render["direction"]}', "loop": render["options"].get("loop", True),
                "durations": times, "source": {"app": "rift-frame", "version": id, "size": variant["size"],
                                               "colour": cadence.colour(p.get("postprocess"))},
                "cels": cels, "steps": steps}
        name = re.sub(r"[^\w-]+", "-", f'{render["label"]}-{render["direction"]}', flags=re.UNICODE).strip("-")[:60] or "clip"
        target = folder / f"{name}-{variant['size']}-{time.strftime('%Y%m%d-%H%M%S')}.beatcel"
        partial = target.with_name(target.name + ".part")
        try:
            with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED) as bundle:
                for cel, file in zip(cels, files, strict=True):
                    bundle.write(file, cel["path"])
                bundle.writestr("beatcel.json", json.dumps(info, ensure_ascii=False, indent=2))
            partial.replace(target)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    return str(target)


def read(path):
    """The description in a project file and a reader for its pictures."""
    bundle = zipfile.ZipFile(path)
    try:
        entries = {row.filename: row for row in bundle.infolist()}
        if sum(row.file_size for row in entries.values()) > MAX_BYTES or entries["beatcel.json"].file_size > MAX_JSON:
            raise refuse("The file is larger than an edited clip can be")
        info = json.loads(bundle.read("beatcel.json"))
        if info["schema"] != SCHEMA:
            raise refuse(f"Unknown format {str(info['schema'])[:60]}")
        return bundle, info
    except BaseException:
        bundle.close()
        raise


def import_clip(p, id, path):
    """Use the frames chosen in an edited project file for finished version `id`."""
    render = p.visible("render", id)
    try:
        bundle, info = read(Path(path).expanduser().resolve(strict=True))
        with bundle:
            source = info.get("source") or {}
            if source.get("version") != id:
                raise Notice("cadence.otherClip", "This file was made from another clip or version")
            size, count, cels = source.get("size"), render["frame_count"], info["cels"]
            if type(size) is not int or len(info["durations"]) != count or len(cels) < count:
                raise refuse("The file does not fit this version")
            variant = variant_of(render, size)
            width, height = json.loads(core.contained(p.root, variant["manifest"]).read_text(encoding="utf-8"))["size"]
            colour = source.get("colour") if isinstance(source.get("colour"), str) else ""
            custom = cadence.settings(p.get("cadence"))["edits"].get(id)
            check_size(custom, size)
            # A repair that comes back untouched keeps the colours it was drawn on.
            drawn = {row["paint"]["sha256"]: row["paint"]["colour"] for row in custom or () if "paint" in row}
            rows, pictures, edit = [], {}, project.uid().removeprefix("r-")
            for step in info["steps"]:
                cel, ms = step["cel"], step["ms"]
                if type(cel) is not int or not 0 <= cel < len(cels) or type(ms) is not int:
                    raise refuse("A step names no frame")
                row = {"index": cels[cel]["origin"] if cel >= count else cel, "duration": str(Fraction(ms, 1000))}
                if cel >= count:
                    if cel not in pictures:
                        with Image.open(io.BytesIO(bundle.read(cels[cel]["path"]))) as image:
                            if image.format != "PNG" or image.size != (width, height):
                                raise refuse("A repaired frame has the wrong size")
                            data = core.canonical_png(image.convert("RGBA"))
                        pictures[cel] = (f"{edit}/{len(pictures):05d}.png", data)
                    file, data = pictures[cel]
                    digest = hashlib.sha256(data).hexdigest()
                    row["paint"] = {"size": size, "file": file, "sha256": digest, "colour": drawn.get(digest, colour)}
                rows.append(row)
            rows = cadence.steps(rows, count, sizes=[size])
    except Notice:
        raise
    except (zipfile.BadZipFile, KeyError, IndexError, TypeError, AttributeError, OSError, ValueError, RuntimeError,
            Image.DecompressionBombError) as error:
        raise refuse(f"The edited clip cannot be read: {error}") from error
    if not pictures and unchanged(p, id, rows):
        return
    with p.lock:
        for file, data in pictures.values():
            target = cadence.paint_root(p, id) / file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        cadence.store(p, render, rows)


def unchanged(p, id, rows):
    """The frames the clip plays already by its frame rate: coming back without a change makes nothing custom."""
    value = cadence.resolved(p, id)
    if value["custom"]:
        return False
    own = tuple(row["duration"] for row in p.artifact(id, "render")["variants"][0]["frames"])
    played = cadence.timing(own, value["fps"], 1) if value["enabled"] else cadence.timing(own, 60, 1, tuple(enumerate(own)))
    return [(row["index"], Fraction(row["duration"]) * 1000) for row in rows] == [(row[0], row[3]) for row in played]
