"""Render the packaged sample offline and verify its actual exported files."""
import argparse
import hashlib
import base64
from bisect import bisect_right
from fractions import Fraction
from html import escape
from itertools import accumulate
from pathlib import Path
import shutil
import time

import numpy as np
from PIL import Image, ImageDraw

from h3_character_studio import core
from h3_character_studio.studio import locomotion, tail_sway
from h3_character_studio.studio.worker import Studio
from build_whale_sample import ACTIONS, read
import whale_cardinal_phases


COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def require(condition, label):
    if not condition:
        raise ValueError(label)


def rgba(path):
    with Image.open(path) as im:
        return im.convert("RGBA")


def render_offline(sample, work):
    app = Studio(work, sample)
    try:
        project = app.open_sample()
        limit = time.monotonic() + 90
        while True:
            state = project.snapshot()
            if all(j["state"] == "done" for j in state["jobs"]):
                break
            failures = [j for j in state["jobs"] if j["state"] not in ("queued", "running", "done")]
            if failures or time.monotonic() >= limit:
                raise ValueError(f"Offline pixel jobs did not finish: {failures}")
            time.sleep(.15)
        require(not state["jobs"] or {j["kind"] for j in state["jobs"]} == {"pixels"}, "Offline invoked a provider")
        return app, project, state
    except BaseException:
        app.close()
        raise


def inspect_clip(sample, export, clip, recipe, evidence):
    options = recipe["pixel_options"]
    untouched = evidence.get("preserve_take") is True
    direction = clip["direction"]
    variant = {v["size"]: v for v in clip["variants"]}
    require(set(variant) == {128, 256}, "Missing export scales")
    stack = {size: [rgba(export / row["path"]) for row in v["frames"]] for size, v in variant.items()}
    first = stack[128]
    ticks = [Fraction(row["duration"]) for row in variant[128]["frames"]]
    require(ticks == list(map(Fraction, recipe["durations"])), "Offline export changed reviewed cadence")
    require(len(first) == len(stack[256]) and [64, 120] == variant[128]["pivot"]
            and [128, 240] == variant[256]["pivot"] and all(v["loop"] for v in variant.values()), "Incorrect pivot or loop")
    for a, b in zip(first, stack[256]):
        require(a.size == (128, 128) and b.size == (256, 256), "Incorrect sprite size")
        if not untouched:
            require(a.resize(b.size, Image.Resampling.NEAREST).tobytes() == b.tobytes(), "Scales diverge")
        box = a.getbbox()
        require(box and 0 < box[0] < box[2] < 128 and 0 < box[1] < box[3] < 128, "Sprite clips canvas")
        require(np.isin(np.asarray(a)[:, :, 3], [0, 255]).all(), "Soft alpha in native sprite")
    preview = export / variant[128]["manifest"]
    manifest = read(preview)
    report = manifest["motion_processing"].get("native")
    preview = preview.with_name("preview.webp")
    with Image.open(preview) as im:
        require(im.is_animated and im.info.get("loop") == 0, "Lossless WebP loop missing")
        duration = 0
        for index in range(im.n_frames):
            im.seek(index)
            im.load()
            duration += im.info["duration"]
        require(duration == evidence["period_ms"], "WebP timing changed")
    verified = dict(frames=len(first), period_ms=duration, webp_sha256=core.digest(preview))
    if untouched:
        require(not options and not manifest["motion_processing"], "Unmodified take has motion edits")
        require(evidence["source_frame_range"] == [0, len(first)], "Unmodified take was trimmed")
        foreground = []
        for i, name in enumerate(recipe["frames"]):
            im = rgba(sample / name)
            foreground.append(im)
            frame = np.asarray(im).copy()
            frame[:, :, 3] = np.where(frame[:, :, 3] >= 128, 255, 0)
            frame[frame[:, :, 3] == 0, :3] = 0
            frame = Image.fromarray(frame)
            for size, outputs in stack.items():
                row = variant[size]["frames"][i]
                require(row["source_index"] == i and row["source_sha256"] == recipe["frame_sha256"][i],
                        "Unmodified take lost H3 frame order or identity")
                require(outputs[i].tobytes() == frame.resize((size,size), Image.Resampling.NEAREST).tobytes(),
                        "Export differs from a plain resize of the recovered H3 foreground")
        verified.update(source_take_unchanged=True, frame_geometry_edits=0,
                        effective_h3_reference_sha256=evidence["generation_reference_sha256"])
        phase_checks = evidence["review"].get("depth_walk_checks")
        if phase_checks:
            reference = core.contained(sample, recipe["recipe"]["generation_reference"]["path"])
            require(core.digest(reference) == evidence["generation_reference_sha256"], "H3 reference changed")
            verified["depth_timing"] = whale_cardinal_phases.verify_depth(
                direction, first, foreground, rgba(reference), phase_checks)
    elif "foot_contact" in options:
        layout = options["foot_contact"]
        supports = [locomotion.visible_sole(im, layout["feet"]) for im in first]
        require({y for y, x in supports} == {120}, "A reviewed exported walk left the support line")
        require(len({im.tobytes() for im in first}) >= 8, "Walk has no distinct stance progression")
        cardinal = evidence["review"].get("cardinal_phase_checks")
        if cardinal is None:
            require(len({tuple(x) for y, x in supports}) >= 5, "Walk has insufficient contact changes")
        notes = evidence["review"]["phases"]
        head_span = max(im.getbbox()[1] for im in first) - min(im.getbbox()[1] for im in first)
        require(head_span <= 7, "Pose bounced excessively above the registered floor")
        verified.update(sole_y=120, maximum_y_correction=max(map(abs, report["vertical_adjustments"])),
                        head_y_span=head_span, floor_specks_removed=sum(report["detached_floor_pixels_removed"]),
                        reviewed_poses=[{**item, "native_support_x": supports[item["source_frame"] -
                                         evidence["source_frame_range"][0]][1]} for item in notes])
        if cardinal is not None:
            verified["cardinal_timing"] = whale_cardinal_phases.verify(
                direction, first, rgba(sample / "masters" / f"{direction}.png"),
                evidence["source_frame_range"][0], cardinal)
    else:
        master = np.asarray(rgba(sample / "masters" / f"{direction}.png")).copy()
        master[master[:, :, 3] == 0] = 0
        spec = options["tail_sway"]
        owned = tail_sway.prepare_mask(spec["polygon"]) & (master[:, :, 3] == 255)
        static = (master[:, :, 3] == 255) & ~owned
        envelope = np.zeros_like(owned)
        for dx in range(-spec["amplitude"], spec["amplitude"] + 1):
            envelope |= np.roll(owned, dx, axis=1)
        frozen = static | ~envelope
        require(first[0].tobytes() == master.tobytes(), "Tail idle does not start at the original master")
        for im in first:
            require(np.array_equal(np.asarray(im)[frozen], master[frozen]), "Idle changed non-tail pixels")
        require(len({im.tobytes() for im in first}) >= 3, "Tail sway is static")
        require(min(report["displacement_px"]) < -1 and max(report["displacement_px"]) > 1
                and report["vertical_displacement_px"] == 0 and report["all_tail_attachments_connected"],
                "Tail did not sway laterally while staying attached")
        verified.update(frozen_body_pixels=int(static.sum()), tail_amplitude=spec["amplitude"],
                        measured_source_range=report["measured_range_px"], outside_tail_changed_pixels=0)
    edges = [round(t * 1000) for t in accumulate([Fraction(0), *ticks])]
    return first, [b-a for a,b in zip(edges, edges[1:])], preview, verified


