"""Place source poses on the character, using the character's own skeleton read from its view.

`body`: rebuild every frame from the neck with the source's bone directions and the
character's bone lengths, so a 7-head performer drives a 7.5-head (or chibi) body
without stretching it. Root motion keeps the source path at one global scale.

`arm`: for close-ups that only show one arm and the blade. The character's body stays
as in its view; only the chosen arm and hand follow the source.
"""
import copy
import math

from .poses import (BODY, COUNTS, L_ANKLE, L_ELBOW, L_HIP, L_KNEE, L_SHOULDER, L_WRIST, NECK, R_ANKLE,
                    R_ELBOW, R_HIP, R_KNEE, R_SHOULDER, R_WRIST, THRESHOLD, point, validate_poses)

# Parent of each OpenPose-18 point when rebuilding from the neck.
PARENT = {0: NECK, R_SHOULDER: NECK, R_ELBOW: R_SHOULDER, R_WRIST: R_ELBOW, L_SHOULDER: NECK,
          L_ELBOW: L_SHOULDER, L_WRIST: L_ELBOW, R_HIP: NECK, R_KNEE: R_HIP, R_ANKLE: R_KNEE,
          L_HIP: NECK, L_KNEE: L_HIP, L_ANKLE: L_KNEE, 14: 0, 15: 0, 16: 14, 17: 15}
ORDER = [0, R_SHOULDER, L_SHOULDER, R_HIP, L_HIP, R_ELBOW, L_ELBOW, R_KNEE, L_KNEE,
         R_WRIST, L_WRIST, R_ANKLE, L_ANKLE, 14, 15, 16, 17]
ARMS = {"right": (R_SHOULDER, R_ELBOW, R_WRIST, "hand_right_keypoints_2d"),
        "left": (L_SHOULDER, L_ELBOW, L_WRIST, "hand_left_keypoints_2d")}
FOOT = {R_ANKLE: range(3, 6), L_ANKLE: range(0, 3)}


def _empty(canvas):
    return {"canvas_width": canvas[0], "canvas_height": canvas[1],
            "people": [{field: [-1.0, -1.0, 0.0] * n for field, n in COUNTS.items()}]}


def _set(person, field, index, xy, score=1.0):
    person[field][index * 3:index * 3 + 3] = [float(xy[0]), float(xy[1]), float(score)]


def _length(a, b):
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _ankle_floor(person):
    ys = [p[1] for p in (point(person, BODY, R_ANKLE), point(person, BODY, L_ANKLE)) if p]
    return max(ys) if ys else None


def _height(person):
    neck, floor = point(person, BODY, NECK), _ankle_floor(person)
    if neck is None or floor is None or floor <= neck[1]:
        raise ValueError("Neck and at least one ankle must be visible to measure height")
    return floor - neck[1]


def _carry(source, target, field, anchor_source, anchor_target, scale, indexes=None):
    """Move dependent points (hands, feet, face) rigidly with their anchor, scaled."""
    flat = source[field]
    for p in indexes if indexes is not None else range(COUNTS[field]):
        x, y, score = flat[p * 3:p * 3 + 3]
        if score >= THRESHOLD and x >= 0 and y >= 0:
            _set(target, field, p, (anchor_target[0] + (x - anchor_source[0]) * scale,
                                    anchor_target[1] + (y - anchor_source[1]) * scale), score)


LEGS = (R_HIP, R_KNEE, R_ANKLE, L_HIP, L_KNEE, L_ANKLE)


def _torso(person):
    neck = point(person, BODY, NECK)
    hips = [h for h in (point(person, BODY, R_HIP), point(person, BODY, L_HIP)) if h]
    if neck is None or not hips or sum(h[1] for h in hips) / len(hips) <= neck[1]:
        raise ValueError("Neck and at least one hip must be visible to measure the torso")
    return sum(h[1] for h in hips) / len(hips) - neck[1]


