"""Sparse original-size dark-edge repair from AW 44e8afb, with a magenta counterpart."""

import math

import numpy as np

from .chroma import key_pixels


KEYS = {"green": [0, 255, 0], "magenta": [255, 0, 255]}
ALGORITHMS = {"green": "supported-dark-edge-unmix-v1", "magenta": "supported-magenta-dark-edge-unmix-v1"}
CONTROLS = {
    "dark_max_exclusive": dict(default=75, min=1, max=128, integer=True),
    "neural_support": dict(default=128 / 255, min=0, max=1),
    "seed_alpha": dict(default=.95, min=0, max=1),
    "seed_distance": dict(default=2., min=0, max=16),
    "minimum_alpha_bound": dict(default=.65, min=0, max=1),
    "max_reconstruction_error": dict(default=4 / 255, min=0, max=1),
}


def parameters(values=None):
    values = {} if values is None else values
    if not isinstance(values, dict) or set(values) - set(CONTROLS):
        raise ValueError("Unknown dark-edge repair settings")
    result = {}
    for name, field in CONTROLS.items():
        value = values.get(name, field["default"])
        if field.get("integer"):
            if type(value) is not int or not field["min"] <= value <= field["max"]:
                raise ValueError(f"{name} must be an integer in {field['min']}..{field['max']}")
        elif type(value) not in (int, float) or not field["min"] < value <= field["max"] or not math.isfinite(value):
            raise ValueError(f"{name} must be finite in ({field['min']}, {field['max']}]")
        result[name] = value
    return result


def _key_pixels(rgb, family, *, hue_degrees=35, saturation=.65):
    # Match the gate that deleted the original pixel, including HSV threshold ties.
    return key_pixels(rgb, KEYS[family], hue_degrees=hue_degrees, saturation=saturation, minimum_value=.045)


def uniform_background(raw, family):
    border = np.concatenate([raw[0], raw[-1], raw[:, 0], raw[:, -1]])
    background = np.median(border, axis=0) / 255
    active = np.asarray(KEYS[family]) != 0
    if (_key_pixels(border, family).mean() < .98
            or background[active].min() < .8 or background[~active].max() > .08):
        return None
    return background


def _magenta_bounds(raw, background):
    red, green, blue = np.moveaxis(raw, -1, 0)
    br, _, bb = background
    # F = (I - (1-alpha)*B0)/alpha must be in gamut, with at least one
    # of the two key channels no higher than green to avoid magenta spill.
    lower = np.maximum(0, 1 - np.minimum(red / br, blue / bb))
    lower = np.maximum(lower, green)
    if br < 1:
        lower = np.maximum(lower, (red - br) / (1 - br))
    if bb < 1:
        lower = np.maximum(lower, (blue - bb) / (1 - bb))
    upper = 1 - np.maximum(0, np.minimum((red - green) / br, (blue - green) / bb))
    return lower, upper


def repair_frame(raw, neural, baseline, settings=None, *, family="green"):
    settings = parameters(settings)
    raw = np.asarray(raw)
    neural = np.asarray(neural, dtype=np.float64)
    baseline = np.asarray(baseline)
    if raw.ndim != 3 or raw.shape[-1] != 3 or baseline.shape != (*raw.shape[:2], 4) or neural.shape != raw.shape[:2]:
        raise ValueError("Raw RGB, neural mask and baseline RGBA must share a canvas")
    if raw.dtype != np.uint8 or baseline.dtype != np.uint8 or not np.isfinite(neural).all() or np.any((neural < 0) | (neural > 1)):
        raise ValueError("Require uint8 RGB/RGBA and a finite neural alpha in 0..1")
    background = uniform_background(raw, family)
    if background is None:
        raise ValueError(f"Repair requires a verified uniform bright-{family} background")

    c = raw.astype(np.float64) / 255
    if family == "green":
        clean = raw[..., 1] <= raw[..., [0, 2]].max(-1)
        lower = np.maximum(0, 1 - c[..., 1] / background[1])
        upper = np.minimum(1, 1 - (c[..., 1] - c[..., [0, 2]].max(-1)) / background[1])
        nominal = np.array([0, background[1], 0])
    else:
        clean = raw[..., [0, 2]].min(-1) <= raw[..., 1]
        lower, upper = _magenta_bounds(c, background)
        nominal = np.array([background[0], 0, background[2]])

    rejected = _key_pixels(raw, family)
    deleted_dark = rejected & (raw.max(-1) < settings["dark_max_exclusive"]) & (baseline[..., 3] == 0)
    supported = deleted_dark & (neural >= settings["neural_support"])
    seeds = (neural >= settings["seed_alpha"]) & clean & (baseline[..., 3] >= 128)
    if seeds.any() and supported.any():
        from scipy.ndimage import distance_transform_edt
        nearby = supported & (distance_transform_edt(~seeds) <= settings["seed_distance"])
    else:
        nearby = np.zeros_like(supported)
    candidate = nearby & (lower >= settings["minimum_alpha_bound"]) & (lower <= upper + 1e-12)
    ys, xs = np.where(candidate)
    alpha = np.clip(neural[ys, xs], lower[ys, xs], upper[ys, xs])
    foreground = (c[ys, xs] - (1 - alpha[:, None]) * nominal) / np.maximum(alpha[:, None], 1e-8)
    rgba = np.column_stack([np.rint(foreground.clip(0, 1) * 255), np.rint(alpha * 255)]).astype(np.uint8)

    # Recompose the actual quantized output against all three observed channels.
    aq = rgba[:, 3] / 255
    error = np.abs(aq[:, None] * (rgba[:, :3] / 255) + (1 - aq[:, None]) * background - c[ys, xs]).max(-1)
    spill = _key_pixels(rgba[:, :3], family, hue_degrees=24, saturation=.08)
    take = (error <= settings["max_reconstruction_error"]) & ~spill & (rgba[:, 3] >= 128)
    accepted = np.zeros(neural.shape, bool)
    accepted[ys[take], xs[take]] = True
    output = baseline.copy()
    output[accepted] = rgba[take]
    if not np.array_equal(output[~accepted], baseline[~accepted]):
        raise AssertionError("Pixels outside accepted sparse repair changed")
    visible = output[..., 3] >= 128
    raw_bad = rejected & visible & ~accepted
    foreground_bad = _key_pixels(output[..., :3], family, hue_degrees=24, saturation=.08) & visible
    if raw_bad.any() or foreground_bad.any():
        raise ValueError(f"Foreground validation failed: raw={raw_bad.sum()}, recovered={foreground_bad.sum()}")
    return output, accepted, dict(
        deleted_dark=int(deleted_dark.sum()), neural_supported=int(supported.sum()), nearby=int(nearby.sum()),
        candidate=int(candidate.sum()), accepted=int(accepted.sum()), background_rgb=(background * 255).tolist(),
        max_reconstruction_error=float(error[take].max(initial=0)), unprotected_rgba_identical=True,
        raw_background_outside_protection=int(raw_bad.sum()), foreground_key_spill=int(foreground_bad.sum()),
    )
