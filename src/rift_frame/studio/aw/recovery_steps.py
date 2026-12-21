"""Individually reusable foreground stages, shared with the original matting worker."""
from __future__ import annotations

import numpy as np
from PIL import Image

from ...core import write_json


def mask_array(image):
    value = np.asarray(image)
    if value.ndim != 2 or image.mode not in {'L', 'I', 'I;16'}:
        raise ValueError('Mask must be a single-channel 8-bit or 16-bit PNG')
    return value.astype(np.float64) / (255 if image.mode == 'L' else 65535)


def save_mask(directory, name, index, alpha):
    target = directory / name
    target.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.rint(alpha.clip(0, 1) * 65535).astype(np.uint16)).save(target / f'{index:05d}.png')


def frame(image, alpha, index, directory, guard, settings, *, start='guard-mask', foreground=None):
    """Each transition preserves its actual output before the next transition."""
    from ...matting import recover
    from . import chroma
    quality = guard.inspect(image,index) if guard is not None else {}
    if start == 'guard-mask':
        alpha, quality = guard.mask(image, alpha, index)
        save_mask(directory, 'guard-mask', index, alpha)
        alpha = np.rint(alpha*65535).astype(np.uint16).astype(np.float64)/65535
        if settings.get('stop_after') == 'guard-mask':
            return None
    if start in {'guard-mask', 'refined-mask', 'foreground'}:
        if guard.key is not None and settings.get('erode', 0):
            raise chroma.ChromaError('chroma_erosion_forbidden', 'Verified chroma requires edge recovery, not whole-silhouette erosion', frame=index)
        if settings.get('matting_band', 0):
            from scipy.ndimage import binary_dilation, binary_erosion
            from pymatting import estimate_alpha_cf
            hard = alpha >= .5
            trimap = np.full(alpha.shape, .5)
            trimap[binary_erosion(hard, iterations=settings['matting_band'])] = 1
            trimap[~binary_dilation(hard, iterations=settings['matting_band'])] = 0
            alpha = estimate_alpha_cf(np.asarray(image).astype(np.float64)/255, trimap,
                laplacian_kwargs={'epsilon': 1e-7, 'radius': 1}, cg_kwargs={'maxiter': 1000}).clip(0, 1)
            save_mask(directory, 'refined-mask', index, alpha)
        foreground = recover(image, alpha, settings.get('recovery', 'ml'), settings.get('regularization', 1e-5),
                             settings.get('small_iterations', 10), settings.get('big_iterations', 2))
        foreground, alpha, quality = guard.recover(image, alpha, foreground, quality, index)
        quality['foreground_checks'] = guard.validate(image, alpha, np.rint(foreground*255).astype(np.uint8),
                                                      index, threshold=settings.get('threshold', .5))
        (directory / 'foreground').mkdir(parents=True, exist_ok=True)
        write_json(directory / 'foreground' / f'{index:05d}.quality.json', quality)
        save_mask(directory, 'soft-mask', index, alpha)
        Image.fromarray(np.rint(foreground*255).astype(np.uint8)).save(directory / 'foreground' / f'{index:05d}.png')
        if settings.get('stop_after') == 'foreground':
            return None
    rgb = np.rint(foreground*255).clip(0,255).astype(np.uint8)
    soft = np.dstack([rgb, np.rint(alpha*255).astype(np.uint8)])
    soft[soft[...,3] == 0, :3] = 0
    (directory / 'rgba-soft').mkdir(parents=True, exist_ok=True)
    Image.fromarray(soft).save(directory / 'rgba-soft' / f'{index:05d}.png')
    if settings.get('stop_after') == 'soft-rgba':
        return None
    return hard_rgba(rgb, alpha, directory, index, settings)


def hard_rgba(rgb, alpha, directory, index, settings):
    from PIL import ImageFilter
    hard = Image.fromarray((alpha >= settings.get('threshold', .5)).astype(np.uint8)*255)
    if settings.get('erode', 0):
        hard = hard.filter(ImageFilter.MinFilter(settings['erode']*2+1))
    pixels = np.dstack([rgb, np.asarray(hard)])
    pixels[pixels[...,3] == 0, :3] = 0
    image = Image.fromarray(pixels)
    (directory / 'rgba-hard').mkdir(parents=True, exist_ok=True)
    image.save(directory / 'rgba-hard' / f'{index:05d}.png')
    return image
