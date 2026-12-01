"""Assemble the offline whale-girl sample from reviewed local Studio takes."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import shutil

from h3_character_studio import core, workflow
from h3_character_studio.studio import pixels, runtime


DIRECTIONS = ("S", "N", "NE", "E", "SE", "SW", "W", "NW")
ACTIONS = {"walk": "Walk", "idle-tail": "Tail idle"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def copy_verified(root, source, destination):
    original = core.contained(root, source["path"])
    if core.digest(original) != source["sha256"]:
        raise ValueError(f"Input does not match its receipt: {original.name}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(original, destination)
    if core.digest(destination) != source["sha256"]:
        raise ValueError(f"Input changed during copy: {original.name}")


def durations(take, count):
    weights = take.get("timing_weights", [1] * count)
    if len(weights) != count or any(type(w) is not int or w <= 0 for w in weights):
        raise ValueError("Use one positive timing weight per selected frame")
    period = take["period_ms"]
    edges, elapsed, total = [0], 0, sum(weights)
    for w in weights:
        elapsed += w
        edges.append(round(Fraction(elapsed * period, total)))
    return [b - a for a, b in zip(edges, edges[1:])]


def assemble(direction_manifest, pose_notes, batches, review, destination, *, revision=1):
    if type(revision) is not int or revision < 1:
        raise ValueError("Use a positive sample revision")
    destination.mkdir(parents=True, exist_ok=False)
    master_dir = direction_manifest.parent
    references = read(direction_manifest)
    spec = {
        "id": f"deepseek-whale-girl-v{revision}",
        "name": "DeepSeek Whale Girl",
        "image_provider": "xiaoxiao-renjian-reference-and-imagegen",
        "preserve_master_canvas": True,
        "masters": {},
        "clips": [],
    }
    provenance = {
        "schema_version": 1,
        "sample": spec["id"],
        "workflow": {"comfy": workflow.COMFY_REVISION, "toonout_node": workflow.NODE_REVISION},
        "master_preparation": {key: value for key, value in references.items() if key != "masters"},
        "masters": {},
        "pose_notes": read(pose_notes)["poses"] if pose_notes else {},
        "clips": {},
    }
    for direction in DIRECTIONS:
        reference = references["masters"][direction]
        rel = f"masters/{direction}.png"
        copy_verified(master_dir, {"path": f"masters-v1/{direction}.png", "sha256": reference["sha256"]},
                      destination / rel)
        spec["masters"][direction] = rel
        provenance["masters"][direction] = {**reference, "file": rel}
    expected = {f"{action}-{direction}" for action in ACTIONS for direction in DIRECTIONS}
    if set(review) != expected:
        raise ValueError("The reviewed selection must contain one walk and one tail idle in all eight directions")

    for action, title in ACTIONS.items():
        for direction in DIRECTIONS:
            key = f"{action}-{direction}"
            picked = review[key]
            batch = core.contained(batches, picked["batch"])
            batch_receipt = read(batch / "batch.json")
            source_key = ("tail" if action == "idle-tail" else action) + "-" + direction
            scene = batch_receipt["scenes"][source_key]
            request = scene["request"]
            root = batch / "project"
            raw_dir = root / "runs" / scene["job"]
            raw = read(raw_dir / "raw-source/source.json")
            finished = read(batch / "result.json")
            [render] = [r for r in finished["renders"] if r["source"] == scene["job"]]
            recovery = read(root / "runs" / render["id"] / "foreground/recovered.json")
            lo, hi = picked["range"]
            if not 0 <= lo < hi - 1 < len(raw["frames"]) == len(recovery["frames"]):
                raise ValueError(f"Invalid reviewed timeline: {key}")
            sha = provenance["masters"][direction]["sha256"]
            receipt = read(raw_dir / "job.json")
            if (sha != scene["master_sha256"] or sha != receipt.get("approved_master_sha256", receipt["master_sha256"])
                    or sha != request["master"]["sha256"]):
                raise ValueError(f"Direction master changed in the generation: {key}")
            generation_reference = request.get("generation_reference")
            reference_sha = (generation_reference or request["master"])["sha256"]
            if (reference_sha != receipt["master_sha256"]
                    or reference_sha != core.digest(raw_dir / "master.png")):
                raise ValueError(f"Frozen generation reference changed: {key}")
            graph_sha = core.digest(raw_dir / "workflow.api.json")
            prompt_sha = core.digest(raw_dir / "prompt.txt")
            if graph_sha != receipt["graph_sha256"] or prompt_sha != receipt["prompt_sha256"]:
                raise ValueError(f"Frozen H3 graph or prompt changed: {key}")
            options = picked["pixel_options"]
            preserve_take = picked.get("preserve_take") is True
            if preserve_take:
                if lo != 0 or hi != len(raw["frames"]) or options:
                    raise ValueError(f"An unmodified take cannot be trimmed or corrected: {key}")
                exact_durations = [f["duration"] for f in raw["frames"]]
                if round(sum(map(Fraction, exact_durations)) * 1000) != picked["period_ms"]:
                    raise ValueError(f"The declared duration differs from the native take: {key}")
                timing = {}
            else:
                times = durations(picked, hi - lo)
                exact_durations = [str(Fraction(t, 1000)) for t in times]
                timing = dict(start=lo, stop=hi, durations_ms=times)
            relative = []
            foreground_sha = []
            for index, frame in enumerate(recovery["frames"][lo:hi]):
                name = f"foreground/{key}/{index:03d}.png"
                copy_verified(root, frame, destination / name)
                relative.append(name)
                foreground_sha.append(frame["sha256"])
            poses = []
            for pose in runtime.pose_rows(request.get("poses", []), request["settings"]["frames"]):
                name = f"guides/{key}/{pose['frame']:03d}.png"
                copy_verified(root, pose, destination / name)
                poses.append({**pose, "path": name})
            recipe = dict(settings=request["settings"], prompt=request["prompt"], seed=request["seed"],
                          background=receipt["background"], master_sha256=sha, poses=poses,
                          selection=timing)
            if generation_reference:
                name = f"guides/{key}/generation-reference.png"
                copy_verified(root, generation_reference, destination / name)
                recipe["generation_reference"] = {**generation_reference, "path": name}
            pixels.validate_options({"size": raw["size"], "frames": raw["frames"], "provenance": raw["provenance"]},
                                    {**options, **recipe["selection"]})
            spec["clips"].append(dict(key=key, label=f"{title} · {direction}", direction=direction, action=action,
                                      provider="minimax-h3+toonout", mode="rgba", frames=relative,
                                      frame_sha256=foreground_sha, durations=exact_durations,
                                      pixel_options=options, recipe=recipe))
            provenance["clips"][key] = dict(
                direction=direction, batch=picked["batch"], h3_job=scene["job"], matte_job=render["id"],
                runtime_manifest_sha256=batch_receipt["runtime_manifest_sha256"], prompt_id=receipt["prompt_id"],
                effective_prompt_sha256=prompt_sha, api_graph_sha256=graph_sha, source_frame_range=[lo, hi],
                raw_frame_sha256=[f["sha256"] for f in raw["frames"][lo:hi]], review=picked["visual_review"],
                observed_source_size=raw["size"], period_ms=picked["period_ms"])
            if preserve_take:
                provenance["clips"][key]["preserve_take"] = True
            if generation_reference:
                provenance["clips"][key]["generation_reference_sha256"] = reference_sha
    core.write_json(destination / "sample.json", spec)
    core.write_json(destination / "PROVENANCE.json", provenance)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directions", type=Path, required=True)
    parser.add_argument("--pose-notes", type=Path)
    parser.add_argument("--batches", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--revision", type=int, default=1)
    a = parser.parse_args()
    assemble(a.directions, a.pose_notes, a.batches, read(a.review), a.output, revision=a.revision)


if __name__ == "__main__":
    main()