def ensemble(results, action, path):
    selected = [results[f"{action}-{d}"] for d in COMPASS]
    timelines = [list(accumulate([0, *duration])) for _, duration, _, _ in selected]
    edges = sorted({t for timeline in timelines for t in timeline})
    canvases = []
    for t in edges[:-1]:
        canvas = Image.new("RGB", (608, 308), "#282d36")
        draw = ImageDraw.Draw(canvas)
        for i, (direction, (sprites, _, _, _), ticks) in enumerate(zip(COMPASS, selected, timelines)):
            frame = sprites[bisect_right(ticks, min(t, ticks[-1] - 1)) - 1]
            x, y = i % 4 * 152, i // 4 * 154
            draw.text((x + 7, y + 5), direction, fill="#f2eee0")
            canvas.paste(frame, (x + 12, y + 15), frame)
        canvases.append(canvas)
    canvases[0].save(path, save_all=True, append_images=canvases[1:], lossless=True, loop=0,
                     duration=[b - a for a, b in zip(edges, edges[1:])])


def board(previews, results):
    style = (
        ":root{color-scheme:dark light;font:15px system-ui}body{margin:auto;max-width:1120px;padding:30px 18px}"
        "h1{font-size:2rem;margin-bottom:4px}p{max-width:48rem;line-height:1.5}.grid{display:grid;gap:12px;"
        "grid-template-columns:repeat(auto-fit,minmax(256px,1fr))}article{border:1px solid #82889680;"
        "border-radius:10px;padding:12px}h2{font-size:1rem;margin:0 0 10px}.pair{display:flex;gap:8px}"
        "figure{margin:0;text-align:center;flex:1}img{width:100%;max-width:128px;aspect-ratio:1;image-rendering:pixelated;"
        "display:block;margin:auto;background:#383e49;border-radius:4px}figcaption{font-size:12px;margin-top:5px}"
    )
    parts = ["<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,"
             f"initial-scale=1'><title>DeepSeek Whale Girl</title><style>{style}</style><main>"
             "<h1>DeepSeek Whale Girl</h1><p>Eight independently framed directions. Walks alternate support at the "
             "same native floor. The idle reuses the approved pose and moves only the attached tail.</p><div class=grid>"]
    for d in COMPASS:
        parts.append(f"<article><h2>{d}</h2><div class=pair>")
        for action, name in ACTIONS.items():
            measured = results[f"{action}-{d}"][3]
            data = base64.b64encode((previews / f"{action}-{d}.webp").read_bytes()).decode()
            parts.append(f"<figure><img alt='{escape(name)} {d}' src='data:image/webp;base64,{data}'>"
                         f"<figcaption>{escape(name)} · {measured['period_ms']/1000:g}s</figcaption></figure>")
        parts.append("</div></article>")
    return "".join(parts) + "</div></main></html>"


