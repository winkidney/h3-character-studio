"""CPU edge finishing over a frozen source, ToonOut mask and matte sequence."""

import json
from pathlib import Path
import re
import shutil
import sys

import numpy as np
from PIL import Image

from ..core import digest, write_json
from . import pixels
from .aw import chroma, dark_edges


def repair_family(root, source, cancelled):
    """A clip uses one verified key family, or BOX without edge repair."""
    backdrop = source["provenance"].get("background", "auto")
    if backdrop == "auto":
        candidates = tuple(dark_edges.KEYS)
    else:
        key = chroma.configured_key(backdrop)
        candidates = tuple(name for name, rgb in dark_edges.KEYS.items() if rgb == key)
    if not candidates:
        return None
    for path in pixels.verified(root, source["frames"]):
        if cancelled():
            raise InterruptedError("Edge background verification cancelled")
        image = pixels.read_png(path).convert("RGB")
        if image.size != tuple(source["size"]):
            raise ValueError("Edge finishing source changed canvas size")
        raw = np.asarray(image)
        candidates = tuple(name for name in candidates if dark_edges.uniform_background(raw, name) is not None)
        if not candidates:
            return None
    return candidates[0]


def read_mask(path, size):
    image = pixels.read_png(path)
    if image.mode not in ("I;16", "I;16B", "I;16L", "I") or image.size != tuple(size):
        raise ValueError("ToonOut neural mask must be a same-canvas 16-bit PNG")
    alpha = np.asarray(image).astype(np.float64)
    if alpha.min() < 0 or alpha.max() > 65535:
        raise ValueError("Neural mask samples must fit unsigned 16-bit alpha")
    return alpha / 65535


def verified_masks(root, source, recovery):
    hashes = [frame["sha256"] for frame in source["frames"]]
    rows = recovery["neural_masks"]
    if (recovery.get("source_sha256") != hashes or len(rows) != len(hashes)
            or [row.get("index") for row in rows] != list(range(len(hashes)))):
        raise ValueError("Neural masks are not bound to the current source frames in order")
    return pixels.verified(root, rows)


def freeze_legacy_masks(root, attempt, source, recovery, recipe, cancelled):
    """Bind surviving masks as new inputs without claiming their old hashes were recorded."""
    frames = recovery["frames"]
    if not frames or len(frames) != len(source["frames"]):
        return None
    owned = Path(frames[0]["path"]).parts
    if (len(owned) != 5 or owned[0] != "runs" or not re.fullmatch(r"r-[0-9a-f]{32}", owned[1])
            or owned[2:4] != ("foreground", "rgba-hard")):
        return None
    if any(Path(frame["path"]).parts != (*owned[:4], f"{i:05d}.png") for i, frame in enumerate(frames)):
        return None
    old = root / "runs" / owned[1]
    foreground = old / "foreground"
    request, receipt = old / "foreground-request.json", foreground / "recovered.json"
    if foreground.resolve() != foreground or any(not p.is_file() or p.is_symlink() for p in (request, receipt)):
        return None
    try:
        spec = json.loads(request.read_text(encoding="utf-8"))
        saved = json.loads(receipt.read_text(encoding="utf-8"))
        if (saved["frames"] != frames or saved["source"] != recovery["source"]
                or spec["source"]["id"] != saved["source"]
                or [f["sha256"] for f in spec["source"]["frames"]] != recipe["source"]
                or spec["source"]["size"] != source["size"]
                or spec["master"]["sha256"] != recipe["master"]
                or spec["background"] != recipe["background"]
                or saved["model_sha256"] != recipe["model"] or spec["model_sha256"] != recipe["model"]
                or spec.get("max_edge_fit_error", chroma.DEFAULT_MAX_EDGE_FIT_ERROR) != recipe["max_edge_fit_error"]):
            return None
    except (OSError, KeyError, TypeError, ValueError):
        return None
    masks = foreground / "neural-soft-mask"
    inputs = [masks / f"{i:05d}.png" for i in range(len(frames))]
    if masks.is_symlink() or any(not path.is_file() or path.is_symlink() for path in inputs):
        return None
    snapshot = attempt / "legacy-neural-masks"
    snapshot.mkdir()
    rows = []
    for i, path in enumerate(inputs):
        if cancelled():
            raise InterruptedError("Neural mask snapshot cancelled")
        copied = snapshot / path.name
        shutil.copyfile(path, copied)
        read_mask(copied, source["size"])
        rows.append(dict(index=i, path=pixels.relative(root, copied), sha256=digest(copied)))
    return {**recovery, "source_sha256": recipe["source"], "neural_masks": rows,
            "mask_origin": "legacy-snapshot"}


def run(request):
    config = json.loads(Path(request).read_text(encoding="utf-8"))
    root, target = Path(config["root"]), Path(config["target"])
    source, recovery, family = config["source"], config["recovery"], config["family"]
    settings = dark_edges.parameters(config["settings"])
    raw = pixels.verified(root, source["frames"])
    baseline = pixels.verified(root, recovery["frames"])
    masks = verified_masks(root, source, recovery)
    if len(raw) != len(baseline):
        raise ValueError("Edge repair baseline does not cover the source sequence")

    target.mkdir(parents=True, exist_ok=False)
    frames, total = [], 0
    for i, (raw_path, baseline_path, mask_path) in enumerate(zip(raw, baseline, masks, strict=True)):
        try:
            original = pixels.read_png(raw_path).convert("RGB")
            matte = pixels.read_png(baseline_path).convert("RGBA")
            alpha = read_mask(mask_path, source["size"])
            repaired, accepted, stats = dark_edges.repair_frame(
                np.asarray(original), alpha, np.asarray(matte), settings, family=family)
        except ValueError as error:
            write_json(target / "quality-failure.json", {"frame": i, "family": family, "error": f"Frame {i + 1}: {error}"})
            raise
        frame_dir = target / f"{i:05d}"
        frame_dir.mkdir()
        rgba_path, mask = frame_dir / "rgba.png", frame_dir / "accepted.png"
        Image.fromarray(repaired).save(rgba_path)
        Image.fromarray(accepted.astype(np.uint8) * 255).save(mask)
        write_json(frame_dir / "report.json", dict(stats, source_sha256=source["frames"][i]["sha256"],
            baseline_sha256=recovery["frames"][i]["sha256"], neural_sha256=recovery["neural_masks"][i]["sha256"],
            accepted_mask_sha256=digest(mask)))
        frames.append(dict(index=i, path=pixels.relative(root, rgba_path), sha256=digest(rgba_path)))
        total += stats["accepted"]
    write_json(target / "repaired.json", dict(frames=frames, finishing=dict(
        mode=f"{family}-repair", algorithm=dark_edges.ALGORITHMS[family], settings=settings,
        repaired_pixels=total, mask_origin=recovery["mask_origin"],
        evidence=pixels.relative(root, target / "repaired.json"))))


if __name__ == "__main__":
    run(sys.argv[1])