def fit_body(poses, reference, *, start_frame=0, legs="source"):
    """Retarget full-body poses onto the reference skeleton's bone lengths and placement.

    legs="reference" is for clips cut off at the knees: the character keeps its own stance
    (hips, legs and feet from its view) and only the upper body follows the source.
    """
    validate_poses(poses)
    validate_poses([reference])
    if legs not in ("source", "reference"):
        raise ValueError("Take the legs from the source or from the character")
    ref = reference["people"][0]
    canvas = (reference["canvas_width"], reference["canvas_height"])
    first = poses[start_frame]["people"][0]
    if legs == "reference":
        return _fit_upper(poses, ref, canvas, first)
    scale = _height(ref) / _height(first)
    src_floor, ref_floor = _ankle_floor(first), _ankle_floor(ref)
    src_neck, ref_neck = point(first, BODY, NECK), point(ref, BODY, NECK)
    lengths = {}
    for child, parent in PARENT.items():
        a, b = point(ref, BODY, parent), point(ref, BODY, child)
        if a and b:
            lengths[child] = _length(a, b)
    output = []
    for frame in poses:
        person = frame["people"][0]
        result = _empty(canvas)
        target = result["people"][0]
        neck = point(person, BODY, NECK)
        if neck is None:
            output.append(result)
            continue
        # Root: the neck's path at one global scale, feet kept on the character's floor line.
        root = (ref_neck[0] + (neck[0] - src_neck[0]) * scale, ref_floor - (src_floor - neck[1]) * scale)
        placed = {NECK: root}
        _set(target, BODY, NECK, root, person[BODY][NECK * 3 + 2])
        for child in ORDER:
            parent = PARENT[child]
            a, b = point(person, BODY, parent), point(person, BODY, child)
            if parent not in placed or a is None or b is None:
                continue
            source_length = _length(a, b)
            if source_length < 1e-6:
                continue
            length = lengths.get(child, source_length * scale)
            placed[child] = (placed[parent][0] + (b[0] - a[0]) / source_length * length,
                             placed[parent][1] + (b[1] - a[1]) / source_length * length)
            _set(target, BODY, child, placed[child], person[BODY][child * 3 + 2])
        for side, (shoulder, elbow, wrist, hand) in ARMS.items():
            if wrist in placed:
                a, b = point(person, BODY, elbow), point(person, BODY, wrist)
                ratio = (lengths.get(wrist, 0) / _length(a, b)) if a and b and _length(a, b) > 1e-6 else scale
                _carry(person, target, hand, point(person, BODY, wrist), placed[wrist], ratio or scale)
        for ankle, indexes in FOOT.items():
            if ankle in placed:
                _carry(person, target, "foot_keypoints_2d", point(person, BODY, ankle), placed[ankle], scale, indexes)
        if 0 in placed:
            _carry(person, target, "face_keypoints_2d", point(person, BODY, 0), placed[0], scale)
        output.append(result)
    return output


