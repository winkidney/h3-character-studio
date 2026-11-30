"""Vertical foot contact registration for curated native walk cycles."""
import numpy as np
from PIL import Image


NATIVE = 128


def validate(spec):
    if not isinstance(spec, dict) or set(spec) != {"feet", "ground", "max_adjustment"}:
        raise ValueError("Choose the foot-only probe, floor and bounded vertical correction")
    feet, ground, limit = spec["feet"], spec["ground"], spec["max_adjustment"]
    if (not isinstance(feet, list) or len(feet) != 4 or any(type(v) is not int for v in feet)
            or not 0 <= feet[0] < feet[2] <= NATIVE or not 0 <= feet[1] < feet[3] <= NATIVE
            or type(ground) is not int or not feet[1] < ground < feet[3]
            or type(limit) is not int or not 0 <= limit <= 12):
        raise ValueError("Invalid native foot contact layout")
    return spec


def visible_sole(frame, feet):
    """Measure the lowest supported two-pixel row in the shoe-only ROI."""
    if frame.mode != "RGBA" or frame.size != (NATIVE, NATIVE):
        raise ValueError("Foot contact is measured on one native RGBA grid")
    x0, y0, x1, y1 = feet
    alpha = np.asarray(frame)[y0:y1, x0:x1, 3] >= 128
    usable = np.flatnonzero(alpha.sum(axis=1) >= 2)
    if not len(usable) or alpha.sum() < 10 or usable[-1] >= alpha.shape[0] - 1:
        raise ValueError("The shoe could not be separated inside the foot contact probe")
    row = int(usable[-1])
    return y0 + row + 1, (np.flatnonzero(alpha[row]) + x0).tolist()


def register(frames, spec):
    validate(spec)
    tracked = [visible_sole(frame, spec["feet"]) for frame in frames]
    offsets = [int(spec["ground"] - y) for y, _ in tracked]
    if max(map(abs, offsets), default=0) > spec["max_adjustment"]:
        raise ValueError("Foot lift is too large to ground without distorting the walk; choose another take")
    output = []
    for frame, offset in zip(frames, offsets):
        box = frame.getchannel("A").getbbox()
        if not box or box[1] + offset <= 0 or box[3] + offset >= NATIVE:
            raise ValueError("Foot registration would crop the character silhouette")
        target = Image.new("RGBA", frame.size)
        target.paste(frame, (0, offset))
        if visible_sole(target, spec["feet"])[0] != spec["ground"]:
            raise ValueError("Adjusted foot probe lost the support sole")
        output.append(target)
    return output, {"policy": "selected visible shoe contact; integer y translation only",
                    "original_sole_y": [y for y, _ in tracked],
                    "native_contact_x_by_frame": [xs for _, xs in tracked],
                    "vertical_adjustments": offsets, "ground": spec["ground"],
                    "horizontal_adjustment_px": 0}
