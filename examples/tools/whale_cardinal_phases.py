"""Read the N/S timing cues from the finished sprite pixels."""
from itertools import groupby

import numpy as np
from PIL import Image


SHOES = ((46, 64), (64, 81))
WRISTS = {"N": ((37, 77, 52, 91), (77, 77, 94, 91)),
          "S": ((35, 76, 53, 91), (73, 76, 94, 91))}


def vertical_offset(frame, reference, box):
    x0, y0, x1, y1 = box
    anchor = reference[y0:y1, x0:x1]

    def error(dy, dx):
        patch = frame[y0+dy:y1+dy, x0+dx:x1+dx]
        visible = (anchor[:, :, 3] != 0) | (patch[:, :, 3] != 0)
        return np.abs(anchor - patch)[visible].mean() + .06 * (abs(dx) + abs(dy))

    return int(min((error(dy, dx), dy, dx) for dy in range(-7, 8) for dx in range(-3, 4))[1])


def shoes(frame):
    locations = []
    for left, right in SHOES:
        r, _, b, a = frame[109:126, left:right].transpose(2, 0, 1)
        mask = (a > 128) & (b - r > 10)
        rows = np.flatnonzero(mask.sum(axis=1) >= 2)
        if len(rows) == 0:
            raise ValueError("One of the two shoe lanes lost its visible sole")
        locations.append((float(np.median(np.nonzero(mask)[1]) + left), int(110 + rows[-1])))
    return locations


def wrist_delta(direction, frame):
    heights = []
    for x0, y0, x1, y1 in WRISTS[direction]:
        r, g, b, a = frame[y0:y1, x0:x1].transpose(2, 0, 1)
        # Peach wrist pixels are distinct from the blue hair and gold trim.
        mask = (a > 128) & (r > 150) & (g > 85) & (b > 85) & (r-g > 17) & (r-b > 15) & (g-b < 45) & (g-b > -18)
        ys, _ = np.nonzero(mask)
        if len(ys) < 4:
            raise ValueError("The marked wrist sample is occluded")
        heights.append(float(ys.mean() + y0))
    return round(heights[0] - heights[1], 2)


def verify(direction, frames, master, source_start, plan):
    """Check annotated load/passing poses independently on the shipped pixels."""
    stack = [np.asarray(f).astype(np.int16) for f in frames]
    reference = np.asarray(master).astype(np.int16)
    foot = [shoes(f) for f in stack]
    gap = min(right[0] - left[0] for left, right in foot)
    if gap < 9:
        raise ValueError("The two foot lanes overlap")
    heights = [(left[1], right[1]) for left, right in foot]
    if any(max(pair) != 120 or min(pair) < 115 for pair in heights):
        raise ValueError("The cardinal walk lost support or lifted a shoe too high")
    support_sides = ["left" if left > right else "right" for left, right in heights if left != right]
    beats = [(side, len(list(frames))) for side, frames in groupby(support_sides)]
    if len(beats) > 1 and beats[0][0] == beats[-1][0]:
        beats[0] = (beats[0][0], beats[0][1] + beats.pop()[1])
    if len(beats) != 2 or min(length for _, length in beats) < 4:
        raise ValueError("The cycle must contain two sustained, alternating supports")
    head = [vertical_offset(f, reference, (34, 12, 94, 59)) for f in stack]
    torso = [vertical_offset(f, reference, (54, 76, 74, 93)) for f in stack]
    if max(head) - min(head) != 1 or max(torso) - min(torso) != 1 or max(abs(a-b) for a,b in zip(head,torso)) > 1:
        raise ValueError("Head and torso no longer share one native pixel of vertical travel")
    observations = []
    wrist_offsets = {}
    for side, mark in plan.items():
        support = {"left": 0, "right": 1}[side]
        load, passing, wrist = [mark[key] - source_start for key in ("load", "passing", "wrist")]
        if not all(0 <= f < len(frames) for f in (load, passing, wrist)):
            raise ValueError("Phase annotation lies outside the exported interval")
        diff = [pair[support][1] - pair[1-support][1] for pair in (foot[load], foot[passing])]
        if not (0 < diff[0] < diff[1] <= 5 and head[load] - head[passing] == torso[load] - torso[passing] == 1):
            raise ValueError("The body no longer rises over the planted shoe during passing")
        wrists = wrist_delta(direction, stack[wrist])
        if wrists * (1 if side == "left" else -1) < .5:
            raise ValueError("Marked wrists no longer show opposed arm motion")
        wrist_offsets[side] = wrists
        observations.append(dict(side=side, load_source_frame=mark["load"], passing_source_frame=mark["passing"],
                                 wrist_source_frame=mark["wrist"], shoe_height_difference=diff,
                                 body_rise_px=head[load] - head[passing]))
    if set(wrist_offsets) != {"left", "right"}:
        raise ValueError("Both sides of the stride must be reviewed")
    return dict(minimum_shoe_center_gap_px=gap, head_and_torso_travel_px=max(head) - min(head),
                support_frame_counts=dict(beats), double_support_frames=len(heights)-len(support_sides),
                left_minus_right_wrist_y_px=wrist_offsets, phases=observations)


