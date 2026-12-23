"""Reference motions of a project: imported clips, their chosen interval and the poses read from them.

An entry lives in the project key ``reference_motions``. Its clip, preview and every extraction are
immutable artifacts; an action card only points at the entry (``motion_source``), and a take freezes
the extraction it used. Nothing here decodes video: motion_ref/video.py runs FFmpeg for that.
"""
import math
from pathlib import Path
import shutil

from .. import core
from ..motion_ref import timeline
from . import runtime
from .install import read_json
from .messages import Notice
from .pixels import relative

KEY = "reference_motions"
VIDEO_SUFFIXES = (".mp4", ".mov", ".webm", ".mkv", ".m4v")
MAX_CLIP_BYTES = 4 * 1024**3
VIEWS = ("front", "back", "left", "right", "other")
SCOPES = ("body", "upper", "arm-right", "arm-left")
AREAS = ("track", "full")
MAX_ENTRIES = 16
# Which direction letters see the performer the way the clip does; skeleton control needs a match.
VIEW_DIRECTIONS = {"front": ("S", "SE", "SW"), "back": ("N", "NE", "NW"), "left": ("W", "SW", "NW"),
                   "right": ("E", "SE", "NE"), "other": ()}
SOURCES = ("text", "skeleton", "video")
VIDEO_SECONDS = (2, 15)  # Ref2VA reads 2-15 s of reference video


def entries(p):
    return p.get(KEY)


def _save(p, rows):
    p.set(KEY, rows)


def entry(p, id):
    row = next((row for row in entries(p) if row["id"] == id), None)
    if row is None:
        raise ValueError("This reference motion is not in the project")
    return row


def _put(p, row):
    with p.lock:
        rows = entries(p)
        index = next((i for i, old in enumerate(rows) if old["id"] == row["id"]), None)
        if index is None:
            if len(rows) >= MAX_ENTRIES:
                raise Notice("motionRef.tooMany", "Use at most 16 reference motions in a project")
            rows.append(row)
        else:
            rows[index] = row
        _save(p, rows)
    return row


def import_clip(p, path):
    from .project import uid
    source = Path(path).resolve(strict=True)
    if source.suffix.lower() not in VIDEO_SUFFIXES or not source.is_file():
        raise Notice("motionRef.videoType", "Choose an MP4, MOV, WebM or MKV video")
    if source.stat().st_size > MAX_CLIP_BYTES:
        raise Notice("motionRef.videoSize", "Choose a video of at most 4 GB")
    clip_id = uid()
    folder = p.owned("assets", clip_id)
    folder.mkdir(parents=True)
    target = folder / ("clip" + source.suffix.lower())
    shutil.copyfile(source, target)
    clip = p.put("motion-clip", dict(path=relative(p.root, target), sha256=core.digest(target),
                                      label=source.name, size=target.stat().st_size), clip_id)
    row = dict(id=uid(), name=source.stem[:80] or "clip", clip={k: clip[k] for k in ("id", "path", "sha256")},
               probe=None, preview=None, start=0.0, end=None, speed=1.0, view="front", scope="body", area="track",
               subject_box=None, motion=None, approved=False)
    return _put(p, row)


def shared_entry(row):
    """An entry from a shared project, checked like a local edit; clip and extraction are attached by the caller."""
    from .project import assert_id
    probe = row.get("probe")
    if probe is not None and (not isinstance(probe, dict) or set(probe) != {"width", "height", "fps", "duration", "codec"}
                              or not all(type(probe[k]) in (int, float) and 0 < probe[k] < 1e6
                                         for k in ("width", "height", "fps", "duration"))
                              or not isinstance(probe["codec"], str) or len(probe["codec"]) > 40):
        raise ValueError("Invalid shared clip facts")
    entry = dict(id=assert_id(row.get("id")), name="clip", clip=None, probe=probe, preview=None, start=0.0, end=None,
                 speed=1.0, view="front", scope="body", area="track", subject_box=None, motion=None, approved=False)
    fields = {k: row[k] for k in ("name", "view", "scope", "area") if k in row}
    for key, values in (("view", VIEWS), ("scope", SCOPES), ("area", AREAS)):
        if fields.get(key, entry[key]) not in values:
            raise ValueError("Invalid shared reference motion")
    name = fields.get("name", "clip")
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 80:
        raise ValueError("Invalid shared reference motion")
    entry.update(fields, name=name.strip())
    if probe:
        entry["start"] = _number(row.get("start", 0.0), "start", 0, probe["duration"])
        entry["end"] = _number(row.get("end"), "end", 0, probe["duration"] + 0.001)
        entry["speed"] = _number(row.get("speed", 1.0), "speed", 0.05, 4)
        output_frames(entry)
    box = row.get("subject_box")
    if box is not None and (not isinstance(box, list) or len(box) != 4 or any(type(v) is not int or v < 0 for v in box)):
        raise ValueError("Invalid shared reference motion")
    entry["subject_box"] = box
    if type(row.get("approved", False)) is not bool:
        raise ValueError("Invalid shared reference motion")
    entry["approved"] = row.get("approved", False)
    return entry