def fit_arm(poses, reference, *, source_arm="auto", target_arm="right"):
    """Keep the character's body; drive one arm and hand from the close-up."""
    validate_poses(poses)
    validate_poses([reference])
    if target_arm not in ARMS or source_arm not in (*ARMS, "auto"):
        raise ValueError("Choose the left or right arm")
    if source_arm == "auto":
        def visible(side):
            joints = ARMS[side][:3]
            return sum(1 for f in poses for j in joints if point(f["people"][0], BODY, j))
        source_arm = max(ARMS, key=visible)
    s_shoulder, s_elbow, s_wrist, s_hand = ARMS[source_arm]
    t_shoulder, t_elbow, t_wrist, t_hand = ARMS[target_arm]
    ref = reference["people"][0]
    anchors = [point(ref, BODY, j) for j in (t_shoulder, t_elbow, t_wrist)]
    if not all(anchors):
        raise ValueError("The character's shoulder, elbow and wrist must be readable in its view")
    upper, fore = _length(anchors[0], anchors[1]), _length(anchors[1], anchors[2])
    base = {"canvas_width": reference["canvas_width"], "canvas_height": reference["canvas_height"],
            "people": [copy.deepcopy(ref)]}
    # The moving hand replaces whatever the view showed for it.
    base["people"][0][t_hand] = [-1.0, -1.0, 0.0] * COUNTS[t_hand]
    output, missing = [], []
    for index, frame in enumerate(poses):
        person = frame["people"][0]
        result = copy.deepcopy(base)
        target = result["people"][0]
        shoulder, elbow, wrist = (point(person, BODY, j) for j in (s_shoulder, s_elbow, s_wrist))
        if elbow is None or wrist is None:
            # Without a forearm the frame says nothing about the arm; keep the view's pose.
            missing.append(index)
            output.append(result)
            continue
        if shoulder is not None and _length(shoulder, elbow) > 1e-6:
            direction = ((elbow[0] - shoulder[0]) / _length(shoulder, elbow), (elbow[1] - shoulder[1]) / _length(shoulder, elbow))
        else:
            direction = ((anchors[1][0] - anchors[0][0]) / upper, (anchors[1][1] - anchors[0][1]) / upper)
        new_elbow = (anchors[0][0] + direction[0] * upper, anchors[0][1] + direction[1] * upper)
        source_fore = _length(elbow, wrist)
        if source_fore < 1e-6:
            missing.append(index)
            output.append(result)
            continue
        new_wrist = (new_elbow[0] + (wrist[0] - elbow[0]) / source_fore * fore,
                     new_elbow[1] + (wrist[1] - elbow[1]) / source_fore * fore)
        _set(target, BODY, t_elbow, new_elbow)
        _set(target, BODY, t_wrist, new_wrist)
        flat = person[s_hand]
        for p in range(COUNTS[s_hand]):
            x, y, score = flat[p * 3:p * 3 + 3]
            if score >= THRESHOLD and x >= 0 and y >= 0:
                _set(target, t_hand, p, (new_wrist[0] + (x - wrist[0]) * fore / source_fore,
                                         new_wrist[1] + (y - wrist[1]) * fore / source_fore), score)
        output.append(result)
    return output, {"source_arm": source_arm, "target_arm": target_arm, "frames_without_forearm": missing}


