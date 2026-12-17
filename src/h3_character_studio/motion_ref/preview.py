"""Make an imported reference clip playable in Studio: a small VP9 WebM, a poster and the clip's facts.

Runs in the GPU runtime (PyAV is not part of the desktop CPU lock). Phone and Bilibili clips are often
HEVC, which Chromium cannot always decode; VP9 always plays. Prints JSON progress lines.

    python -m h3_character_studio.motion_ref.preview CLIP OUTPUT_FOLDER
"""
from fractions import Fraction
import json
from pathlib import Path
import sys

PREVIEW_WIDTH = 640


def emit(**event):
    print(json.dumps(event), flush=True)


def make(clip, folder):
    import av
    from PIL import Image

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with av.open(str(clip)) as source:
        stream = next((s for s in source.streams if s.type == "video"), None)
        if stream is None:
            raise ValueError("The file has no video stream")
        width, height = stream.codec_context.width, stream.codec_context.height
        rate = stream.average_rate or stream.guessed_rate or Fraction(30)
        duration = (float(stream.duration * stream.time_base) if stream.duration
                    else float(source.duration / av.time_base) if source.duration else None)
        scale = min(1.0, PREVIEW_WIDTH / width)
        out_w, out_h = max(2, round(width * scale / 2) * 2), max(2, round(height * scale / 2) * 2)
        part = folder / "preview.webm.part"
        with av.open(str(part), "w", format="webm") as target:
            encoded = target.add_stream("libvpx-vp9", rate=rate)
            encoded.width, encoded.height, encoded.pix_fmt = out_w, out_h, "yuv420p"
            # Realtime settings: a preview for choosing the interval, not a delivery file.
            encoded.options = {"deadline": "realtime", "cpu-used": "8", "crf": "36", "b": "0", "row-mt": "1"}
            first, count = None, 0
            for frame in source.decode(stream):
                if first is None:
                    first = frame.time or 0.0
                    frame.to_image().save(folder / "poster.png")
                small = frame.reformat(width=out_w, height=out_h, format="yuv420p")
                small.pts, small.time_base = count, Fraction(1) / rate
                for packet in encoded.encode(small):
                    target.mux(packet)
                count += 1
                if duration and count % 30 == 0:
                    emit(stage="encode", percent=min(99, round((frame.time or 0) / duration * 100)))
            for packet in encoded.encode():
                target.mux(packet)
        if not count:
            raise ValueError("The video has no frames")
        part.replace(folder / "preview.webm")
        with Image.open(folder / "poster.png") as poster:
            poster.thumbnail((PREVIEW_WIDTH, PREVIEW_WIDTH))
            poster.save(folder / "poster-small.png")
    info = {"width": width, "height": height, "fps": float(rate), "frames": count,
            "duration": duration or count / float(rate), "start": float(first or 0.0), "codec": stream.codec_context.name}
    (folder / "probe.json").write_text(json.dumps(info), encoding="utf-8")
    return info


def main():
    try:
        info = make(Path(sys.argv[1]), Path(sys.argv[2]))
    except Exception as error:  # reported to Studio as the task's failure
        emit(stage="error", message=str(error)[:600])
        sys.exit(1)
    emit(stage="done", **info)


if __name__ == "__main__":
    main()
