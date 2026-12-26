"""Private loopback ComfyUI lifecycle and lossless H3 submission recovery."""
from contextlib import nullcontext
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time
import uuid
import urllib.error
from urllib.parse import quote

import yaml

from .. import core, generation, prompts, setup, workflow
from ..motion_ref import graphs as motion_graphs, timeline
from . import install
from .install import read_json
from .messages import Notice, Progress
from .pixels import read_png, relative, ingest
from .runtime_location import RuntimeLocations
from .aw import chroma

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LEGACY_CONNECT_LIMIT = 2.5
CANVAS_SIZES = (256, 384, 512, 640, 768, 896, 1024)
FRAME_COUNTS = tuple(range(22, 261, 17))
# Names from the pinned ComfyUI KSamplerSelect/BasicScheduler schemas.
SAMPLERS = (
    "res_multistep", "euler", "euler_cfg_pp", "euler_ancestral", "euler_ancestral_cfg_pp", "heun", "heunpp2",
    "exp_heun_2_x0", "exp_heun_2_x0_sde", "dpm_2", "dpm_2_ancestral", "lms", "dpm_fast", "dpm_adaptive",
    "dpmpp_2s_ancestral", "dpmpp_2s_ancestral_cfg_pp", "dpmpp_sde", "dpmpp_sde_gpu", "dpmpp_2m", "dpmpp_2m_cfg_pp",
    "dpmpp_2m_sde", "dpmpp_2m_sde_gpu", "dpmpp_2m_sde_heun", "dpmpp_2m_sde_heun_gpu", "dpmpp_3m_sde",
    "dpmpp_3m_sde_gpu", "ddpm", "lcm", "ipndm", "ipndm_v", "deis", "cfgpp_ud10_ab", "res_multistep_cfg_pp",
    "res_multistep_ancestral", "res_multistep_ancestral_cfg_pp", "gradient_estimation", "gradient_estimation_cfg_pp",
    "er_sde", "seeds_2", "seeds_3", "sa_solver", "sa_solver_pece", "ddim", "uni_pc", "uni_pc_bh2",
)
SCHEDULERS = ("simple", "sgm_uniform", "karras", "exponential", "ddim_uniform", "beta", "normal", "linear_quadratic", "kl_optimal")
DIRECTIONS = {
    "N": "directly away from camera, back view facing screen up", "NE": "rear three-quarter, facing screen up-right",
    "E": "profile facing screen right", "SE": "front three-quarter, facing screen down-right",
    "S": "directly toward the camera, front view facing screen down", "SW": "front three-quarter, facing screen down-left",
    "W": "profile facing screen left", "NW": "rear three-quarter, facing screen up-left",
}
ACTIONS = prompts.ACTION_LABELS


class PendingSubmission(RuntimeError):
    """Never resubmit automatically when the first outcome is not provable."""


def env_for(home, source=None):
    """The environment of a GPU runtime process. `source` puts Rift Frame's own code on its path; ComfyUI never gets it."""
    env = os.environ.copy()
    for k in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "CONDA_PREFIX", "VIRTUAL_ENV"):
        env.pop(k, None)
    if source:
        env["PYTHONPATH"] = str(source)
    return dict(env, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME=str(home / "hf-cache"),
                PYTHONNOUSERSITE="1", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
                NO_PROXY="localhost,127.0.0.1,::1", no_proxy="localhost,127.0.0.1,::1")


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def identity(state):
    try:
        details = generation.request(state["url"], "/h3-studio/identity", timeout=1)
        return details if details.get("instance") == state["instance"] else None
    except (OSError, ValueError):
        return None


def identify(state):
    return identity(state) is not None


def confirmed_stopped(state, *, timeout=LEGACY_CONNECT_LIMIT):
    try:
        live = generation.request(state["url"], "/h3-studio/identity", timeout=timeout)
        return isinstance(live, dict) and bool(live.get("instance")) and live["instance"] != state["instance"]
    except (OSError, ValueError) as error:
        reason = error.reason if isinstance(error, urllib.error.URLError) else error
        # CPython can preserve Winsock's refusal code as a plain OSError.
        # A timeout or reset is not proof that the listener stopped.
        winsock_refused = 10061
        return isinstance(reason, ConnectionRefusedError) or (
            isinstance(reason, OSError) and (
                reason.errno in (errno.ECONNREFUSED, winsock_refused)
                or getattr(reason, "winerror", None) == winsock_refused))


