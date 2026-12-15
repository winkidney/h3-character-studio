"""Palette post-processing: a project-wide, non-destructive colour pass over finished sprites.

The pixel step keeps its own sampling and edges. This pass only recolours: it maps every sprite colour to a
character palette (with user rules first), then restores small accent colours (blush, eyes, gems) in cells where
the original-resolution frame shows them clearly. Outline-dark colours are never overwritten nor inserted.
"""
import copy
import hashlib
import json

import numpy as np

SCHEMA = 1
VERSION = "palette-post-1"

EXTRACT_LIMITS = {
    "accent_share": (0.001, 0.1), "accent_dist": (4.0, 40.0), "hue_dist": (2.0, 30.0), "hue_deg": (5.0, 90.0),
    "min_chroma": (0.0, 0.3), "accent_slots": (0.0, 0.5), "fringe_px": (0, 8), "fringe_ratio": (0.3, 1.0),
}
MAPPING_LIMITS = {
    "lightness_weight": (0.5, 3.0), "accent_cover": (0.1, 0.9), "outline_lightness": (0.0, 0.7),
    "merge_threshold": (0.0, 30.0), "protect_share": (0.0, 0.2), "accent_radius": (2.0, 30.0),
}
COUNT_LIMITS = (4, 64)
RULE_RANGE = (0.0, 40.0)
MAX_RULES = 64
MAX_COLORS = 64

AUTO = {
    "schema": SCHEMA,
    "name": "auto",
    "palette": {
        "source": "auto",
        "count": 24,
        "colors": [],
        "exclude": [],
        "extract": {"accent_share": 0.02, "accent_dist": 12.0, "hue_dist": 6.0, "hue_deg": 20.0, "min_chroma": 0.07,
                    "accent_slots": 0.25, "fringe_px": 2, "fringe_ratio": 0.6},
    },
    "rules": [],
    "mapping": {"lightness_weight": 1.5, "accent_protect": True, "accent_cover": 0.34, "protect_share": 0.02,
                "outline_lightness": 0.36,
                "merge_threshold": 0.0, "despeckle": False, "accent_radius": 8.0},
}


# ---------------------------------------------------------------- colour maths

def oklab(rgb):
    """sRGB 0-255 (any shape ending in 3) to OKLab."""
    c = np.asarray(rgb, np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                   [0.2119034982, 0.6806995451, 0.1073969566],
                   [0.0883024619, 0.2817188376, 0.6299787005]])
    lms = np.cbrt(c @ m1.T)
    m2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                   [1.9779984951, -2.4285922050, 0.4505937099],
                   [0.0259040371, 0.7827717662, -0.8086757660]])
    return lms @ m2.T


def delta(a, b):
    """Plain OKLab distance x100 (about ΔE); what range sliders use."""
    return np.sqrt(((np.asarray(a) - np.asarray(b)) ** 2).sum(-1)) * 100


def keys(rgb):
    rgb = np.asarray(rgb, np.int64)
    return (rgb[..., 0] << 16) | (rgb[..., 1] << 8) | rgb[..., 2]


def unkey(k):
    k = np.asarray(k, np.int64)
    return np.stack([(k >> 16) & 255, (k >> 8) & 255, k & 255], -1)


def hexc(rgb):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb)


def parse_hex(value):
    if not isinstance(value, str) or len(value.lstrip("#")) != 6:
        raise ValueError("Colours must be six-digit hex values")
    value = value.lstrip("#")
    try:
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        raise ValueError("Colours must be six-digit hex values") from None


def nearest(lab, plab, weight=1.0):
    """Index of the nearest palette entry, lightness weighted, in chunks to bound memory."""
    w = np.array([weight, 1.0, 1.0])
    p = plab * w
    out = np.empty(len(lab), np.int64)
    for s in range(0, len(lab), 65536):
        x = lab[s:s + 65536] * w
        d = (x ** 2).sum(1)[:, None] - 2 * x @ p.T + (p ** 2).sum(1)[None]
        out[s:s + 65536] = np.argmin(d, 1)
    return out


# ---------------------------------------------------------------- profiles

