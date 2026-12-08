"""Pack the three bundled character samples from reviewed Studio projects.

Generic walk/run and idle clips come from the projects made by motion_batch.py
(one per preset, created from the catalog). Special motions come from earlier
approved runs kept under --specials. Each clip keeps one loop (or the whole
one-shot motion) of its ToonOut foreground, scaled to 384 px and stored as
lossless WebP. Recipes rebuild generic clips from their card and replay the
frozen text of special clips.

    PYTHONPATH=src .venv/bin/python examples/tools/build_samples.py \
        --qa output/prompt-v2-qa --specials output/special-takes --output examples/desktop/samples
"""
import argparse
import hashlib
import io
import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from h3_character_studio import core, prompts  # noqa: E402
from h3_character_studio.studio import samples  # noqa: E402

SIZE = 384
LOOPED = {"walk": (14, 40), "run": (8, 30)}
# Special motions approved before the generic prompt work. Runs are folders
# under --specials/<preset>/; "pixels" holds the ToonOut foreground.
CHARACTERS = {
    "acheng": {
        "id": "acheng-v1", "summary": {"en": "Walk · Run · Welcome wave · Breathing idle",
                                       "zh-CN": "行走 · 跑步 · 南向招手 · 呼吸待机"},
        "specials": [{"key": "wave-S", "run": "r-1690ed44025243a78ff3211200ab3444",
                      "pixels": "r-6f2e852d984f485fa81d433a6f47b4f4", "template": "Welcome wave"}],
    },
    "deepseek": {
        "id": "deepseek-v1", "summary": {"en": "Walk · Run · Eat white rice · Steel basin · Tail idle",
                                         "zh-CN": "行走 · 跑步 · 吃白饭 · 戴不锈钢脸盆 · 摆尾待机"},
        "specials": [{"key": "rice-SE", "run": "r-dada693271f549ae8399839d7b5346e6",
                      "pixels": "r-28f28b45884942378da16df6a5678233", "template": "Eat white rice"},
                     {"key": "basin-SW", "run": "r-49db037a8e0a40de9e7ac9fa9b50da5b",
                      "pixels": "r-d0bcf0b6396f4cfc9480d3c5a51a5791", "template": "Wear a steel basin"}],
        "raw": "walk-S",
    },
    "moon": {
        "id": "moon-v1", "summary": {"en": "Walk · Run · Breathing idle", "zh-CN": "行走 · 跑步 · 呼吸待机"},
        "specials": [],
    },
}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def jobs(root):
    db = sqlite3.connect(f"file:{root / 'studio.sqlite'}?mode=ro", uri=True)
    try:
        return [(job, kind, json.loads(spec), state)
                for job, kind, spec, state in db.execute("select id, kind, spec, state from job order by rowid")]
    finally:
        db.close()


def workspace(root):
    db = sqlite3.connect(f"file:{root / 'studio.sqlite'}?mode=ro", uri=True)
    try:
        rows = dict(db.execute("select key, data from project"))
    finally:
        db.close()
    return {key: json.loads(value) for key, value in rows.items()}


def durations(count, fps=24):
    return [round((k + 1) * 1000 / fps) - round(k * 1000 / fps) for k in range(count)]


def foreground(run_root, pixel_job):
    recovered = read(run_root / "runs" / pixel_job / "foreground" / "recovered.json")
    paths = []
    for row in recovered["frames"]:
        path = core.contained(run_root, row["path"])
        if core.digest(path) != row["sha256"]:
            raise ValueError(f"Foreground frame changed: {path}")
        paths.append(path)
    return recovered["source"], paths


