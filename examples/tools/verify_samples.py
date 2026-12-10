"""Open every bundled sample offline, finish it, export it and check the files.

No GPU and no H3 runtime are needed: the bundled foreground is already recovered.
For each sample this unpacks the ZIP into a fresh Studio home, waits for the
pixel jobs, exports the sample's sizes, and checks that every recipe still resolves
against the approved masters. Generic recipes must rebuild the exact prompt they
were made with, unless the built-in text has since changed (reported, not fatal).
Samples with frame-level provenance also verify the finished pixel digests.

    PYTHONPATH=src .venv/bin/python examples/tools/verify_samples.py --sample examples/desktop --output OUT
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from h3_character_studio import core  # noqa: E402
from h3_character_studio.studio import pixels, samples  # noqa: E402
from h3_character_studio.studio.worker import Studio  # noqa: E402


def require(condition, label):
    if not condition:
        raise ValueError(label)


def verify(sample_folder, key, work):
    studio = Studio(work / "home", sample_folder)
    report = {"sample": key, "clips": {}}
    try:
        studio.open_sample(key, "zh-CN")
        p = studio.active
        meta = studio.samples.meta(key)
        provenance_file = studio.samples.unpacked(key) / "PROVENANCE.json"
        provenance = json.loads(provenance_file.read_text(encoding="utf-8")) if provenance_file.is_file() else {}
        clips = {c["key"]: c for c in meta["clips"]}
        limit = time.monotonic() + 1800
        while any(j["state"] in ("queued", "running") for j in p.snapshot()["jobs"]):
            require(time.monotonic() < limit, "Pixel jobs did not finish in 30 minutes")
            time.sleep(1)
        snapshot = p.snapshot()
        failed = [(j["label"], j.get("detail")) for j in snapshot["jobs"] if j["state"] != "done"]
        require(not failed, f"Pixel jobs failed: {failed}")
        sources = {s["provenance"].get("sample_recipe") or s["label"]: s for s in snapshot["sources"]}
        require(len(snapshot["sources"]) == len(clips), "Every clip becomes one source")
        expected_renders = sum(1 for c in clips.values() if c.get("auto_pixels", True))
        require(len(snapshot["renders"]) == expected_renders, "Every finished clip has one pixel render")
        renders = {r["source"]: r for r in snapshot["renders"]}
        for name, clip in clips.items():
            row = {"frames": len(clip["frames"])}
            if "recipe" in clip:
                source = sources[name]
                spec = studio.sample_recipe(p, source["id"])
                row["recipe"] = clip["recipe"]["kind"]
                if clip["recipe"]["kind"] == "node":
                    digest = hashlib.sha256(spec["final_prompt"].encode()).hexdigest()
                    row["prompt_reproduced"] = digest == clip["recipe"]["final_prompt_sha256"]
                else:
                    require(spec["prompt"] == clip["recipe"]["prompt"], f"{name}: frozen text changed")
            if expected := provenance.get(name, {}).get("final_frame_rgba"):
                render = renders[sources[name]["id"]]
                require({str(v["size"]) for v in render["variants"]} == set(expected), f"{name}: sizes changed")
                require(row.get("prompt_reproduced") is True, f"{name}: H3 replay text changed")
                evidence = provenance[name]
                require(spec["identity_reference"]["sha256"] == evidence["identity_sha256"]
                        and spec["generation_reference"]["sha256"] == evidence["direction_sha256"]
                        and spec["settings"] == evidence["settings"] and spec["seed"] == evidence["seed"],
                        f"{name}: H3 replay inputs changed")
                require(all(spec["pixel_options"][k] == v for k, v in evidence.get("matting", {}).items()),
                        f"{name}: ToonOut replay settings changed")
                require(spec["auto_pixels"] is (not bool(evidence.get("external_matting"))),
                        f"{name}: the original matting route was not retained")
                for variant in render["variants"]:
                    frames = variant["frames"]
                    digests = []
                    for frame in frames:
                        with Image.open(core.contained(p.root, frame["path"])) as image:
                            digests.append(samples.rgba_digest(image))
                    require(digests == expected[str(variant["size"])], f"{name}: offline pixels differ from the finish")
                    require([f["duration"] for f in frames] == clip["durations"], f"{name}: frame timing changed")
                row["pixels_reproduced"] = True
            report["clips"][name] = row
        out = work / "export"
        out.mkdir()
        sizes = p.get("canvas_draft").get("export_sizes", pixels.DEFAULT_SIZES)
        folder = Path(p.export(out, [r["id"] for r in snapshot["renders"]], sizes)["folder"])
        for size in sizes:
            atlases = list(folder.rglob(f"{size}/atlas.png"))
            require(len(atlases) == expected_renders, f"One {size}px atlas per finished clip")
            with Image.open(atlases[0]) as atlas:
                require(atlas.mode == "RGBA", "Atlas keeps transparency")
        report["export"] = str(folder)
    finally:
        studio.close()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sample", type=Path, default=ROOT / "examples/desktop")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--only", nargs="+", help="Verify only these sample IDs")
    args = parser.parse_args()
    index = json.loads((args.sample / "samples/index.json").read_text(encoding="utf-8"))
    if args.only and set(args.only) - {r["id"] for r in index["samples"]}:
        parser.error("Unknown sample ID in --only")
    args.output.mkdir(parents=True, exist_ok=False)
    reports = []
    for row in index["samples"]:
        if args.only and row["id"] not in args.only:
            continue
        work = args.output / row["id"]
        work.mkdir()
        reports.append(verify(args.sample, row["id"], work))
        drifted = [k for k, v in reports[-1]["clips"].items() if v.get("prompt_reproduced") is False]
        print(row["id"], "ok", f"{len(reports[-1]['clips'])} clips", f"prompt drift: {drifted}" if drifted else "", flush=True)
    (args.output / "report.json").write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