def _number(value, limits, name, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (integer and not float(value).is_integer()):
        raise ValueError(f"Invalid post-processing value: {name}")
    lo, hi = limits
    if not lo <= value <= hi:
        raise ValueError(f"Post-processing value out of range: {name}")
    return int(value) if integer else float(value)


def normalize(profile):
    """Validate a profile (from the UI, a project or an imported file) and fill defaults."""
    if not isinstance(profile, dict) or profile.get("schema", SCHEMA) != SCHEMA:
        raise ValueError("Unsupported post-processing profile")
    if set(profile) - {"schema", "name", "palette", "rules", "mapping"}:
        raise ValueError("This is not a post-processing profile")
    out = copy.deepcopy(AUTO)
    name = profile.get("name", out["name"])
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 80 or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Profile names need 1 to 80 characters on one line")
    out["name"] = name.strip()
    palette = profile.get("palette", {})
    if not isinstance(palette, dict):
        raise ValueError("Invalid post-processing palette")
    source = palette.get("source", "auto")
    if source not in ("auto", "fixed"):
        raise ValueError("Palette source must be auto or fixed")
    out["palette"]["source"] = source
    count = palette.get("count", out["palette"]["count"])
    out["palette"]["count"] = "auto" if count == "auto" else _number(count, COUNT_LIMITS, "count", integer=True)
    colors = palette.get("colors", [])
    if not isinstance(colors, list) or len(colors) > MAX_COLORS:
        raise ValueError("Invalid palette colours")
    seen, clean = set(), []
    for entry in colors:
        if not isinstance(entry, dict):
            raise ValueError("Invalid palette colours")
        rgb = hexc(parse_hex(entry.get("rgb")))
        if rgb not in seen:
            seen.add(rgb)
            row = {"rgb": rgb, "locked": bool(entry.get("locked", source == "fixed"))}
            # A fixed colour can hand its pixels to another palette colour ("merge into").
            if source == "fixed" and entry.get("merge"):
                row["merge"] = hexc(parse_hex(entry["merge"]))
            clean.append(row)
    if source == "fixed":
        targets = {c["rgb"]: c.get("merge") for c in clean}
        for row in clean:
            if row.get("merge") and (row["merge"] not in targets or targets[row["merge"]] or row["merge"] == row["rgb"]):
                raise ValueError("Merge palette colours into a colour that stays in the palette")
        if not any(not c.get("merge") for c in clean):
            raise ValueError("A fixed palette needs at least one colour")
    out["palette"]["colors"] = clean
    exclude = palette.get("exclude", [])
    if not isinstance(exclude, list) or len(exclude) > MAX_COLORS:
        raise ValueError("Invalid excluded accents")
    out["palette"]["exclude"] = _dedupe(hexc(parse_hex(c)) for c in exclude)
    extract = palette.get("extract", {})
    if not isinstance(extract, dict):
        raise ValueError("Invalid extraction settings")
    for key, limits in EXTRACT_LIMITS.items():
        if key in extract:
            out["palette"]["extract"][key] = _number(extract[key], limits, key, integer=key == "fringe_px")
    rules = profile.get("rules", [])
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise ValueError("Invalid colour rules")
    out["rules"], seen = [], set()
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict) or rule.get("action") not in ("merge", "keep"):
            raise ValueError("Colour rules must merge or keep")
        rule_id = base = str(rule.get("id") or f"r{i + 1}")[:32]
        n = i + 1
        while rule_id in seen:  # ids address rules in the editor; a hand-edited profile may repeat one
            rule_id, n = f"{base[:24]}-{n}", n + 1  # short enough to survive the next normalize unchanged
        seen.add(rule_id)
        clean_rule = {"id": rule_id, "from": hexc(parse_hex(rule.get("from"))),
                      "range": _number(rule.get("range", 6), RULE_RANGE, "range"), "action": rule["action"],
                      "enabled": bool(rule.get("enabled", True))}
        if rule["action"] == "merge":
            clean_rule["to"] = hexc(parse_hex(rule.get("to")))
        out["rules"].append(clean_rule)
    mapping = profile.get("mapping", {})
    if not isinstance(mapping, dict):
        raise ValueError("Invalid mapping settings")
    for key, limits in MAPPING_LIMITS.items():
        if key in mapping:
            out["mapping"][key] = _number(mapping[key], limits, key)
    for key in ("accent_protect", "despeckle"):
        if key in mapping:
            if type(mapping[key]) is not bool:
                raise ValueError(f"Invalid post-processing value: {key}")
            out["mapping"][key] = mapping[key]
    return out


def auto_profile():
    return copy.deepcopy(AUTO)


PROFILE_BYTES = 256 * 1024
PROFILE_FORMAT = "h3-studio-postprocess"