def verify(sample, output):
    output.mkdir(parents=True, exist_ok=False)
    authored = read(sample / "sample.json")
    provenance = read(sample / "PROVENANCE.json")
    recipes = {clip["key"]: clip for clip in authored["clips"] if "recipe" in clip}
    # Unmatted raw clips let users try a matting method offline; they are never finished automatically.
    raw = [clip for clip in authored["clips"] if "recipe" not in clip]
    expected = {f"{action}-{d}" for d in COMPASS for action in ACTIONS}
    require(set(recipes) == expected and len(recipes) == len(expected), "Missing an authored direction or action")
    for clip in raw:
        require(clip.get("auto_pixels") is False and clip["mode"] == "toonout", "Raw sample clips must wait for a matting choice")
        require(provenance["clips"][clip["key"]]["raw_frame_sha256"] == clip["frame_sha256"], "Raw sample frames changed")
        require([hashlib.sha256((sample / path).read_bytes()).hexdigest() for path in clip["frames"]] == clip["frame_sha256"],
                "Raw sample file does not match its hash")
    app, project, state = render_offline(sample, output / "offline-profile")
    try:
        require(len(state["renders"]) == len(expected) and len(state["sources"]) == len(expected) + len(raw)
                and set(state["masters"]) == set(COMPASS), "Wrong offline master or take count")
        for d, id in state["masters"].items():
            require(project.artifact(id)["sha256"] == provenance["masters"][d]["sha256"], "Approved master was reframed")
        for source in state["sources"]:
            key = source["provenance"].get("sample_recipe")
            if key is None:
                continue
            job = app.sample_recipe(project, source["id"])
            require(job["master"]["sha256"] == provenance["masters"][source["direction"]]["sha256"],
                    "Sample regeneration picked the wrong master")
            authored_recipe = recipes[key]["recipe"]
            require(job["pixel_options"] == {**recipes[key]["pixel_options"], **authored_recipe["selection"]},
                    "Sample regeneration changed the recorded processing")
            require(job.get("generation_reference", {}).get("sha256") ==
                    authored_recipe.get("generation_reference", {}).get("sha256"),
                    "Sample regeneration picked the wrong high-resolution reference")
        export = Path(project.export(output, [r["id"] for r in state["renders"]])["folder"])
        by_label = {rec["label"]: key for key, rec in recipes.items()}
        previews = output / "previews"
        previews.mkdir()
        results = {}
        for clip in read(export / "character.json")["clips"]:
            key = by_label[clip["label"]]
            results[key] = inspect_clip(sample, export, clip, recipes[key], provenance["clips"][key])
            shutil.copyfile(results[key][2], previews / f"{key}.webp")
        require(set(results) == expected, "Missing an exported clip")
        for action in ACTIONS:
            ensemble(results, action, output / f"{action}-8way.webp")
        (output / "preview.html").write_text(board(previews, results), encoding="utf-8")
        core.write_json(output / "QA.json", dict(sample=authored["id"], master_count=len(state["masters"]),
                        checks="actual offline Studio PNG, atlas, lossless WebP and exact rational manifest export",
                        visual_review="authoring phase notes; no human approval decision",
                        clips={key: value[3] for key, value in results.items()}))
        print(export)
    finally:
        app.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    verify(args.sample.resolve(), args.output.resolve())