def preview_job(row):
    if not row["clip"]:
        raise Notice("motionRef.noClip", "This project was shared without the source video")
    return dict(label=row["name"], reference_motion=row["id"], clip=row["clip"])


def finish_preview(p, id, folder):
    """Keep the runtime's preview beside the clip and default the interval to the whole clip (capped)."""
    row = entry(p, id)
    info = read_json(folder / "probe.json")
    target = p.owned("assets", row["clip"]["id"])
    files = {}
    for name in ("preview.webm", "poster.png", "poster-small.png"):
        shutil.copyfile(folder / name, target / name)
        files[name.split(".")[0].replace("-", "_")] = relative(p.root, target / name)
    probe = {key: info[key] for key in ("width", "height", "fps", "duration", "codec")}
    if not all(type(probe[k]) in (int, float) and probe[k] > 0 for k in ("width", "height", "fps", "duration")):
        raise ValueError("The clip preview reported an invalid size or duration")
    end = row["end"] if row["end"] else round(min(probe["duration"], row["start"] + 10.0), 3)
    return _put(p, {**row, "probe": probe, "preview": files, "end": end})


def output_frames(row):
    """Real-speed frames the interval covers."""
    return timeline.frame_count(row["start"], row["end"], row["speed"])


def generation_frames(count, slow=1):
    """Longest H3 length (17k+5, at most 260) the motion fills; slow=2 renders it at half speed."""
    fitting = [n for n in runtime.FRAME_COUNTS if n <= count * slow - (slow - 1)]
    if not fitting:
        raise Notice("motionRef.tooShort", "The interval is shorter than the shortest H3 clip (22 frames)")
    return fitting[-1]


def _number(value, name, low, high):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} is out of range")
    return round(float(value), 3)


def update(p, id, fields):
    row = dict(entry(p, id))
    allowed = {"name", "start", "end", "speed", "view", "scope", "area", "subject_box"}
    if not isinstance(fields, dict) or set(fields) - allowed:
        raise ValueError("Unknown reference motion field")
    if "name" in fields:
        name = fields["name"]
        if not isinstance(name, str) or not 0 < len(name.strip()) <= 80:
            raise Notice("error.actionName", "Give the motion a name of at most 80 characters")
        row["name"] = name.strip()
    for key, values in (("view", VIEWS), ("scope", SCOPES), ("area", AREAS)):
        if key in fields:
            if fields[key] not in values:
                raise ValueError(f"Unknown {key}")
            row[key] = fields[key]
    probe = row["probe"]
    window = {k: fields[k] for k in ("start", "end", "speed") if k in fields}
    if window:
        if not probe:
            raise Notice("motionRef.preparing", "Wait until the clip preview is ready")
        row["start"] = _number(window.get("start", row["start"]), "start", 0, probe["duration"])
        row["end"] = _number(window.get("end", row["end"]), "end", 0, probe["duration"] + 0.001)
        row["speed"] = _number(window.get("speed", row["speed"]), "speed", 0.05, 4)
        try:
            count = output_frames(row)
        except ValueError as error:
            raise Notice("motionRef.interval", str(error)) from error
        if count > max(runtime.FRAME_COUNTS):
            raise Notice("motionRef.tooLong", "Choose at most 260 frames (about 10.8 s of real motion)",
                         {"frames": count})
        generation_frames(count)
    if "subject_box" in fields:
        box = fields["subject_box"]
        if box is not None:
            if (not isinstance(box, list) or len(box) != 4 or any(type(v) not in (int, float) for v in box)
                    or not probe or box[2] < 8 or box[3] < 8 or box[0] < 0 or box[1] < 0
                    or box[0] + box[2] > probe["width"] + 1 or box[1] + box[3] > probe["height"] + 1):
                raise ValueError("Draw the person's box inside the video frame")
            box = [round(v) for v in box]
        row["subject_box"] = box
    # A new interval or subject needs a new extraction; names, view and fit do not.
    old = entry(p, id)
    changed = any(old[k] != row[k] for k in ("start", "end", "speed", "area", "subject_box"))
    if changed and not row["clip"]:
        raise Notice("motionRef.noClip", "This project was shared without the source video")
    if changed:
        row["motion"], row["approved"] = None, False
    return _put(p, row)