def loop_range(paths, action):
    """One gait cycle: the period whose lower-body silhouettes repeat best."""
    count = len(paths)
    if action not in LOOPED:
        # Takes end on their first pose, so the last frame duplicates frame 0.
        return 0, count - 1
    masks = []
    for path in paths:
        with Image.open(path) as image:
            alpha = np.asarray(image.convert("RGBA").getchannel("A").resize((192, 192))) > 127
        ys = np.nonzero(alpha.any(axis=1))[0]
        top, bottom = (ys.min(), ys.max()) if len(ys) else (0, 191)
        masks.append(alpha[top + (bottom - top) * 55 // 100:bottom + 1])
    height = min(m.shape[0] for m in masks)
    masks = [m[-height:] for m in masks]

    def diff(a, b):
        union = np.count_nonzero(a | b)
        return np.count_nonzero(a ^ b) / union if union else 0.0

    low, high = LOOPED[action]
    best = None
    for start in range(0, count // 3):
        for period in range(low, min(high, count - start - 3) + 1):
            score = float(np.mean([diff(masks[start + t], masks[start + period + t]) for t in (-1, 0, 1, 2)
                                   if 0 <= start + t and start + period + t < count]))
            if best is None or score < best[0] - 1e-9:
                best = (score, start, period)
    _, start, period = best
    return start, start + period


def frame_set(paths, lo, hi, key):
    names, rgba, files = [], [], {}
    for index, path in enumerate(paths[lo:hi]):
        with Image.open(path) as image:
            small = image.convert("RGBA").resize((SIZE, SIZE), Image.Resampling.LANCZOS)
        name = f"frames/{key}/{index:03d}.webp"
        files[name] = samples.webp_bytes(small)
        # Digest of what the WebP decodes to, so the unpacker can verify it.
        with Image.open(io.BytesIO(files[name])) as decoded:
            rgba.append(samples.rgba_digest(decoded))
        names.append(name)
    return names, rgba, files


def node_key(node):
    action = node["common"]["action"]
    return action if action != "custom" else "custom-" + node["directions"][0]


def pack(preset, qa, specials, output, scores):
    config = CHARACTERS[preset]
    root = qa / preset
    meta_rows = workspace(root)
    nodes = meta_rows["action_nodes"]
    catalog = {row["id"]: row for row in read(ROOT / "examples/presets/catalog.json")["presets"]}[preset]
    by_id = {node["id"]: node for node in nodes}
    entries = [{"key": node_key(n), "node": {**{k: v for k, v in n.items() if k not in ("id", "name")},
                "name": next((a["name"] for a in catalog["actions"] if a["action"] == n["common"]["action"]
                              and a["directions"][0] == n["directions"][0]), {"en": n["name"], "zh-CN": n["name"]})}}
               for n in nodes]
    titles = {e["key"]: e["node"]["name"] for e in entries}
    taken = {}
    all_jobs = jobs(root)
    renders = {spec["source"]["id"] if isinstance(spec.get("source"), dict) else spec.get("source"): job
               for job, kind, spec, state in all_jobs if kind == "pixels" and state == "done"}
    for job, kind, spec, state in all_jobs:
        if kind == "h3" and state == "done" and spec.get("action_id") in by_id:
            taken[(node_key(by_id[spec["action_id"]]), spec["direction"])] = (job, spec)
    masters = {}
    clips, files, provenance, qa_rows = [], {}, {}, {}
    for (key, direction), (job, spec) in sorted(taken.items()):
        if key.startswith("custom"):
            continue
        render = renders.get(job)
        if not render:
            raise ValueError(f"{preset} {key} {direction} has no finished ToonOut render")
        source, paths = foreground(root, render)
        lo, hi = loop_range(paths, spec["action"])
        clip_key = f"{key}-{direction}"
        names, rgba, packed = frame_set(paths, lo, hi, clip_key)
        files.update(packed)
        receipt = read(root / "runs" / job / "job.json")
        masters[direction] = spec["master"]["sha256"]
        times = durations(hi - lo, spec["settings"]["fps"])
        label = {loc: f"{titles[key][loc]} · {direction}" for loc in ("en", "zh-CN")}
        clips.append(dict(key=clip_key, node=key, label=label, direction=direction, action=spec["action"],
                          provider="minimax-h3+toonout", mode="rgba", frames=names, frame_rgba=rgba,
                          durations=[str(t / 1000) for t in times], fps=str(spec["settings"]["fps"]), pixel_options={},
                          recipe=dict(kind="node", seed=spec["seed"], background=spec["background"],
                                      master_sha256=spec["master"]["sha256"], prompt_version=spec.get("prompt_version"),
                                      final_prompt_sha256=hashlib.sha256(spec["final_prompt"].encode()).hexdigest(),
                                      selection=dict(start=lo, stop=hi, durations_ms=times))))
        provenance[clip_key] = dict(h3_job=job, matte_job=render, frame_range=[lo, hi], prompt_id=receipt.get("prompt_id"),
                                    prompt_sha256=receipt["prompt_sha256"], graph_sha256=receipt["graph_sha256"])
        if row := scores.get(f"{preset}-{clip_key}-s{spec['seed']}"):
            qa_rows[clip_key] = row
    for special in config["specials"]:
        run_root = specials / preset
        frozen = read(run_root / "runs" / special["run"] / "frozen-request.json")
        receipt = read(run_root / "runs" / special["run"] / "job.json")
        prompt = (run_root / "runs" / special["run"] / "prompt.txt").read_text(encoding="utf-8")
        if core.digest(run_root / "runs" / special["run"] / "prompt.txt") != receipt["prompt_sha256"]:
            raise ValueError(f"Frozen prompt changed: {special['key']}")
        direction = frozen["direction"]
        if masters.get(direction) and masters[direction] != frozen["master"]["sha256"]:
            raise ValueError(f"{special['key']} was made from a different {direction} master")
        _, paths = foreground(run_root, special["pixels"])
        node = next(e["key"] for e in entries if e["key"] == f"custom-{direction}")
        names, rgba, packed = frame_set(paths, 0, len(paths), special["key"])
        files.update(packed)
        times = durations(len(paths), frozen["settings"]["fps"])
        clips.append(dict(key=special["key"], node=node, label={loc: f"{titles[node][loc]} · {direction}" for loc in ("en", "zh-CN")},
                          direction=direction, action="custom", provider="minimax-h3+toonout", mode="rgba",
                          frames=names, frame_rgba=rgba, durations=[str(t / 1000) for t in times],
                          fps=str(frozen["settings"]["fps"]), pixel_options={"loop": False},
                          recipe=dict(kind="verbatim", prompt=prompt, seed=frozen["seed"], background=frozen["background"],
                                      settings=frozen["settings"], loop=False, master_sha256=frozen["master"]["sha256"])))
        provenance[special["key"]] = dict(h3_job=special["run"], matte_job=special["pixels"], frame_range=[0, len(paths)],
                                          prompt_id=receipt.get("prompt_id"), prompt_sha256=receipt["prompt_sha256"],
                                          graph_sha256=receipt["graph_sha256"])
    if raw := config.get("raw"):
        key, direction = raw.rsplit("-", 1)
        job, spec = taken[(key, direction)]
        paths = sorted((root / "runs" / job / "raw-source").glob("*.png"))
        lo, hi = next((c["recipe"]["selection"]["start"], c["recipe"]["selection"]["stop"]) for c in clips if c["key"] == raw)
        names, rgba, packed = frame_set(paths, lo, hi, "raw-" + raw)
        files.update(packed)
        clips.append(dict(key="raw-" + raw, label={"en": f"Raw H3 · Walk · {direction}", "zh-CN": f"H3 原片 · 行走 · {direction}"},
                          direction=direction, provider="minimax-h3", mode="toonout", background=spec["background"],
                          frames=names, frame_rgba=rgba, durations=[str(t / 1000) for t in durations(hi - lo)],
                          fps="24", pixel_options={}, auto_pixels=False))
    meta = {"version": 2, "id": config["id"], "preset": preset, "name": catalog["name"],
            "global_prompt": meta_rows.get("global_prompt", {}), "pixel_recipe": catalog.get("pixel_recipe"),
            "prompt_version": prompts.PROMPT_VERSION, "nodes": entries, "clips": clips}
    files["PROVENANCE.json"] = json.dumps(provenance, ensure_ascii=False, indent=1).encode()
    files["QA.json"] = json.dumps(qa_rows, ensure_ascii=False, indent=1).encode()
    archive = output / f"{config['id']}.zip"
    samples.build_zip(archive, meta, files)
    preview = output / f"{config['id']}.webp"
    walk = next(c for c in clips if c["key"] == "walk-S")
    sprite_preview(root, taken[("walk", "S")][0], renders, preview, walk)
    print(preset, archive.stat().st_size // 1024, "KiB", len(clips), "clips", flush=True)
    return dict(id=config["id"], preset=preset, name=catalog["name"], summary=config["summary"],
                zip=archive.name, sha256=core.digest(archive), size=archive.stat().st_size,
                preview={"path": preview.name, "sha256": core.digest(preview)})


def sprite_preview(root, job, renders, dest, clip):
    """Home-page preview: the finished 128 px walk loop of the south view."""
    result = read(root / "runs" / renders[job] / "sprites" / "result.json")
    variant = next(v for v in result["variants"] if v["size"] == 128)
    manifest = read(core.contained(root, variant["manifest"]))
    lo, hi = clip["recipe"]["selection"]["start"], clip["recipe"]["selection"]["stop"]
    frames = []
    for row in manifest["frames"][lo:hi]:
        with Image.open(core.contained(root, variant["manifest"]).parent / row["path"]) as image:
            frames.append(image.convert("RGBA"))
    frames[0].save(dest, save_all=True, append_images=frames[1:], duration=clip["recipe"]["selection"]["durations_ms"],
                   loop=0, lossless=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--qa", type=Path, required=True)
    parser.add_argument("--specials", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--characters", default="acheng,deepseek,moon")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    scores_path = args.qa / "review" / "qa-scores.json"
    scores = read(scores_path) if scores_path.exists() else {}
    rows = [pack(key, args.qa, args.specials, args.output, scores) for key in args.characters.split(",")]
    core.write_json(args.output / "index.json", {"version": 1, "samples": rows})


if __name__ == "__main__":
    main()
