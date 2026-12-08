"""Measure generic walk/run takes and lay them out for frame-by-frame visual scoring.

For every character project under OUTPUT (see motion_batch.py) this picks the
latest finished take per motion, direction and seed, then writes into OUTPUT/review:

- <preset>-<action>-<dir>-s<seed>.png   contact sheet of every raw frame
- <preset>-<action>-s<seed>-eight.webp  the directions of one seed side by side at real speed
- <preset>-<action>-eight.webp         the newest take of each direction, as a sample would use them
- qa-scores.json                 measurements plus empty visual score fields

The measurements support the visual score; they never replace it. The rubric
is in docs/animation-quality.md ("通用走跑评分").

    PYTHONPATH=src .venv/bin/python examples/tools/motion_qa.py --output output/prompt-v2-qa
"""
import argparse
import json
import sqlite3
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
RUBRIC = {"facing": 20, "gait": 25, "torso": 15, "identity": 15, "loop": 10, "frame": 10, "pixels": 5}


def frames_of(run):
    return sorted((run / "raw-source").glob("*.png"))


def masks(files):
    """Foreground masks against the median border colour of each frame."""
    rows, colours = [], []
    for path in files:
        with Image.open(path) as image:
            rgb = np.asarray(image.convert("RGB")).astype(np.int16)
        border = np.concatenate((rgb[2, ::16], rgb[-3, ::16], rgb[::16, 2], rgb[::16, -3]))
        background = np.median(border, axis=0)
        colours.append(np.abs(border - background).max(axis=1).mean())
        rows.append(np.abs(rgb - background).max(axis=2) > 48)
    return np.stack(rows), colours


def iou(a, b):
    union = np.count_nonzero(a | b)
    return np.count_nonzero(a & b) / union if union else 1.0


def measure(stack, colours, fps):
    boxes, centres, feet = [], [], []
    for mask in stack:
        y, x = np.nonzero(mask)
        top, bottom = int(y.min()), int(y.max())
        boxes.append((top, bottom, int(x.min()), int(x.max())))
        height = bottom - top
        upper = mask[top:top + int(height * 0.45)]
        uy, ux = np.nonzero(upper)
        centres.append(float(ux.mean()) if len(ux) else float(x.mean()))
        # Lowest point on each half of the lower body tells which foot is down.
        lower = mask[top + int(height * 0.8):bottom + 1]
        ly, lx = np.nonzero(lower)
        mid = (lx.min() + lx.max()) / 2
        left, right = ly[lx < mid], ly[lx >= mid]
        feet.append(int(left.max() if len(left) else 0) - int(right.max() if len(right) else 0))
    tops, bottoms = [b[0] for b in boxes], [b[1] for b in boxes]
    heights = [b[1] - b[0] for b in boxes]
    signs = [int(np.sign(f)) for f in feet if abs(f) >= 3]
    contact_changes = sum(1 for a, b in zip(signs, signs[1:]) if a != b)
    # Upper-body shape against the first frame after aligning horizontally:
    # turning into another view changes it far more than arm swing does.
    first_top, first_h = boxes[0][0], heights[0]
    reference = stack[0][first_top:first_top + int(first_h * 0.45)]
    shape = []
    for mask, (top, _, _, _), centre in zip(stack, boxes, centres):
        band = mask[top:top + reference.shape[0]]
        if band.shape != reference.shape:
            band = np.resize(band, reference.shape)
        shape.append(iou(np.roll(band, int(round(centres[0] - centre)), axis=1), reference))
    adjacent = [np.count_nonzero(a ^ b) for a, b in zip(stack, stack[1:])]
    seam = np.count_nonzero(stack[-1] ^ stack[0])
    return {
        "frames": len(stack), "fps": fps,
        "background_noise": round(float(max(colours)), 2),
        "height_median": float(np.median(heights)), "height_span": max(heights) - min(heights),
        "head_span": max(tops) - min(tops), "sole_span": max(bottoms) - min(bottoms),
        "upper_sway_x": round(max(centres) - min(centres), 1),
        "contact_changes": contact_changes,
        "upper_shape_min": round(min(shape), 3), "upper_shape_median": round(float(np.median(shape)), 3),
        "loop_seam_ratio": round(seam / max(1.0, float(np.median(adjacent))), 2),
        "touches_edge": bool(any(b[0] <= 1 or b[2] <= 1 or b[3] >= stack.shape[2] - 2 or b[1] >= stack.shape[1] - 2
                                 for b in boxes)),
    }