class Runtime:
    def __init__(self, home, source, models, pack, *, checkout=None, override=None):
        self.home, self.source = Path(home), Path(source)
        self.models = models
        self.locations = RuntimeLocations(pack, checkout, override)
        self.process = None
        self.instance = None
        self.starting_instance = None
        self.exit_revision = 0
        self.state_file = self.home / "comfy-active.json"
        state = self.state()
        if state and self.owns(state):
            self.reconcile_mode(state)

    def layout(self):
        found = self.locations.locate()
        if not found or not found.layout:
            raise Notice("error.runtimeRequired", "Choose or install a local H3 CUDA runtime in Settings")
        return found.layout

    def available(self):
        found = self.locations.locate()
        return bool(found and found.layout)

    def running(self):
        process = self.process
        return process is not None and process.poll() is None

    def state(self):
        return read_json(self.state_file) if self.state_file.exists() else None

    def owns(self, state):
        instance = state.get("instance", "")
        return (isinstance(instance, str) and re.fullmatch(r"[0-9a-f]{32}", instance)
                and Path(state.get("base", "")).resolve() == self.home / "comfy" / instance
                and re.fullmatch(r"http://127\.0\.0\.1:[1-9][0-9]{0,4}", state.get("url", "")))

    def native_active(self):
        state = self.state()
        if (state and state.get("instance") == self.instance and self.process is not None
                and self.process.poll() is not None):
            self.clear_native(state)
            return False
        return bool(state and state.get("native_open"))

    def reconcile_mode(self, state):
        live = identity(state)
        if live and live.get("mode") in ("studio", "native"):
            active = live["mode"] == "native"
            if state.get("native_open") != active:
                state["native_open"] = active
                core.write_json(self.state_file, state)
        elif not live and state.get("native_open"):
            self.clear_native(state)
        return live

    def clear_native(self, state, *, verified_stopped=False):
        current = self.state()
        if (current and current.get("instance") == state.get("instance") and
                (current.get("native_open") or (verified_stopped and current.get("legacy_shutdown_failed")))):
            current["native_open"] = False
            if verified_stopped:
                current["legacy_shutdown_failed"] = False
            core.write_json(self.state_file, current)

    def switch(self, desired, state=None):
        state = state or self.state()
        if not state or not self.owns(state) or not identify(state):
            if state and self.owns(state):
                self.clear_native(state)
            return
        try:
            result = generation.request(state["url"], "/h3-studio/mode", {"key": state["key"], "mode": desired})
        except urllib.error.HTTPError as error:
            if error.code == 409:
                raise ValueError("Wait for the native ComfyUI queue to finish first") from error
            raise
        state["native_open"] = result["mode"] == "native"
        core.write_json(self.state_file, state)

    def ensure(self, *, cancelled=lambda: False, cpu=False):
        if cancelled():
            raise InterruptedError("Runtime start cancelled")
        layout = self.layout()
        layout_record = layout.record()
        refs = {} if cpu else self.models.paths()
        # Optional weights only extend what ComfyUI can load; the base H3 set stays required.
        optional = {} if cpu else self.models.optional_paths()
        refs = {**refs, **{key: {k: v for k, v in row.items() if k != "subdir"} for key, row in optional.items()}}
        state = self.state()
        if state and self.owns(state) and self.reconcile_mode(state):
            if (state["instance"] != self.instance or state["refs"] != refs or state["cpu"] != cpu
                    or state.get("layout") != layout_record):
                if not self.close():
                    raise ValueError("Wait for the existing native queue before changing the H3 setup")
            else:
                return state
        if self.process and self.process.poll() is None:
            raise ValueError("A previous Studio runtime is still starting or stopping")
        instance = uuid.uuid4().hex
        key = uuid.uuid4().hex + uuid.uuid4().hex
        base = self.home / "comfy" / instance
        folders = {name: base / name for name in ("input", "output", "temp", "user", "data")}
        for folder in folders.values():
            folder.mkdir(parents=True)
        setup.write_nodes(folders["data"] / "custom_nodes/RiftFrame")
        model_paths = {m["id"]: {m["subdir"]: str(Path(refs[m["id"]]["path"]).parent)}
                       for m in setup.models() if m["id"] in refs and m["subdir"] != "toonout"}
        model_paths.update({key: {row["subdir"]: str(Path(row["path"]).parent)} for key, row in optional.items()})
        (base / "models.yaml").write_text(yaml.safe_dump(model_paths, allow_unicode=True), encoding="utf-8")
        port = available_port()
        arguments = [str(layout.python), str(layout.comfy / "main.py"), "--listen", "127.0.0.1", "--port", str(port),
                     "--base-directory", str(folders["data"]), "--input-directory", str(folders["input"]),
                     "--output-directory", str(folders["output"]), "--user-directory", str(folders["user"]),
                     "--temp-directory", str(folders["temp"]), "--extra-model-paths-config", str(base / "models.yaml"),
                     "--disable-auto-launch", "--disable-api-nodes", "--disable-all-custom-nodes",
                     "--whitelist-custom-nodes", "RiftFrame", "--preview-method", "none"]
        arguments.extend(["--cpu"] if cpu else ["--lowvram", "--reserve-vram", "1", "--fast-disk",
                                               "--disable-pinned-memory", "--cache-none"])
        if cancelled():
            raise InterruptedError("Runtime start cancelled")
        self.starting_instance = instance
        try:
            with (base / "comfy.log").open("ab") as log:
                process = subprocess.Popen(arguments, cwd=base, env=dict(env_for(self.home),
                                           RIFT_FRAME_RUNTIME_INSTANCE=instance, RIFT_FRAME_RUNTIME_KEY=key), stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT, creationflags=FLAGS)
            self.process = process
            self.instance = instance
            state = dict(instance=instance, url=f"http://127.0.0.1:{port}", base=str(base), refs=refs, cpu=cpu, key=key,
                         layout=layout_record, native_open=False)
            core.write_json(self.state_file, state)
            deadline = time.monotonic() + 90
            while process.poll() is None and time.monotonic() < deadline:
                if cancelled():
                    raise InterruptedError("Runtime start cancelled")
                if identify(state):
                    node = "MiniMaxH3ReferenceToVideo"
                    if node not in generation.request(state["url"], f"/object_info/{node}", timeout=5):
                        raise ValueError(f"The local ComfyUI runtime is missing {node}. See {base / 'comfy.log'}")
                    return state
                time.sleep(.4)
            raise ValueError(f"ComfyUI did not start. Check the NVIDIA driver and the log at {base / 'comfy.log'}")
        except (OSError, ValueError):
            self.close(startup=True)
            raise
        finally:
            self.starting_instance = None

    def native(self, graph_path=None, *, cancelled=lambda: False):
        state = self.ensure(cancelled=cancelled)
        if graph_path:
            path = Path(graph_path)
            dest = Path(state["base"]) / "user/default/workflows" / f"studio-{path.parent.name}.json"
            core.write_json(dest, read_json(path))
        self.switch("native", state)
        return state["url"]

    def exit_admission(self, pending):
        state = self.state()
        if not state or not self.owns(state) or not isinstance(state.get("key"), str):
            return False
        current = state["instance"] == self.instance
        if current and self.starting_instance == self.instance:
            # No native workspace or Studio submission is admitted before startup finishes.
            return False
        live = current and self.running()
        if not live and (current or not identify(state)):
            return False
        try:
            self.exit_revision += 1
            result = generation.request(state["url"], "/h3-studio/exit-admission",
                                        {"key": state["key"], "pending": pending, "revision": self.exit_revision}, timeout=.7)
            return result.get("busy") is not False
        except urllib.error.HTTPError as error:
            # An older Studio instance has no barrier protocol. Never adopt
            # that process into the new session or signal it using a saved PID.
            if error.code == 404 and pending:
                try:
                    queue = generation.request(state["url"], "/queue", timeout=.4)
                    return bool(queue.get("queue_running") or queue.get("queue_pending"))
                except (OSError, ValueError):
                    pass
            return pending
        except (OSError, ValueError):
            return pending

    def stop_legacy_jobs(self, state):
        """A 409 from the old authenticated shutdown handler proves ownership.

        Use the pinned ComfyUI queue endpoints only in that instance. Never
        recover a process handle from an old PID, port or executable name.
        """
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            if not identify(state):
                return False
            try:
                generation.request(state["url"], "/queue", {"clear": True}, timeout=.4, allow_empty=True)
                generation.request(state["url"], "/interrupt", {}, timeout=.4, allow_empty=True)
                generation.request(state["url"], "/h3-studio/shutdown", {"key": state["key"]}, timeout=.4)
                return True
            except urllib.error.HTTPError as error:
                if error.code != 409:
                    return False
            except (OSError, ValueError):
                return False
            time.sleep(.15)
        return False

    def record_legacy_shutdown(self, state, failed):
        current = self.state()
        if current and current.get("instance") == state.get("instance"):
            current["legacy_shutdown_failed"] = failed
            core.write_json(self.state_file, current)

    def legacy_shutdown_failed(self):
        state = self.state()
        return bool(state and state.get("legacy_shutdown_failed"))

    def close(self, *, startup=False, studio_exit=False, legacy_confirmed=False):
        proc = self.process
        state = self.state()
        owned = state and self.owns(state) and "key" in state
        current = owned and state["instance"] == self.instance
        stopped_legacy = False
        if not startup and owned and (current if studio_exit and proc else identify(state)):
            try:
                generation.request(state["url"], "/h3-studio/shutdown",
                                   {"key": state["key"], "studio_exit": studio_exit and bool(current)},
                                   timeout=.7 if studio_exit else 2)
            except urllib.error.HTTPError as error:
                if error.code == 409:
                    if studio_exit and not proc and legacy_confirmed:
                        if not self.stop_legacy_jobs(state):
                            self.record_legacy_shutdown(state, True)
                            return False
                    elif not (studio_exit and current and proc):
                        if studio_exit and not proc:
                            self.record_legacy_shutdown(state, True)
                        return False
                elif not (studio_exit and current and proc):
                    if studio_exit and not proc:
                        self.record_legacy_shutdown(state, True)
                        return False
                    raise
            except (OSError, ValueError):
                if not (studio_exit and current and proc):
                    if studio_exit and not proc:
                        self.record_legacy_shutdown(state, True)
                        return False
                    raise
            if proc and proc.poll() is None:
                try:
                    proc.wait(timeout=.75 if studio_exit else 7)
                except subprocess.TimeoutExpired:
                    pass
            elif not proc:
                # Winsock can delay a localhost refusal beyond the short
                # identity probes. Allow a bounded connection attempt before
                # treating the previous instance as unverified.
                deadline = time.monotonic() + (4 if studio_exit else 7)
                while (remaining := deadline - time.monotonic()) > 0:
                    if confirmed_stopped(state, timeout=min(LEGACY_CONNECT_LIMIT, remaining)):
                        stopped_legacy = True
                        break
                    time.sleep(max(0, min(.15, deadline - time.monotonic())))
                if not stopped_legacy:
                    if studio_exit:
                        self.record_legacy_shutdown(state, True)
                    return False
        elif not startup and not proc and owned and identify(state):
            return False
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5 if studio_exit else 12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
        self.process = None
        if owned:
            self.clear_native(state, verified_stopped=bool(current or stopped_legacy))
        return True


