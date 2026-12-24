"""Make an imported reference clip playable in Studio: a small VP9 WebM, a poster and the clip's facts.

Phone and Bilibili clips are often HEVC, which Chromium cannot always decode; VP9 always plays. The work is done by
the ffprobe and ffmpeg programs (see video.py), not by a library in this process.
"""
import json
from pathlib import Path

from PIL import Image

from . import video

PREVIEW_WIDTH = 640


def make(clip, folder, *, tools, progress=lambda percent: None, cancelled=lambda: False):
    ffprobe, ffmpeg = tools
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    info = video.probe(ffprobe, clip)
    scale = min(1.0, PREVIEW_WIDTH / info["width"])
    width, height = (max(2, round(info[side] * scale / 2) * 2) for side in ("width", "height"))
    part, poster, count = folder / "preview.webm.part", folder / "poster.png", 0
    with video.running([ffmpeg, "-v", "error", "-nostdin", "-y", "-noautorotate", "-i", clip,
                        # Realtime settings: a preview for choosing the interval, not a delivery file.
                        "-map", "0:v:0", "-vf", f"scale={width}:{height}", "-fps_mode", "vfr", "-c:v", "libvpx-vp9",
                        "-deadline", "realtime", "-cpu-used", "8", "-crf", "36", "-b:v", "0", "-row-mt", "1",
                        "-pix_fmt", "yuv420p", "-f", "webm", part,
                        "-map", "0:v:0", "-frames:v", "1", "-update", "1", "-pix_fmt", "rgb24", "-f", "image2", poster,
                        "-progress", "pipe:1", "-stats_period", "0.5"]) as proc:
        for line in proc.stdout:
            if cancelled():
                raise InterruptedError("Clip preview cancelled")
            key, _, value = line.decode("ascii", "replace").strip().partition("=")
            if key == "frame" and value.isdecimal():
                count = int(value)
            elif key == "out_time_us" and value.isdecimal() and info["duration"]:
                progress(min(99, round(int(value) / 1e6 / info["duration"] * 100)))
    if not count or not poster.is_file():
        raise ValueError("The video has no frames")
    part.replace(folder / "preview.webm")
    with Image.open(poster) as image:
        image.thumbnail((PREVIEW_WIDTH, PREVIEW_WIDTH))
        image.save(folder / "poster-small.png")
    facts = {"width": info["width"], "height": info["height"], "fps": float(info["rate"]), "frames": count,
             "duration": info["duration"] or count / float(info["rate"]), "start": info["start"], "codec": info["codec"]}
    (folder / "probe.json").write_text(json.dumps(facts), encoding="utf-8")
    return facts
