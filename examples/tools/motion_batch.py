"""Generate the generic walk/run takes for characters of the online case library in an isolated Studio home.

Each character keeps one project under OUTPUT/<case id>, started from the newest revision of that case. A direction is only queued
again when its current prompt and seed differ from every finished or pending take,
so later rounds rerun exactly the directions whose built-in text changed. --seeds
screens several seeds per direction with the same text.

    PYTHONPATH=src .venv/bin/python examples/tools/motion_batch.py \
        --output output/prompt-v2-qa --runtime RUNTIME_DIR --models-json MODELS_JSON \
        --characters acheng,deepseek,moon --actions walk --directions N,NE,SW,E --seeds 41,42
"""
import argparse
import copy
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rift_frame.studio import runtime, worker  # noqa: E402

ACTIVE = ("queued", "running", "reconcile", "cancelling")


def workspace(p):
    return {key: p.get(key) for key in ("name", "action_nodes", "global_prompt", "canvas_draft")}


def seeded(node, directions, seed):
    """The card with one seed for the given directions, keeping any direction text."""
    if seed is None:
        return node
    node = copy.deepcopy(node)
    for d in directions:
        node["overrides"][d] = {**node["overrides"].get(d, {}), "seed": str(seed)}
    return node


def wanted(studio, p, actions, directions, seed):
    jobs = [p.job(j["id"]) for j in p.snapshot()["jobs"] if j["kind"] == "h3" and j["state"] in ("done", *ACTIVE)]
    ws, needed = workspace(p), []
    for node in ws["action_nodes"]:
        if node["common"]["action"] not in actions:
            continue
        missing = []
        for d in node["directions"]:
            if d not in directions:
                continue
            prompt = studio.dispatch("h3.previewPrompt", dict(project=p.get("id"), direction=d, action=node,
                                                              global_prompt=ws["global_prompt"]))["prompt"]
            if not any(j["spec"]["direction"] == d and j["spec"].get("final_prompt") == prompt
                       and (seed is None or str(j["spec"]["seed"]) == str(seed)) for j in jobs):
                missing.append(d)
        if missing:
            needed.append((seeded(node, missing, seed), missing))
    return ws, needed


def start(studio, key, root, *, basic):
    library = studio.dispatch("library.refresh", {"force": True})
    entry = next((row for row in library["items"] if row["id"] == key), None)
    if not entry:
        raise SystemExit(f"The online case library has no case {key}")
    studio.dispatch("library.open", {"id": key, "revision": entry["versions"][0]["revision"], "mode": "template",
                                     "path": str(root), "basic": basic, "locale": "zh-CN"})
    return studio.active


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True, help="unpacked H3 runtime folder")
    parser.add_argument("--models-json", type=Path, help="models.json of a Studio home that already references the weights")
    parser.add_argument("--characters", default="acheng,deepseek,moon")
    parser.add_argument("--actions", default="walk,run")
    parser.add_argument("--directions", default=",".join(runtime.DIRECTIONS))
    parser.add_argument("--seeds", default=None,
                        help="comma-separated seeds to screen; default keeps each card's own seed")
    parser.add_argument("--keep-seeds", action="store_true",
                        help="keep the --seeds overrides on the cards, so the project (and samples built from it) "
                             "record them; default restores the cards after screening")
    parser.add_argument("--no-process", action="store_true", help="keep raw takes only, skip ToonOut and pixels")
    parser.add_argument("--catalog", action="store_true",
                        help="create projects with the case's own cards (idles and special motions) instead of the basic template")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    out = args.output.resolve()
    home = out / "workshop"
    home.mkdir(parents=True, exist_ok=True)
    if args.models_json and not (home / "models.json").exists():
        # The copied record keeps file identities, so the weights are referenced
        # in place without hashing 52 GB again.
        shutil.copy2(args.models_json, home / "models.json")
    actions, directions = set(args.actions.split(",")), args.directions.split(",")
    studio = worker.Studio(home, checkout=ROOT, dev_runtime=args.runtime)
    try:
        for key in args.characters.split(","):
            root = out / key
            root.mkdir(exist_ok=True)
            p = studio.open(root) if (root / "studio.sqlite").exists() else start(studio, key, root, basic=not args.catalog)
            base = workspace(p)
            for seed in args.seeds.split(",") if args.seeds else [None]:
                ws, needed = wanted(studio, p, actions, directions, seed)
                plan = [(node["common"]["action"], missing) for node, missing in needed]
                print(key, f"seed {seed}" if seed else "", plan or "up to date", flush=True)
                if needed and not args.dry_run:
                    edited = {n["id"]: n for n, _ in needed}
                    ws = {**base, "action_nodes": [edited.get(n["id"], n) for n in base["action_nodes"]]}
                    if args.keep_seeds:
                        base = ws
                    studio.dispatch("h3.enqueueNodes", dict(project=p.get("id"), workspace=ws, actions=[
                        dict(id=node["id"], directions=missing, process=not args.no_process) for node, missing in needed]))
            if args.seeds and not args.dry_run:
                p.save_workspace({"action_nodes": base["action_nodes"]})
            while not args.dry_run and any(j["state"] in ACTIVE for j in p.snapshot()["jobs"]):
                time.sleep(10)
            failed = [(j["id"], j.get("error")) for j in p.snapshot()["jobs"] if j["state"] == "failed"]
            print(key, "done", json.dumps(failed, ensure_ascii=False) if failed else "", flush=True)
    finally:
        studio.close()


if __name__ == "__main__":
    main()
