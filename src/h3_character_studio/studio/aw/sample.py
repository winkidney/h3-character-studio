"""RGBA area sampling from Asset Workbench's animation.sample-only."""

import numpy as np
from PIL import Image


def sample(image, size, crop):
    pixels = np.array(image.convert("RGBA").crop(tuple(crop)).resize((size, size), Image.Resampling.BOX))
    coverage = pixels[..., 3].copy()
    pixels[..., 3] = np.where(coverage >= 128, 255, 0).astype(np.uint8)
    pixels[pixels[..., 3] == 0, :3] = 0
    return Image.fromarray(pixels), Image.fromarray(coverage)
