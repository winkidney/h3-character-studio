"""Standalone command line without AssetWorkbench or game-repository imports."""
import argparse
import json
from pathlib import Path
import sys

import yaml
from . import extraction, generation, recipe, setup, reference
from .studio import cli as studio
from .studio.install import RELEASE
from .studio.messages import Notice
from .studio.postprocess import cli as postprocess


# Summary and example of the commands that work on plain files, without a Studio project.
ABOUT = {
    "validate": ("Check a character file and its references", "validate hero.yaml"),
    "normalize-master": ("Fit a reference onto the canvas H3 expects", "normalize-master hero.png --output master.png --root-x 310"),
    "download-models": ("Download the pinned model weights, about 50 GB", "download-models --models-dir /data/h3"),
    "prepare-runtime": ("Set up a ComfyUI runtime for H3", "prepare-runtime --runtime ./runtime --install-gpu"),
    "serve": ("Run the prepared ComfyUI", "serve --runtime ./runtime"),
    "doctor": ("Check a running ComfyUI and its models", "doctor --runtime ./runtime --verify-models"),
    "prepare": ("Freeze one generation request", "prepare hero.yaml --direction down --output ./walk-s"),
    "run": ("Submit a prepared request and watch it", "run ./walk-s"),
    "resume": ("Keep watching a submitted request", "resume ./walk-s"),
    "palette": ("Extract a palette from a master", "palette master.png --output palette.json"),
    "extract": ("Turn raw frames into a pixel animation", "extract ./walk-s/raw --output ./walk --palette palette.json --runtime ./runtime"),
    "select": ("Cut a loop out of an animation", "select ./walk --output ./loop --start 4 --stop 30"),
    "review": ("Write a review page for an animation", "review ./loop --output ./review"),
    "normals": ("Build normal maps from reviewed geometry", "normals ./loop --geometry geometry.yaml --output ./normals"),
    "verify-normals": ("Check normal maps against their animation", "verify-normals ./loop ./normals"),
    "assemble": ("Assemble a delivery bundle", "assemble delivery.yaml --output ./bundle"),
    "verify": ("Check a delivery bundle", "verify ./bundle"),
}


def parser():
    p = argparse.ArgumentParser(prog="rift-frame", formatter_class=argparse.RawDescriptionHelpFormatter,
                                description="Turn character references into game-ready sprite animations. Every command prints one "
                                "JSON document on stdout; progress and errors go to stderr. Exit codes: 0 done, 2 failed, 130 stopped.")
    p.add_argument("--version", action="version", version=RELEASE.lstrip("v"), help="Print the release and exit")
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name):
        about, example = ABOUT[name]
        return sub.add_parser(name, help=about, description=about, epilog=f"Example:\n  rift-frame {example}",
                              formatter_class=p.formatter_class)
    q = add("validate"); q.add_argument("character", type=Path)
    q = add("normalize-master"); q.add_argument("source", type=Path)
    q.add_argument("--output", required=True, type=Path); q.add_argument("--root-x", required=True, type=float)
    q = add("download-models"); q.add_argument("--models-dir", default=setup.model_root(), type=Path)
    q = add("prepare-runtime")
    q.add_argument("--runtime", required=True, type=Path); q.add_argument("--models-dir", default=setup.model_root(), type=Path)
    q.add_argument("--model-files", type=Path, help="YAML map of model ID to existing file path")
    q.add_argument("--source-caches", type=Path, help="YAML map of comfyui/birefnet to local clean Git source cache")
    q.add_argument("--install-gpu", action="store_true")
    q.add_argument("--wheelhouse", type=Path, help="Offline hashed GPU dependency wheels")
    q = add("serve"); q.add_argument("--runtime", required=True, type=Path)
    q.add_argument("--port", type=int, default=8197); q.add_argument("--python", type=Path)
    q = add("doctor"); q.add_argument("--runtime", required=True, type=Path)
    q.add_argument("--url", default="http://127.0.0.1:8197"); q.add_argument("--verify-models", action="store_true")
    q = add("prepare")
    q.add_argument("character", type=Path); q.add_argument("--direction", choices=recipe.DIRECTIONS, required=True)
    q.add_argument("--output", required=True, type=Path); q.add_argument("--url", default="http://127.0.0.1:8197")
    for command in ("run", "resume"):
        q = add(command); q.add_argument("directory", type=Path)
        q.add_argument("--observe-seconds", type=int, default=30)
    q = add("palette"); q.add_argument("master", type=Path)
    q.add_argument("--output", required=True, type=Path); q.add_argument("--colors", type=int, default=96)
    q = add("extract"); q.add_argument("raw", type=Path)
    q.add_argument("--output", required=True, type=Path); q.add_argument("--palette", required=True, type=Path)
    q.add_argument("--runtime", type=Path); q.add_argument("--prepared-rgba", action="store_true")
    q.add_argument("--pivot", type=int, nargs=2, default=[128, 240])
    q = add("select"); q.add_argument("animation", type=Path)
    q.add_argument("--output", required=True, type=Path); q.add_argument("--start", required=True, type=int)
    q.add_argument("--stop", required=True, type=int)
    q = add("review"); q.add_argument("animation", type=Path); q.add_argument("--output", required=True, type=Path)
    q = add("normals"); q.add_argument("animation", type=Path)
    q.add_argument("--geometry", required=True, type=Path); q.add_argument("--output", required=True, type=Path)
    q.add_argument("--edits", type=Path); q.add_argument("--painted-layers", type=Path); q.add_argument("--materials", type=Path, help="Reviewed per-frame material ownership JSON")
    q = add("verify-normals"); q.add_argument("animation", type=Path); q.add_argument("normals", type=Path)
    q = add("assemble"); q.add_argument("spec", type=Path); q.add_argument("--output", required=True, type=Path)
    q = add("verify"); q.add_argument("bundle", type=Path)
    postprocess.add_parser(sub)
    studio.add_commands(sub)
    return p