def extraction_box(row):
    if row["area"] == "track":
        if not row["subject_box"]:
            raise Notice("motionRef.boxRequired", "Draw a box around the person on the first frame")
        return row["subject_box"]
    # Close-ups: the whole frame, padded to SDPose's 3:4 like timeline.letterbox().
    width, height = row["probe"]["width"], row["probe"]["height"]
    return [0, 0, max(width, -(-height * 3 // 4)), max(height, -(-width * 4 // 3))]


def extraction_job(p, id):
    row = entry(p, id)
    if not row["clip"]:
        raise Notice("motionRef.noClip", "This project was shared without the source video")
    if not row["probe"]:
        raise Notice("motionRef.preparing", "Wait until the clip preview is ready")
    count = output_frames(row)
    return dict(label=row["name"], reference_motion=row["id"], clip=row["clip"], start=row["start"], end=row["end"],
                speed=row["speed"], area=row["area"], subject_box=extraction_box(row), frames=count)


def finish_extraction(p, id, spec, folder):
    """Store what the runtime read; the entry points at it and waits for review."""
    from ..motion_ref import fit, poses as pose_ops
    from .project import uid
    frames = read_json(folder / "raw.json")
    pose_ops.validate_poses(frames, spec["frames"])
    motion_id = uid()
    target = p.owned("assets", motion_id)
    target.mkdir(parents=True)
    files = {}
    for name in ("raw.json", "timeline.json", "track.json", "overlay.webp", "skeleton.webp"):
        if (folder / name).is_file():
            shutil.copyfile(folder / name, target / name)
            files[name.split(".")[0]] = relative(p.root, target / name)
    # Body and hands only: a back view never shows the face, and that is not a problem to review.
    report = pose_ops.diagnostics(frames, fields=[pose_ops.BODY, "hand_right_keypoints_2d", "hand_left_keypoints_2d"])
    core.write_json(target / "diagnostics.json", report)
    issues = [dict(frame=r["frame"], outside=r["outside"], jumps=len(r["jumps"]))
              for r in report["frames"] if r["outside"] or r["jumps"]]
    record = p.put("motion", dict(reference_motion=id, poses=dict(path=files["raw"], sha256=core.digest(target / "raw.json")),
                                  frames=len(frames), canvas=[frames[0]["canvas_width"], frames[0]["canvas_height"]],
                                  window={k: spec[k] for k in ("start", "end", "speed")}, area=spec["area"],
                                  previews={k: files[k] for k in ("overlay", "skeleton") if k in files},
                                  issues=issues[:200], issue_count=len(issues),
                                  # A clip cut off above the feet, or a back view that hides the neck, can only
                                  # drive some body parts; review offers just those.
                                  scopes=fit.usable_scopes(frames)), motion_id)
    row = entry(p, id)
    # The interval may have changed while extracting; only a matching extraction is attached.
    if all(row[k] == spec[k] for k in ("start", "end", "speed", "area")):
        _put(p, {**row, "motion": record["id"], "approved": False})
    return record


def approve(p, id, approved):
    row = entry(p, id)
    if type(approved) is not bool or (approved and not row["motion"]):
        raise ValueError("Extract the motion before approving it")
    return _put(p, {**row, "approved": approved})


def remove(p, id, action_nodes):
    entry(p, id)
    if any((node.get("motion_source") or {}).get("ref") == id for node in action_nodes):
        raise Notice("motionRef.inUse", "A motion still uses this reference; switch it back to text first")
    with p.lock:
        _save(p, [row for row in entries(p) if row["id"] != id])


def source(value, refs):
    """Validate an action card's motion source; text (None) keeps today's behaviour."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"kind", "ref", "strength", "clean"}:
        raise ValueError("Invalid motion source")
    kind = value.get("kind")
    if kind not in SOURCES:
        raise ValueError("Unknown motion source")
    if kind == "text":
        return None
    ref = value.get("ref")
    if ref not in refs:
        raise Notice("motionRef.missing", "Choose a reference motion of this project")
    strength = value.get("strength", 1.0)
    clean = value.get("clean", False)
    if type(strength) not in (int, float) or not 0.1 <= strength <= 2 or type(clean) is not bool:
        raise ValueError("Invalid motion source options")
    result = dict(kind=kind, ref=ref)
    if kind == "skeleton":
        result.update(strength=round(float(strength), 2), clean=clean)
    return result


def take_inputs(p, value, direction):
    """Frozen inputs for one take, plus the H3 frame count they fix."""
    row = entry(p, value["ref"])
    count = output_frames(row)
    if value["kind"] == "video":
        if not row["clip"]:
            raise Notice("motionRef.noClip", "This project was shared without the source video")
        seconds = count / timeline.FPS
        if not VIDEO_SECONDS[0] <= seconds <= VIDEO_SECONDS[1]:
            raise Notice("motionRef.videoLength", "Reference video generation needs 2 to 15 seconds of motion",
                         {"seconds": round(seconds, 1)})
        clip = row["clip"]
        return dict(reference_video=dict(path=clip["path"], sha256=clip["sha256"], start=row["start"], end=row["end"],
                                         speed=row["speed"], turbo=True, reference_motion=row["id"])), generation_frames(count)
    if not row["motion"]:
        raise Notice("motionRef.notExtracted", "Extract the reference motion before generating with it")
    motion = p.artifact(row["motion"], "motion")
    if row["scope"] not in motion.get("scopes", SCOPES):
        raise Notice("motionRef.scopeUnusable", "The clip does not show the body parts this scope follows",
                     {"scope": row["scope"]})
    slow = 2 if value["clean"] else 1
    frames = generation_frames(count, slow)
    control = dict(poses=motion["poses"], fit=row["scope"], strength=value["strength"], slow=slow,
                   face=direction not in VIEW_DIRECTIONS["back"], reference_motion=row["id"], motion=motion["id"])
    return dict(motion_control=control), frames


def view_matches(row, direction):
    return row["view"] == "other" or direction in VIEW_DIRECTIONS[row["view"]]