def action_settings(data):
    width, frames, steps = data.get("width", 768), data.get("frames", 56), data.get("steps", 40)
    height = data.get("height", width)
    if any(type(side) is not int or side not in CANVAS_SIZES for side in (width, height)):
        raise ValueError("Use a supported H3 width and height (256–1024 px)")
    if type(frames) is not int or frames not in FRAME_COUNTS:
        raise ValueError("H3 frame count must be 17k+5, from 22 to 260")
    if type(steps) is not int or not 1 <= steps <= 100:
        raise ValueError("H3 steps must be 1 to 100")
    fps, denoise = data.get("fps", 24.0), data.get("denoise", 1.0)
    if type(fps) not in (int, float) or not 1 <= fps <= 60:
        raise ValueError("Output FPS must be 1 to 60")
    if type(denoise) not in (int, float) or not 0 < denoise <= 1:
        raise ValueError("Denoise must be greater than 0 and at most 1")
    sampler, scheduler = data.get("sampler", "res_multistep"), data.get("scheduler", "simple")
    if sampler not in SAMPLERS or scheduler not in SCHEDULERS:
        raise ValueError("Choose a supported sampler and scheduler")
    limits = {"tile_size": (64, 32), "overlap": (0, 32), "temporal_size": (8, 4), "temporal_overlap": (4, 4)}
    decode = {k: data.get(k, default) for k, default in workflow.DECODE_DEFAULTS.items()}
    if any(type(decode[k]) is not int or not minimum <= decode[k] <= 4096 or decode[k] % step
           for k, (minimum, step) in limits.items()):
        raise ValueError("Use valid VAE tile distances in multiples of 32 px or 4 frames")
    if decode["overlap"] * 4 > decode["tile_size"] or decode["temporal_overlap"] * 2 > decode["temporal_size"]:
        raise ValueError("VAE overlap must fit within a quarter of the spatial tile and half of the temporal tile")
    flags = {k: data.get(k, default) for k, default in (("anchor_end", True), ("allow_upscale", True))}
    if any(type(v) is not bool for v in flags.values()):
        raise ValueError("Invalid H3 input processing option")
    return dict(width=width, height=height, frames=frames, steps=steps, fps=float(fps), mid_guide_frame=-1,
                sampler=sampler, scheduler=scheduler, denoise=float(denoise), **decode, **flags)


def generation_prompt(spec, background):
    if "final_prompt" in spec:
        return spec["final_prompt"]
    mode = spec.get("prompt_mode", "studio")
    if mode == "verbatim":
        prompt = spec["prompt"]
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("An original H3 prompt is required")
        return prompt
    if mode != "studio":
        raise ValueError("Unknown H3 prompt mode")
    settings = spec["settings"]
    return prompts.motion_prompt(spec["action"], spec["direction"], background, frames=settings["frames"],
                                 anchor_end=settings.get("anchor_end", True),
                                 with_identity=bool(spec.get("identity_reference")),
                                 notes=spec["prompt"])


