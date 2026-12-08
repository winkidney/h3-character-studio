"""Open every bundled sample offline, finish it, export it and check the files.

No GPU and no H3 runtime are needed: the frames are finished ToonOut output.
For each sample this unpacks the ZIP into a fresh Studio home, waits for the
pixel jobs, exports 128 and 256 px, and checks that every recipe still resolves
against the approved masters. Generic recipes must rebuild the exact prompt they
were made with, unless the built-in text has since changed (reported, not fatal).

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
        clips = {c["key"]: c for c in meta["clips"]}
        limit = time.monotonic() + 1800
        while any(j["state"] in ("queued", "running") for j in p.snapshot()["jobs"]):
            require(time.monotonic() < limit, "Pixel jobs did not finish in 30 minutes")
            time.sleep(1)
        snapshot = p.snapshot()
        failed = [(j["label"], j.get("error")) for j in snapshot["jobs"] if j["state"] != "done"]
        require(not failed, f"Pixel jobs failed: {failed}")
        sources = {s["provenance"].get("sample_recipe") or s["label"]: s for s in snapshot["sources"]}
        require(len(snapshot["sources"]) == len(clips), "Every clip becomes one source")
        expected_renders = sum(1 for c in clips.values() if c.get("auto_pixels", True))
        require(len(snapshot["renders"]) == expected_renders, "Every finished clip has one pixel render")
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
            report["clips"][name] = row
        out = work / "export"
        out.mkdir()
        folder = Path(p.export(out, [r["id"] for r in snapshot["renders"]], [128, 256])["folder"])
        for size in (128, 256):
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
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    index = json.loads((args.sample / "samples/index.json").read_text(encoding="utf-8"))
    reports = []
    for row in index["samples"]:
        work = args.output / row["id"]
        work.mkdir()
        reports.append(verify(args.sample, row["id"], work))
        drifted = [k for k, v in reports[-1]["clips"].items() if v.get("prompt_reproduced") is False]
        print(row["id"], "ok", f"{len(reports[-1]['clips'])} clips", f"prompt drift: {drifted}" if drifted else "", flush=True)
    (args.output / "report.json").write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