def execute(args):
    if hasattr(args, "studio"): return studio.execute(args)
    c = args.command
    if c == "normalize-master": return reference.normalize(args.source, args.output, root_x=args.root_x)
    if c == "validate":
        spec, settings, references = recipe.load(args.character)
        return dict(id=spec["id"], settings=settings, references={k: v["master_sha256"] for k, v in references.items()})
    if c == "download-models": return setup.download_models(args.models_dir)
    if c == "prepare-runtime":
        overrides = yaml.safe_load(args.model_files.read_text(encoding="utf-8")) if args.model_files else None
        caches = yaml.safe_load(args.source_caches.read_text(encoding="utf-8")) if args.source_caches else None
        return setup.prepare(args.runtime, args.models_dir, overrides, install_gpu=args.install_gpu, source_caches=caches, wheelhouse=args.wheelhouse)
    if c == "serve":
        if not 1024 <= args.port <= 65535: raise ValueError("Use an unprivileged port")
        return dict(exit_code=setup.launch(args.runtime, args.port, args.python))
    if c == "doctor":
        runtime = json.loads((args.runtime / "runtime.json").read_text(encoding="utf-8"))
        info = generation.request(args.url, "/object_info")
        required = {"RiftFrameRawFrames", "RiftFrameReference", "MiniMaxH3ImageToVideo", "MiniMaxH3AddGuide"}
        missing = sorted(required - set(info))
        if missing: raise ValueError("Required nodes missing: " + str(missing))
        if args.verify_models:
            if "models_root" in runtime:
                verified = setup.verify_models(runtime["models_root"])
                if verified != runtime["models"]:
                    raise ValueError("Runtime model paths differ from its model root")
            else:
                setup.verify_models(".", runtime["models"])
        return dict(nodes_ready=True, models_verified=args.verify_models,
                    system_stats=generation.request(args.url, "/system_stats"), inference_verified=False)
    if c == "prepare": return generation.prepare(args.character, args.direction, args.output, args.url)
    if c in ("run", "resume"):
        if not 0 <= args.observe_seconds <= 60: raise ValueError("Observe 0..60 seconds; resume to keep watching")
        if c == "run": generation.submit(args.directory)
        return generation.follow(args.directory, args.observe_seconds)
    if c == "palette": return dict(palette_rgb=extraction.palette(args.master, args.output, args.colors))
    if c == "extract": return extraction.extract(args.raw, args.output, args.palette, runtime=args.runtime,
                                                  prepared_rgba=args.prepared_rgba, pivot=args.pivot)
    if c == "select": return extraction.select(args.animation, args.output, args.start, args.stop)
    if c == "review": return extraction.review(args.animation, args.output)
    if c in ("normals", "verify-normals", "assemble", "verify"):
        from . import delivery, normals  # these need OpenCV, which the desktop app's Python leaves out
    if c == "normals":
        if args.edits and args.painted_layers: raise ValueError("Choose geometry edits or painted layers, not both")
        return normals.build(args.animation, args.geometry, args.output, edits=args.edits, painted_layers=args.painted_layers, material_annotations=args.materials)
    if c == "verify-normals": return normals.verify(args.animation, args.normals)
    if c == "assemble": return delivery.assemble(args.spec, args.output)
    if c == "verify": return delivery.verify(args.bundle)
    if c == "postprocess": return postprocess.execute(args)


def main():
    # A pipe on Windows otherwise uses the system code page, which cannot hold every name and prompt.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser().parse_args()
    try:
        result = execute(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if isinstance(result, dict) and result.get("exit_code"):
            sys.exit(result["exit_code"] if result["exit_code"] > 0 else 2)
        if isinstance(result, dict) and result.get("status") in ("failed", "rejected", "submission_unknown"):
            sys.exit(2)
    except KeyboardInterrupt:
        print(json.dumps(dict(status="cancelled", error="Stopped before it finished")), file=sys.stderr)
        sys.exit(130)
    except Notice as error:
        print(json.dumps(dict(status="error", error=str(error), key=error.key, values=error.values or {}), ensure_ascii=False),
              file=sys.stderr)
        sys.exit(2)
    except ModuleNotFoundError as error:
        if (error.name or "rift_frame").split(".")[0] == "rift_frame":
            raise
        print(json.dumps(dict(status="error", error=f"This command needs the Python package {error.name}, which this installation "
                              "leaves out. Install rift-frame with uv to use it (docs/cli.md)", key="cli.package",
                              values={"package": error.name})), file=sys.stderr)
        sys.exit(2)
    except (ValueError, OSError, KeyError) as error:
        print(json.dumps(dict(status="error", error=str(error)), ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
