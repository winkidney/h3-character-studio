"""One H3 render with libtela in its own process, so its CUDA memory is gone before ToonOut starts.

    python -m rift_frame.studio.tela_worker request.json   # render
    python -m rift_frame.studio.tela_worker --probe ROOT   # load the library and check its ABI
    python -m rift_frame.studio.tela_worker --gpu          # name the GPU tela would use

Progress goes to stdout as JSON lines. Frames are sealed like the ComfyUI raw node: lossless PNGs and a
raw.json written last, so a half-written output is never taken as a finished clip.
"""
import json
from pathlib import Path
import sys
import time

from PIL import Image

from .. import core
from . import tela


def emit(**event):
    print(json.dumps(event), flush=True)


def render(request_path):
    request_path = Path(request_path)
    request = json.loads(request_path.read_text(encoding="utf-8"))
    target = Path(request["target"])
    target.mkdir(parents=True, exist_ok=False)  # never overwrite an earlier output
    sheets = [Image.open(path).convert("RGB") for path in request["sheets"]]
    started = time.monotonic()
    last = [0.0]

    def progress(event):
        now = time.monotonic()
        if event["stage"] in ("step", "encode", "encoded", "decode", "decoded") or now - last[0] > 2:
            last[0] = now
            emit(**event, elapsed=round(now - started, 2))

    # Kept in tela.log, so a report from a user names the card and the engine build.
    emit(stage="gpu", gpu=tela.first_gpu(), engine=request.get("engine_version"),
         folder=Path(request["engine_root"]).name)
    tela.use_tools(request.get("tools"))
    options = list(request["options"])
    if not any(row.startswith("vram-budget=") for row in options):
        free = tela.free_vram_mib(request["engine_root"])
        budget = tela.auto_vram_budget(free)
        emit(stage="vram", free_mib=free, budget=budget or "auto")
        if budget:
            options.append(f"vram-budget={budget}")
    engine = tela.Engine(request["engine_root"], options, progress=progress)
    try:
        loaded = time.monotonic()
        frames, timing = engine.render(request["prompt"], int(request["seed"]), request["width"], request["height"],
                                       request["frames"], sheets)
    finally:
        engine.close()
    finished = time.monotonic()
    core.write_json(target / "request.json", {k: v for k, v in request.items() if k != "target"})
    if len(frames) != request["frames"]:
        raise ValueError("H3 frame count changed; output retained for diagnosis")
    raw = target / "raw"
    raw.mkdir()
    records = []
    for index, frame in enumerate(frames):
        path = raw / f"{index:05d}.png"
        Image.fromarray(frame).save(path)
        records.append(dict(path=str(path.relative_to(target)), sha256=core.digest(path), index=index))
    core.write_json(target / "timing.json", dict(timing, open_s=round(loaded - started, 2),
                                                 render_s=round(finished - loaded, 2)))
    core.write_json(target / "raw.json", dict(schema_version=1, fps=request["fps"], frames=records,
                                              generation_complete=True, visual_approval="pending"))
    emit(stage="sealed", frames=len(records))


def probe(root, tools=None):
    tela.use_tools(tools)
    lib = tela.load(root)
    emit(stage="probe", abi=lib.tela_abi_version())


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv[:1] == ["--gpu"]:
            emit(stage="gpu", gpu=tela.first_gpu())
        elif argv[:1] == ["--probe"]:
            probe(argv[1], argv[2] if len(argv) > 2 else None)
        else:
            render(argv[0])
    except Exception as error:  # the parent shows this line to the user
        emit(stage="error", message=str(error)[:2000])
        sys.exit(1)


if __name__ == "__main__":
    main()
