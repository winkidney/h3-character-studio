"""Re-render a recorded ComfyUI H3 run with tela and record time, VRAM and host memory.

    python examples/tools/tela_compare.py RUN_DIR OUT_DIR --engine TELA_ROOT --models MODELS_ROOT [--vram-budget 8gb]

RUN_DIR is a Studio run folder (workflow.api.json, prompt.txt, direction-input.png or master.png,
optional identity.png). The same prepared reference, prompt, seed, size, frames, sampler and sigma
schedule go to tela; only the noise generator differs between the engines.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from h3_character_studio.comfy_nodes import prepare_reference  # noqa: E402
from h3_character_studio.studio import tela  # noqa: E402

MODEL_FILES = {
    "minimax_h3_fl2va_pruned_int8_convrot": "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "qwen3vl_32b_minimax_h3_int8_convrot": "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    "minimax_h3_video_vae_int8_convrot": "vae/minimax_h3_video_vae_int8_convrot.safetensors",
}


def recorded_request(run):
    graph = json.loads((run / "workflow.api.json").read_text(encoding="utf-8"))
    prep = graph["2"]["inputs"]
    node6 = graph["6"]
    sampler = graph["9"]["inputs"]["sampler_name"]
    schedule = graph["8"]["inputs"]
    guides = sorted(v["inputs"]["frame_idx"] for v in graph.values() if v["class_type"] == "MiniMaxH3AddGuide")
    identity = node6["class_type"] == "MiniMaxH3ReferenceToVideo"
    frames = node6["inputs"]["length"]
    anchor_end = (frames - 1 in guides) if identity else "last_frame" in node6["inputs"]
    extra = [f for f in guides if 0 < f < frames - 1]
    if extra:
        raise ValueError("Pose guides are not replayed by this comparison")
    source = run / ("direction-input.png" if (run / "direction-input.png").exists() else "master.png")
    return dict(identity=identity, frames=frames, width=node6["inputs"]["width"], height=node6["inputs"]["height"],
                background=prep["background"], allow_upscale=prep.get("allow_upscale", True), source=source,
                anchor_end=anchor_end, seed=graph["10"]["inputs"]["noise_seed"],
                settings=dict(steps=schedule["steps"], sampler=sampler, scheduler=schedule["scheduler"],
                              denoise=schedule["denoise"]),
                prompt=(run / "prompt.txt").read_text(encoding="utf-8"))


class Monitor:
    """Samples whole-GPU memory with nvidia-smi and this process's anonymous and file-backed RSS.

    File-backed pages are mapped weights the kernel can drop; anonymous memory is what the render needs.
    """

    def __init__(self):
        self.peak_gpu, self.baseline_gpu, self.stop = 0, None, threading.Event()
        self.peak_anon = self.peak_file = 0
        self.thread = threading.Thread(target=self.run, daemon=True)

    def gpu_used(self):
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, check=True).stdout
        return int(out.split()[0])

    def run(self):
        while not self.stop.wait(.5):
            self.peak_gpu = max(self.peak_gpu, self.gpu_used())
            status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
            self.peak_anon = max(self.peak_anon, int(status.get("RssAnon", "0 kB").split()[0]) // 1024)
            self.peak_file = max(self.peak_file, int(status.get("RssFile", "0 kB").split()[0]) // 1024)

    def __enter__(self):
        self.baseline_gpu = self.gpu_used()
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()


def peak_rss_mib():
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) // 1024
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--vram-budget")
    parser.add_argument("--audio", default="none", choices=("none", "generate"))
    parser.add_argument("--spark", action="store_true")
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    request = recorded_request(args.run)
    args.out.mkdir(parents=True, exist_ok=False)
    reference = prepare_reference(Image.open(request["source"]), request["background"], request["width"],
                                  request["height"], allow_upscale=request["allow_upscale"])
    reference.save(args.out / "reference.png")
    keyframe = str(args.out / "reference.png")
    sheets = []
    if request["identity"]:
        sheets = [reference, Image.open(args.run / "identity.png").convert("RGB")]
    models = {key: str(args.models / rel) for key, rel in MODEL_FILES.items()}
    rows = tela.options(models, request["settings"], args.engine, first=keyframe,
                        last=keyframe if request["anchor_end"] else None, prompt_refs=len(sheets),
                        vram_budget=args.vram_budget or tela.auto_vram_budget(tela.free_vram_mib(args.engine)),
                        audio=args.audio, spark=args.spark)
    events = []
    seed = request["seed"] if args.seed is None else args.seed
    with Monitor() as monitor:
        started = time.monotonic()
        engine = tela.Engine(args.engine, rows, progress=lambda e: events.append((time.monotonic() - started, e)))
        loaded = time.monotonic()
        frames, timing = engine.render(request["prompt"], seed, request["width"], request["height"],
                                       request["frames"], sheets)
        finished = time.monotonic()
        engine.close()
    raw = args.out / "raw"
    raw.mkdir()
    for index, frame in enumerate(frames):
        Image.fromarray(frame).save(raw / f"{index:05d}.png")
    report = dict(run=str(args.run), options=rows, seed=seed, identity=request["identity"],
                  frames=len(frames), expected_frames=request["frames"],
                  open_s=round(loaded - started, 2), render_s=round(finished - loaded, 2),
                  total_s=round(finished - started, 2), gpu_baseline_mib=monitor.baseline_gpu,
                  gpu_peak_mib=monitor.peak_gpu, peak_rss_mib=peak_rss_mib(), peak_anon_mib=monitor.peak_anon,
                  peak_file_mib=monitor.peak_file, timing=timing,
                  stages=[dict(t=round(t, 2), **e) for t, e in events if e["stage"] not in ("block",)][-80:])
    (args.out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("frames", "open_s", "render_s", "total_s", "gpu_peak_mib",
                                             "peak_rss_mib", "peak_anon_mib", "peak_file_mib")}))


if __name__ == "__main__":
    main()
