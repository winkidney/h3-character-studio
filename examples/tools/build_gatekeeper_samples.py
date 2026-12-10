"""Bundle the Gatekeeper cycles from reviewed Studio runs and lossless repaired frames.

Pass the two role folders' parent as --production. Under each role, project/
is the Studio project and review/finish-DIR.json names its H3 run and pixel
render, with the exclusive raw-frame selection and the visual review notes.
For each sample back up the full-resolution foreground before the final BOX
pass, so offline Studio reproduces the delivered PNGs without CUDA.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import shutil
from pathlib import Path

from PIL import Image

from build_samples import read, workspace
from h3_character_studio import core, prompts
from h3_character_studio.studio import pixels, runtime, samples
from h3_character_studio.studio.presets import Catalog

ROLES = {"b": "gatekeeper-pixel64", "normal": "gatekeeper-original"}


def frame_record(image_path):
    with Image.open(image_path) as image:
        if image.mode != "RGBA" or image.size != (768, 768):
            raise ValueError("Expected an original-size transparent H3 foreground")
        digest = samples.rgba_digest(image)
        data = samples.webp_bytes(image)
    with Image.open(io.BytesIO(data)) as image:
        if samples.rgba_digest(image) != digest:
            raise ValueError("Lossless WebP round trip changed a foreground frame")
    return digest, data


def capture_clip(work, entry, direction, title, pool):
    root = work / "project"
    review = read(work / "review" / f"finish-{direction}.json")
    h3_path = root / "runs" / review["h3"]
    matte = root / "runs" / review["rendering"]
    frozen, receipt = read(h3_path / "frozen-request.json"), read(h3_path / "job.json")
    settings = frozen["settings"]
    if (frozen["direction"] != direction or frozen["action"] != "walk" or not frozen["loop"]
            or [settings[k] for k in ("width", "height", "frames", "fps", "steps")] != [768, 768, 56, 24, 40]
            or frozen["generation_reference"]["sha256"] != entry["directions"][direction]["sha256"]
            or frozen["identity_reference"]["sha256"] != entry["design"]["sha256"]
            or core.digest(h3_path / "prompt.txt") != receipt["prompt_sha256"]):
        raise ValueError(f"{direction}: H3 receipt does not match the template and default 40-step recipe")

    start, stop = (review["selection"][k] for k in ("start", "stop"))
    raw = read(h3_path / "raw-source/source.json")["frames"][start:stop]
    result = read(matte / "sprites/result.json")
    if external := review.get("external_matting"):
        source = read(matte / "frozen-request.json")["source"]
        origin = source["provenance"]
        if (source["id"] != result["source"] or source["mode"] != "rgba"
                or origin["provider"] != "external-matte" or origin["tool"] != external["tool"]):
            raise ValueError(f"{direction}: external foreground metadata changed")
        cut = read(root / "assets" / origin["derived_from"] / "source.json")
        if [f["sha256"] for f in cut["frames"]] != [f["sha256"] for f in raw]:
            raise ValueError(f"{direction}: external foreground does not derive from the selected raw frames")
        prepared = source["frames"]
    else:
        prepared = read(matte / "edge-repair/repaired.json")["frames"]
    paths = pixels.verified(root, prepared)
    variant_sizes = [v["size"] for v in result["variants"]]
    if (not 0 <= start < stop <= settings["frames"] or len(raw) != len(paths)
            or len(paths) != result["frame_count"] or variant_sizes != entry["pixel_recipe"]["sizes"]):
        raise ValueError(f"{direction}: inconsistent interval, foreground or sizes")

    expected_source = [row["sha256"] for row in raw]
    render_inputs = [row["sha256"] for row in prepared] if external else expected_source
    durations = [row["duration"] for row in raw]
    final_frames = {}
    for v in result["variants"]:
        fs = v["frames"]
        if ([f["source_sha256"] for f in fs] != render_inputs
                or [f["duration"] for f in fs] != durations):
            raise ValueError(f"{direction}: finished frames do not trace to the selected H3 interval")
        digests = []
        for frame in fs:
            with Image.open(core.contained(root, frame["path"])) as image:
                digests.append(samples.rgba_digest(image))
        final_frames[str(v["size"])] = digests

    key = f"walk-{direction}"
    frames, hashes, payload = [], [], {}
    for i, (digest, data) in enumerate(pool.map(frame_record, paths)):
        name = f"frames/{key}/{i:03d}.webp"
        frames.append(name)
        hashes.append(digest)
        payload[name] = data
    replay_matting = {} if external else {k: result["options"][k] for k in ("max_edge_fit_error", "dark_edge_repair")}
    clip = dict(key=key, node="walk", label={loc: f"{name} · {direction}" for loc, name in title.items()},
                action="walk", direction=direction, mode="rgba", frames=frames,
                provider="minimax-h3+chroma-key-workbench" if external else "minimax-h3+toonout",
                frame_rgba=hashes, durations=durations, fps=str(settings["fps"]),
                pixel_options=dict(sizes=variant_sizes, edge_finish=True, loop=True),
                recipe=dict(kind="node", seed=frozen["seed"], background=frozen["background"],
                            master_sha256=frozen["master"]["sha256"], prompt_version=frozen["prompt_version"],
                            final_prompt_sha256=hashlib.sha256(frozen["final_prompt"].encode()).hexdigest(),
                            selection={"start": start, "stop": stop}, pixel_options=replay_matting,
                            **({"auto_pixels": False} if external else {})))
    evidence = dict(h3_run=review["h3"], pixel_render=review["rendering"], frame_range=[start, stop],
                    direction_sha256=frozen["generation_reference"]["sha256"],
                    identity_sha256=frozen["identity_reference"]["sha256"], raw_frame_sha256=expected_source,
                    prompt_sha256=receipt["prompt_sha256"], graph_sha256=receipt["graph_sha256"],
                    seed=frozen["seed"], settings=settings, matting=replay_matting, final_frame_rgba=final_frames,
                    **({"external_matting": external} if external else {}))
    return clip, evidence, payload, review


def pack(role, production, output, catalog):
    work, preset = production / role, ROLES[role]
    entry = catalog.entry(preset)
    id = preset + "-v1"
    [action] = workspace(work / "project")["action_nodes"]
    [authored] = entry["actions"]
    title = authored["name"]
    node = {**action, "common": {**action["common"], "auto_pixels": True}, "name": title}
    del node["id"]
    clips, provenance, payload, qa = [], {}, {}, {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for d in runtime.DIRECTIONS:
            clip, origin, files, review = capture_clip(work, entry, d, title, pool)
            clips.append(clip)
            provenance[clip["key"]] = origin
            payload.update(files)
            qa[clip["key"]] = review
            print(id, d, len(clip["frames"]), flush=True)
    meta = dict(version=2, id=id, preset=preset, name=entry["name"], global_prompt=entry["global_prompt"],
                pixel_recipe=entry["pixel_recipe"], prompt_version=prompts.PROMPT_VERSION,
                nodes=[{"key": "walk", "node": node}], clips=clips)
    for name, data in (("PROVENANCE.json", provenance), ("QA.json", qa)):
        payload[name] = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    archive = output / f"{id}.zip"
    samples.build_zip(archive, meta, payload)
    preview = output / f"{id}.webp"
    shutil.copyfile(catalog.asset(preset, "preview")[0], preview)
    sizes = "64×64" if role == "b" else "128×128 / 256×256"
    return dict(id=id, preset=preset, name=entry["name"],
                summary={"en": f"Eight-direction brisk walk · {sizes}", "zh-CN": f"八向果断快步循环 · {sizes}"},
                zip=archive.name, sha256=core.digest(archive), size=archive.stat().st_size,
                preview={"path": preview.name, "sha256": core.digest(preview)})


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--production", type=Path, required=True)
    parser.add_argument("--presets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--roles", nargs="+", choices=tuple(ROLES), default=list(ROLES))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    index = args.output / "index.json"
    data = read(index) if index.exists() else {"version": 1, "samples": []}
    catalog = Catalog(args.presets)
    for role in args.roles:
        entry = pack(role, args.production, args.output, catalog)
        data["samples"] = [old for old in data["samples"] if old["id"] != entry["id"]]
        data["samples"].append(entry)
    index.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
