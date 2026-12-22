"""Reference image intake: name what is wrong with a PNG and offer fixes the user confirms.

Nothing here changes a file the user chose. ``assess`` describes the image and
``apply`` returns a new image with the confirmed fixes, in a fixed order.
"""
import numpy as np
from PIL import Image

from .. import reference
from . import references
from .messages import Notice

FIXES = ("background", "specks", "crop")
SOLID_TOLERANCE = 24      # max channel difference that still counts as the border color
SOLID_BORDER = .97        # share of border pixels that must match for a "solid" background
MIN_FILL = .4             # figure box below 40% of the canvas: offer to crop the empty margin
SPECK_SHARE = .005        # islands under 0.5% of the main figure are specks
SMALL_FIGURE = 128        # px; smaller designs give H3 little to go by
FITTED_ROLES = ("master", "motion-reference")  # these become H3's first frame, so their size is the character's size


AREA = 4                  # column of the area in the stats ``connected`` returns


def connected(mask, connectivity=8):
    """Label connected regions: (count, labels, stats[x, y, w, h, area], centers), background is 0.

    Same results as OpenCV's connectedComponentsWithStats, which Studio's CPU package does not ship.
    Runs of pixels on each row are joined with the runs they touch on the row above.
    """
    mask = np.asarray(mask, bool)
    height, width = mask.shape
    edges = np.diff(np.pad(mask, ((0, 0), (1, 1))).astype(np.int8), axis=1)
    rows, starts = np.nonzero(edges == 1)
    ends = np.nonzero(edges == -1)[1]
    parent = list(range(len(starts)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    reach = 1 if connectivity == 8 else 0
    first = np.searchsorted(rows, np.arange(height + 1))
    for row in range(1, height):
        i, above_end, j, end = first[row - 1], first[row], first[row], first[row + 1]
        while i < above_end and j < end:
            if starts[i] < ends[j] + reach and starts[j] < ends[i] + reach:
                a, b = root(i), root(j)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            if ends[i] < ends[j]:
                i += 1
            else:
                j += 1
    roots = np.array([root(i) for i in range(len(starts))], dtype=np.int64)
    _, ids = np.unique(roots, return_inverse=True)
    ids = ids.astype(np.int32) + 1
    count = int(ids.max(initial=0)) + 1
    lengths = ends - starts
    labels = np.zeros(height * width, np.int32)
    offsets = np.repeat(rows * width + starts - np.cumsum(lengths) + lengths, lengths)
    labels[offsets + np.arange(lengths.sum())] = np.repeat(ids, lengths)
    stats = np.zeros((count, 5), np.int64)
    centers = np.zeros((count, 2))
    if count > 1:
        area = np.bincount(ids, lengths, count)
        left = np.full(count, width); np.minimum.at(left, ids, starts)
        right = np.zeros(count, np.int64); np.maximum.at(right, ids, ends)
        top = np.full(count, height); np.minimum.at(top, ids, rows)
        bottom = np.zeros(count, np.int64); np.maximum.at(bottom, ids, rows + 1)
        stats[1:] = np.stack([left, top, right - left, bottom - top, area], axis=1)[1:]
        centers[1:, 0] = (np.bincount(ids, (starts + ends - 1) * lengths / 2, count) / np.maximum(area, 1))[1:]
        centers[1:, 1] = (np.bincount(ids, rows * lengths, count) / np.maximum(area, 1))[1:]
    stats[0, 4] = height * width - stats[1:, 4].sum()
    return count, labels.reshape(height, width), stats, centers


def hex_color(rgb):
    return "#" + "".join(f"{int(c):02X}" for c in rgb)


def solid_background(rgb):
    """The border color and the pixels connected to the border in that color, or (None, None)."""
    rgb = rgb.astype(np.int16)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    color = np.median(border, axis=0).round().astype(np.int16)
    if (np.abs(border - color).max(axis=1) <= SOLID_TOLERANCE).mean() < SOLID_BORDER:
        return None, None
    near = np.abs(rgb - color).max(axis=2) <= SOLID_TOLERANCE
    _, labels, _, _ = connected(near, connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    return color, np.isin(labels, edge[edge > 0])


def islands(visible):
    """Labels of the visible pixels and the small islands outside the main figure's box.

    Islands inside that box are details (fur tips, highlights) and are kept.
    """
    count, labels, stats, centers = connected(visible)
    if count <= 2:
        return labels, []
    areas = stats[1:, AREA]
    main = 1 + int(np.argmax(areas))
    x, y, w, h = stats[main, :4]
    limit = max(4, SPECK_SHARE * areas.max())
    return labels, [i for i in range(1, count) if i != main and stats[i, AREA] < limit
                    and not (x <= centers[i][0] <= x + w and y <= centers[i][1] <= y + h)]


def edge_residue(visible, share=.05):
    """Pixels of small islands that touch the canvas edge apart from the main figure.

    Matting tools often leave an unkeyed strip at a frame border; it would make the
    frame touch the crop and stop pixel processing.
    """
    count, labels, stats, _ = connected(visible)
    if count <= 2:
        return np.zeros_like(visible)
    areas = stats[1:, AREA]
    main = 1 + int(np.argmax(areas))
    edge = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0, main}
    return np.isin(labels, [i for i in edge if stats[i, AREA] < share * areas.max()])


def bounds(visible):
    ys, xs = np.nonzero(visible)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def first_frames(image, square):
    """The first frame H3 gets from this picture alone: fitted to the canvas, and at its own size."""
    box = reference.subject_bounds(image)
    return {name: reference.frame_motion_reference(image, box, reference.shared_motion_layout([box], square, square, upscale=up))
            for name, up in (("canvas", True), ("natural", False))}


def assess(image, role, square=768):
    """Issues are ordered by what the user has to decide: blocking, fixable, the size on a `square` canvas, then advice."""
    rgba = np.asarray(image.convert("RGBA"))
    height, width = rgba.shape[:2]
    alpha = rgba[..., 3]
    issues, fixes = [], []
    report = dict(size=[width, height], issues=issues, fixes=fixes)
    if alpha.min() >= 128:
        color, background = solid_background(rgba[..., :3])
        if background is None or not .02 < (~background).mean() < .95:
            issues.append(dict(code="opaque", severity="blocking", values={"width": width, "height": height}))
            return report
        issues.append(dict(code="solidBackground", severity="fixable",
                           values={"color": hex_color(color), "width": width, "height": height}))
        fixes.append("background")
        # Direction masters must be transparent; importing the opaque original would only fail later.
        report["needs_fix"] = role == "master"
        alpha = np.where(background, 0, 255).astype(np.uint8)
    visible = alpha >= 128
    if not visible.any():
        issues.append(dict(code="empty", severity="blocking", values={"width": width, "height": height}))
        return report
    labels, specks = islands(visible)
    if specks:
        issues.append(dict(code="specks", severity="fixable", values={"count": len(specks)}))
        fixes.append("specks")
        visible = visible & ~np.isin(labels, specks)
    x0, y0, x1, y1 = bounds(visible)
    report["figure"] = [x0, y0, x1, y1]
    sides = [name for name, hit in (("left", x0 == 0), ("top", y0 == 0), ("right", x1 == width),
                                    ("bottom", y1 == height)) if hit]
    if sides:
        issues.append(dict(code="touchesEdge", severity="warn", values={"sides": sides}))
    fill = (x1 - x0) * (y1 - y0) / (width * height)
    if fill < MIN_FILL:
        issues.append(dict(code="margin", severity="fixable", values={"percent": round(100 * (1 - fill))}))
        fixes.append("crop")
    figure = y1 - y0
    if role in FITTED_ROLES:
        standard = reference.shared_motion_layout([(x0, y0, x1, y1)], square, square, upscale=True)["figure_height"]
        values = {"height": figure, "standard": standard, "canvas": square}
        report["figure_height"] = {**values, "first_frame": min(figure, standard)}
        if references.small(figure, standard):
            issues.append(dict(code="canvasFit", severity="choice", values=values))
        elif figure > standard:
            issues.append(dict(code="scaledDown", severity="info", values=values))
    elif figure < SMALL_FIGURE:
        issues.append(dict(code="small", severity="warn", values={"height": y1 - y0}))
    if role == "master" and reference.master_height(x1 - x0 + 4, y1 - y0 + 4) < reference.MASTER_HEIGHT:
        issues.append(dict(code="wide", severity="info", values={"ratio": f"{(x1 - x0) / (y1 - y0):.2f}"}))
    seen = alpha > 0
    soft = ((alpha > 0) & (alpha < 255)).sum() / max(1, seen.sum())
    if "background" not in fixes and soft > .25:
        issues.append(dict(code="softEdges", severity="info", values={"percent": round(100 * soft)}))
    return report


def apply(image, fixes):
    """A new RGBA image with the confirmed fixes: background, then specks, then crop."""
    if not isinstance(fixes, list) or any(fix not in FIXES for fix in fixes) or len(set(fixes)) != len(fixes):
        raise ValueError("Unknown image fix")
    rgba = np.asarray(image.convert("RGBA")).copy()
    if "background" in fixes:
        _, background = solid_background(rgba[..., :3])
        if background is None:
            raise Notice("intake.notSolid", "The background is not one solid color")
        rgba[background] = 0
    visible = rgba[..., 3] >= 128
    if not visible.any():
        raise Notice("intake.empty", "No visible character is left", {"width": rgba.shape[1], "height": rgba.shape[0]})
    if "specks" in fixes:
        labels, specks = islands(visible)
        rgba[np.isin(labels, specks)] = 0
        visible = rgba[..., 3] >= 128
    result = Image.fromarray(rgba)
    if "crop" in fixes:
        x0, y0, x1, y1 = bounds(visible)
        pad = max(8, round(.06 * max(x1 - x0, y1 - y0)))
        result = result.crop((max(0, x0 - pad), max(0, y0 - pad), min(result.width, x1 + pad), min(result.height, y1 + pad)))
    return result
