"""Read reference clips with the ffprobe and ffmpeg programs; no video library is loaded into this process.

`tools` is the (ffprobe, ffmpeg) pair from studio.h3_api.tools(): the LGPL build pinned in data/tela.lock.json,
or the ones on PATH in development. Display rotation is ignored everywhere, so boxes drawn on the preview fit
the frames the poses are read from.
"""
from contextlib import contextmanager
from fractions import Fraction
import json
import subprocess
import tempfile

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@contextmanager
def running(command, stdout=subprocess.PIPE):
    """The started program; stopped on any exit from the block, and its own message raised if it failed."""
    with tempfile.TemporaryFile() as errors:
        proc = subprocess.Popen([str(part) for part in command], stdin=subprocess.DEVNULL, stdout=stdout, stderr=errors,
                                creationflags=FLAGS)
        try:
            yield proc
            code = proc.wait(timeout=60)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if proc.stdout:
                proc.stdout.close()
        if code:
            errors.seek(0)
            raise ValueError(errors.read().decode("utf-8", "replace").strip()[-400:] or f"FFmpeg stopped with code {code}")


def ask(command, cancelled=lambda: False):
    """The program's JSON answer, read as it comes so that a long clip can still be cancelled."""
    with running(command) as proc:
        chunks = []
        while chunk := proc.stdout.read1(1 << 16):
            if cancelled():
                raise InterruptedError("Reading the clip was cancelled")
            chunks.append(chunk)
    return json.loads(b"".join(chunks))


def _seconds(*values):
    return next((float(v) for v in values if v not in (None, "N/A")), None)


def _rate(*values):
    for value in values:
        top, _, bottom = (value or "").partition("/")
        if top.isdecimal() and bottom.isdecimal() and int(top) and int(bottom):
            return Fraction(int(top), int(bottom))
    return Fraction(30)


def probe(ffprobe, path):
    """Facts of the first video stream."""
    info = ask([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                "stream=width,height,avg_frame_rate,r_frame_rate,time_base,start_pts,start_time,duration,codec_name"
                ":format=duration", "-of", "json", path])
    if not info.get("streams"):
        raise ValueError("The file has no video stream")
    stream = info["streams"][0]
    return dict(width=stream["width"], height=stream["height"], codec=stream.get("codec_name", "unknown"),
                rate=_rate(stream.get("avg_frame_rate"), stream.get("r_frame_rate")),
                time_base=Fraction(stream["time_base"]), start_pts=stream.get("start_pts") or 0,
                start=_seconds(stream.get("start_time")) or 0.0,
                duration=_seconds(stream.get("duration"), info.get("format", {}).get("duration")))


def timestamps(ffprobe, path, until=None, *, cancelled=lambda: False):
    """Presentation timestamps of the decoded frames, from the first one, optionally only up to about `until` seconds."""
    interval = [] if until is None else ["-read_intervals", f"%{until:.3f}"]
    info = ask([ffprobe, "-v", "error", "-threads", "0", "-select_streams", "v:0", *interval, "-show_entries", "frame=pts",
                "-of", "json", path], cancelled)
    pts = [frame.get("pts") for frame in info.get("frames", [])]
    if any(type(value) is not int for value in pts):
        raise ValueError("The source video has a frame without a presentation timestamp")
    return pts


def frames(ffmpeg, path, first, last, width, height, *, cancelled=lambda: False):
    """RGB bytes of the decoded frames first..last (ordinals from the start of the clip), one at a time."""
    size, count = width * height * 3, last - first + 1
    with running([ffmpeg, "-v", "error", "-nostdin", "-noautorotate", "-i", path, "-map", "0:v:0",
                  "-vf", f"select=between(n\\,{first}\\,{last})", "-fps_mode", "passthrough", "-frames:v", str(count),
                  "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]) as proc:
        for _ in range(count):
            if cancelled():
                raise InterruptedError("Reading the clip was cancelled")
            data = proc.stdout.read(size)
            if len(data) != size:
                proc.wait(timeout=60)
                if proc.returncode:
                    return  # running() raises with FFmpeg's own message
                raise ValueError("The source video ended before the requested interval")
            yield data
