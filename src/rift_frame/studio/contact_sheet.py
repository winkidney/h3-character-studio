"""One PNG with a clip's frames side by side, so a reviewer who cannot play it can still judge it."""
import math

from PIL import Image, ImageDraw

CHECKER = ((74, 78, 88), (92, 96, 106))
LABEL = 14
MAX_CELLS = 120


def background(size, step=8):
    tile = Image.new("RGB", (step * 2, step * 2), CHECKER[0])
    ImageDraw.Draw(tile).rectangle((step, 0, step * 2 - 1, step - 1), fill=CHECKER[1])
    ImageDraw.Draw(tile).rectangle((0, step, step - 1, step * 2 - 1), fill=CHECKER[1])
    out = Image.new("RGB", size)
    for x in range(0, size[0], step * 2):
        for y in range(0, size[1], step * 2):
            out.paste(tile, (x, y))
    return out


def build(paths, target, *, cell=192, columns=None, every=1):
    """Small sprites are enlarged by whole pixels, larger frames are scaled down. Returns the frame numbers shown."""
    shown = list(range(0, len(paths), every))
    if not shown:
        raise ValueError("This clip has no frames")
    if len(shown) > MAX_CELLS:
        raise ValueError(f"A sheet holds at most {MAX_CELLS} frames; use a larger --every")
    columns = min(columns or math.ceil(math.sqrt(len(shown) * 1.6)), len(shown))
    rows = math.ceil(len(shown) / columns)
    sheet = background((columns * cell, rows * (cell + LABEL)))
    draw = ImageDraw.Draw(sheet)
    for place, index in enumerate(shown):
        with Image.open(paths[index]) as image:
            frame = image.convert("RGBA")
        scale = cell / max(frame.size)
        if scale >= 1:
            size, method = tuple(side * int(scale) for side in frame.size), Image.Resampling.NEAREST
        else:
            size, method = tuple(max(1, round(side * scale)) for side in frame.size), Image.Resampling.LANCZOS
        frame = frame.resize(size, method)
        x, y = place % columns * cell, place // columns * (cell + LABEL)
        sheet.paste(frame, (x + (cell - size[0]) // 2, y + LABEL + (cell - size[1]) // 2), frame)
        draw.rectangle((x, y, x + cell - 1, y + LABEL - 1), fill=(24, 26, 32))
        draw.text((x + 4, y + 1), str(index), fill=(240, 240, 240))
    sheet.save(target)
    return shown
