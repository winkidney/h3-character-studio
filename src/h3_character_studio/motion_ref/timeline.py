"""Map a reference video interval onto the 24 fps output timeline.

`speed` is how fast the clip plays relative to the real motion: 0.3 for footage
slowed to 0.3x. Output frame i shows the source at start + i / 24 / speed, so a
slow-motion clip comes back at real speed while poses are read from sharper frames.
"""
import bisect
from fractions import Fraction
import math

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


def normalize_video(path, start, end, speed=1.0):
    """Decode real presentation timestamps and return the sampled RGB frames and timeline.

    Runs in the GPU runtime (PyAV is not part of the desktop CPU lock).
    """
    import av
    import numpy as np
    from .. import core
    count = frame_count(start, end, speed)
    targets = [target_seconds(start, speed, i) for i in range(count)]
    pts, picked, previous, k = [], {}, None, 0
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        base = stream.time_base
        origin = stream.start_time or 0
        # Decode from the start so source_frame is a real decoded-frame ordinal.
        # Keep only frames a target lands on: a long 1080p clip does not fit in memory.
        for frame in container.decode(stream):
            if frame.pts is None:
                raise ValueError("The source video has a frame without a presentation timestamp")
            seconds = (frame.pts - origin) * base
            while k < count and targets[k] < seconds:
                if previous is not None:
                    picked[previous[0]] = previous[1]
                k += 1
            # The first frame past the interval still proves its end is covered.
            pts.append(frame.pts)
            if k == count:
                break
            previous = (len(pts) - 1, frame.to_ndarray(format="rgb24"))
        if k < count and previous is not None:
            picked[previous[0]] = previous[1]
    mapping = sampling_map(pts, base, start, end, speed, origin_pts=origin)
    images = np.stack([picked[row["source_frame"]] for row in mapping])
    return images, {"schema_version": 1, "start": start, "end": end, "speed": speed, "fps": FPS,
                    "frame_count": count, "duration": count / FPS, "mapping": mapping,
                    "source_sha256": core.digest(path)}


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