def safe_background(master, *, prefer_green=False):
    palette = chroma.master_colors(master)
    choices = (("#ff00ff", [255, 0, 255]), ("#00ff00", [0, 255, 0]))
    for color, rgb in reversed(choices) if prefer_green else choices:
        try:
            chroma.validate_palette(palette, rgb)
            # The final contamination check is more sensitive than the basic
            # palette check. Neutral lets ToonOut preserve those shadow colors.
            if not chroma.key_pixels(palette, rgb, hue_degrees=35, saturation=.08).any():
                return color
        except chroma.ChromaError as error:
            if error.code != "background_palette_conflict":
                raise
    # AW's neural-only route is preferable to deleting intentional colors.
    return "#808080"


def cancel_prompt(service, state, raw):
    pid = state.get("prompt_id")
    if not pid or not identify(service):
        raise PendingSubmission("Original ComfyUI task is unknown; no other task was cancelled")
    try:
        deadline = time.monotonic() + 30
        acknowledged = False
        while time.monotonic() < deadline:
            if raw.is_file():
                return False  # The finished result won the race.
            if not acknowledged:
                ack = generation.request(service["url"], f"/api/jobs/{quote(pid, safe='')}/cancel", {}, timeout=2)
                acknowledged = ack.get("cancelled") is True
            q = generation.request(service["url"], "/queue", timeout=2)
            if not any(row[1] == pid for key in ("queue_running", "queue_pending") for row in q.get(key, [])):
                if not acknowledged and not raw.is_file():
                    raise PendingSubmission("Original task is absent without a cancellation acknowledgement")
                return not raw.is_file()
            time.sleep(.25)
    except (OSError, ValueError) as error:
        raise PendingSubmission("Cancellation was not confirmed. Check the original task before retrying.") from error
    raise PendingSubmission("ComfyUI has not confirmed cancellation of the original task")


def pose_rows(rows, frame_count):
    if not isinstance(rows, list) or len(rows) > 8:
        raise ValueError("Use at most eight pose guides")
    frames = [row["frame"] for row in rows]
    if any(type(i) is not int or not 0 < i < frame_count - 1 for i in frames) or len(set(frames)) != len(frames):
        raise ValueError("Pose guides require distinct internal frame indexes")
    return sorted(rows, key=lambda row: row["frame"])


def frozen_pose_name(frame):
    return f"poses/{frame:03d}.png"


def freeze_inputs(root, attempt, spec):
    """Copy every H3 input into the task folder and check it against the frozen request. Both engines use it."""
    master = core.contained(root, spec["master"]["path"])
    if core.digest(master) != spec["master"]["sha256"]:
        raise ValueError("Frozen H3 master has changed")
    # Chromakey choice is fixed before generation. Preserve even a small intended key-colored decoration.
    background = spec.get("background") or safe_background(read_png(master).convert("RGBA"))
    prompt = generation_prompt(spec, background)
    reference = spec.get("generation_reference", spec["master"])
    source = core.contained(root, reference["path"])
    frozen = source.read_bytes()
    if hashlib.sha256(frozen).hexdigest() != reference["sha256"]:
        raise ValueError("Frozen H3 generation reference has changed")
    core.replace_bytes(attempt / "prompt.txt", prompt.encode("utf-8"))
    core.replace_bytes(attempt / "master.png", frozen)
    upload = attempt / "master.png"
    layout = spec.get("reference_layout")
    if layout:
        from ..reference import frame_motion_reference
        with read_png(upload) as original:
            fitted = frame_motion_reference(original, tuple(layout["source_bounds"]), layout)
        upload = attempt / "direction-input.png"
        core.replace_bytes(upload, core.canonical_png(fitted))
    identity = spec.get("identity_reference")
    if identity:
        identity_bytes = core.contained(root, identity["path"]).read_bytes()
        if hashlib.sha256(identity_bytes).hexdigest() != identity["sha256"]:
            raise ValueError("Frozen H3 identity reference has changed")
        if identity["sha256"] == reference["sha256"]:
            raise ValueError("Use a distinct global design reference")
        core.replace_bytes(attempt / "identity.png", identity_bytes)
    poses = {}
    for row in pose_rows(spec.get("poses", []), spec["settings"]["frames"]):
        frame = row["frame"]
        path = core.contained(root, row["path"])
        if core.digest(path) != row["sha256"]:
            raise ValueError("Frozen H3 pose guide has changed")
        local = attempt / frozen_pose_name(frame)
        local.parent.mkdir(exist_ok=True)
        core.replace_bytes(local, path.read_bytes())
        poses[frame] = local
    control = spec.get("motion_control")
    if control:
        path = core.contained(root, control["poses"]["path"])
        if core.digest(path) != control["poses"]["sha256"]:
            raise ValueError("The frozen reference motion has changed")
        core.replace_bytes(attempt / "motion-poses.json", path.read_bytes())
    clip = spec.get("reference_video")
    if clip:
        path = core.contained(root, clip["path"])
        if core.digest(path) != clip["sha256"]:
            raise ValueError("The frozen reference video has changed")
        core.replace_bytes(attempt / ("reference-video" + path.suffix.lower()), path.read_bytes())
    return dict(background=background, prompt=prompt, reference=reference, layout=layout, upload=upload, poses=poses)


def motion_summary(spec):
    """What drove the motion, for labels and metadata; None for prompt-only takes."""
    if control := spec.get("motion_control"):
        return dict(kind="skeleton", reference_motion=control["reference_motion"], strength=control["strength"],
                    clean=control["slow"] == 2)
    if clip := spec.get("reference_video"):
        return dict(kind="video", reference_motion=clip["reference_motion"])
    return None


def ingest_raw(root, attempt, spec, raw_dir, state, *, workflow_file, extra=None, any_length=False):
    manifest = read_json(raw_dir / "raw.json")
    if not manifest.get("generation_complete") or (
            not any_length and len(manifest["frames"]) != spec["settings"]["frames"]):
        raise ValueError("H3 lossless output has the wrong frame count")
    rows = manifest["frames"]
    if (spec.get("motion_control") or {}).get("slow") == 2:
        # Rendered at half speed against a 2x skeleton; every second frame is the real-speed motion.
        rows = rows[::2]
    summary = motion_summary(spec)
    target = attempt / "raw-source"
    if (target / "source.json").is_file():
        from .pixels import verified
        source = read_json(target / "source.json")
        verified(root, source["frames"])
        return source
    if target.exists():
        # An interrupted local copy is not an upstream generation retry.
        target.rename(attempt / ("interrupted-copy-" + uuid.uuid4().hex[:8]))
    return ingest(root, target, [core.contained(raw_dir, row["path"]) for row in rows],
                  label=spec["label"], direction=spec["direction"], mode="toonout", fps=str(manifest["fps"]),
                  expected=[row["sha256"] for row in rows], provenance=dict(provider="minimax-h3",
                  master=spec["master"], generation_reference_sha256=state["master_sha256"],
                  background=state["background"], prompt_id=state.get("prompt_id"), action=spec["action"],
                  **{key: spec[key] for key in ("action_id", "name", "loop") if key in spec},
                  workflow=relative(root, workflow_file), api_graph_sha256=state["graph_sha256"],
                  **({"identity_reference_sha256": state["identity_reference_sha256"]}
                     if "identity_reference_sha256" in state else {}),
                  **({"motion_source": summary} if summary else {}), **(extra or {})))


