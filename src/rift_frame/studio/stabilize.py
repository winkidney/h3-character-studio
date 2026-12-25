"""Remove flickering sprite pixels where the picture holds still, and leave motion alone.

Every frame is sampled on its own, so an outline that moves by a fraction of a cell between frames turns sprite pixels on
and off. That shows most where nothing else moves. Each cell is handled by how much its surroundings change:

- still: a state must outlast `HOLD` frames to show (temporal median);
- slow, such as breathing: the original frame is steadied against its motion-matched neighbours before sampling, then
  leftover one-frame dots are repaired;
- fast, such as swings and effects: the sampled cell stays as it is.

Dots detached from the character (snow, sparks, drops) are never touched. Only numpy and Pillow: the packaged worker
has no OpenCV.
"""
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import os

import numpy as np
from PIL import Image, ImageFilter

from .aw import sample

GRID = 128            # motion is judged once on this grid, for every sprite size
STILL, FAST = 20, 60  # blurred change (0-255) up to which a cell is still, and above which it is fast
HOLD = 3              # frames a state must outlast in still areas
MATCH, REACH, BLOCK = 384, 4, 8  # motion search: working size, reach and block side in pixels
BAND = 256            # rows per step at source size, to bound memory on large canvases


def dilate(mask):
    """Grow by one cell in all eight directions; the last two axes are the picture."""
    for axis in (-1, -2):
        pad = np.zeros_like(mask[..., :1] if axis == -1 else mask[..., :1, :])
        cut = (lambda a, b: (..., slice(a, b))) if axis == -1 else (lambda a, b: (..., slice(a, b), slice(None)))
        mask = mask | np.concatenate([mask[cut(1, None)], pad], axis) | np.concatenate([pad, mask[cut(None, -1)]], axis)
    return mask


