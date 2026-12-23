"""Map a reference video interval onto the 24 fps output timeline.

`speed` is how fast the clip plays relative to the real motion: 0.3 for footage
slowed to 0.3x. Output frame i shows the source at start + i / 24 / speed, so a
slow-motion clip comes back at real speed while poses are read from sharper frames.
"""
import bisect
from fractions import Fraction
import math
from pathlib import Path

FPS = 24
MAX_SECONDS = 60


def _number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    return Fraction(str(value))


def frame_count(start, end, speed=1.0):
    """Whole output frames covered by [start, end) of the source at the given speed."""
    start, end, speed = _number(start, "start"), _number(end, "end"), _number(speed, "speed")
    if start < 0 or end <= start:
        raise ValueError("Use a source interval with 0 <= start < end")
    if not Fraction(1, 20) <= speed <= 4:
        raise ValueError("Source speed must be between 0.05 and 4")
    count = math.floor((end - start) * speed * FPS)
    if count < 1 or count > MAX_SECONDS * FPS:
        raise ValueError("The interval must give 1 to 1440 output frames (at most 60 seconds)")
    return count


def target_seconds(start, speed, index):
    return Fraction(str(start)) + Fraction(index, FPS) / Fraction(str(speed))


def sampling_map(pts, time_base, start, end, speed=1.0, *, origin_pts=0):
    """Pick the source frame whose presentation interval contains each target time."""
    count = frame_count(start, end, speed)
    base = Fraction(time_base)
    times = [(int(p) - origin_pts) * base for p in pts]
    if not times or any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("Source PTS must exist and increase strictly")
    last = target_seconds(start, speed, count - 1)
    if times[0] > Fraction(str(start)) or times[-1] < last:
        raise ValueError("The source video does not cover the requested interval")
    rows = []
    for index in range(count):
        target = target_seconds(start, speed, index)
        source = bisect.bisect_right(times, target) - 1
        rows.append({"frame": index, "source_frame": source, "source_pts": pts[source],
                     "source_seconds": float(times[source]), "target_source_seconds": float(target)})
    return rows


def normalize_video(path, start, end, speed=1.0, *, tools, output, pad=False, cancelled=lambda: False):
    """Sample the clip into `output`, a .npy of uint8 RGB frames, and return the timeline.

    Two passes: ffprobe gives the real presentation timestamps, then ffmpeg decodes only the interval's frames.
    Frames are written as they come, because a long 1080p interval does not fit in memory.
    """
    import numpy as np
    from .. import core
    from . import video
    ffprobe, ffmpeg = tools
    count = frame_count(start, end, speed)
    info = video.probe(ffprobe, path)
    origin, base = info["start_pts"], info["time_base"]
    last = target_seconds(start, speed, count - 1)
    pts = video.timestamps(ffprobe, path, float(origin * base) + float(last) + 2, cancelled=cancelled)
    if not pts or (pts[-1] - origin) * base < last:
        # A gap longer than the margin: read on to the end before saying that the clip is too short.
        pts = video.timestamps(ffprobe, path, cancelled=cancelled)
    mapping = sampling_map(pts, base, start, end, speed, origin_pts=origin)
    first, final = mapping[0]["source_frame"], mapping[-1]["source_frame"]
    timeline = {"schema_version": 1, "start": start, "end": end, "speed": speed, "fps": FPS,
                "frame_count": count, "duration": count / FPS, "mapping": mapping}
    shape, rows = (info["height"], info["width"], 3), iter(mapping)
    row = next(rows)
    with open(output, "wb") as stream:
        decoded = video.frames(ffmpeg, path, first, final, info["width"], info["height"], cancelled=cancelled)
        for index, data in enumerate(decoded, first):
            if row is None or row["source_frame"] != index:
                continue
            image = np.frombuffer(data, np.uint8).reshape(1, *shape)
            if pad:
                image, timeline["letterbox"] = letterbox(image)
            if not stream.tell():
                np.lib.format.write_array_header_1_0(stream, {"descr": "|u1", "fortran_order": False,
                                                              "shape": (count, *image.shape[1:])})
            while row is not None and row["source_frame"] == index:  # slowed targets show one source frame twice
                stream.write(image.tobytes())
                row = next(rows, None)
    if row is not None:
        raise ValueError("The source video ended before the requested interval")
    return {**timeline, "source_sha256": core.digest(path)}


def prepare(path, folder, name, start, end, speed=1.0, *, tools, pad=False, cancelled=lambda: False):
    """Put the sampled frames and their timeline into ComfyUI's input folder; returns the graph's timeline inputs."""
    from .. import core
    frames = Path(folder) / f"{name}.npy"
    try:
        timeline = normalize_video(path, start, end, speed, tools=tools, output=frames, pad=pad, cancelled=cancelled)
    except BaseException:
        frames.unlink(missing_ok=True)
        raise
    record = Path(folder) / f"{name}.json"
    core.write_json(record, {"frames": frames.name, "frames_sha256": core.digest(frames), "timeline": timeline})
    return {"timeline": record.name, "timeline_sha256": core.digest(record)}


def letterbox(images, aspect=(3, 4)):
    """Pad frames with neutral grey to SDPose's 3:4 input instead of letting it stretch a wide clip.

    Coordinates stay in the padded canvas; fitting only uses directions and lengths.
    """
    import numpy as np
    height, width = images.shape[1:3]
    target_w, target_h = max(width, -(-height * aspect[0] // aspect[1])), max(height, -(-width * aspect[1] // aspect[0]))
    left, top = (target_w - width) // 2, (target_h - height) // 2
    padded = np.full((len(images), target_h, target_w, 3), 128, dtype=images.dtype)
    padded[:, top:top + height, left:left + width] = images
    return padded, {"left": left, "top": top, "width": target_w, "height": target_h}