def equivalent_graph(attempt, spec, frozen):
    """The same take as a ComfyUI graph keeps "Open in ComfyUI" working; it gets its images when opened."""
    core.write_json(attempt / "workflow.api.json", workflow.graph(
        "master.png", attempt.name, spec["settings"], frozen["prompt"], int(spec["seed"]),
        poses={frame: local.name for frame, local in frozen["poses"].items()}, background=frozen["background"],
        identity_reference="identity.png" if spec.get("identity_reference") else None))


def tela_request(attempt, spec, frozen, pack, choice, models):
    """The tela render for this frozen task. Its keyframes and references match workflow.graph()."""
    from . import tela
    from ..reference import prepare_reference
    settings = spec["settings"]
    # The skeleton and reference-video inputs exist only in the ComfyUI graph.
    blocked = tela.unsupported(settings) or next(
        (key for key in ("motion_control", "reference_video") if spec.get(key)), None)
    if blocked:
        raise Notice("h3.telaUnsupported", f"tela cannot run this H3 setting ({blocked}); switch the engine to ComfyUI",
                     {"setting": blocked})
    width, height = settings["width"], settings["height"]
    prepared = prepare_reference(read_png(frozen["upload"]), frozen["background"], width, height,
                                 allow_upscale=settings.get("allow_upscale", True))
    keyframe = attempt / "tela-reference.png"
    prepared.save(keyframe)  # opaque RGB, the picture ComfyUI hands to the H3 nodes
    anchor_end = settings.get("anchor_end", True)
    sheets, pins = [], []
    if spec.get("identity_reference"):
        # Like MiniMaxH3ReferenceToVideo without a VAE: both pictures reach only the prompt encoder.
        sheets = [str(keyframe), str(attempt / "identity.png")]
    prompt_refs = len(sheets)
    for frame, local in sorted(frozen["poses"].items()):
        pose = prepare_reference(read_png(local), frozen["background"], width, height,
                                 allow_upscale=settings.get("allow_upscale", True))
        path = attempt / f"tela-pose-{frame:03d}.png"
        pose.save(path)
        sheets.append(str(path))
        pins.append(frame)
    if pins:
        pins = ["none"] * prompt_refs + pins
    budget = choice["vram_budget"]
    rows = tela.options({key: models[key]["path"] for key in models}, settings, pack.location(),
                        first=str(keyframe), last=str(keyframe) if anchor_end else None, prompt_refs=prompt_refs,
                        pins=pins, vram_budget=None if budget == "auto" else budget, spark=choice.get("spark", False))
    tools = pack.tools_dir()
    return dict(engine_root=str(pack.location()), engine_version=pack.version, options=rows, prompt=frozen["prompt"],
                tools=str(tools) if tools else None,
                seed=int(spec["seed"]), width=width, height=height, frames=settings["frames"], fps=settings["fps"],
                sheets=sheets, target=str(attempt / "tela"),
                host_ram_mb=install.RAM_BUDGETS.get(choice.get("ram_budget", "auto")) or tela.auto_host_ram(tela.total_ram_mib()))


def h3_tela(pack, choice, models, root, attempt, spec, *, cancelled, progress, closing=lambda: False):
    """Render with tela in a child process. Nothing outlives Studio, so an unsealed output is a lost render."""
    job = attempt / "job.json"
    raw_dir = attempt / "tela"
    state = read_json(job) if job.exists() else None
    if state and state.get("engine") == "tela" and (raw_dir / "raw.json").is_file():
        return ingest_raw(root, attempt, spec, raw_dir, state, workflow_file=attempt / "tela-request.json",
                          extra=dict(engine="tela", engine_version=state.get("engine_version")))
    if state and state.get("submission_attempts"):
        raise ValueError("The previous tela render stopped before its frames were sealed. Retry to render again.")
    frozen = freeze_inputs(root, attempt, spec)
    request = tela_request(attempt, spec, frozen, pack, choice, models)
    core.write_json(attempt / "tela-request.json", request)
    equivalent_graph(attempt, spec, frozen)
    state = dict(run_id=attempt.name, engine="tela", engine_version=pack.version, status="prepared",
                 submission_attempts=1, background=frozen["background"],
                 master_sha256=frozen["reference"]["sha256"], approved_master_sha256=spec["master"]["sha256"],
                 prompt_sha256=core.digest(attempt / "prompt.txt"), graph_sha256=core.digest(attempt / "tela-request.json"))
    if spec.get("identity_reference"):
        state["identity_reference_sha256"] = spec["identity_reference"]["sha256"]
    if frozen["layout"]:
        state["direction_input_sha256"] = core.digest(frozen["upload"])
        state["reference_layout"] = frozen["layout"]
    core.write_json(job, state)
    if cancelled():
        raise InterruptedError("H3 generation cancelled before submission")
    import sys
    log = attempt / "tela.log"
    arguments = [sys.executable, "-m", "rift_frame.studio.tela_worker", str(attempt / "tela-request.json")]
    env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(Path(__file__).resolve().parents[2]))
    if request.get("host_ram_mb"):
        # tela sizes its host weight heap from this; the rest streams from the checkpoint file.
        env["H3_HOST_RAM_MB"] = str(request["host_ram_mb"])
    steps = spec["settings"]["steps"]
    error = None
    with log.open("ab") as stderr:
        proc = subprocess.Popen(arguments, cwd=attempt, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=stderr, creationflags=FLAGS)
        reader = _LineReader(proc.stdout)
        try:
            while proc.poll() is None or reader.pending():
                if cancelled() or closing():
                    proc.terminate()
                    proc.wait(timeout=20)
                    raise InterruptedError("H3 generation cancelled")
                for event in reader.take():
                    with log.open("a", encoding="utf-8") as text:
                        text.write(json.dumps(event) + "\n")
                    if event.get("stage") == "error":
                        error = event.get("message")
                    elif event.get("stage") == "step":
                        done = event.get("step", 0) + 1
                        progress(Progress("progress.telaStep", f"H3 rendering (tela) · step {done}/{steps}",
                                          {"step": done, "steps": steps}))
                    elif event.get("stage") in ("encode", "decode"):
                        progress(Progress(f"progress.tela{event['stage'].title()}", f"H3 {event['stage']} (tela)", {}))
                time.sleep(.25)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    if proc.returncode or not (raw_dir / "raw.json").is_file():
        state["status"] = "failed"
        core.write_json(job, state)
        detail = error or f"exit {proc.returncode}; see tela.log"
        from . import tela
        short = tela.HOST_RAM_SHORT.search(detail)
        if short:
            # Memory ran out before tela could start; say so in words and name the one setting that helps.
            limited = request.get("host_ram_mb") == tela.SMALL_RAM_BUDGET_MB
            # Under a memory limit tela may count the limit as the machine's total; say what the computer has.
            physical = tela.total_ram_mib()
            total = f"{physical / 1024:.2f}" if physical else short.group(2)
            fix = (", or use a shorter clip or a lower resolution" if limited
                   else ", or set the memory limit to 8 GB (`rift-frame engine set --ram 8gb`)")
            raise Notice("h3.telaMemoryLimited" if limited else "h3.telaMemory",
                         f"tela ran out of free memory ({short.group(1)} of {total} GiB free). Close programs that "
                         f"use a lot of memory{fix}, then try again. tela said: {detail}",
                         {"available": short.group(1), "total": total})
        if pack.beta is True:
            raise Notice("h3.telaBeta", "tela could not render H3 on this RTX 20-series card: " + detail, {"detail": detail})
        raise ValueError("tela could not render H3: " + detail)
    state["status"] = "generated"
    core.write_json(job, state)
    return ingest_raw(root, attempt, spec, raw_dir, state, workflow_file=attempt / "tela-request.json",
                      extra=dict(engine="tela", engine_version=pack.version))