def label(mask):
    """8-connected component of every cell (0 is empty) and the size of each component."""
    height, width = mask.shape
    edges = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    rows, starts = np.nonzero(edges == 1)
    ends = np.nonzero(edges == -1)[1]
    parent = list(range(len(rows)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first = np.searchsorted(rows, np.arange(height + 1)).tolist()
    s, e = starts.tolist(), ends.tolist()
    for y in range(1, height):
        i, j = first[y - 1], first[y]
        while i < first[y] and j < first[y + 1]:
            if s[i] <= e[j] and s[j] <= e[i]:
                a, b = find(i), find(j)
                parent[max(a, b)] = min(a, b)
            if e[i] < e[j]:
                i += 1
            else:
                j += 1
    roots = np.array([find(i) for i in range(len(rows))], np.int64)
    ids = np.unique(roots, return_inverse=True)[1] + 1 if len(roots) else roots
    out = np.zeros(height * width, np.int64)
    out[mask.ravel()] = np.repeat(ids, ends - starts)
    return out.reshape(mask.shape), np.bincount(out)


def body(solid):
    """The largest component of each frame: the character without loose effects."""
    out = np.zeros_like(solid)
    for t, mask in enumerate(solid):
        if mask.any():
            labels, sizes = label(mask)
            out[t] = labels == 1 + sizes[1:].argmax()
    return out


def small(mask, limit=3):
    """Only the groups of at most `limit` cells: a larger patch that changes together is motion or an effect."""
    out = np.zeros_like(mask)
    for t, frame in enumerate(mask):
        if frame.any():
            labels, sizes = label(frame)
            out[t] = frame & (sizes <= limit)[labels]
    return out


def coverage(image, size):
    """Share of each cell the character covers."""
    return np.asarray(image.getchannel("A").resize((size, size), Image.Resampling.BOX), np.float32) / 255


def solid_colors(image, size):
    """The opaque source color nearest each cell center, and where a cell has one; never a blend."""
    a = np.asarray(image)
    scale = image.width / size
    steps = min(int(np.ceil(scale)), 8)
    offsets = ((np.arange(steps) + .5) / steps - .5) * scale
    center = (np.arange(size) + .5) * scale
    points = sorted(((y, x) for y in offsets for x in offsets), key=lambda p: p[0] ** 2 + p[1] ** 2)
    out = np.zeros((size, size, 3), np.uint8)
    found = np.zeros((size, size), bool)
    for limit in (200, 128):  # an almost opaque pixel carries less background
        for y, x in [(0, 0), *points]:
            pick = a[(center + y).astype(int)[:, None], (center + x).astype(int)[None]]
            new = ~found & (pick[..., 3] >= limit)
            out[new] = pick[new][:, :3]
            found |= new
            if found.all():
                return out, found
    return out, found


class Clip:
    """The square crops of one clip at source size, read on demand: a long clip does not fit in memory."""

    def __init__(self, load, count, loop):
        self.load, self.count, self.loop = load, count, loop
        self.kept = OrderedDict()
        self.closed = False
        if loop and count > 2:
            first, last = (premultiplied(np.asarray(self.frame(i))) for i in (0, count - 1))
            # Some loops end on a copy of their first frame. Counted twice, it would outvote its neighbours.
            self.closed = float(np.abs(first - last).mean()) < .05
            self.count -= self.closed

    def at(self, t):
        return t % self.count if self.loop else min(max(t, 0), self.count - 1)

    def frame(self, t):
        if t not in self.kept:
            self.kept[t] = self.load(t).convert("RGBA")
            while len(self.kept) > 4:
                self.kept.popitem(last=False)
        self.kept.move_to_end(t)
        return self.kept[t]

    def shift(self, stack, by):
        return stack[[self.at(t + by) for t in range(self.count)]]


def soften(image):
    """Blur over about 1.5 cells, so one flickering cell hardly counts but a moving limb or effect does."""
    side = GRID * 3
    small_image = image.convert("RGBa").resize((side, side), Image.Resampling.BOX)
    channels = [c.filter(ImageFilter.GaussianBlur(4.5)).resize((GRID, GRID), Image.Resampling.BOX)
                for c in small_image.split()]
    return np.stack([np.asarray(c, np.int16) for c in channels], -1)


def change(clip, soft):
    """How much each grid cell's surroundings change around a frame."""
    step = np.abs(soft - clip.shift(soft, -1)).max(-1)
    near = np.maximum(step, clip.shift(step, 1))
    # Held one frame longer on both sides, so the areas themselves do not flicker.
    return np.maximum.reduce([near, clip.shift(near, -1), clip.shift(near, 1)])


def area(level, limit, size):
    mask = dilate(level > limit)
    if size < GRID:
        k = GRID // size
        return mask.reshape(len(mask), size, k, size, k).any((2, 4))
    return mask.repeat(size // GRID, 1).repeat(size // GRID, 2)


def luma(image):
    side = min(MATCH, image.width)
    back = Image.new("RGBA", image.size, (110, 110, 110, 255))
    return np.asarray(Image.alpha_composite(back, image).convert("L").resize((side, side), Image.Resampling.BOX), np.int16)


def motion(here, there):
    """Integer offset per block that best finds `here` in `there`; standing still wins ties."""
    side = len(here)
    blocks = side // BLOCK
    padded = np.pad(there, REACH, mode="edge")
    best = np.full((blocks, blocks), np.inf)
    found = np.zeros((blocks, blocks, 2), np.int64)
    moves = sorted(((y, x) for y in range(-REACH, REACH + 1) for x in range(-REACH, REACH + 1)),
                   key=lambda m: m[0] ** 2 + m[1] ** 2)
    for y, x in moves:
        gap = np.abs(here - padded[REACH + y:REACH + y + side, REACH + x:REACH + x + side])
        cost = gap[:blocks * BLOCK, :blocks * BLOCK].reshape(blocks, BLOCK, blocks, BLOCK).sum((1, 3), dtype=np.int32)
        # Blocks overlap by half on every side, so a block on an edge sees which way the edge went.
        wide = np.pad(cost, 1)
        cost = cost * 2 + wide[:-2, 1:-1] + wide[2:, 1:-1] + wide[1:-1, :-2] + wide[1:-1, 2:] + 24 * (y * y + x * x) ** .5
        better = cost < best
        best[better] = cost[better]
        found[better] = y, x
    return found


def premultiplied(a):
    return np.concatenate([a[..., :3].astype(np.uint16) * a[..., 3:] // 255, a[..., 3:]], -1).astype(np.int16)


def steadied(frame, before, after):
    """Each pixel of `frame`, or the matching one of a neighbour when that is the middle value of the three."""
    a = np.asarray(frame)
    side = len(a)
    here = luma(frame)
    scale = side / len(here)
    sources = []
    for other in (before, after):
        moves = np.rint(motion(here, luma(other)) * scale).astype(np.int64)
        block = np.minimum((np.arange(side) / scale / BLOCK).astype(int), len(moves) - 1)
        sources.append((np.asarray(other), moves, block))
    out = a.copy()
    columns = np.arange(side)[None]
    for top in range(0, side, BAND):
        rows = np.arange(top, min(top + BAND, side))
        picks = [a[rows]]
        for other, moves, block in sources:
            move = moves[block[rows][:, None], block[None]]
            picks.append(other[np.clip(rows[:, None] + move[..., 0], 0, side - 1), np.clip(columns + move[..., 1], 0, side - 1)])
        x, y, z = map(premultiplied, picks)
        middle = np.maximum(np.minimum(x, y), np.minimum(np.maximum(x, y), z))
        gaps = np.stack([np.abs(v - middle).sum(-1) for v in (x, y, z)])
        out[rows] = np.take_along_axis(np.stack(picks), gaps.argmin(0)[None, ..., None], 0)[0]
    return Image.fromarray(out)


def repair(clip, solid, color, cover, where):
    """Undo dots that last one frame: on the character only, and only where the original edge is undecided."""
    before, after = clip.shift(solid, -1), clip.shift(solid, 1)
    c = color.astype(np.int16)
    last, following = clip.shift(c, -1), clip.shift(c, 1)
    flash = (np.abs(last - following).max(-1) <= 40) & (np.minimum(np.abs(c - last).max(-1), np.abs(c - following).max(-1)) >= 80)
    dot = small(solid & ~before & ~after & body(solid)) & (cover < .8) & where
    hole = small(~solid & before & after) & (cover > .2) & where
    tint = small(solid & before & after & flash) & where
    fill = hole | tint
    return (solid & ~dot) | hole, np.where(fill[..., None], last, c).astype(np.uint8)


def hold(clip, solid, color, frames):
    """Temporal median of the outline; the color is the window's most typical one, always a color that was there."""
    if not frames:
        return solid, color
    out, tint = solid.copy(), color.copy()
    for t in range(clip.count):
        window = [clip.at(t + d) for d in (0, *(s * d for d in range(1, frames + 1) for s in (-1, 1)))]
        on, c = solid[window], color[window].astype(np.int16)
        out[t] = on.sum(0) > frames
        cost = np.stack([(np.abs(c - own).sum(-1, dtype=np.int32) * on).sum(0) for own in c])
        cost[~on] = 1 << 30
        tint[t] = np.take_along_axis(c, cost.argmin(0)[None, ..., None], 0)[0]
    return out, tint


def choose(where, a, b):
    return np.where(where, a[0], b[0]), np.where(where[..., None], a[1], b[1])


def stabilize(load, sprites, *, loop, use_box, cancelled=lambda: False, progress=lambda done, total: None):
    """Return `sprites` ({size: [RGBA image]}) with flicker removed. `load(i)` gives frame i's square crop at source size."""
    total = len(next(iter(sprites.values())))
    clip = Clip(load, total, loop)
    n = clip.count
    base = {size: np.stack([np.asarray(f) for f in frames[:n]]) for size, frames in sprites.items()}

    def work(images):
        frame, before, after = images
        steady = steadied(frame, before, after)
        rows = {}
        for size in sprites:
            if use_box:
                a = np.asarray(sample.sample(steady, size, (0, 0, steady.width, steady.height))[0])
                solid, color = a[..., 3] > 0, a[..., :3]
            else:
                color, found = solid_colors(steady, size)
                share = coverage(steady, size)
                center = np.asarray(steady.resize((size, size), Image.Resampling.NEAREST))[..., 3] >= 128
                # A cell covered by exactly half goes with plain sampling, or a straight edge would shift by a cell.
                solid = np.where(np.abs(share - .5) < .01, center, share > .5) & found
            rows[size] = solid, color, coverage(frame, size)
        return soften(frame), rows

    done = []
    lanes = max(1, min(4, (os.cpu_count() or 2) - 1))
    with ThreadPoolExecutor(lanes) as pool:
        for start in range(0, n, lanes):
            if cancelled():
                raise InterruptedError("Pixel processing cancelled")
            batch = [tuple(clip.frame(clip.at(t + d)) for d in (0, -1, 1)) for t in range(start, min(start + lanes, n))]
            done += pool.map(work, batch)
            progress(len(done), n)
    level = change(clip, np.stack([soft for soft, _ in done]))
    frames = min(HOLD if n >= 8 * HOLD else 2, (n - 1) // 2)
    result = {}
    for size, original in base.items():
        if cancelled():
            raise InterruptedError("Pixel processing cancelled")
        solid, color, cover = (np.stack([rows[size][i] for _, rows in done]) for i in range(3))
        start = original[..., 3] > 0, original[..., :3]
        moving, fast = area(level, STILL, size), area(level, FAST, size)
        figure = body(start[0])
        now = choose(dilate(figure | body(solid)), (solid, color), start)
        now = repair(clip, *now, cover, ~fast)
        now = choose(~moving & dilate(figure), hold(clip, *now, frames), now)
        now = repair(clip, *now, cover, ~fast)
        now = choose(~fast, now, start)
        out = np.concatenate([now[1], now[0][..., None] * np.uint8(255)], -1)
        out[~now[0]] = 0
        # Sampling already checked the canvas border; nothing new may appear on it.
        rim = np.ones((size, size), bool)
        rim[1:-1, 1:-1] = False
        out[:, rim] = original[:, rim]
        images = [Image.fromarray(frame) for frame in out]
        result[size] = images + ([images[0].copy()] if clip.closed else [])
    return result
