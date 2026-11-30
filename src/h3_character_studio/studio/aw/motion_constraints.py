"""Explicit pixel regions retain generated motion; all other pixels are fixed."""
import json
import hashlib
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from . import core


def parse_regions(value, sizes):
    if value == '':
        return None
    if not isinstance(value, str):
        raise ValueError('motion_regions must be a JSON string or empty')
    spec = json.loads(value)
    if not isinstance(spec, dict) or not {'canvas', 'rectangles'} <= set(spec) or set(spec) - {'canvas', 'rectangles', 'reference_alpha_margin'}:
        raise ValueError('motion_regions requires canvas and rectangles')
    canvas, rectangles = spec['canvas'], spec['rectangles']
    if not isinstance(canvas, list) or len(canvas) != 2 or any(type(v) is not int or not 1 <= v <= 2048 for v in canvas):
        raise ValueError('motion_regions canvas must contain two positive integers')
    if not isinstance(rectangles, list) or not 1 <= len(rectangles) <= 32:
        raise ValueError('motion_regions requires 1..32 explicit rectangles')
    for rectangle in rectangles:
        if not isinstance(rectangle, list) or len(rectangle) != 4 or any(type(v) is not int for v in rectangle):
            raise ValueError('motion region rectangles require integer x0,y0,x1,y1')
        x0, y0, x1, y1 = rectangle
        if not 0 <= x0 < x1 <= canvas[0] or not 0 <= y0 < y1 <= canvas[1]:
            raise ValueError('motion region is outside its reference canvas')
        for size in sizes:
            if any(coordinate * size % canvas[i % 2] for i, coordinate in enumerate(rectangle)):
                raise ValueError('motion region must map exactly to integer pixels in every variant')
    if 'reference_alpha_margin' in spec:
        margin = spec['reference_alpha_margin']
        if type(margin) is not int or not 0 <= margin <= 16:
            raise ValueError('reference_alpha_margin must be an integer from 0 to 16')
        if any(margin * size % dimension for size in sizes for dimension in canvas):
            raise ValueError('reference alpha margin must map exactly to every variant')
    return spec


def constrain(frames, spec):
    if not frames or any(frame.mode != 'RGBA' or frame.size != frames[0].size for frame in frames):
        raise ValueError('Motion constraints require ordered RGBA frames on one canvas')
    width, height = frames[0].size
    mask = np.zeros((height, width), dtype=bool)
    for x0, y0, x1, y1 in spec['rectangles']:
        mask[y0 * height // spec['canvas'][1]:y1 * height // spec['canvas'][1],
             x0 * width // spec['canvas'][0]:x1 * width // spec['canvas'][0]] = True
    reference = np.asarray(frames[0])
    if 'reference_alpha_margin' in spec:
        margin = spec['reference_alpha_margin'] * width // spec['canvas'][0]
        if margin != spec['reference_alpha_margin'] * height // spec['canvas'][1]:
            raise ValueError('Reference alpha margin requires uniform scaling')
        alpha = frames[0].getchannel('A')
        if margin:
            alpha = alpha.filter(ImageFilter.MaxFilter(margin * 2 + 1))
        mask &= np.asarray(alpha) != 0
    constrained = []
    changed_outside = []
    inside_states = set()
    for frame in frames:
        generated = np.asarray(frame)
        result = generated.copy()
        changed_outside.append(int(np.any(generated != reference, axis=2)[~mask].sum()))
        result[~mask] = reference[~mask]
        assert np.array_equal(result[mask], generated[mask])
        assert np.array_equal(result[~mask], reference[~mask])
        inside_states.add(result[mask].tobytes())
        constrained.append(Image.fromarray(result))
    if len(frames) > 1 and len(inside_states) == 1:
        raise ValueError('Explicit motion regions contain no changing pixels; retain failure and review the regions')
    return constrained, {'policy': 'generated motion inside explicit rectangles; frame 0 RGBA elsewhere',
                         'regions': spec, 'reference_frame': 0,
                         'reference_rgba_sha256': hashlib.sha256(reference.tobytes()).hexdigest(),
                         'locked_pixels': int((~mask).sum()),
                         'replaced_pixels_by_frame': changed_outside,
                         'outside_rgba_exact': True, 'inside_generated_rgba_exact': True,
                         'unique_inside_rgba_frames': len(inside_states),
                         'frame_count': len(frames), 'canvas': [width, height]}


def export_constrained(worker, destination, spec, *, fps, loop):
    """Read the sealed worker bundle and export a separate constrained derivative."""
    worker, destination = Path(worker), Path(destination)
    metadata = json.loads((worker / 'animation.json').read_text())
    report = json.loads((worker / 'report.json').read_text())
    frames = [Image.open(worker / frame['path']).convert('RGBA') for frame in metadata['frames']]
    frames, evidence = constrain(frames, spec)
    report['loop'] = loop
    report['processing']['motion_constraints'] = evidence
    report['checks']['outside_motion_regions_rgba_exact'] = True
    report['checks']['inside_motion_regions_rgba_exact'] = True
    core.export_frames(frames, report, destination)
    candidate = core.save_candidate(destination / 'candidate', frames, fps=fps,
                                    sources=report['sources'], effective_size=report['effective_source_size'],
                                    provenance={'parent_worker': str(worker),
                                                'parent_animation_sha256': core.digest(worker / 'animation.json'),
                                                'motion_constraints': evidence})
    edit = core.make_edit(candidate, list(range(len(frames))), report['durations_ms'])
    edit['loop'] = loop
    core.save_edit(candidate, edit)
    core.write_json(destination / 'motion-constraints.json', evidence)
    assert [frame['duration_ms'] for frame in metadata['frames']] == report['durations_ms']
    return evidence