def h3_api(pack, provider, keys, root, attempt, spec, *, cancelled, progress, closing=lambda: False, send_gate=nullcontext):
    """Render with a hosted H3 service. The request is sent once; a restarted task only asks for its result."""
    from . import h3_api as api
    from ..reference import prepare_reference
    job, target, request_file = attempt / "job.json", attempt / "api", attempt / "api-request.json"
    state = read_json(job) if job.exists() else None
    provider = state["provider"] if state else provider
    service, key = api.PROVIDERS[provider], keys.get(provider)

    def save():
        core.write_json(job, state)

    def stopped():
        if closing():
            if state["submission_attempts"]:
                raise PendingSubmission("Studio exited while the H3 service was working. Check the task before retrying.")
            raise InterruptedError("Studio exited before the take was sent")
        if cancelled():
            # Neither service can take a running task back, so it may still be charged.
            raise InterruptedError("Stopped waiting; the H3 service may still finish and charge this task")

    def finished():
        """The service is done with the picture; a failed removal is retried when the task is checked again."""
        try:
            service.clean(key, state)
        except (*api.NETWORK, ValueError) as error:
            state["cleanup_error"] = str(error)[:300]
        save()

    def result():
        return ingest_raw(root, attempt, spec, target, state, workflow_file=request_file, any_length=True,
                          extra=dict(engine="api", engine_version=service.model, api_provider=provider))

    if (target / "raw.json").is_file():
        return result()
    if not key:
        raise (PendingSubmission if state and state.get("submission_attempts") else ValueError)(
            "The API key for this H3 service is missing; enter it in Settings")
    if not (state and state.get("submission_attempts")):
        blocked = api.unsupported(provider, spec)
        if blocked:
            raise Notice("h3.apiUnsupported", f"This H3 service cannot use {blocked}", {"setting": blocked})
        api.tools(pack)  # before paying for a video that could not be read
        if state:
            finished()  # Studio stopped before sending; take back a picture it had already published
        frozen = freeze_inputs(root, attempt, spec)
        settings = spec["settings"]
        seconds = api.seconds_for(provider, settings["frames"])
        prompt = api.timed_prompt(frozen["prompt"], settings["frames"], seconds)
        if service.prompt_limit and len(prompt) > service.prompt_limit:
            raise Notice("api.promptTooLong", f"This H3 service takes at most {service.prompt_limit} characters",
                         {"limit": service.prompt_limit, "count": len(prompt)})
        prepared = prepare_reference(read_png(frozen["upload"]), frozen["background"], settings["width"],
                                     settings["height"], allow_upscale=settings.get("allow_upscale", True))
        prepared.save(attempt / "api-reference.png")
        png = (attempt / "api-reference.png").read_bytes()
        core.replace_bytes(attempt / "prompt.txt", prompt.encode("utf-8"))
        equivalent_graph(attempt, spec, frozen)
        state = dict(run_id=attempt.name, engine="api", provider=provider, model=service.model, status="prepared",
                     submission_attempts=0, seconds=seconds, background=frozen["background"],
                     master_sha256=frozen["reference"]["sha256"], approved_master_sha256=spec["master"]["sha256"],
                     prompt_sha256=core.digest(attempt / "prompt.txt"))
        if frozen["layout"]:
            state["direction_input_sha256"] = core.digest(frozen["upload"])
            state["reference_layout"] = frozen["layout"]
        save()
        progress(Progress("progress.apiSend", "Sending the take to the H3 service", {}))
        try:
            stopped()
            body = service.body(settings, prompt, seconds, int(spec["seed"]), service.picture(key, png, state, save))
            core.write_json(request_file, api.request_record(body, png))
            state["graph_sha256"] = core.digest(request_file)
            with send_gate():
                stopped()
                state.update(submission_attempts=1, status="submitted")
                save()
                state["task_id"] = service.submit(key, body)
        except api.Refused as error:
            if state["submission_attempts"] and isinstance(error.status, int) and error.status >= 500:
                raise PendingSubmission(f"The H3 service failed while taking the task ({error}). "
                                        "Check your account there before retrying.") from error
            state.update(status="rejected", error=str(error))
            finished()
            raise Notice("api.rejected", f"The H3 service refused the task: {error}", {"reason": str(error)}) from error
        except (InterruptedError, PendingSubmission):
            finished()  # stopped before anything was sent
            raise
        except (*api.NETWORK, ValueError) as error:
            if not state["submission_attempts"]:
                finished()
                raise Notice("api.unreachable", f"Could not reach the H3 service: {error}",
                             {"reason": str(error)[:300]}) from error
            raise PendingSubmission("The H3 service did not confirm the task. Check your account there before "
                                    "retrying; it may have been charged.") from error
        if not isinstance(state["task_id"], str) or not state["task_id"]:
            state["task_id"] = None
            save()
            raise PendingSubmission("The H3 service took the task without naming it. Check your account there.")
        save()
    elif not state.get("task_id"):
        raise PendingSubmission("The H3 service never confirmed this task. Check your account there before retrying.")
    target.mkdir(exist_ok=True)
    video = target / "video.mp4"
    if not video.is_file():
        try:
            failure = api.follow(service, key, state, video, stopped=stopped, progress=progress, unknown=PendingSubmission)
        except InterruptedError:
            finished()
            raise
        state.update(status="failed" if failure else "generated", **({"error": failure} if failure else {}))
        finished()
        if failure:
            raise Notice("api.failed", f"The H3 service could not render the take: {failure}", {"reason": failure})
    progress(Progress("progress.apiDecode", "Reading the frames of the H3 video", {}))
    api.decode(pack, video, target)
    return result()


