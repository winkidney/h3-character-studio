"""OpenPose-style whole-body frames inside ComfyUI: subject tracking, checks and drawing.

A frame is {"canvas_width", "canvas_height", "people": [person]} where each field
of a person is a flat [x, y, score, ...] list. Missing points are negative.
Ported from AssetWorkbench's motion replay (MIT).
"""
import importlib.util
import math
from pathlib import Path

import numpy as np

COUNTS = {"pose_keypoints_2d": 18, "foot_keypoints_2d": 6,
          "face_keypoints_2d": 70, "hand_right_keypoints_2d": 21,
          "hand_left_keypoints_2d": 21}
THRESHOLD = .3


def box(value):
    if (not isinstance(value, list) or len(value) != 4 or any(
            type(v) not in (int, float) or not math.isfinite(v) for v in value) or min(value[2:]) <= 0):
        raise ValueError("The subject box must be [x, y, width, height] on the first sampled frame")
    return [float(v) for v in value]


def track_bboxes(detections, initial_box, *, min_iou=.2, ambiguity=.1):
    """Follow the person the user framed on the first frame; never pick by detector rank."""
    def iou(a, b):
        ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
        iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
        area = ix * iy
        return area / max(1e-9, a[2] * a[3] + b[2] * b[3] - area)
    previous, selected = box(initial_box), []
    for frame, boxes in enumerate(detections):
        scored = sorted(((iou(previous, [b[k] for k in ("x", "y", "width", "height")]), b)
                         for b in boxes if b.get("label", "person") == "person"), key=lambda r: r[0], reverse=True)
        if not scored or scored[0][0] < min_iou or (len(scored) > 1 and scored[0][0] - scored[1][0] < ambiguity):
            raise ValueError(f"The person is missing or ambiguous at frame {frame}. "
                             "Frame them again, or use a fixed area for close-ups")
        row = dict(scored[0][1])
        selected.append([row])
        previous = [row[k] for k in ("x", "y", "width", "height")]
    return selected


def fixed_bboxes(initial_box, count):
    """Close-ups (an arm and a blade) have no whole person to detect: read the same area every frame."""
    x, y, w, h = box(initial_box)
    return [[{"x": x, "y": y, "width": w, "height": h, "label": "person"}] for _ in range(count)]


def validate_poses(poses, count=None):
    if not isinstance(poses, list) or not poses or (count is not None and len(poses) != count):
        raise ValueError("The pose count must match the whole timeline")
    canvas = None
    for index, frame in enumerate(poses):
        size = (frame.get("canvas_width"), frame.get("canvas_height"))
        if any(type(v) is not int or v <= 0 for v in size) or (canvas and size != canvas):
            raise ValueError("Every pose must use the same positive canvas")
        canvas = size
        people = frame.get("people")
        if not isinstance(people, list) or len(people) != 1:
            raise ValueError(f"Expected exactly the selected person at frame {index}")
        for field, n in COUNTS.items():
            flat = people[0].get(field)
            if not isinstance(flat, list) or len(flat) != n * 3 or any(
                    type(v) not in (int, float) or not math.isfinite(v) for v in flat):
                raise ValueError(f"Invalid {field} at frame {index}")
    return canvas


def drawer(comfy_source):
    """ComfyUI's own pose renderer (numpy and Pillow only), loaded from the runtime's source tree."""
    path = Path(comfy_source) / "comfy_extras/pose/keypoint_draw.py"
    spec = importlib.util.spec_from_file_location("rift_frame_keypoint_draw", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.KeypointDraw()


def draw_pose(frame, renderer, threshold=THRESHOLD, *, face=True):
    person = frame["people"][0]
    parts = [np.asarray(person[k], dtype=np.float32).reshape(n, 3) for k, n in COUNTS.items()]
    # The renderer expects 68 face landmarks, without the two appended eye points.
    parts[2] = parts[2][:68]
    points = np.concatenate(parts)
    canvas = np.zeros((frame["canvas_height"], frame["canvas_width"], 3), dtype=np.uint8)
    return renderer.draw_wholebody_keypoints(canvas, points[:, :2], points[:, 2], threshold=threshold,
                                             draw_body=True, draw_head=True, draw_hands=True, draw_face=face,
                                             draw_feet=True, stick_width=4, face_point_size=3)
