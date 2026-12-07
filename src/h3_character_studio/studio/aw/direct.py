"""Direct resize primitives from Asset Workbench animation/direct_source.py."""

def check_silhouette(image):
    import numpy as np
    alpha=np.asarray(image)[...,3]
    if not alpha.any() or alpha[0].any() or alpha[-1].any() or alpha[:,0].any() or alpha[:,-1].any():
        raise ValueError('Empty or clipped target silhouette')


def resize_frame(image, crop, size):
    from PIL import Image
    return image.crop(crop).resize((size,size),Image.Resampling.NEAREST)
