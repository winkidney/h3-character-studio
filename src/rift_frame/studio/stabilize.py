"""Remove flickering sprite pixels where the picture holds still, and leave motion alone.

Every frame is sampled on its own, so an outline that moves by a fraction of a cell between frames turns sprite pixels on
and off. That shows most where nothing else moves. Each cell is handled by how much its surroundings change:

- still: a state must outlast `HOLD` frames to show (a weighted vote over the frames around it);
- slow, such as breathing: the original frame is steadied against its motion-matched neighbours before sampling, then
  leftover one-frame dots are repaired and a short vote fixes cells that blink back and forth;
- a thin detail sweeping across cells (a swaying strand) keeps its sampled cells in either area;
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
HOLD, SLOW = 4, 2      # still and slow areas vote over this many frames on each side
MATCH, REACH, BLOCK = 384, 4, 8  # motion search: working size, reach and block side in pixels
BAND = 256            # rows per step at source size, to bound memory on large canvases
DETAIL = 4            # cells that move on together, at least, to count as a passing detail rather than a blink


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


def body(solid, check=lambda: None):
    """The largest component of each frame: the character without loose effects."""
    out = np.zeros_like(solid)
    for t, mask in enumerate(solid):
        check()
        if mask.any():
            labels, sizes = label(mask)
            out[t] = labels == 1 + sizes[1:].argmax()
    return out


def small(mask, check, limit=3):
    """Only the groups of at most `limit` cells: a larger patch that changes together is motion or an effect."""
    out = np.zeros_like(mask)
    for t, frame in enumerate(mask):
        check()
        if frame.any():
            labels, sizes = label(frame)
            out[t] = frame & (sizes <= limit)[labels]
    return out


def coverage(image, size):
    """Share of each cell the character covers."""
    return np.asarray(image.getchannel("A").resize((size, size), Image.Resampling.BOX), np.float32) / 255


class Clip:
    """The square crops of one clip at source size, read on demand: a long clip does not fit in memory."""

    def __init__(self, load, count, loop):
        self.load, self.count, self.loop = load, count, loop
        self.kept = OrderedDict()
        self.closed = False
        if loop and count > 2:
            # Some loops end on an exact copy of their first frame. Counted twice, it would outvote its neighbours.
            self.closed = np.array_equal(np.asarray(self.frame(0)), np.asarray(self.frame(count - 1)))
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

    def window(self, t, reach):
        """The frames within `reach` of t and their weights; the outermost two count half, so a vote over an even
        number of frames ends in the same place for every frame of a pattern that repeats every 2, 4 or 8 frames."""
        rows = [(t + d, .5 if abs(d) == reach else 1.) for d in range(-reach, reach + 1)]
        if self.loop:
            rows = [(u % self.count, w) for u, w in rows]
        else:  # a one-shot has nothing before its first frame or after its last
            rows = [(u, w) for u, w in rows if 0 <= u < self.count]
        return [u for u, _ in rows], np.array([w for _, w in rows], np.float32)[:, None, None]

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


def repair(clip, solid, color, cover, where, check):
    """Undo dots that last one frame: on the character only, and only where the original edge is undecided."""
    before, after = clip.shift(solid, -1), clip.shift(solid, 1)
    c = color.astype(np.int16)
    last, following = clip.shift(c, -1), clip.shift(c, 1)
    flash = (np.abs(last - following).max(-1) <= 40) & (np.minimum(np.abs(c - last).max(-1), np.abs(c - following).max(-1)) >= 80)
    dot = small(solid & ~before & ~after & body(solid, check), check) & (cover < .8) & where
    hole = small(~solid & before & after, check) & (cover > .2) & where
    tint = small(solid & before & after & flash, check) & where
    fill = hole | tint
    return (solid & ~dot) | hole, np.where(fill[..., None], last, c).astype(np.uint8)


def hold(clip, solid, color, share, reach, where, step, *, own=False):
    """Within `where`, each cell takes the weighted majority of its states around the frame, ties going to the average
    coverage `share`. Its color is the one closest to the window's others by the same weights, always a color that was
    there; a tie goes to the same color in every frame. With `own`, a cell that was already solid keeps its own color:
    where things move, a neighbour's color would trail behind."""
    if not reach:
        return solid, color
    out, tint = solid.copy(), color.copy()
    for t in range(clip.count):
        step(t)
        cells = where[t]
        if not cells.any():
            continue
        window, weight = clip.window(t, reach)
        w = weight[:, 0, 0]
        on = solid[window][:, cells]
        score = (on * w[:, None]).sum(0) / w.sum()
        tie = np.abs(score - .5) < 1e-4
        out[t][cells] = (score > .5) | (tie & ((share[window][:, cells] * w[:, None]).sum(0) / w.sum() >= .5))
        c = color[window][:, cells].astype(np.int32)
        vote = on * w[:, None]
        cost = np.stack([(np.abs(c - own_color).sum(-1) * vote).sum(0) for own_color in c]).astype(np.float64)
        # Weights are multiples of a half, so this only orders ties, and the same way in every frame.
        cost += ((c[..., 0] << 16) | (c[..., 1] << 8) | c[..., 2]) / float(1 << 24) * .1
        cost[~on] = np.inf
        pick = np.take_along_axis(c, cost.argmin(0)[None, :, None], 0)[0]
        keep = ~on.any(0) | (solid[t][cells] if own else False)
        tint[t][cells] = np.where(keep[:, None], color[t][cells], pick)
    return out, tint