def depth_wrists(frame):
    heights = []
    for x0, x1 in ((34,57), (70,96)):
        r,g,b,a = frame[76:96,x0:x1].transpose(2,0,1)
        mask = (a>128)&(r>150)&(g>85)&(b>85)&(r-g>17)&(r-b>15)&(g-b<46)&(g-b>-19)
        y, _ = np.nonzero(mask)
        if len(y) < 4:
            raise ValueError("The marked depth-swing pose hides a wrist")
        heights.append(float(y.mean()+76))
    return round(heights[0]-heights[1],2)


def rear_cuffs(image):
    # In the rear view, hair often occludes the wrist skin; the sleeve seams
    # are observable across the contact phase instead.
    scale = image.width / 128
    data = np.asarray(image).astype(np.int16)
    centers = []
    for x0, x1 in ((37, 52), (77, 91)):
        area = data[round(75*scale):round(92*scale), round(x0*scale):round(x1*scale)]
        r, g, b, a = area.transpose(2, 0, 1)
        mask = (a > 127) & (r > 155) & (g > 150) & (b > 168) & (np.ptp(area[:, :, :3], axis=2) < 70)
        ys, xs = np.nonzero(mask)
        remaining = set(zip(ys.tolist(), xs.tolist()))
        components = []
        while remaining:
            component = [remaining.pop()]
            for y, x in component:
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        point = (y+dy, x+dx)
                        if point in remaining:
                            remaining.remove(point)
                            component.append(point)
            components.append(component)
        cuff = max(components, key=len, default=[])
        if not 1 <= len(cuff)/(scale*scale) <= 23:
            raise ValueError("The rear sleeve cue is missing or has become a large white panel")
        centers.append(float(np.mean([y for y, _ in cuff])/scale + 75))
    return round(centers[0] - centers[1], 2)


def lip_band(frame, offset):
    scale = frame.width/128
    x0,y0,x1,y1 = (round(k*scale) for k in (59,53+offset,71,59+offset))
    region = np.asarray(frame)[y0:y1,x0:x1].astype(np.int16)
    r,g,b,a = region.transpose(2,0,1)
    pigment = (a>127)&(r>100)&(r-g>59)&(r-b>45)&(g>40)
    return dict(area_at_512=round(int(pigment.sum())*(4/scale)**2,1),
                thickness_at_512=round(int(pigment.sum(0).max())*4/scale,1))


def verify_depth(direction, frames, foreground, reference, plan):
    """Check actual perspective cues on an entire take with no pose corrections."""
    stack = [np.asarray(f).astype(np.int16) for f in frames]
    ref = np.asarray(reference.resize((128,128), Image.Resampling.NEAREST)).astype(np.int16)
    tracks = [shoes(f) for f in stack]
    gap = min(right[0]-left[0] for left,right in tracks)
    floors = [max(left[1],right[1]) for left,right in tracks]
    if gap < 9 or min(floors)<118 or max(floors)>121:
        raise ValueError("A source walking take crosses its lanes or leaves its floor")
    legs = [left[1]-right[1] for left,right in tracks]
    supports = [difference > 0 for difference in legs if difference]
    switches = sum(a != b for a,b in zip(supports, supports[1:]+supports[:1]))
    if switches != 2 or supports.count(True) < 4 or supports.count(False) < 4:
        raise ValueError("The complete H3 loop does not alternate its supports")
    head = [vertical_offset(f, ref, (34,12,94,58)) for f in stack]
    torso = [vertical_offset(f, ref, (54,75,74,92)) for f in stack]
    wrist_deltas = {}
    rises = {}
    for side in ("right","left"):
        mark = plan[side]
        first, last = mark["wrist_range"]
        if not 0 <= first <= last < len(frames) or last - first < 2:
            raise ValueError("Check the wrist across a sustained contact phase")
        wrists = [rear_cuffs(foreground[i]) if direction == "N" else depth_wrists(stack[i])
                  for i in range(first,last+1)]
        polarity = (1 if side == "right" else -1) * (1 if direction=="S" else -1)
        if min(y*polarity for y in wrists)<1.4:
            raise ValueError("The visible wrists do not reverse correctly for this camera")
        hand = "left" if side == "right" else "right"
        wrist_deltas[hand] = [min(wrists), max(wrists)]
        load, passing = mark["load"],mark["passing"]
        rise = [head[load]-head[passing],torso[load]-torso[passing]]
        if min(rise)<1 or max(rise)>4 or abs(rise[0]-rise[1]) > 1:
            raise ValueError("The head and torso do not rise over the loaded foot")
        support = 1 if side=="right" else 0
        if tracks[passing][support][1] <= tracks[passing][1-support][1]:
            raise ValueError("The marked passing pose has the wrong support shoe")
        rises[side] = rise
    out = dict(minimum_shoe_center_gap_px=gap, untreated_floor_y_extent=[min(floors),max(floors)],
               screen_wrist_difference_for_forward_arm=wrist_deltas, body_rise_head_and_torso_px=rises,
               hand_evidence="rear cuff center" if direction=="N" else "front wrist skin")
    if direction == "S":
        lips = [lip_band(im,y) for im,y in zip(foreground,head)]
        area = max(p["area_at_512"] for p in lips)
        height = max(p["thickness_at_512"] for p in lips)
        if area > 120 or height > 11:
            raise ValueError("The S walk develops an open mouth")
        out["mouth"] = dict(frames=len(lips), max_pigment_area_at_512=area, max_band_height_at_512=height)
    return out
