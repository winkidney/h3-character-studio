"""`rift-frame postprocess`: the palette pass on any PNG frames, without a Studio project. Uses only the engine."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from . import engine as pp


def _rgba(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("RGBA"))


def _crop(value):
    try:
        box = tuple(int(v) for v in value.split(","))
    except ValueError:
        box = ()
    if len(box) != 4 or min(box) < 0 or box[2] - box[0] <= 0 or box[2] - box[0] != box[3] - box[1]:
        raise ValueError("Give the crop as a square X0,Y0,X1,Y1 box with X0<X1")
    return box


def run(frames, output, profile=None, samples=None, originals=None, crop=None):
    """Map PNG `frames` to one palette and write them, with the palette files, into `output` (file names kept).
    The palette is taken from `samples` (default: the frames). Accent protection needs the original-resolution
    `originals`, one per frame, and the square `crop` box of them the sprites were sampled from. Everything is read
    and mapped before anything is written."""
    frames, output = [Path(f) for f in frames], Path(output)
    if not frames:
        raise ValueError("Give at least one frame")
    if any(f.suffix.lower() != ".png" for f in frames):
        raise ValueError("Frames must be PNG files")
    # Case-insensitive file systems would let A.png and a.png overwrite each other.
    if len({f.name.lower() for f in frames}) != len(frames):
        raise ValueError("Frame file names must be unique")
    if bool(originals) != (crop is not None):
        raise ValueError("Original frames and the crop box go together")
    if originals and len(originals) != len(frames):
        raise ValueError("Give one original frame per frame")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("The output folder must be empty")
    box = _crop(crop) if crop is not None else None
    value = pp.read_profile(profile) if profile else pp.auto_profile()
    sprites = [_rgba(f) for f in frames]
    sources = [_rgba(o) for o in originals] if originals else [None] * len(frames)
    for source in sources:
        if source is not None and (box[2] > source.shape[1] or box[3] > source.shape[0]):
            raise ValueError("The crop box must lie inside every original frame")
    state = pp.extract([_rgba(s) for s in samples] if samples else sprites, value, sprites=sprites)
    mapper = pp.Mapper(value, state)
    mapped, protected = [], 0
    for sprite, source in zip(sprites, sources):
        frame, changed = mapper.apply(sprite, source, box)
        mapped.append(frame)
        protected += int(changed.sum())
    colors = mapper.used
    output.mkdir(parents=True, exist_ok=True)
    for path, frame in zip(frames, mapped):
        Image.fromarray(frame, "RGBA").save(output / path.name)
    (output / "palette.gpl").write_text(pp.gpl(value["name"], colors), encoding="utf-8")
    (output / "palette.hex").write_text("".join(c.lstrip("#") + "\n" for c in colors), encoding="utf-8")
    (output / "postprocess-profile.json").write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"version": pp.VERSION, "frames": len(frames), "colors": colors, "accent_pixels": protected,
            "accent_protection": bool(originals) and mapper.protects(), "output": str(output)}


def add_parser(sub):
    q = sub.add_parser("postprocess", help="Map PNG frames to one character palette",
                       formatter_class=argparse.RawDescriptionHelpFormatter,
                       epilog="Example:\n  rift-frame postprocess a.png b.png --output ./mapped")
    q.add_argument("frames", nargs="+", type=Path)
    q.add_argument("--output", required=True, type=Path)
    q.add_argument("--profile", type=Path, help="Profile JSON exported from Studio, or an export's postprocess-profile.json (default: auto)")
    q.add_argument("--samples", nargs="+", type=Path, help="PNG frames to take the palette from (default: the frames)")
    q.add_argument("--originals", nargs="+", type=Path, help="Original-resolution frames, one per frame, for accent protection")
    q.add_argument("--crop", help="Square X0,Y0,X1,Y1 box of the originals the sprites were sampled from")


def execute(args):
    return run(args.frames, args.output, profile=args.profile, samples=args.samples, originals=args.originals,
               crop=args.crop)
