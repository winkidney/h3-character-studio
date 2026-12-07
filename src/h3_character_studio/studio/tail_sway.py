"""Retarget measured H3 tail motion onto a frozen native character."""
import hashlib

import numpy as np
from PIL import Image, ImageDraw


NATIVE = 128


def _rgba(image):
    if image.mode != "RGBA" or image.size != (NATIVE, NATIVE):
        raise ValueError("Tail retargeting needs registered native 128px RGBA frames")
    data = np.asarray(image).copy()
    if not np.isin(data[:, :, 3], (0, 255)).all():
        raise ValueError("Tail retargeting needs hard alpha")
    data[data[:, :, 3] == 0] = 0
    return data


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def prepare_mask(polygon):
    if (not isinstance(polygon, list) or not 3 <= len(polygon) <= 48 or any(
            not isinstance(vertex, list) or len(vertex) != 2
            or not all(_integer(x, 1, NATIVE - 2) for x in vertex) for vertex in polygon)):
        raise ValueError("Choose an explicit tail polygon inside the native canvas")
    region = Image.new("1", (NATIVE, NATIVE))
    ImageDraw.Draw(region).polygon([tuple(vertex) for vertex in polygon], fill=1)
    return np.asarray(region, dtype=bool)


def _swept_horizontal(mask, limit):
    padded = np.pad(mask, ((0, 0), (limit, limit)))
    return np.logical_or.reduce([padded[:, i:i + NATIVE] for i in range(2 * limit + 1)])


def _touching(layer, body):
    layer = np.pad(layer, 1)
    return any(np.any(body & layer[1 + y:1 + y + NATIVE, 1 + x:1 + x + NATIVE])
               for y in (-1, 0, 1) for x in (-1, 0, 1) if x or y)


def _measure(observed, probe, sign):
    x0, y0, x1, y1 = probe
    positions = []
    for frame in observed:
        data = _rgba(frame)[y0:y1, x0:x1]
        rgb = data[:, :, :3].astype(np.int16)
        blue = (rgb[:, :, 2] > 34) & (rgb[:, :, 2] - rgb[:, :, 0] >= 12)
        xs = np.nonzero((data[:, :, 3] != 0) & blue)[1]
        positions.append(x0 + float(np.quantile(xs, .13 if sign < 0 else .87)) if len(xs) >= 8 else None)
    exists = np.asarray([i for i, point in enumerate(positions) if point is not None])
    if len(exists) < max(4, len(observed) // 2):
        raise ValueError("The H3 tail was not visible in enough frames of the probe")
    values = np.interp(np.arange(len(positions)), exists, [positions[i] for i in exists])
    if np.ptp(values) < 1:
        raise ValueError("The H3 tail probe detected no lateral motion")
    return values, positions


def retarget(reference, observed, spec):
    """Drive a connected tail layer from the dominant measured lateral sway.

    Only the hand-selected tail is resampled. The original non-tail pixels are
    drawn over it unchanged. Horizontal inverse sampling preserves pixel art and
    suppresses the vertical blips of the generated clip.
    """
    if not isinstance(spec, dict) or set(spec) != {"polygon", "root_x", "side", "amplitude", "probe"}:
        raise ValueError("Tail retargeting requires ownership, attachment, amplitude and a motion probe")
    side = spec["side"]
    limit = spec["amplitude"]
    root_x = spec["root_x"]
    probe = spec["probe"]
    if (side not in ("left", "right") or not _integer(limit, 1, 4) or not _integer(root_x, 1, NATIVE - 2)
            or not isinstance(probe, list) or len(probe) != 4 or not all(_integer(x, 0, NATIVE) for x in probe)
            or probe[0] >= probe[2] or probe[1] >= probe[3]
            or not 8 <= len(observed) <= 260):
        raise ValueError("Invalid tail retargeting layout or timeline")
    neutral = _rgba(reference)
    native_alpha = neutral[:, :, 3] != 0
    owned = prepare_mask(spec["polygon"]) & native_alpha
    static = native_alpha & ~owned
    if owned.sum() < 8 or owned.sum() > native_alpha.sum() / 3 or not _touching(owned, static):
        raise ValueError("The owned tail must touch the frozen character without selecting its body")

    sign = -1 if side == "left" else 1
    xs = np.arange(NATIVE)
    span = float((sign * (np.nonzero(owned)[1] - root_x)).max())
    if span <= max(6, 2 * limit):
        raise ValueError("Tail attachment needs enough room for monotonic movement at this amplitude")
    weights = np.square(np.clip(sign * (xs - root_x) / span, 0, 1))
    values, measurements = _measure(observed, probe, sign)
    phases = np.arange(len(observed)) * (2 * np.pi / len(observed))
    # Use the measured leading phase of the dominant wobble, then wrap around a
    # single complete cycle starting at the neutral approved pose.
    signal = values - values.mean()
    a, b = float(signal @ np.sin(phases)), float(signal @ np.cos(phases))
    if np.hypot(a, b) < .35 * len(values):
        raise ValueError("No coherent lateral H3 sway could be recovered")
    offsets = limit * (1 if (a if abs(a) > .01 else b) >= 0 else -1) * np.sin(phases)
    swept = _swept_horizontal(owned, limit)
    tail = neutral.copy()
    tail[~owned] = 0
    layer = neutral.copy()
    layer[owned] = 0
    output = []
    for offset in offsets:
        sample_x = np.rint(np.interp(xs, xs + offset * weights, xs)).astype(int)
        moved = tail[:, sample_x]
        moved_alpha = moved[:, :, 3] != 0
        if not _touching(moved_alpha, static):
            raise ValueError("A retargeted tail disconnected from its anchor")
        frame = layer.copy()
        frame[moved_alpha & ~static] = moved[moved_alpha & ~static]
        if (not np.array_equal(frame[static], neutral[static])
                or not np.array_equal(frame[~swept], neutral[~swept])):
            raise ValueError("Retargeted frame changed pixels outside tail ownership")
        output.append(Image.fromarray(frame))
    if len({im.tobytes() for im in output}) < 3:
        raise ValueError("Subpixel sway disappeared on the native grid")
    report = dict(policy="H3-probed lateral phase; frozen body; nearest tail resample",
                  measured_tip_x=measurements, measured_range_px=float(np.ptp(values)),
                  inferred_phase=[a, b], displacement_px=[round(float(x), 4) for x in offsets],
                  frame_count=len(output), frozen_body_pixels=int(static.sum()),
                  swept_mask_sha256=hashlib.sha256(swept.tobytes()).hexdigest(),
                  frozen_rgba_exact=True, vertical_displacement_px=0,
                  all_tail_attachments_connected=True)
    return output, report
