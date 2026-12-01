"""ToonOut CUDA worker used only by the separate runtime pack."""
import json
from pathlib import Path
import sys

import numpy as np

from ..core import digest, write_json
from ..matting import predictor
from .aw import chroma, recovery_steps
from .pixels import read_png, relative, verified


def run(request):
    config = json.loads(Path(request).read_text(encoding="utf-8"))
    root, target = Path(config["root"]), Path(config["target"])
    source = config["source"]
    paths = verified(root, source["frames"])
    master = verified(root, [config["master"]])[0]
    palette = chroma.master_colors(read_png(master).convert("RGBA"))
    guard = chroma.Guard(config["background"], palette,
                         max_edge_fit_error=config.get("max_edge_fit_error", chroma.DEFAULT_MAX_EDGE_FIT_ERROR))
    guard.inspect(read_png(paths[0]), 0)
    target.mkdir(parents=True, exist_ok=False)
    model = Path(config["model"])
    if digest(model) != config["model_sha256"]:
        raise ValueError("Verified ToonOut model changed before use")
    predict = predictor("toonout", 1024, "cuda", "float32", models=model.parent,
                        node_source=config["birefnet"], comfy_source=config["comfy"], _pack_verified=True)
    rows, masks = [], []
    for i, path in enumerate(paths):
        image = read_png(path).convert("RGB")
        mask = np.rint(predict([image])[0] * 65535).astype(np.uint16)
        recovery_steps.save_mask(target, "neural-soft-mask", i, mask.astype(np.float64) / 65535)
        mask_path = target / "neural-soft-mask" / f"{i:05d}.png"
        masks.append(dict(index=i, path=relative(root, mask_path), sha256=digest(mask_path)))
        try:
            recovery_steps.frame(image, mask.astype(np.float64) / 65535, i, target, guard, {})
        except chroma.ChromaError as error:
            chroma.save_failure(target, error, image)
            raise
        output = target / "rgba-hard" / f"{i:05d}.png"
        rows.append(dict(path=relative(root, output), sha256=digest(output)))
        print(f"ToonOut {i + 1}/{len(paths)}", flush=True)
    write_json(target / "recovered.json", dict(frames=rows, source=source["id"], model_sha256=config["model_sha256"],
        max_edge_fit_error=guard.max_edge_fit_error, source_sha256=[row["sha256"] for row in source["frames"]],
        neural_masks=masks, mask_origin="toonout"))


if __name__ == "__main__":
    run(sys.argv[1])