def read_profile(path):
    """A profile file: Studio's exported JSON (wrapped with its format and schema) or a bare profile, such as an
    export's `postprocess-profile.json`."""
    with open(path, "rb") as f:
        raw = f.read(PROFILE_BYTES + 1)
    if len(raw) > PROFILE_BYTES:
        raise ValueError("Profile files are at most 256 KiB")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("This is not a post-processing profile") from error
    if isinstance(data, dict) and data.get("format") == PROFILE_FORMAT:
        data = data.get("profile")
    return normalize(data)


# ---------------------------------------------------------------- extraction

def opaque_pixels(frame):
    a = np.asarray(frame)
    return a[a[..., 3] >= 128][:, :3]


class Samples:
    """Colour statistics of the palette samples, binned to 5 bits a channel for speed."""

    def __init__(self, frames):
        self.frames = [np.asarray(f.convert("RGBA") if hasattr(f, "convert") else f) for f in frames]
        if not self.frames:
            raise ValueError("Choose at least one sample frame for the palette")
        bins = []
        for f in self.frames:
            m = f[..., 3] >= 128
            b = np.full(f.shape[:2], -1, np.int64)
            q = f[..., :3].astype(np.int64) >> 3
            b[m] = (q[m, 0] << 10) | (q[m, 1] << 5) | q[m, 2]
            bins.append(b)
        flat = np.concatenate([b[b >= 0] for b in bins])
        if not len(flat):
            raise ValueError("The palette samples have no visible pixels")
        rgb = np.concatenate([f[f[..., 3] >= 128][:, :3] for f in self.frames]).astype(np.float64)
        uniq, inv, counts = np.unique(flat, return_inverse=True, return_counts=True)
        sums = np.zeros((len(uniq), 3))
        np.add.at(sums, inv, rgb)
        self.colors = np.clip(np.round(sums / counts[:, None]), 0, 255).astype(np.int64)
        self.counts = counts.astype(np.float64)
        self.lab = oklab(self.colors)
        # Per-pixel bin index into self.colors, -1 for transparent.
        self.labels = []
        for b in bins:
            lab_img = np.full(b.shape, -1, np.int64)
            lab_img[b >= 0] = np.searchsorted(uniq, b[b >= 0])
            self.labels.append(lab_img)


def kmeans(lab, weights, k, fixed=(), iters=25):
    """Weighted k-means; `fixed` centres never move. Deterministic farthest-point seeding."""
    fixed = [np.asarray(f, np.float64) for f in fixed]
    centers = list(fixed) or [lab[np.argmax(weights)]]
    k = min(k, len(lab) + len(fixed))
    while len(centers) < k:
        d = np.min([((lab - c) ** 2).sum(1) for c in centers], axis=0)
        if not (d * weights).any():
            break
        centers.append(lab[np.argmax(d * weights)])
    centers = np.array(centers)
    nf = len(fixed)
    for _ in range(iters):
        idx = nearest(lab, centers)
        moved = False
        for j in range(nf, len(centers)):
            sel = idx == j
            if sel.any():
                c = np.average(lab[sel], axis=0, weights=weights[sel])
                moved |= not np.allclose(c, centers[j])
                centers[j] = c
        if not moved:
            break
    return centers, nearest(lab, centers)


def _erode(mask, steps):
    """Binary erosion with a 3x3 square, `steps` times (outside the frame counts as empty)."""
    for _ in range(steps):
        pad = np.pad(mask, 1, constant_values=False)
        h, w = mask.shape
        mask = np.logical_and.reduce([pad[y:y + h, x:x + w] for y in range(3) for x in range(3)])
    return mask