def _fit_upper(poses, ref, canvas, first):
    # A turning performer often hides a hip for a few frames; measure the torso where it shows.
    torsos = []
    for frame in poses:
        try:
            torsos.append(_torso(frame["people"][0]))
        except ValueError:
            pass
    if not torsos:
        raise ValueError("Neck and at least one hip must be visible to measure the torso")
    scale = _torso(ref) / sorted(torsos)[len(torsos) // 2]
    src_neck, ref_neck = point(first, BODY, NECK), point(ref, BODY, NECK)
    if src_neck is None:
        raise ValueError("The first frame must show the neck")
    lengths = {}
    for child, parent in PARENT.items():
        a, b = point(ref, BODY, parent), point(ref, BODY, child)
        if a and b:
            lengths[child] = _length(a, b)
    output = []
    for frame in poses:
        person = frame["people"][0]
        result = _empty(canvas)
        target = result["people"][0]
        for joint in LEGS:
            if p := point(ref, BODY, joint):
                _set(target, BODY, joint, p, ref[BODY][joint * 3 + 2])
        target["foot_keypoints_2d"] = list(ref["foot_keypoints_2d"])
        neck = point(person, BODY, NECK)
        if neck is None:
            output.append(result)
            continue
        # The neck sways with the source around the character's own neck; the stance stays planted.
        root = (ref_neck[0] + (neck[0] - src_neck[0]) * scale, ref_neck[1] + (neck[1] - src_neck[1]) * scale)
        placed = {NECK: root}
        _set(target, BODY, NECK, root, person[BODY][NECK * 3 + 2])
        for child in ORDER:
            parent = PARENT[child]
            if child in LEGS:
                continue
            a, b = point(person, BODY, parent), point(person, BODY, child)
            if parent not in placed or a is None or b is None:
                continue
            source_length = _length(a, b)
            if source_length < 1e-6:
                continue
            length = lengths.get(child, source_length * scale)
            placed[child] = (placed[parent][0] + (b[0] - a[0]) / source_length * length,
                             placed[parent][1] + (b[1] - a[1]) / source_length * length)
            _set(target, BODY, child, placed[child], person[BODY][child * 3 + 2])
        for side, (shoulder, elbow, wrist, hand) in ARMS.items():
            if wrist in placed:
                a, b = point(person, BODY, elbow), point(person, BODY, wrist)
                ratio = (lengths.get(wrist, 0) / _length(a, b)) if a and b and _length(a, b) > 1e-6 else scale
                _carry(person, target, hand, point(person, BODY, wrist), placed[wrist], ratio or scale)
        if 0 in placed:
            _carry(person, target, "face_keypoints_2d", point(person, BODY, 0), placed[0], scale)
        output.append(result)
    return output


BACK_FACE = (0, 14, 15, 16, 17)  # nose, eyes and ears: from behind they would ask H3 for a face


def fit(poses, reference, scope, *, face=True):
    """Place the clip's poses on the character for one of the reference motion scopes."""
    if not face:
        reference = copy.deepcopy(reference)
        for index in BACK_FACE:
            _set(reference["people"][0], BODY, index, (-1, -1), 0.0)
    if scope == "body":
        return fit_body(poses, reference)
    if scope == "upper":
        return fit_body(poses, reference, legs="reference")
    if scope in ("arm-right", "arm-left"):
        return fit_arm(poses, reference, source_arm="auto", target_arm=scope.split("-")[1])[0]
    raise ValueError("Unknown reference motion scope")


def _midpoint(a, b):
    out = copy.deepcopy(a)
    for field, n in COUNTS.items():
        fa, fb, fo = a["people"][0][field], b["people"][0][field], out["people"][0][field]
        for i in range(n):
            if fa[i * 3 + 2] >= THRESHOLD and fb[i * 3 + 2] >= THRESHOLD:
                fo[i * 3:i * 3 + 3] = [(fa[i * 3] + fb[i * 3]) / 2, (fa[i * 3 + 1] + fb[i * 3 + 1]) / 2,
                                       min(fa[i * 3 + 2], fb[i * 3 + 2])]
    return out


def timed(poses, frames, slow=1):
    """Exactly `frames` control poses. slow=2 inserts a midpoint between neighbours: H3 renders the motion at
    half speed, which avoids the smear frames fast swings get, and keeping every second frame restores it."""
    if slow not in (1, 2):
        raise ValueError("Slow motion is 1x or 2x")
    if slow == 2:
        expanded = []
        for a, b in zip(poses, poses[1:]):
            expanded += [a, _midpoint(a, b)]
        poses = expanded + poses[-1:]
    if len(poses) < frames:
        raise ValueError("The reference motion is shorter than the H3 clip")
    return poses[:frames]


SCOPES = ("body", "upper", "arm-right", "arm-left")
# An upright figure on a 768 canvas, only used to check which scopes a clip can drive.
_STAND = {0: (384, 150), 1: (384, 200), 2: (344, 200), 3: (334, 270), 4: (330, 340), 5: (424, 200), 6: (434, 270),
          7: (438, 340), 8: (360, 360), 9: (358, 470), 10: (356, 580), 11: (408, 360), 12: (410, 470), 13: (412, 580),
          14: (374, 140), 15: (394, 140), 16: (364, 146), 17: (404, 146)}
COVERAGE = 0.8


def _covered(person, scope):
    seen = lambda *indexes: all(point(person, BODY, i) for i in indexes)
    if scope == "body":
        return seen(NECK) and (seen(R_ANKLE) or seen(L_ANKLE))
    if scope == "upper":
        return seen(NECK) and (seen(R_SHOULDER) or seen(L_SHOULDER))
    # Arm scopes take whichever arm of the clip is visible.
    return any(seen(*ARMS[side][1:3]) for side in ARMS)


def usable_scopes(poses):
    """The scopes this clip can drive: the fit accepts it and the parts it follows are seen in most frames."""
    stand = _empty((768, 768))
    for index, xy in _STAND.items():
        _set(stand["people"][0], BODY, index, xy)
    usable = []
    for scope in SCOPES:
        share = sum(_covered(frame["people"][0], scope) for frame in poses) / max(len(poses), 1)
        if share < COVERAGE:
            continue
        try:
            fit(poses, stand, scope)
        except ValueError:
            continue
        usable.append(scope)
    return usable