class _LineReader:
    """Collect JSON lines from the child without blocking the cancel checks."""

    def __init__(self, stream):
        import threading
        self.lines, self.lock = [], threading.Lock()
        self.thread = threading.Thread(target=self.read, args=(stream,), daemon=True)
        self.thread.start()

    def read(self, stream):
        for raw in stream:
            try:
                event = json.loads(raw)
            except ValueError:
                event = {"stage": "log", "text": raw.decode("utf-8", "replace").rstrip()}
            with self.lock:
                self.lines.append(event)

    def take(self):
        with self.lock:
            lines, self.lines = self.lines, []
        return lines

    def pending(self):
        with self.lock:
            return bool(self.lines) or self.thread.is_alive()


def run_motion_graph(service, run_id, graph, *, cancelled, limit=30 * 60):
    """Run a pose-reading graph in the Studio-owned ComfyUI and return its output folder."""
    out = Path(service["base"]) / "output/rift-frame-motion" / run_id
    response = generation.request(service["url"], "/prompt", dict(prompt=graph, client_id=uuid.uuid4().hex),
                                  headers={"X-H3-Studio-Key": service["key"]})
    if response.get("node_errors") or "prompt_id" not in response:
        raise ValueError("ComfyUI rejected the pose reading: " + json.dumps(response)[:600])
    pid, deadline = response["prompt_id"], time.monotonic() + limit
    while not (out / "done.json").is_file():
        if cancelled():
            generation.request(service["url"], "/interrupt", {}, headers={"X-H3-Studio-Key": service["key"]},
                               allow_empty=True)
            raise InterruptedError("Reading poses cancelled")
        if time.monotonic() > deadline:
            raise TimeoutError("Reading poses exceeded its time limit")
        status = generation.request(service["url"], f"/history/{pid}").get(pid, {}).get("status", {})
        if status.get("status_str") == "error":
            messages = [m[1].get("exception_message", "") for m in status.get("messages", [])
                        if isinstance(m, list) and len(m) > 1 and isinstance(m[1], dict)]
            raise ValueError("Reading poses failed in ComfyUI: " + (" ".join(messages) or "see the runtime log")[:600])
        time.sleep(1.5)
    # The pose models would otherwise stay in VRAM next to H3; on 12 GB a long skeleton take then runs out of memory.
    generation.request(service["url"], "/free", {"unload_models": True, "free_memory": True},
                       headers={"X-H3-Studio-Key": service["key"]}, allow_empty=True)
    return out


def build_control(service, attempt, spec, frozen, run_id, cancelled):
    """Read the character's own skeleton from the exact first frame H3 gets, and fit the clip onto it."""
    from ..reference import prepare_reference
    from ..motion_ref import fit
    settings, control = spec["settings"], spec["motion_control"]
    with read_png(frozen["upload"]) as image:
        canvas = prepare_reference(image, frozen["background"], settings["width"], settings["height"],
                                   allow_upscale=settings.get("allow_upscale", True))
    still = f"{run_id}-still"
    canvas.save(Path(service["base"]) / "input" / f"{still}.png")
    out = run_motion_graph(service, still, motion_graphs.still(f"{still}.png", still, [0, 0, canvas.width, canvas.height]),
                           cancelled=cancelled)
    reference = read_json(out / "raw.json")[0]
    core.write_json(attempt / "character-pose.json", reference)
    try:
        poses = fit.fit(read_json(attempt / "motion-poses.json"), reference, control["fit"], face=control["face"])
    except ValueError as error:
        raise Notice("motionRef.fitFailed", str(error)) from error
    core.write_json(attempt / "motion-control.json", {"poses": fit.timed(poses, settings["frames"], control["slow"]),
                                                      "face": control["face"]})
    name = f"{run_id}-motion-control.json"
    shutil.copyfile(attempt / "motion-control.json", Path(service["base"]) / "input" / name)
    return name


def reference_video_graph(runtime, attempt, service, run_id, graph, clip, tools, cancelled):
    files = runtime.models.optional_paths()
    if "singularity_h3_ref2va_v1_3_int8" not in files:
        raise Notice("motionRef.videoModelMissing", "Choose the reference video model in Settings first")
    lora = files.get("minimax_h3_ref2v_turbo_4step_v0_1") if clip.get("turbo", True) else None
    local = next(attempt.glob("reference-video.*"))
    sampled = timeline.prepare(local, Path(service["base"]) / "input", f"{run_id}-reference", clip["start"], clip["end"],
                               clip["speed"], tools=tools(), cancelled=cancelled)
    return motion_graphs.attach_reference_video(
        graph, sampled, unet=Path(files["singularity_h3_ref2va_v1_3_int8"]["path"]).name,
        lora=Path(lora["path"]).name if lora else None)


STEP_BAR = re.compile(rb"(\d+)/(\d+) \[")