def sheet(files, dest, size=128):
    cols = 8
    rows = (len(files) + cols - 1) // cols
    board = Image.new("RGB", (cols * size, rows * (size + 12)), (38, 38, 42))
    draw = ImageDraw.Draw(board)
    for n, path in enumerate(files):
        with Image.open(path) as image:
            board.paste(image.convert("RGB").resize((size, size), Image.Resampling.LANCZOS),
                        (n % cols * size, n // cols * (size + 12)))
        draw.text((n % cols * size + 2, n // cols * (size + 12) + size), str(n), fill="white")
    board.save(dest)


def eight_way(clips, dest, size=192):
    """Raw takes of one motion at real speed, laid out like a compass."""
    layout = {"NW": (0, 0), "N": (1, 0), "NE": (2, 0), "W": (0, 1), "E": (2, 1), "SW": (0, 2), "S": (1, 2), "SE": (2, 2)}
    count = min(len(files) for files, _ in clips.values())
    fps = next(iter(clips.values()))[1]
    boards = []
    for t in range(count):
        board = Image.new("RGB", (3 * size, 3 * (size + 14)), (52, 54, 60))
        draw = ImageDraw.Draw(board)
        for d, (files, _) in clips.items():
            x, y = layout[d]
            with Image.open(files[t]) as image:
                board.paste(image.convert("RGB").resize((size, size), Image.Resampling.LANCZOS), (x * size, y * (size + 14)))
            draw.text((x * size + 4, y * (size + 14) + size), d, fill="white")
        boards.append(board)
    step = [round((k + 1) * 1000 / fps) - round(k * 1000 / fps) for k in range(count)]
    boards[0].save(dest, save_all=True, append_images=boards[1:], duration=step, loop=0, quality=90)


def latest_takes(root):
    db = sqlite3.connect(f"file:{root / 'studio.sqlite'}?mode=ro", uri=True)
    try:
        rows = db.execute("select id, spec, state from job where kind='h3' order by rowid").fetchall()
    finally:
        db.close()
    takes = {}
    for job, spec, state in rows:
        spec = json.loads(spec)
        if state == "done" and spec["action"] in ("walk", "run"):
            takes[spec["action"], spec["direction"], str(spec["seed"])] = (job, spec)
    return takes


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--characters", default="acheng,deepseek,moon")
    args = parser.parse_args()
    review = args.output / "review"
    review.mkdir(exist_ok=True)
    scores_path = review / "qa-scores.json"
    previous = json.loads(scores_path.read_text(encoding="utf-8")) if scores_path.exists() else {}
    characters = args.characters.split(",")
    # Rows of characters not measured this time keep their scores.
    scores = {name: row for name, row in previous.items()
              if not any(name.startswith(f"{key}-") for key in characters)}
    for key in characters:
        root = args.output / key
        if not (root / "studio.sqlite").exists():
            continue
        by_action, newest = {}, {}
        for (action, direction, seed), (job, spec) in latest_takes(root).items():
            files = frames_of(root / "runs" / job)
            if not files:
                continue
            fps = spec["settings"]["fps"]
            name = f"{key}-{action}-{direction}-s{seed}"
            old = previous.get(name, {})
            if old.get("run") == job and (review / f"{name}.png").exists():
                row = old["metrics"]  # Takes never change once finished.
            else:
                stack, colours = masks(files)
                row = measure(stack, colours, fps)
                sheet(files, review / f"{name}.png")
            by_action.setdefault((action, seed), {})[direction] = (files, fps, name)
            newest.setdefault(action, {})[direction] = (files, fps, name)  # takes come in job order
            # Visual scores belong to one take; a new take starts unscored.
            visual = old.get("visual") if old.get("run") == job else None
            scores[name] = {"run": job, "seed": spec["seed"], "prompt_version": spec.get("prompt_version"),
                            "background": spec["background"], "metrics": row,
                            "visual": visual or {**{k: None for k in RUBRIC}, "total": None, "hard_fail": None, "notes": ""}}
        # Height is compared with every take of the same motion, whatever its seed.
        for action in {a for a, _ in by_action}:
            names = [n for (a, _), clips in by_action.items() if a == action for *_, n in clips.values()]
            median = float(np.median([scores[n]["metrics"]["height_median"] for n in names]))
            for n in names:
                scores[n]["metrics"]["height_vs_character"] = round(scores[n]["metrics"]["height_median"] / median, 3)
        boards = {f"{key}-{action}-s{seed}-eight.webp": clips for (action, seed), clips in by_action.items()}
        # The newest take of every direction, i.e. what a sample built now would use.
        boards.update({f"{key}-{action}-eight.webp": clips for action, clips in newest.items()})
        for board, clips in boards.items():
            dest = review / board
            runs = sorted(scores[n]["run"] for *_, n in clips.values())
            if previous.get(dest.name) != runs or not dest.exists():
                eight_way({d: (files, fps) for d, (files, fps, _) in clips.items()}, dest)
            scores[dest.name] = runs
    scores_path.write_text(json.dumps(scores, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, row in scores.items():
        if name.endswith(".webp"):
            continue
        m = row["metrics"]
        print(f"{name:22} {row['run'][:10]} h={m['height_median']:.0f} ({m['height_vs_character']}) head={m['head_span']} "
              f"sole={m['sole_span']} sway={m['upper_sway_x']} contacts={m['contact_changes']} "
              f"shape={m['upper_shape_min']}/{m['upper_shape_median']} seam={m['loop_seam_ratio']} "
              f"edge={m['touches_edge']} total={row['visual']['total']}")


if __name__ == "__main__":
    main()
