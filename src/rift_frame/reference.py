"""One-time master layout preparation; animation frames never recenter."""
from pathlib import Path
import numpy as np
from PIL import Image
from . import core


def subject_bounds(image):
    alpha = image.convert("RGBA").getchannel("A").point([0] * 128 + [255] * 128)
    return alpha.getbbox() if alpha.getextrema() == (0, 255) else None


def shared_motion_layout(bounds, width, height, *, upscale=False, keep_size=None):
    """One square-safe figure height and floor for all directions of a role.

    No figure in `keep_size` is enlarged, so the smallest of them sets the height; every figure unless given."""
    bounds = list(bounds)
    square = min(width, height)
    limit = 7 * square // 8
    heights = [600 * square // 768]
    heights += [limit * (y1 - y0) // (x1 - x0) for x0, y0, x1, y1 in bounds]
    if not upscale:
        heights += [y1 - y0 for _, y0, _, y1 in (bounds if keep_size is None else keep_size)]
    return {"width": width, "height": height, "figure_height": min(heights),
            "ground": (height - square) // 2 + 15 * square // 16}


def frame_motion_reference(image, bounds, layout):
    """Frame the original once, before H3. Never change an animation frame."""
    tile = image.convert("RGBA").crop(bounds)
    if min(tile.size) <= 0 or layout["figure_height"] < 1:
        raise ValueError("Invalid character reference framing")
    w, h = layout["width"], layout["height"]
    scale = layout["figure_height"] / tile.height
    fitted = tile.resize((max(1, round(tile.width * scale)), layout["figure_height"]), Image.Resampling.NEAREST)
    result = Image.new("RGBA", (w, h))
    result.paste(fitted, ((w - fitted.width) // 2, layout["ground"] - fitted.height))
    return result


def prepare_reference(image, background, width, height, *, allow_upscale=True):
    """Fit an RGBA reference onto the key-colour canvas; every H3 engine starts from this exact picture.

    ComfyUI's RiftFrameReference node makes the same one (tests/test_comfy_plugin.py)."""
    image = image.convert("RGBA")
    scale = min(width / image.width, height / image.height)
    if not allow_upscale:
        scale = min(scale, 1.0)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.NEAREST)
    result = Image.new("RGBA", (width, height), (*core.rgb(background), 255))
    result.alpha_composite(image, ((width - image.width) // 2, (height - image.height) // 2))
    return result.convert("RGB")


MASTER_SIZE, MASTER_HEIGHT = 768, 600
MASTER_WIDTH = 7 * MASTER_SIZE // 8


def master_height(width, height):
    """Figure height on the 768 master canvas: 600 px, or less when the width would not fit."""
    return max(1, min(MASTER_HEIGHT, MASTER_WIDTH * height // width))


def normalize(source, output, *, root_x, size=768, height=648, ground=720):
    source, output = Path(source), Path(output)
    if output.exists():
        raise ValueError("Prepared master exists; choose a new output")
    image = Image.open(source).convert("RGBA")
    alpha = np.asarray(image.getchannel("A"))
    ys, xs = np.where(alpha >= 128)
    if not len(ys) or not 0 <= root_x < image.width or not 0 < height <= ground < size:
        raise ValueError("Nonempty master and valid explicit layout required")
    scale = height / (ys.max() + 1 - ys.min())
    resized = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.NEAREST)
    offset = (round(size / 2 - root_x * scale), round(ground - (ys.max() + 1) * scale))
    result = Image.new("RGBA", (size, size))
    result.paste(resized, offset)
    pixels = np.asarray(result.getchannel("A"))
    # Low-alpha edge noise from the source is retained, never used as an anchor.
    if (pixels[0] >= 128).any() or (pixels[-1] >= 128).any() or (pixels[:, 0] >= 128).any() or (pixels[:, -1] >= 128).any():
        raise ValueError("Prepared visible silhouette touches an edge")
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output)
    record = dict(schema_version=1, source_sha256=core.digest(source), output_sha256=core.digest(output),
        source_size=list(image.size), source_solid_bbox=[int(xs.min()), int(ys.min()), int(xs.max()+1), int(ys.max()+1)],
        source_root_x=root_x, scale=float(scale), offset=list(offset), size=[size, size],
        character_height=height, ground=ground, resize="nearest", alpha_anchor_threshold=128,
        per_animation_frame_recentering=False)
    core.write_json(output.with_suffix(".layout.json"), record)
    return record