def _box_sum(mask, radius):
    """Count of set pixels in the (2r+1)^2 window around every pixel."""
    s = np.pad(np.asarray(mask, np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    h, w = mask.shape
    y0 = np.clip(np.arange(h) - radius, 0, h)
    y1 = np.clip(np.arange(h) + radius + 1, 0, h)
    x0 = np.clip(np.arange(w) - radius, 0, w)
    x1 = np.clip(np.arange(w) + radius + 1, 0, w)
    return s[y1][:, x1] - s[y0][:, x1] - s[y1][:, x0] + s[y0][:, x0]


def area_resize(mask, size):
    """Area-weighted downscale of a 2-D mask to `size` (h, w), also for non-integer factors.
    The integral image is piecewise bilinear, so interpolating it gives exact fractional-cell sums."""
    hc, wc = mask.shape
    h, w = size
    s = np.pad(np.asarray(mask, np.float64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))

    def axis(n, length):
        pos = np.linspace(0, length, n + 1)
        lo = np.minimum(np.floor(pos).astype(np.int64), length - 1)
        return lo, pos - lo

    ly, fy = axis(h, hc)
    rows = s[ly] * (1 - fy)[:, None] + s[ly + 1] * fy[:, None]
    lx, fx = axis(w, wc)
    grid = rows[:, lx] * (1 - fx) + rows[:, lx + 1] * fx
    return (grid[1:, 1:] - grid[:-1, 1:] - grid[1:, :-1] + grid[:-1, :-1]) / ((hc / h) * (wc / w))


def cell_cover(labels, wanted, size):
    """Per sprite cell, the area share each wanted label covers in `labels` (an original-resolution index map that
    is downscaled to `size`), like an area resize of every label mask but touching only the wanted pixels.
    Returns (k, h, w) for k = len(wanted)."""
    hc, wc = labels.shape
    h, w = size
    lookup = np.full(int(max(labels.max(), max(wanted, default=0))) + 2, -1, np.int64)
    lookup[np.asarray(wanted, np.int64)] = np.arange(len(wanted))
    k = lookup[np.where(labels >= 0, labels, -1)]
    ys, xs = np.nonzero(k >= 0)
    out = np.zeros(len(wanted) * h * w)
    if not len(ys):
        return out.reshape(len(wanted), h, w)
    if hc < h or wc < w:  # never for sprites (crops are at least 256 px); keep the general path exact
        return np.stack([area_resize(labels == v, size) for v in wanted])
    k = k[ys, xs]

    def spans(pos, scale, n):
        # A source pixel [p, p+1) lands on output [p*scale, (p+1)*scale): at most two cells when downscaling.
        a, b = pos * scale, (pos + 1) * scale
        first = np.minimum(np.floor(a).astype(np.int64), n - 1)
        second = np.minimum(first + 1, n - 1)
        w1 = np.minimum(b, first + 1) - a
        w2 = np.where(b > first + 1, b - (first + 1), 0.0)
        return first, second, w1, w2

    fy, sy, wy1, wy2 = spans(ys, h / hc, h)
    fx, sx, wx1, wx2 = spans(xs, w / wc, w)
    base = k * h * w
    for cy, wy in ((fy, wy1), (sy, wy2)):
        for cx, wx in ((fx, wx1), (sx, wx2)):
            weight = wy * wx
            keep = weight > 0
            out += np.bincount((base + cy * w + cx)[keep], weights=weight[keep], minlength=out.size)
    return out.reshape(len(wanted), h, w)


def _hue(lab):
    return np.degrees(np.arctan2(lab[..., 2], lab[..., 1]))


def _chroma(lab):
    return np.hypot(lab[..., 1], lab[..., 2])


def find_accents(samples, extract, outline_lightness):
    """Small colour groups that the main colours cannot represent, that form real patches and are not matte fringe."""
    lab, counts = samples.lab, samples.counts
    total = counts.sum()
    major, _ = kmeans(lab, counts, 12)
    # Fine enough that a mouth (a few hundred pixels) is not averaged into the skin shadow next to it.
    centers, idx = kmeans(lab, np.sqrt(counts), 128)
    top = float(major[:, 0].max())
    share = np.bincount(idx, weights=counts, minlength=len(centers)) / total
    cands = []
    for j in np.where((share > 0) & (share < extract["accent_share"]))[0]:
        d = delta(major, centers[j])
        near = major[np.argmin(d)]
        dist = float(d.min())
        chroma = float(_chroma(centers[j]))
        dh = abs((_hue(centers[j]) - _hue(near) + 180) % 360 - 180)
        by_hue = dist > extract["hue_dist"] and chroma >= extract["min_chroma"] and dh > extract["hue_deg"]
        # Same hue but much more saturated than its main colour, e.g. a red mouth next to a muted skin shadow.
        by_vivid = dist > extract["hue_dist"] and chroma >= extract["min_chroma"] and chroma - float(_chroma(near)) >= 0.05
        # Highlights (eye glints, shine) are brighter than every main colour but carry no hue.
        by_light = dist > extract["hue_dist"] and centers[j, 0] > top + 0.03
        if dist > extract["accent_dist"]:
            kind = "dist"
        elif by_hue:
            kind = "hue"
        elif by_vivid:
            kind = "vivid"
        elif by_light:
            kind = "light"
        else:
            continue
        cands.append(dict(j=int(j), dist=dist, chroma=max(chroma, extract["min_chroma"]) if kind == "light" else chroma,
                          kind=kind))
    # Shades of one accent share one slot.
    groups = []
    for c in sorted(cands, key=lambda c: -c["dist"]):
        home = next((g for g in groups if delta(centers[g["lead"]], centers[c["j"]]) < 8), None)
        if home:
            home["clusters"].append(c["j"])
        else:
            groups.append(dict(lead=c["j"], clusters=[c["j"]], dist=c["dist"], chroma=c["chroma"], kind=c["kind"]))
    pixel_groups = [idx[np.clip(l, 0, None)] for l in samples.labels]
    scale = samples.frames[0].shape[0] / 256
    min_patch = max(2, int(round(2 * scale * scale)))
    # A real patch has `min_patch` pixels close together, not scattered single pixels.
    window = max(1, int(np.ceil(np.sqrt(min_patch))) // 2 + 1)
    ring_px = max(1, int(round(extract["fringe_px"] * scale)))
    rings = []
    for f in samples.frames:
        solid = f[..., 3] >= 128
        rings.append(solid & ~_erode(solid, ring_px))
    accents = []
    for g in groups:
        gshare = float(share[g["clusters"]].sum())
        if gshare >= extract["accent_share"] or centers[g["lead"], 0] < outline_lightness:
            continue
        patch, members, on_ring, where = 0, 0, 0, None
        for fi, (labels, groups_img, ring) in enumerate(zip(samples.labels, pixel_groups, rings)):
            mask = (labels >= 0) & np.isin(groups_img, g["clusters"])
            members += int(mask.sum())
            on_ring += int((mask & ring).sum())
            if mask.any():
                dense = np.where(mask, _box_sum(mask, window), 0)
                best = int(np.argmax(dense))
                if dense.flat[best] > patch:
                    patch = int(dense.flat[best])
                    y, x = divmod(best, mask.shape[1])
                    where = {"set": "samples", "frame": fi, "x": int(x), "y": int(y)}
        if patch < min_patch or (members and on_ring / members >= extract["fringe_ratio"]):
            continue
        j = g["lead"]
        sel = np.where(idx == j)[0]
        rep = samples.colors[sel[np.argmin(((lab[sel] - centers[j]) ** 2).sum(1))]]
        accents.append(dict(rgb=hexc(rep), share=gshare, dist=g["dist"], kind=g["kind"], patch=patch, where=where,
                            score=g["dist"] * np.sqrt(gshare) * max(g["chroma"], 0.02),
                            members=np.where(np.isin(idx, g["clusters"]))[0]))
    accents.sort(key=lambda a: -a["score"])
    used = np.where(share >= 0.005)[0] if (share >= 0.005).any() else np.arange(len(share))
    o = used[np.argmin(centers[used, 0])]
    sel = np.where(idx == o)[0]
    outline = hexc(samples.colors[sel[np.argmin(((lab[sel] - centers[o]) ** 2).sum(1))]])
    return accents, outline


def _dedupe(rgbs):
    out = []
    for c in rgbs:
        if c not in out:
            out.append(c)
    return out


def _build(samples, count, locked, accents, outline):
    # Locked colours always stay, even past the colour count; accents only fill what is left.
    fixed = _dedupe([*locked, outline, *[a["rgb"] for a in accents]])[:max(count, len(_dedupe(locked)))]
    count = max(count, len(fixed))
    flab = oklab(np.array([parse_hex(c) for c in fixed]))
    centers, idx = kmeans(samples.lab, samples.counts, count, fixed=flab)
    free = []
    for j in range(len(fixed), len(centers)):
        sel = np.where(idx == j)[0]
        if len(sel):
            free.append(hexc(samples.colors[sel[np.argmin(((samples.lab[sel] - centers[j]) ** 2).sum(1))]]))
    return _dedupe(fixed + free)


def assign(lab, plab, accent, weight, radius):
    """Nearest palette entry (lightness weighted), but an accent entry only takes colours within `radius` ΔE of
    it: a small red accent must not pull a grey-brown nose, while the nose's own colour keeps its pixels."""
    idx = nearest(lab, plab, weight)
    if accent.any() and not accent.all():
        far = accent[idx] & (delta(lab, plab[idx]) > radius)
        if far.any():
            base = np.flatnonzero(~accent)
            idx[far] = base[nearest(lab[far], plab[base], weight)]
    return idx


def _merge_close(palette, shares, locked, threshold):
    """Fold palette colours closer than `threshold` into their more used neighbour; locked colours stay."""
    out = list(palette)
    while threshold > 0 and len(out) > 1:
        lab = oklab(np.array([parse_hex(c) for c in out]))
        pairs = sorted((float(delta(lab[i], lab[j])), i, j) for i in range(len(out)) for j in range(i + 1, len(out)))
        drop = None
        for d, i, j in pairs:
            if d >= threshold:
                break
            weaker = sorted((i, j), key=lambda n: (out[n] in locked, shares.get(out[n], 0)))[0]
            if out[weaker] not in locked:
                drop = weaker
                break
        if drop is None:
            break
        out.pop(drop)
    return out


def palette_errors(samples, palette, accents, weight, radius):
    plab = oklab(np.array([parse_hex(c) for c in palette]))
    kept = {a["rgb"] for a in accents}
    idx = assign(samples.lab, plab, np.array([c in kept for c in palette]), weight, radius)
    err = delta(samples.lab, plab[idx])
    mean = float(np.average(err, weights=samples.counts))
    worst = 0.0
    for a in accents:
        if len(a["members"]):
            worst = max(worst, float(np.average(err[a["members"]], weights=samples.counts[a["members"]])))
    return mean, worst


def _sprite_accents(samples, extract, outline_lightness, sprites, known):
    """Accents seen only in rendered sprites: a 1-2 px mouth line in the master becomes a visible stroke there."""
    found, _ = find_accents(Samples(sprites), extract, outline_lightness)
    out = []
    for a in found:
        if a["where"]:
            a["where"] = {**a["where"], "set": "sprites"}
        lab = oklab(np.array([parse_hex(a["rgb"])]))[0]
        if any(delta(lab, oklab(np.array([parse_hex(k["rgb"])]))[0]) < 5 for k in known + out):
            continue
        # Members are counted on the full-size samples so the error check stays comparable.
        a["members"] = np.where(delta(samples.lab, lab) < 8)[0]
        out.append(a)
    return out


def extract(samples, profile, sprites=None):
    """Resolve the profile's palette on the given samples. Returns the palette state stored in the project.
    `sprites` are rendered frames; accents that only show at sprite size are looked for there too."""
    profile = normalize(profile)
    pal, mapping = profile["palette"], profile["mapping"]
    weight = mapping["lightness_weight"]
    if not isinstance(samples, Samples):
        samples = Samples(samples)
    accents, outline = find_accents(samples, pal["extract"], mapping["outline_lightness"])
    if sprites:
        accents = sorted(accents + _sprite_accents(samples, pal["extract"], mapping["outline_lightness"], sprites,
                                                   accents), key=lambda a: -a["score"])
    excluded = set(pal["exclude"])
    accents = [a for a in accents if a["rgb"] not in excluded]
    locked = [c["rgb"] for c in pal["colors"] if c["locked"]]
    merged = {}
    if pal["source"] == "fixed":
        colors = [c["rgb"] for c in pal["colors"]]
        merged = {c["rgb"]: c["merge"] for c in pal["colors"] if c.get("merge")}
        kept = []
    else:
        counts = [pal["count"]] if pal["count"] != "auto" else list(range(16, 33, 4))
        for count in counts:
            slots = max(1, int(round(count * pal["extract"]["accent_slots"]))) if pal["extract"]["accent_slots"] else 0
            kept = accents[:slots]
            colors = _build(samples, count, locked, kept, outline)
            if pal["count"] == "auto":
                mean, worst = palette_errors(samples, colors, kept, weight, mapping["accent_radius"])
                if mean < 3.5 and worst < 6:
                    break
    kept_rgb = {a["rgb"] for a in kept}
    radius = mapping["accent_radius"]
    plab = oklab(np.array([parse_hex(c) for c in colors]))
    idx = assign(samples.lab, plab, np.array([c in kept_rgb for c in colors]), weight, radius)
    share = np.bincount(idx, weights=samples.counts, minlength=len(colors)) / samples.counts.sum()
    shares = {c: float(s) for c, s in zip(colors, share)}
    if pal["source"] == "auto":  # a fixed palette is exactly what the user chose
        colors = _merge_close(colors, shares, set(locked), mapping["merge_threshold"])
    plab = oklab(np.array([parse_hex(c) for c in colors]))
    idx = assign(samples.lab, plab, np.array([c in kept_rgb for c in colors]), weight, radius)
    target = np.array([colors.index(merged.get(c, c)) for c in colors])
    share = np.bincount(target[idx], weights=samples.counts, minlength=len(colors)) / samples.counts.sum()
    order = np.argsort(plab[:, 0])
    entries = []
    for i in order:
        row = {"rgb": colors[i], "share": round(float(share[i]), 5), "locked": colors[i] in locked,
               "accent": colors[i] in kept_rgb}
        if colors[i] in merged:
            row["merge"] = merged[colors[i]]
        entries.append(row)
    suggestions = [{"rgb": a["rgb"], "share": round(a["share"], 5), "kind": a["kind"], "where": a["where"],
                    "kept": a["rgb"] in kept_rgb} for a in accents]
    state = {"colors": entries, "outline": outline, "accents": suggestions}
    state["sha256"] = digest_state(profile, state)
    return state


def digest_state(profile, palette_state):
    body = {"version": VERSION, "rules": profile["rules"], "mapping": profile["mapping"],
            "colors": [[c["rgb"], c.get("merge"), bool(c.get("accent"))] for c in palette_state["colors"]],
            "small": [c["rgb"] for c in palette_state["colors"] if c["share"] < profile["mapping"]["protect_share"]]}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- mapping

class Mapper:
    """Rules and palette resolved once; maps any frame with a per-colour lookup."""

    def __init__(self, profile, palette_state):
        self.profile = normalize(profile)
        self.mapping = self.profile["mapping"]
        self.palette = [c["rgb"] for c in palette_state["colors"]]
        if not self.palette:
            raise ValueError("The post-processing palette is empty")
        share = self.mapping["protect_share"]
        merged = {c["rgb"]: c["merge"] for c in palette_state["colors"] if c.get("merge")}
        # Colours that cover little of the character can be restored where blending hid them.
        self.small = {c["rgb"] for c in palette_state["colors"]
                      if (c["share"] < share or c.get("accent")) and c["rgb"] not in merged}
        self.rules = [r for r in self.profile["rules"] if r["enabled"]]
        # Kept and merge-target colours join the output palette; a rule that outputs a merged palette colour outputs
        # its target instead, so merging a colour removes it everywhere and unmerging brings the rules back as they were.
        rule_out = [merged.get(c, c) for c in (r["from"] if r["action"] == "keep" else r["to"] for r in self.rules)]
        extra = rule_out
        self.output = _dedupe(self.palette + extra)
        self.rgb = np.array([parse_hex(c) for c in self.output], np.uint8)
        self.lab = oklab(self.rgb)
        self.base_lab = self.lab[: len(self.palette)]
        self.accent = np.array([bool(c.get("accent")) for c in palette_state["colors"]])
        # Merged palette colours still catch their pixels but hand them to their target.
        self.alias = np.array([self.output.index(merged.get(c, c)) for c in self.palette], np.int64)
        self.used = _dedupe([self.output[i] for i in self.alias] + extra)
        self.dark = self.lab[:, 0] < self.mapping["outline_lightness"]
        self.small_idx = np.array([i for i, c in enumerate(self.output) if c in self.small and not self.dark[i]], np.int64)
        self.rule_lab = oklab(np.array([parse_hex(r["from"]) for r in self.rules])) if self.rules else np.zeros((0, 3))
        self.rule_to = np.array([self.output.index(c) for c in rule_out], np.int64)
        self.digest = hashlib.sha256(json.dumps({"v": VERSION, "out": self.output, "merged": merged, "rules": self.rules,
                                                 "mapping": self.mapping, "small": sorted(self.small),
                                                 "accent": [c for c, a in zip(self.palette, self.accent) if a]},
                                                sort_keys=True).encode()).hexdigest()

    def index(self, rgb):
        """Output palette index for each colour (N,3)."""
        lab = oklab(rgb)
        idx = self.alias[assign(lab, self.base_lab, self.accent, self.mapping["lightness_weight"], self.mapping["accent_radius"])]
        if len(self.rules):
            claimed = np.zeros(len(lab), bool)
            for r in range(len(self.rules)):
                hit = ~claimed & (delta(lab, self.rule_lab[r]) <= self.rules[r]["range"])
                idx[hit] = self.rule_to[r]
                claimed |= hit
        return idx

    def frame_index(self, frame):
        """Palette index per pixel; -1 where transparent."""
        a = np.asarray(frame)
        solid = a[..., 3] > 0
        out = np.full(a.shape[:2], -1, np.int64)
        if solid.any():
            k = keys(a[..., :3][solid])
            uniq, inv = np.unique(k, return_inverse=True)
            out[solid] = self.index(unkey(uniq))[inv]
        return out

    def source_index(self, source, crop):
        """Palette index map of the cropped original frame (alpha hardened), reusable for every sprite size."""
        x0, y0, x1, y1 = crop
        region = np.asarray(source)[y0:y1, x0:x1]
        hard = region.copy()
        hard[..., 3] = np.where(region[..., 3] >= 128, 255, 0)
        return self.frame_index(hard).astype(np.int16)

    def protects(self):
        return bool(self.mapping["accent_protect"] and len(self.small_idx))

    def apply(self, frame, source=None, crop=None, sidx=None):
        """Recolour one sprite frame. `source` is the original-resolution frame the sprite was sampled from and
        `crop` its square crop box (or `sidx`, their `source_index`); small accent colours are then restored where
        they cover a cell."""
        a = np.asarray(frame).copy()
        idx = self.frame_index(a)
        solid = idx >= 0
        a[solid, :3] = self.rgb[idx[solid]]
        changed = np.zeros(idx.shape, bool)
        if sidx is None and source is not None and crop is not None and self.protects():
            sidx = self.source_index(source, crop)
        if sidx is not None and self.protects():
            h, w = idx.shape
            cover = cell_cover(sidx, self.small_idx, (h, w))
            pick = np.argmax(cover, 0)
            strength = np.take_along_axis(cover, pick[None], 0)[0]
            best = self.small_idx[pick]
            base_dark = np.zeros(idx.shape, bool)
            base_dark[solid] = self.dark[idx[solid]]
            changed = solid & (strength >= self.mapping["accent_cover"]) & ~base_dark & (best != idx)
            a[changed, :3] = self.rgb[best[changed]]
            idx[changed] = best[changed]
        if self.mapping["despeckle"]:
            a, idx = self._despeckle(a, idx)
        return a, changed

    def _despeckle(self, a, idx):
        """Single pixels unlike all four solid neighbours take the most common neighbour colour (not outline, not accents)."""
        h, w = idx.shape
        pad = np.pad(idx, 1, constant_values=-1)
        nb = np.stack([pad[:-2, 1:-1], pad[2:, 1:-1], pad[1:-1, :-2], pad[1:-1, 2:]])
        solid_nb = nb >= 0
        lonely = (idx >= 0) & (solid_nb.sum(0) >= 3) & ~(nb == idx[None]).any(0)
        keep = np.zeros(len(self.output), bool)
        keep[self.dark] = True
        keep[self.small_idx] = True
        lonely &= ~keep[np.clip(idx, 0, None)]
        for y, x in zip(*np.nonzero(lonely)):
            vals = nb[:, y, x][nb[:, y, x] >= 0]
            v, c = np.unique(vals, return_counts=True)
            idx[y, x] = v[np.argmax(c)]
            a[y, x, :3] = self.rgb[idx[y, x]]
        return a, idx


def colour_table(frames, limit=16384):
    """Exact unique sprite colours, most frequent first, as columns (hex, share, flat OKLab) so a whole clip fits
    in one reply; `rest` is the share of colours past the limit."""
    k = np.concatenate([keys(np.asarray(f)[np.asarray(f)[..., 3] > 0][:, :3]) for f in frames])
    if not len(k):
        return {"rgb": [], "share": [], "lab": [], "rest": 0.0}
    uniq, counts = np.unique(k, return_counts=True)
    order = np.argsort(-counts, kind="stable")[:limit]
    rgb = unkey(uniq[order])
    total = counts.sum()
    return {"rgb": [hexc(c) for c in rgb], "share": np.round(counts[order] / total, 7).tolist(),
            "lab": np.round(oklab(rgb), 4).ravel().tolist(), "rest": round(float(counts[order].sum() / total * -1 + 1), 6)}


def gpl(name, colors):
    lines = ["GIMP Palette", f"Name: {name}", "Columns: 8", "#"]
    for c in colors:
        r, g, b = parse_hex(c)
        lines.append(f"{r:3d} {g:3d} {b:3d}\t{c}")
    return "\n".join(lines) + "\n"