def sampled_step(console, since, steps):
    """The latest sampling step ComfyUI printed after byte `since` of its console log: its progress bar ends a line
    with "18/40 [". Other bars (pose reading, decoding) have other totals and are skipped."""
    try:
        with console.open("rb") as stream:
            size = stream.seek(0, 2)
            stream.seek(max(since, size - 65536))
            tail = stream.read()
    except OSError:
        return None
    found = [int(done) for done, total in STEP_BAR.findall(tail) if int(total) == steps and int(done) <= steps]
    return found[-1] if found else None


def h3(runtime, root, attempt, spec, *, cancelled, progress, closing=lambda: False, send_gate=None, tools=None):
    """`tools` returns the ffprobe and ffmpeg paths; only a reference video needs them."""
    job = attempt / "job.json"
    state = read_json(job) if job.exists() else None
    if state and state.get("submission_attempts"):
        service = state["service"]
        if not runtime.owns(service) or state["run_id"] != attempt.name:
            raise PendingSubmission("This task was sent by another Studio runtime or a release before the rename. "
                                    "Abandon it, then retry with the same settings.")
        # Completed sealed frames are recoverable even after the owned runtime exited.
        raw = Path(service["base"]) / "output/rift-frame" / state["run_id"] / "raw.json"
        if not (raw.is_file() or identify(service)):
            raise PendingSubmission("Cannot find the original ComfyUI instance. Previous submission not repeated.")
    else:
        service = runtime.ensure(cancelled=cancelled)
        queue_state = generation.request(service["url"], "/queue")
        if any(queue_state.get(key) for key in ("queue_running", "queue_pending")):
            raise ValueError("Native ComfyUI is busy. Wait for its queue before dispatching Studio generation.")
        run_id = attempt.name
        frozen = freeze_inputs(root, attempt, spec)
        background, prompt, reference, layout = (frozen[k] for k in ("background", "prompt", "reference", "layout"))
        identity, upload = spec.get("identity_reference"), frozen["upload"]
        image = generation.upload(service["url"], upload, run_id + ".png")
        identity_image = None
        if identity:
            identity_image = generation.upload(service["url"], attempt / "identity.png", run_id + "-identity.png")
        poses = {frame: generation.upload(service["url"], local, f"{run_id}-pose-{frame:03d}.png")
                 for frame, local in frozen["poses"].items()}
        graph = workflow.graph(image, run_id, spec["settings"], prompt, int(spec["seed"]),
                               poses=poses, background=background, identity_reference=identity_image)
        control = spec.get("motion_control")
        if control:
            progress(Progress("progress.motionFit", "Fitting the reference motion to the character", {}))
            name = build_control(service, attempt, spec, frozen, run_id, cancelled)
            motion_graphs.attach_control(graph, name, core.digest(attempt / "motion-control.json"), spec["settings"],
                                         control["strength"])
        clip = spec.get("reference_video")
        if clip:
            graph = reference_video_graph(runtime, attempt, service, run_id, graph, clip, tools, cancelled)
        info = generation.request(service["url"], "/object_info")
        missing = sorted({node["class_type"] for node in graph.values()} - set(info))
        if missing:
            raise ValueError("Pinned ComfyUI nodes not found: " + ", ".join(missing))
        core.write_json(attempt / "workflow.api.json", graph)
        core.write_json(attempt / "workflow.json", workflow.api_to_ui(graph, info))
        state = dict(run_id=run_id, url=service["url"], service={k: service[k] for k in ("url", "base", "instance")}, status="prepared",
                     client_id=uuid.uuid4().hex, submission_attempts=0, background=background,
                     master_sha256=reference["sha256"], approved_master_sha256=spec["master"]["sha256"],
                     prompt_sha256=core.digest(attempt / "prompt.txt"),
                     graph_sha256=core.digest(attempt / "workflow.api.json"))
        if identity:
            state["identity_reference_sha256"] = identity["sha256"]
        if control:
            state["motion_control_sha256"] = core.digest(attempt / "motion-control.json")
        if clip:
            state["reference_video_sha256"] = clip["sha256"]
        if layout:
            state["direction_input_sha256"] = core.digest(upload)
            state["reference_layout"] = layout
        core.write_json(job, state)
        if cancelled():
            raise InterruptedError("H3 generation cancelled before submission")
        state = generation.submit(attempt, headers={"X-H3-Studio-Key": service["key"]}, send_gate=send_gate)
    raw_dir = Path(service["base"]) / "output/rift-frame" / state["run_id"]
    # ComfyUI reports sampling steps only on its console, which the owned runtime writes to this log.
    console = Path(service["base"]) / "comfy.log"
    try:
        seen = console.stat().st_size
    except OSError:
        seen = None
    steps = spec["settings"]["steps"]
    # Keep the original provider UUID and job graph across network or process loss.
    deadline = time.monotonic() + 90 * 60
    while not (raw_dir / "raw.json").is_file():
        if state["status"] == "rejected":
            raise ValueError("ComfyUI rejected H3. See the saved workflow and job response.")
        if state["status"] == "failed":
            if "OutOfMemoryError" in json.dumps(state.get("error", [])):
                raise Notice("h3.outOfMemory", "The GPU ran out of memory; use fewer frames, a smaller canvas or fewer steps")
            raise ValueError("H3 failed in ComfyUI. See the saved provider history and runtime log.")
        if time.monotonic() > deadline:
            raise PendingSubmission("Original H3 task exceeded the wait limit. Check its native history before retrying.")
        if closing():
            raise PendingSubmission("Studio exited while H3 was active. Check the original task before retrying.")
        if cancelled():
            if cancel_prompt(service, state, raw_dir / "raw.json"):
                raise InterruptedError("H3 generation cancelled")
            break
        pid = state.get("prompt_id")
        step = sampled_step(console, seen, steps) if pid and seen is not None else None
        if step:
            progress(Progress("progress.h3Step", f"H3 rendering · step {step}/{steps}", {"step": step, "steps": steps}))
        else:
            progress(Progress("progress.h3" if pid else "progress.h3Reconcile", "H3 rendering · " + (pid or "checking")[:13],
                              {"id": pid[:13]} if pid else {}))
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
    try:  # the sampled reference video, uncompressed; its clip stays frozen beside the task
        (Path(service["base"]) / "input" / f"{state['run_id']}-reference.npy").unlink(missing_ok=True)
    except OSError:
        pass
    return ingest_raw(root, attempt, spec, raw_dir, state, workflow_file=attempt / "workflow.json")