def runs(clip, state):
    """For every cell and frame, how many frames its state has already lasted and how many more it will last."""
    n = clip.count
    back, ahead = np.zeros(state.shape, np.int32), np.zeros(state.shape, np.int32)
    # A loop wraps, so one more lap carries runs across its seam.
    for k in range(1, 2 * n if clip.loop else n):
        t = k % n
        back[t] = np.where(state[t] == state[t - 1], np.minimum(back[t - 1] + 1, n), 0)
    for k in range(2 * n - 2 if clip.loop else n - 2, -1, -1):
        t = k % n
        ahead[t] = np.where(state[t] == state[(t + 1) % n], np.minimum(ahead[(t + 1) % n] + 1, n), 0)
    return back, ahead


def moving_detail(clip, state, back, ahead, cells, radius):
    """Which of `cells` (frame, y, x) may hold a detail passing through: the state came from a cell within `radius`
    that let it go when it arrived, and moves on to a cell that takes it when it leaves. Only thin details hand their
    state over like this: a thick edge that grows or shrinks keeps its inner cells.

    The state must go on to a cell that did not have it before, unless it travelled here: a swaying strand turns back
    at the end of its swing, but it reached that end through cells it passed in a few frames. A thin limb that jitters
    hops between the same cells, and one that jumps for a moment left a cell it had held. Single cells along an edge can
    blink in turn like a passing detail, so the caller also asks for a group."""
    t, y, x = cells
    n, height, width = state.shape
    first, last = t - back[cells], t + ahead[cells]
    if clip.loop:
        opened, closed = np.ones(len(t), bool), np.ones(len(t), bool)
    else:  # a one-shot's first and last frames have nothing before or after them
        opened, closed = first > 0, last < n - 1
    before, start, end, after = ((first - 1) % n, first % n, last % n, (last + 1) % n)
    own = state[cells]
    came, goes = ~opened, ~closed
    travelled, turned = ~opened, ~closed
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dy == dx == 0:
                continue
            ny, nx = y + dy, x + dx
            inside = (ny >= 0) & (ny < height) & (nx >= 0) & (nx < width)
            ny, nx = ny.clip(0, height - 1), nx.clip(0, width - 1)
            had, kept, held, took = (state[f, ny, nx] == own for f in (before, start, end, after))
            handed = inside & opened & had & ~kept
            came |= handed & ~(~held & took)
            goes |= inside & closed & ~held & took & ~had
            # The neighbour held the state briefly, and did not get it from this cell.
            lasted = back[before, ny, nx]
            got = (before - lasted - 1) % n
            travelled |= handed & (lasted < 3) & ((state[got, y, x] != own) | ((not clip.loop) & (before - lasted == 0)))
            turned |= inside & closed & ~held & took
    return (came & goes) | (travelled & turned)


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
            # Sampled as the frame was, so a thin line kept by nearest neighbor is not lost here.
            if use_box:
                a = np.asarray(sample.sample(steady, size, (0, 0, steady.width, steady.height))[0])
                solid = a[..., 3] > 0
            else:
                a = np.asarray(steady.resize((size, size), Image.Resampling.NEAREST))
                solid = a[..., 3] >= 128
            rows[size] = solid, a[..., :3], coverage(frame, size), coverage(steady, size)
        return soften(frame), rows

    done = []
    lanes = max(1, min(4, (os.cpu_count() or 2) - 1))
    with ThreadPoolExecutor(lanes) as pool:
        for start in range(0, n, lanes):
            if cancelled():
                raise InterruptedError("Pixel processing cancelled")
            batch = [tuple(clip.frame(clip.at(t + d)) for d in (0, -1, 1)) for t in range(start, min(start + lanes, n))]
            done += pool.map(work, batch)
            progress(len(done), n * (1 + 2 * len(sprites)))
    level = change(clip, np.stack([soft for soft, _ in done]))
    reach = min(HOLD if n >= 3 * HOLD else SLOW, (n - 1) // 2)
    slow = min(SLOW, reach)

    def check():
        if cancelled():
            raise InterruptedError("Pixel processing cancelled")

    def step(index):
        def tick(t):
            check()
            if t % 8 == 7 or t == n - 1:
                progress(n * (1 + index) + t + 1, n * (1 + 2 * len(sprites)))
        return tick

    result = {}
    for index, (size, original) in enumerate(base.items()):
        check()
        solid, color, cover, share = (np.stack([rows[size][i] for _, rows in done]) for i in range(4))
        start = original[..., 3] > 0, original[..., :3]
        moving, fast = area(level, STILL, size), area(level, FAST, size)
        figure = body(start[0], check)
        now = choose(dilate(figure | body(solid, check)), (solid, color), start)
        now = repair(clip, *now, cover, ~fast, check)
        # Around the character in this frame or the next to it, so a part that jumps away for a frame can be held back.
        near = dilate(figure | clip.shift(figure, -1) | clip.shift(figure, 1))
        still, slow_area = ~moving & near, moving & ~fast & near
        held = hold(clip, *now, share, reach, still, step(2 * index))
        steady = hold(clip, *now, share, slow, slow_area, step(2 * index + 1), own=True)
        now = choose(still, held, choose(slow_area, steady, now))
        now = repair(clip, *now, cover, ~fast, check)
        now = choose(~fast, now, start)
        # A thin strand that sweeps across cells shows in each only briefly, and steadying or voting can drop it; such a
        # strand stays as sampled. Judged on the sampled frames, as they are what steadying may have lost.
        flipped = now[0] != start[0]
        if flipped.any():
            check()
            radius = max(2, 4 * size // GRID)  # about the same distance on the source for every size
            spread = lambda mask: [mask := dilate(mask) for _ in range(radius)][-1]
            judged = np.nonzero(flipped)
            passing = np.zeros_like(flipped)
            passing[tuple(c[moving_detail(clip, start[0], *runs(clip, start[0]), judged, radius)] for c in judged)] = True
            passing &= ~small(passing, check, DETAIL - 1)
            # The cells a passing strand just left or is about to take are empty as sampled too.
            left = clip.shift(start[0], -1) | clip.shift(start[0], 1)
            now = choose(passing | (spread(passing) & now[0] & ~start[0] & left), start, now)
        out = np.concatenate([now[1], now[0][..., None] * np.uint8(255)], -1)
        out[~now[0]] = 0
        # Sampling already checked the canvas border; nothing new may appear on it.
        rim = np.ones((size, size), bool)
        rim[1:-1, 1:-1] = False
        out[:, rim] = original[:, rim]
        images = [Image.fromarray(frame) for frame in out]
        result[size] = images + ([images[0].copy()] if clip.closed else [])
    return result
