"""Private loopback ComfyUI lifecycle and lossless H3 submission recovery."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import uuid

import yaml

from .. import core, generation, setup, workflow
from .install import interpreter, read_json
from .pixels import read_png, relative, ingest
from .aw import chroma

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DIRECTIONS = {
    "N": "directly away from camera, back view facing screen up", "NE": "rear three-quarter, facing screen up-right",
    "E": "profile facing screen right", "SE": "front three-quarter, facing screen down-right",
    "S": "directly toward the camera, front view facing screen down", "SW": "front three-quarter, facing screen down-left",
    "W": "profile facing screen left", "NW": "rear three-quarter, facing screen up-left",
}
ACTIONS = {
    "walk": ("Walk", "Walk in place with natural alternate grounded foot contacts, alternating stride and opposite arm swing."),
    "idle-breathe": ("Breathing idle", "Stand planted. Gentle breathing, a light shoulder rise and a blink, then return to neutral."),
    "idle-look": ("Curious idle", "Stay planted. Glance sideways and back, with slight head and shoulder motion and no torso turn."),
    "dance": ("Short dance", "Perform a two-beat cute side-step dance in place, alternate feet and lift both hands briefly, then return to the exact stance."),
}


class PendingSubmission(RuntimeError):
    """Never resubmit automatically when the first outcome is not provable."""


@dataclass(frozen=True)
class Layout:
    python: Path
    comfy: Path
    birefnet: Path

    @classmethod
    def packed(cls, root):
        return cls(interpreter(root), root / "sources/comfy", root / "sources/birefnet")


def env_for(home, source):
    env = os.environ.copy()
    for k in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "CONDA_PREFIX", "VIRTUAL_ENV"):
        env.pop(k, None)
    return dict(env, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME=str(home / "hf-cache"),
                PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(source),
                NO_PROXY="localhost,127.0.0.1,::1", no_proxy="localhost,127.0.0.1,::1")


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def identify(state):
    try:
        return generation.request(state["url"], "/h3-studio/identity").get("instance") == state["instance"]
    except (OSError, ValueError):
        return False


class Runtime:
    def __init__(self, home, source, models, pack, *, development=None):
        self.home, self.source = Path(home), Path(source)
        self.models, self.pack = models, pack
        self.development = development
        self.process = None
        self.state_file = self.home / "comfy-active.json"

    def layout(self):
        if self.development:
            return self.development
        if not self.pack.ready():
            raise ValueError("Install or import the CUDA runtime pack in Setup")
        return Layout.packed(self.pack.root)

    def state(self):
        return read_json(self.state_file) if self.state_file.exists() else None

    def ensure(self, *, cancelled=lambda: False, cpu=False):
        layout = self.layout()
        refs = {} if cpu else self.models.paths()
        state = self.state()
        if state and identify(state):
            if state["refs"] != refs or state["cpu"] != cpu:
                raise ValueError("Model registration changed while ComfyUI is running. Restart Studio to switch safely.")
            return state
        if self.process and self.process.poll() is None:
            raise ValueError("A previous Studio runtime is still starting or stopping")
        instance = uuid.uuid4().hex
        base = self.home / "comfy" / instance
        folders = {name: base / name for name in ("input", "output", "temp", "user", "data")}
        for folder in folders.values():
            folder.mkdir(parents=True)
        nodes = folders["data"] / "custom_nodes/H3CharacterStudio"
        nodes.mkdir(parents=True)
        (nodes / "__init__.py").write_text(
            "import os\nfrom aiohttp import web\nfrom server import PromptServer\n"
            "from h3_character_studio.comfy_nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS\n"
            "@PromptServer.instance.routes.get('/h3-studio/identity')\n"
            "async def studio_identity(request):\n    return web.json_response({'instance': os.environ['H3_RUNTIME_INSTANCE']})\n",
            encoding="utf-8")
        model_paths = {m["id"]: {m["subdir"]: str(Path(refs[m["id"]]["path"]).parent)}
                       for m in setup.models() if m["id"] in refs and m["subdir"] != "toonout"}
        (base / "models.yaml").write_text(yaml.safe_dump(model_paths, allow_unicode=True), encoding="utf-8")
        port = available_port()
        arguments = [str(layout.python), str(layout.comfy / "main.py"), "--listen", "127.0.0.1", "--port", str(port),
                     "--base-directory", str(folders["data"]), "--input-directory", str(folders["input"]),
                     "--output-directory", str(folders["output"]), "--user-directory", str(folders["user"]),
                     "--temp-directory", str(folders["temp"]), "--extra-model-paths-config", str(base / "models.yaml"),
                     "--disable-auto-launch", "--disable-api-nodes", "--disable-all-custom-nodes",
                     "--whitelist-custom-nodes", "H3CharacterStudio", "--preview-method", "none"]
        arguments.extend(["--cpu"] if cpu else ["--lowvram", "--reserve-vram", "1", "--fast-disk",
                                               "--disable-pinned-memory", "--cache-none"])
        with (base / "comfy.log").open("ab") as log:
            self.process = subprocess.Popen(arguments, cwd=base, env=dict(env_for(self.home, self.source),
                                            H3_RUNTIME_INSTANCE=instance), stdin=subprocess.DEVNULL, stdout=log,
                                            stderr=subprocess.STDOUT, creationflags=FLAGS)
        state = dict(instance=instance, url=f"http://127.0.0.1:{port}", base=str(base), refs=refs, cpu=cpu)
        core.write_json(self.state_file, state)
        deadline = time.monotonic() + 90
        while self.process.poll() is None and time.monotonic() < deadline:
            if cancelled():
                self.close()
                raise InterruptedError("Runtime start cancelled")
            if identify(state):
                return state
            time.sleep(.4)
        self.close()
        raise ValueError("ComfyUI did not start. Check the NVIDIA driver and the runtime diagnostic log.")

    def native(self, graph_path=None):
        state = self.ensure()
        if graph_path:
            path = Path(graph_path)
            dest = Path(state["base"]) / "user/default/workflows" / f"studio-{path.parent.name}.json"
            core.write_json(dest, read_json(path))
        return state["url"]

    def close(self):
        proc, self.process = self.process, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def action_settings(data):
    side, frames, steps = data.get("width", 768), data.get("frames", 56), data.get("steps", 40)
    if type(side) is not int or side not in (256, 384, 512, 640, 768, 896, 1024):
        raise ValueError("Use a supported square H3 canvas (256–1024)")
    if type(frames) is not int or frames not in range(22, 261, 17):
        raise ValueError("H3 frame count must be 17k+5, from 22 to 260")
    if type(steps) is not int or not 1 <= steps <= 100:
        raise ValueError("H3 steps must be 1 to 100")
    return dict(width=side, height=side, frames=frames, steps=steps, fps=24.0, mid_guide_frame=-1)


def action_prompt(kind, direction, background, custom):
    motion = custom.strip() or ACTIONS[kind][1]
    return (f"The exact same single character as in the image. {DIRECTIONS[direction]}. Keep that fixed direction, "
            "identity, clothes, scale and floor anchor throughout. Fixed full-body mildly elevated orthographic camera. "
            f"{motion} Keep small contiguous pixel colors and a crisp silhouette. Fixed square framing. Flat uniform "
            f"{background} background with no drawn floor, shadows, cuts, text, zoom, extra limbs or props.")


def safe_background(master):
    palette = chroma.master_colors(master)
    for color, rgb in (("#ff00ff", [255, 0, 255]), ("#00ff00", [0, 255, 0])):
        try:
            chroma.validate_palette(palette, rgb)
            return color
        except chroma.ChromaError as error:
            if error.code != "background_palette_conflict":
                raise
    # AW's neural-only route is preferable to deleting intentional colors.
    return "#808080"


def h3(runtime, root, attempt, spec, *, cancelled, progress):
    job = attempt / "job.json"
    state = read_json(job) if job.exists() else None
    if state and state.get("submission_attempts"):
        service = state["service"]
        # Completed sealed frames are recoverable even after the owned runtime exited.
        raw = Path(service["base"]) / "output/h3-character" / state["run_id"] / "raw.json"
        if not (raw.is_file() or identify(service)):
            raise PendingSubmission("Cannot find the original ComfyUI instance. Previous submission not repeated.")
    else:
        service = runtime.ensure(cancelled=cancelled)
        queue_state = generation.request(service["url"], "/queue")
        if any(queue_state.get(key) for key in ("queue_running", "queue_pending")):
            raise ValueError("Native ComfyUI is busy. Wait for its queue before dispatching Studio generation.")
        master = core.contained(root, spec["master"]["path"])
        if core.digest(master) != spec["master"]["sha256"]:
            raise ValueError("Frozen H3 master has changed")
        run_id = attempt.name
        # Chromakey choice is fixed before generation. Preserve even a small intended key-colored decoration.
        background = safe_background(read_png(master).convert("RGBA"))
        prompt = action_prompt(spec["action"], spec["direction"], background, spec["prompt"])
        (attempt / "prompt.txt").write_text(prompt, encoding="utf-8")
        (attempt / "master.png").write_bytes(master.read_bytes())
        image = generation.upload(service["url"], master, run_id + ".png")
        graph = workflow.graph(image, run_id, spec["settings"], prompt, int(spec["seed"]))
        graph["2"]["inputs"]["background"] = background
        info = generation.request(service["url"], "/object_info")
        missing = sorted({node["class_type"] for node in graph.values()} - set(info))
        if missing:
            raise ValueError("Pinned ComfyUI nodes not found: " + ", ".join(missing))
        core.write_json(attempt / "workflow.api.json", graph)
        core.write_json(attempt / "workflow.json", workflow.api_to_ui(graph, info))
        state = dict(run_id=run_id, url=service["url"], service=service, status="prepared",
                     client_id=uuid.uuid4().hex, submission_attempts=0, background=background,
                     master_sha256=core.digest(attempt / "master.png"), prompt_sha256=core.digest(attempt / "prompt.txt"),
                     graph_sha256=core.digest(attempt / "workflow.api.json"))
        core.write_json(job, state)
        if cancelled():
            raise InterruptedError("H3 generation cancelled before submission")
        state = generation.submit(attempt)
    raw_dir = Path(service["base"]) / "output/h3-character" / state["run_id"]
    # Keep the original provider UUID and job graph across network or process loss.
    deadline = time.monotonic() + 90 * 60
    while not (raw_dir / "raw.json").is_file():
        if state["status"] == "rejected":
            raise ValueError("ComfyUI rejected H3. See the saved workflow and job response.")
        if state["status"] == "failed":
            raise ValueError("H3 failed in ComfyUI. See the saved provider history and runtime log.")
        if time.monotonic() > deadline:
            raise PendingSubmission("Original H3 task exceeded the wait limit. Check its native history before retrying.")
        if cancelled():
            if state.get("prompt_id") and identify(service):
                q = generation.request(service["url"], "/queue")
                pid = state["prompt_id"]
                if any(row[1] == pid for row in q.get("queue_pending", [])):
                    generation.request(service["url"], "/queue", {"delete": [pid]})
                elif [row[1] for row in q.get("queue_running", [])] == [pid]:
                    generation.request(service["url"], "/interrupt", {"prompt_id": pid})
            else:
                raise PendingSubmission("Cancelled while ComfyUI submission was unknown; no remote job was cancelled")
            raise InterruptedError("H3 generation cancelled")
        progress("H3 rendering · " + state.get("prompt_id", "finding original submission")[:13])
        try:
            state = generation.follow(attempt, seconds=2)
        except (OSError, ValueError) as error:
            raise PendingSubmission("Lost the original ComfyUI connection; reconcile before retrying") from error
        if not state.get("prompt_id") or state["status"] == "generated":
            if not (raw_dir / "raw.json").exists():
                raise PendingSubmission("Original task has no verified lossless output yet")
    manifest = read_json(raw_dir / "raw.json")
    if not manifest.get("generation_complete") or len(manifest["frames"]) != spec["settings"]["frames"]:
        raise ValueError("H3 lossless output has the wrong frame count")
    try:
        state = generation.follow(attempt, seconds=6)
    except OSError:
        pass  # Verified completed frame receipt remains portable after shutdown.
    target = attempt / "raw-source"
    if (target / "source.json").is_file():
        from .pixels import verified
        source = read_json(target / "source.json")
        verified(root, source["frames"])
    else:
        if target.exists():
            # An interrupted local copy is not an upstream generation retry.
            target.rename(attempt / ("interrupted-copy-" + uuid.uuid4().hex[:8]))
        source = ingest(root, target, [core.contained(raw_dir, row["path"]) for row in manifest["frames"]],
                        label=spec["label"], direction=spec["direction"], mode="toonout", fps=str(manifest["fps"]),
                        expected=[row["sha256"] for row in manifest["frames"]], provenance=dict(provider="minimax-h3",
                        master=spec["master"], background=state["background"], prompt_id=state.get("prompt_id"),
                        workflow=relative(root, attempt / "workflow.json"), api_graph_sha256=state["graph_sha256"]))
    return source
