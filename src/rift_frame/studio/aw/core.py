"""The AW frame and atlas serializer retained by Studio."""
import math
from pathlib import Path

from PIL import Image

from ...core import canonical_png, digest, write_json

VERSION = 1


def export_frames(frames, report, directory):
    directory = Path(directory)
    if (directory / "animation.json").exists():
        raise ValueError("Export exists; choose a new output directory")
    (directory / "frames").mkdir(parents=True, exist_ok=True)
    w, h = frames[0].size
    columns = min(8, len(frames))
    rows = math.ceil(len(frames) / columns)
    atlas = Image.new("RGBA", (columns * (w+2), rows * (h+2)))
    entries = []
    for i, im in enumerate(frames):
        path = f"frames/{i:05}.png"
        (directory / path).write_bytes(canonical_png(im))
        x, y = (i % columns) * (w+2) + 1, (i // columns) * (h+2) + 1
        atlas.paste(im, (x, y))
        bounds = im.getchannel("A").getbbox()
        entries.append({"path": path, "sha256": digest(directory / path), "region": [x,y,w,h],
                        "visible_bounds": list(bounds) if bounds else None,
                        "source": report["sources"][i], "duration_ms": report["durations_ms"][i]})
    (directory / "atlas.png").write_bytes(canonical_png(atlas))
    frames[0].save(directory / "preview.webp", format="WEBP", save_all=True,
                   append_images=frames[1:], duration=report["durations_ms"], loop=0 if report["loop"] else 1,
                   lossless=True, exact=True)
    data = {"version": VERSION, "size": [w,h], "pivot": report["pivot"], "loop": report["loop"],
            "atlas": "atlas.png", "effective_source_size": report["effective_source_size"],
            "frames": entries, "motion_processing": report.get("motion_processing", {}), "color_processing": report.get("color_processing", "historical"),
            **({"palette_rgb": report["palette_rgb"]} if "palette_rgb" in report else {})}
    write_json(directory / "animation.json", data)
    write_json(directory / "report.json", report)
    return directory
