"""OpenPose-style whole-body frames: checks, explicit repairs and review hints.

A frame is {"canvas_width", "canvas_height", "people": [person]} where each field
of a person is a flat [x, y, score, ...] list. Missing points are negative.
"""
import copy
import hashlib
import json
import math

COUNTS = {"pose_keypoints_2d": 18, "foot_keypoints_2d": 6,
          "face_keypoints_2d": 70, "hand_right_keypoints_2d": 21,
          "hand_left_keypoints_2d": 21}
BODY = "pose_keypoints_2d"
# OpenPose 18 body indexes.
NECK, R_SHOULDER, R_ELBOW, R_WRIST, L_SHOULDER, L_ELBOW, L_WRIST = 1, 2, 3, 4, 5, 6, 7
R_HIP, R_KNEE, R_ANKLE, L_HIP, L_KNEE, L_ANKLE = 8, 9, 10, 11, 12, 13
THRESHOLD = .3


def coordinates_hash(poses):
    return hashlib.sha256(json.dumps(poses, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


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


def point(person, field, index, threshold=THRESHOLD):
    x, y, score = person[field][index * 3:index * 3 + 3]
    return (x, y) if score >= threshold and x >= 0 and y >= 0 else None


def correct(poses, edits):
    """Explicit point repairs. Copies first; nothing is interpolated or smoothed."""
    validate_poses(poses)
    if not isinstance(edits, list):
        raise ValueError("Repairs must be a list")
    result, seen = copy.deepcopy(poses), set()
    for edit in edits:
        if not isinstance(edit, dict) or not {"frame", "field", "point", "reason"} <= set(edit):
            raise ValueError("Each repair needs frame, field, point and reason")
        f, field, p = edit["frame"], edit["field"], edit["point"]
        if type(f) is not int or not 0 <= f < len(result) or field not in COUNTS or type(p) is not int or not 0 <= p < COUNTS[field]:
            raise ValueError("A repair targets an invalid frame or point")
        if not isinstance(edit["reason"], str) or not edit["reason"].strip():
            raise ValueError("Give each repair a reason")
        if (f, field, p) in seen:
            raise ValueError("Repair each point at most once")
        seen.add((f, field, p))
        flat = result[f]["people"][0][field]
        for offset, name in enumerate(("x", "y", "confidence")):
            if name in edit:
                value = edit[name]
                if type(value) not in (int, float) or not math.isfinite(value) or (name == "confidence" and value < 0):
                    raise ValueError("Repairs need finite coordinates and a non-negative confidence")
                flat[p * 3 + offset] = value
    return result


def transform(poses, canvas, scale, offset):
    """One scale and offset per call; used per frame by the follow camera."""
    if (not isinstance(canvas, (list, tuple)) or len(canvas) != 2 or any(type(v) is not int or v < 32 for v in canvas)
            or type(scale) not in (int, float) or not math.isfinite(scale) or scale <= 0
            or len(offset) != 2 or any(type(v) not in (int, float) or not math.isfinite(v) for v in offset)):
        raise ValueError("Use a fixed canvas, a positive scale and a finite offset")
    output = copy.deepcopy(poses)
    for frame in output:
        frame.update(canvas_width=canvas[0], canvas_height=canvas[1])
        for field in COUNTS:
            flat = frame["people"][0][field]
            for i in range(0, len(flat), 3):
                if flat[i + 2] > 0 and flat[i] >= 0 and flat[i + 1] >= 0:
                    flat[i], flat[i + 1] = flat[i] * scale + offset[0], flat[i + 1] * scale + offset[1]
    return output


def diagnostics(poses, threshold=THRESHOLD, fields=None):
    """Points to review. Counts per frame keep the report small for long clips."""
    fields = fields or list(COUNTS)
    frames, previous = [], None
    for i, frame in enumerate(poses):
        person = frame["people"][0]
        row = {"frame": i, "uncertain": 0, "outside": 0, "jumps": []}
        for field in fields:
            flat = person[field]
            for p in range(COUNTS[field]):
                x, y, score = flat[p * 3:p * 3 + 3]
                if score < threshold or x < 0 or y < 0:
                    row["uncertain"] += 1
                elif not (0 <= x < frame["canvas_width"] and 0 <= y < frame["canvas_height"]):
                    row["outside"] += 1
                elif previous:
                    old = previous[field][p * 3:p * 3 + 3]
                    if old[2] >= threshold and math.hypot(x - old[0], y - old[1]) > frame["canvas_height"] * .15:
                        row["jumps"].append([field, p])
        frames.append(row)
        previous = person
    return {"schema_version": 1, "threshold": threshold, "fields": fields, "frames": frames,
            "jump_frames": [r["frame"] for r in frames if r["jumps"]],
            "checks_requiring_eyes": ["identity", "left_right_swap", "contact_order", "rhythm"]}
