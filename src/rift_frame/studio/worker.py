"""Stdio JSON-RPC worker for the packaged desktop app and integration tests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import zipfile

from .. import core, generation, reference, workflow
from . import bundle, cadence, cadence_exchange, canvas, cli_parity, estimate, tela, edge_worker, h3_api, home_lock, install, intake, library, matte_exchange, motion, pixels, presets, project, reference_motion, references, runtime, samples, shares, takes, updates, web_tools
from ..motion_ref import graphs as motion_graphs, preview, timeline
from . import postprocess
from .aw import chroma, dark_edges
from .messages import Notice, Progress
from .process_tree import OwnedTree


BACKGROUND_READS = {"state", "asset.path", "intake.asset", "preset.asset", "sample.asset", "matting.path", "cadence.path", "project.position", "pixels.edge_failure", "h3.details",
                    "h3.previewPrompt", "queue.history", "library.refresh", "library.preview", "update.check", "cadence.scores"} | postprocess.BACKGROUND


class Studio:
    active = None

    def __init__(self, home, sample, manifest_sha256=None, preset_folder=None,
                 *, prepare_h3=False, checkout=None, dev_runtime=None, matting=None, matting_url=None,
                 cadence_tool=None, cadence_url=None, library_opener=None, online_library=True,
                 update_url=updates.UPDATE_URL, open_root=None, queue="all", strict_params=False):
        self.figures = {}  # character size by picture digest
        self.home, self.sample = Path(home).resolve(), Path(sample).resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.models = install.Models(self.home)
        self.pack = install.RuntimePack(self.home, manifest_sha256)
        self.tela = install.TelaPack(self.home)
        # Asking the driver takes a moment; the first state waits only for what is left of it.
        threading.Thread(target=self.tela.gpu, daemon=True).start()
        self.engine = install.EngineChoice(self.home)
        self.api_keys = h3_api.ApiKeys(self.home)
        self.runtime = runtime.Runtime(self.home, Path(__file__).resolve().parents[2], self.models, self.pack,
                                       checkout=checkout, override=dev_runtime)
        self.presets = presets.Catalog(preset_folder or self.sample.parent / "presets")
        self.samples = samples.Samples(self.sample, self.home)
        self.post = postprocess.Tool(self.home)
        self.library = library.Library(self.home, self.presets, self.samples, opener=library_opener, enabled=online_library)
        self.lock = threading.RLock()
        self.gpu = threading.RLock()
        self.setup_lock = threading.Lock()
        self.setup_progress = None
        self.setup_cancel = threading.Event()
        self.export_progress = None
        self.sources = install.Sources(self.home)
        self.matting = web_tools.WebTool(self.home, matting, url=matting_url)
        self.cadence_tool = web_tools.WebTool(self.home, cadence_tool, kind=web_tools.CADENCE, url=cadence_url)
        self.updates = updates.UpdateCheck(self.home, update_url)
        self.job_progress = None
        self.estimate = estimate.Estimator(estimate.Timings(self.home / "timings.json"))
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.h3_wake = threading.Event()
        self.h3_status = {"phase": "checking"} if prepare_h3 else None
        self.admission = threading.Condition()
        self.preparing_exit = False
        self.active_requests = 0
        self.running_job = False
        self.opened = {}
        self.active = None
        self.recent_file = self.home / "recent.json"
        self.strict_params = strict_params
        self.own_jobs = set() if queue == "own" else None
        # Only re-open the last project. Queued work in other projects waits until opened.
        self.recent = install.read_json(self.recent_file) if self.recent_file.exists() else []
        if open_root is not None:
            self.open(open_root)  # a project asked for by name must open, or say why it cannot
        elif self.recent:
            try:
                self.open(self.recent[0])
            except (OSError, ValueError):
                pass
        self.scheduler = threading.Thread(target=self.schedule, name="studio-queue", daemon=True)
        if queue != "none":
            self.scheduler.start()
        self.h3_preparer = None
        if prepare_h3:
            self.h3_preparer = threading.Thread(target=self.prepare_h3, name="studio-h3-setup", daemon=True)
            self.request_h3_preparation()
            self.h3_preparer.start()

    def request_h3_preparation(self):
        if self.h3_status is not None and not self.stop.is_set():
            if self.h3_status["phase"] != "starting":
                self.h3_status = {"phase": "checking"}
            self.h3_wake.set()

    def runtime_issue(self, location):
        if location and location.detail:
            return {"key": "h3Setup.invalidRuntime", "detail": location.detail}
        return {"key": "h3Setup.devRuntime" if self.runtime.locations.allows_local else "h3Setup.runtimeMissing"}

    @staticmethod
    def model_issue(models):
        unreadable = next((file for file in models["files"] if file["status"] == "unreadable"), None)
        if unreadable:
            return {"key": "h3Setup.modelUnreadable", "values": {"model": unreadable["id"]}}
        missing = sum(file["status"] == "missing" for file in models["files"])
        return {"key": "h3Setup.modelsMissing", "values": {"count": missing}} if missing else None

    def native_issue(self, location, models):
        """Why ComfyUI cannot open now. It always runs from the local runtime and weights, while a hosted H3
        service is ready without them, so what is missing here comes before anything the engine still needs."""
        issue = self.runtime_issue(location) if not location or not location.layout else self.model_issue(models)
        if issue:
            return issue
        status = self.current_h3(location, models)
        if status is None or status["phase"] == "ready":
            return None
        return status.get("issue") or {"key": "h3Setup." + status["phase"]}

    def require_native(self):
        issue = self.native_issue(self.runtime.locations.locate(), self.models.inspect())
        if issue:
            raise Notice(issue["key"], f"ComfyUI cannot open: {issue.get('detail') or issue['key']}. "
                         "`rift-frame setup show` lists what is missing", issue.get("values"))

    def prepare_h3(self):
        while not self.stop.is_set():
            self.h3_wake.wait()
            with self.gpu:
                self.h3_wake.clear()
                if self.stop.is_set():
                    break
                try:
                    self.check_and_start_h3()
                except InterruptedError:
                    if self.stop.is_set():
                        break
                    self.h3_status = {"phase": "failed", "issue": {"key": "h3Setup.serviceStopped"}}
                except (OSError, ValueError, RuntimeError) as error:
                    self.h3_status = {"phase": "failed", "issue": {"key": "h3Setup.startFailed", "detail": str(error)[:650]}}
                finally:
                    self.wake.set()

    def check_and_start_h3(self):
        install.check_stop(self.stop.is_set)
        self.h3_status = {"phase": "checking"}
        if self.engine.get()["engine"] == "api":
            issue = self.api_issue()
            if self.runtime.running() and not self.runtime.native_active():
                self.runtime.close()
            self.h3_status = {"phase": "blocked", "issue": issue} if issue else {"phase": "ready"}
            return
        location = self.runtime.locations.locate()
        models = self.models.inspect()
        issue = self.runtime_issue(location) if not location or not location.layout else self.model_issue(models)
        if issue:
            if self.runtime.running() and not self.runtime.native_active():
                self.runtime.close()
            self.h3_status = {"phase": "blocked", "issue": issue}
            return
        if self.engine.get()["engine"] == "tela":
            if not self.tela.ready():
                self.h3_status = {"phase": "blocked", "issue": self.tela.issue() or {"key": "h3Setup.telaMissing"}}
                return
            self.h3_status = {"phase": "starting"}
            # A ComfyUI server left from the other engine would hold memory tela needs.
            if self.runtime.running() and not self.runtime.native_active():
                self.runtime.close()
            self.probe_tela()
            self.h3_status = {"phase": "ready"}
            return
        self.h3_status = {"phase": "starting"}
        self.runtime.ensure(cancelled=self.stop.is_set)
        self.h3_status = {"phase": "ready"}

    def api_issue(self):
        """What a hosted H3 service still needs; local weights and the GPU runtime are not part of it."""
        choice = self.engine.get()
        if not self.api_keys.get(choice["api_provider"]):
            return {"key": "h3Setup.apiKeyMissing"}
        if h3_api.PROVIDERS[choice["api_provider"]].publishes_pictures and not choice["api_publish"]:
            return {"key": "h3Setup.apiPublish"}
        try:
            h3_api.tools(self.tela)
        except Notice as error:
            return {"key": error.key}
        return None

    def api_status(self):
        try:
            tools = bool(h3_api.tools(self.tela))
        except Notice:
            tools = False
        return dict(tools_ready=tools, tools_size=self.tela.tools_asset["size"],
                    providers=[dict(id=name, has_key=bool(self.api_keys.get(name)), anchor_end=service.anchor_end,
                                    publishes_pictures=service.publishes_pictures, durations=service.durations)
                               for name, service in h3_api.PROVIDERS.items()])

    def probe_tela(self):
        """Load libtela and run its FFmpeg tools in a child process: a missing CUDA library, driver or tool shows
        up here, not mid-task."""
        tools = self.tela.tools_dir()
        result = subprocess.run([sys.executable, "-m", "rift_frame.studio.tela_worker", "--probe",
                                 str(self.tela.location())] + ([str(tools)] if tools else []),
                                capture_output=True, encoding="utf-8", errors="replace", timeout=120,
                                env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2])),
                                creationflags=runtime.FLAGS)
        if result.returncode:
            lines = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
            detail = next((row.get("message") for row in lines if row.get("stage") == "error"), result.stderr[-600:])
            raise ValueError("tela could not load: " + str(detail))

    def current_h3(self, location, models):
        status = self.h3_status
        if status and status["phase"] != "checking" and self.engine.get()["engine"] == "api":
            issue = self.api_issue()
            return {"phase": "blocked", "issue": issue} if issue else status
        if status and status["phase"] != "checking":
            if not location or not location.layout:
                return {"phase": "blocked", "issue": self.runtime_issue(location)}
            if not models["ready"]:
                return {"phase": "blocked", "issue": self.model_issue(models)}
            tela = self.engine.get()["engine"] == "tela"
            if tela and not self.tela.ready():
                return {"phase": "blocked", "issue": self.tela.issue() or {"key": "h3Setup.telaMissing"}}
            if status["phase"] == "ready" and not tela and not self.runtime.running():
                return {"phase": "failed", "issue": {"key": "h3Setup.serviceStopped"}}
            if status["phase"] == "blocked":
                return {"phase": "blocked", "issue": {"key": "h3Setup.resourcesFound"}}
        return status

    def h3_running(self):
        status = self.h3_status
        if status is None:
            return True
        if self.engine.get()["engine"] == "api":
            return status["phase"] == "ready" and self.api_issue() is None
        service = self.tela.ready() if self.engine.get()["engine"] == "tela" else self.runtime.running()
        return status["phase"] == "ready" and service and self.runtime.available() and self.models.inspect()["ready"]

    def h3_configuration_busy(self, native_active):
        return self.running_job or native_active or (self.h3_status or {}).get("phase") in ("checking", "starting")

    def can_run(self, p, task):
        if self.own_jobs is not None and task["id"] not in self.own_jobs:
            if task["retry_of"] not in self.own_jobs:
                return False  # left waiting by someone else; a command only runs what it asked for
            self.own_jobs.add(task["id"])
        status = self.h3_status
        if status is None:
            return True
        h3 = task["kind"] == "h3"
        if h3 and task["state"] == "reconcile":
            # An actual submission can be recovered from the original service or sealed frames.
            try:
                receipt = install.read_json(p.owned("runs", task["id"]) / "job.json")
            except (OSError, ValueError):
                receipt = None
            if isinstance(receipt, dict) and receipt.get("submission_attempts"):
                return True
        if task["kind"] == "motion-preview":
            return self.runtime.available()
        if task["kind"] == "motion-extract":
            try:
                return (status["phase"] not in ("checking", "blocked") and self.runtime.available()
                        and self.models.inspect()["ready"] and self.models.groups()["reference-motion"]["ready"])
            except (OSError, ValueError, KeyError, TypeError):
                return False
        source = task["spec"].get("source")
        toonout = task["kind"] == "pixels" and isinstance(source, dict) and source.get("mode") == "toonout"
        if not (h3 or toonout):
            return True
        try:
            if h3:
                return self.h3_running()
            return (status["phase"] not in ("checking", "blocked") and self.runtime.available()
                    and self.models.inspect()["ready"])
        except (OSError, ValueError, KeyError, TypeError):
            # Files can disappear between or during readiness checks. Leave the task queued.
            return False

    def estimating(self, method, *args, **kwargs):
        """Call the estimator; it is a convenience, so a fault there is logged and never stops a task or the state."""
        try:
            return getattr(self.estimate, method)(*args, **kwargs)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            return None

    def queue_running(self):
        scheduler = getattr(self, "scheduler", None)  # the state can be read while the worker still opens a project
        # The same conditions under which `schedule` takes no task at all.
        return (bool(scheduler and scheduler.is_alive()) and not self.stop.is_set() and not self.preparing_exit
                and not self.runtime.native_active())

    def startable(self):
        """Whether the queue would take a waiting task now, as `can_run` judges it, for the estimate. Each readiness
        check runs at most once per state poll."""
        checked = {}
        def ready(name, check):
            if name not in checked:
                try:
                    checked[name] = bool(check())
                except (OSError, ValueError, KeyError, TypeError):
                    checked[name] = False
            return checked[name]
        def can_start(job, phases):
            if self.own_jobs is not None and job["id"] not in self.own_jobs and job.get("retry_of") not in self.own_jobs:
                return False
            status = self.h3_status
            if status is None:
                return True
            if job["kind"] == "h3":
                # A submission being looked up again runs without H3; it has no time either way.
                return job["state"] == "reconcile" or ready("h3", self.h3_running)
            if job["kind"] == "motion-preview":
                return ready("runtime", self.runtime.available)
            if job["kind"] == "motion-extract" or "toonout" in phases:
                return ready("toonout", lambda: status["phase"] not in ("checking", "blocked") and self.runtime.available()
                             and self.models.inspect()["ready"])
            return True
        return can_start

    def require_reference_models(self, takes):
        """Say what is missing before queueing, instead of a take failing later."""
        needs = {("reference-motion" if spec.get("motion_control") else "reference-video")
                 for spec in takes if spec.get("motion_control") or spec.get("reference_video")}
        if not needs:
            return
        engine = self.engine.get()["engine"]
        if engine in ("tela", "api"):
            raise Notice(f"h3.{engine}Unsupported", "This engine cannot run reference motions; switch to ComfyUI",
                         {"setting": "reference_motion"})
        groups = self.models.groups()
        for group in sorted(needs):
            if not groups[group]["ready"]:
                raise Notice("motionRef.modelsMissing", f"Download or choose the {group} models in Settings first",
                             {"group": group})

    def require_h3(self, takes=()):
        choice = self.engine.get()
        if choice["engine"] == "api":
            for spec in takes:
                if blocked := h3_api.unsupported(choice["api_provider"], spec):
                    raise Notice("h3.apiUnsupported", f"This H3 service cannot use {blocked}", {"setting": blocked})
            if any(spec.get("auto_pixels") for spec in takes) and not (
                    self.runtime.available() and self.models.inspect()["ready"]):
                raise Notice("api.mattingMissing", "Processing needs the local H3 runtime; generate the raw clip only")
        else:
            self.runtime.layout()
            self.models.paths()
        if not self.h3_running():
            raise Notice("h3Setup.notReady", "Wait for H3 to be ready before starting generation")

    def open(self, root, create=False, name="Untitled character", locale="en"):
        candidate = Path(root).resolve(strict=True)
        with self.lock:
            project_store = self.opened.get(str(candidate))
            if create or project_store is None:
                project_store = project.Project(candidate, create=create, name=name, locale=locale)
                try:
                    project_store.recover()
                    self.initialize_actions(project_store, locale)
                except Exception:
                    project_store.close()
                    raise
                self.opened[str(candidate)] = project_store
            self.active = project_store
            self.recent = [str(candidate), *(p for p in self.recent if p != str(candidate))][:12]
            core.write_json(self.recent_file, self.recent)
        self.wake.set()
        return project_store

    @staticmethod
    def initialize_actions(p, locale):
        saved = p.get("action_nodes")
        if saved is not None:
            legacy = [row for row in saved if "prompt_layer" not in row]
            if legacy:
                archive = p.get("action_migration_archive")
                # Keep old direction assignments and alternate inputs for
                # recovery without exposing them as active independent cards.
                archive.update((row["id"], row) for row in legacy)
                p.save_workspace({"action_migration_archive": archive,
                                  "action_nodes": [motion.node(p, row, editing=True) for row in saved]})
            if lifted := motion.lift_character_parts(p.get("global_prompt"), p.get("action_nodes")):
                p.save_workspace({"global_prompt": lifted[0], "action_nodes": lifted[1]})
            return
        labels = {"walk": "行走", "run": "跑步", "idle-breathe": "呼吸待机", "idle-look": "顾盼待机",
                  "idle-tail": "摆尾待机", "dance": "短舞步"}
        nodes = []
        for row in p.get("branches") or [{"id": project.uid(), "action": "walk", "direction": None}]:
            kind, direction = row["action"], row["direction"]
            name = labels.get(kind, "自定义动作") if locale == "zh-CN" else runtime.ACTIONS[kind]
            overrides = {direction: {"view_id": row["view_id"]}} if row.get("view_id") else {}
            nodes.append(motion.node(p, dict(id=row["id"], name=name, common=row,
                                             directions=[direction] if direction else [], overrides=overrides), editing=True))
        p.set("action_nodes", nodes)

    def new_preset(self, root, key, locale, *, basic=False):
        candidate = Path(root).resolve(strict=True)
        if basic and key is None:
            name = "未命名角色" if locale == "zh-CN" else "Untitled character"
        else:
            entry = self.presets.entry(key)
            name = entry["name"].get(locale, entry["name"]["en"])
        with self.lock:
            with shares.staged_project(candidate, name=name, locale=locale) as p:
                if key is None:
                    p.save_workspace(presets.basic_motion_workspace(p, locale))
                else:
                    self.presets.populate(p, key, locale, basic=basic)
            return self.open(candidate, locale=locale)

    @staticmethod
    def workspace(p, args):
        name = args.get("name")
        nodes = args.get("action_nodes")
        pixel = args.get("pixel_draft", {})
        if not isinstance(name, str) or not (0 < len(name.strip()) <= 120):
            raise Notice("error.projectName", "Give the project a name of at most 120 characters")
        if not isinstance(nodes, list) or len(nodes) > 32:
            raise ValueError("Use at most 32 action nodes")
        actions = [motion.node(p, row, editing=True) for row in nodes]
        if len({row["id"] for row in actions}) != len(actions):
            raise ValueError("Action node identities must be distinct")
        if not isinstance(pixel, dict) or len(json.dumps(pixel)) > 256 * 1024:
            raise ValueError("Invalid pixel workspace draft")
        return {"name": name.strip(), "action_nodes": actions, "pixel_draft": pixel,
                "global_prompt": motion.prompt_layer(args.get("global_prompt", p.get("global_prompt"))),
                "canvas_draft": canvas.workspace(p, args.get("canvas_draft", p.get("canvas_draft")), actions)}

    def template_traits(self, p):
        return p.get("template_traits") or self.presets.traits(p.get("preset"))

    @staticmethod
    def compile_takes(p, workspace, row, directions, process):
        validated = motion.node(p, {**row, "directions": directions, "common": {**row["common"], "auto_pixels": process}})
        recipe = workspace["canvas_draft"]["recipes"].get(row["id"], {})
        options = pixels.options_from_draft("toonout", recipe, loop=row["loop"]) if process else None
        return motion.compile_node(p, validated, pixel_options=options, global_layer=workspace["global_prompt"])

    def restart(self, p, args):
        """Put generation tasks in the queue again as their motions are now, with the project's current references.

        A waiting task gives way to its replacement; one whose motion or picture is gone is only cancelled."""
        workspace = self.workspace(p, args["workspace"])
        nodes = {row["id"]: row for row in workspace["action_nodes"]}
        ids = [project.assert_id(id) for id in args["ids"]] if isinstance(args.get("ids"), list) else []
        if not 1 <= len(ids) <= 200:
            raise ValueError("Select up to 200 tasks")
        with p.lock:  # nothing starts between looking at a task and replacing it
            p.save_workspace(workspace)
            rows, dropped = [], []
            for id in dict.fromkeys(ids):
                job = p.job(id)
                spec, waiting = job["spec"], job["state"] == "queued"
                if job["kind"] != "h3" or job["state"] not in references.RESTARTABLE:
                    if len(ids) == 1:
                        raise Notice("reference.started", "This task cannot be started again now")
                    continue
                node = nodes.get(spec.get("action_id"))
                try:
                    if not node or spec["direction"] not in node["directions"]:
                        raise Notice("reference.noMotion", "The motion of this task, or its direction, is no longer in the project")
                    [take] = self.compile_takes(p, workspace, node, [spec["direction"]], spec.get("auto_pixels", True))
                    rows.append(("h3", take, id))
                except ValueError:
                    if not waiting:
                        raise
                    dropped.append(id)
                if waiting:
                    p.cancel(id)
            enqueued = p.enqueue(rows)
        self.wake.set()
        return dict(self.current(), enqueued=enqueued, dropped=dropped)

    def queue_nodes(self, p, args):
        workspace = self.workspace(p, args["workspace"])
        selections = args.get("actions")
        if not isinstance(selections, list) or not selections:
            raise ValueError("Select an action to generate")
        action_by_id = {row["id"]: row for row in workspace["action_nodes"]}
        takes, seen = [], set()
        for selection in selections:
            row = action_by_id.get(selection.get("id"))
            if row is None or row["id"] in seen:
                raise ValueError("Choose distinct actions in this project")
            seen.add(row["id"])
            directions = selection.get("directions", row["directions"])
            if (not isinstance(directions, list) or not directions or len(set(directions)) != len(directions)
                    or set(directions) - set(row["directions"])):
                raise ValueError("Choose a selected direction from the action")
            process = selection.get("process", row["common"]["auto_pixels"])
            if type(process) is not bool:
                raise ValueError("Choose whether to process the generated footage")
            takes.extend(self.compile_takes(p, workspace, row, directions, process))
        if len(takes) > 32:
            raise ValueError("Generate at most 32 clips at once")
        self.require_reference_models(takes)
        self.require_h3(takes)
        ids = p.enqueue([("h3", row, None) for row in takes], workspace=workspace)
        self.wake.set()
        return dict(self.current(), enqueued=ids)

    def sample_target(self, key=None):
        try:
            return self.home / "examples" / self.samples.entry(key)["id"]
        except ValueError:
            return None

    def sample_of(self, root):
        """The bundled sample a project folder was created from, if any."""
        root = Path(root).resolve()
        if root.parent == (self.home / "examples").resolve() and root.name in self.samples.entries:
            return root.name
        return None

    def sample_preview(self, name):
        # Only catalogued sample previews can be served to the home page.
        return str(self.samples.preview(name))

    def reset_sample(self, key=None):
        """Start a sample again. The old copy is renamed, never deleted, so finished work stays recoverable."""
        target = self.sample_target(key)
        with self.lock:
            if not target or not (target / "studio.sqlite").exists():
                return
            if self.running_job:
                raise Notice("sample.resetBusy", "Wait for the running task to finish before resetting the sample")
            store = self.opened.pop(str(target.resolve()), None)
            if store:
                if self.active is store:
                    self.active = None
                store.close()
            backup = target.with_name(f"{target.name}-backup-{time.strftime('%Y%m%d-%H%M%S')}")
            target.rename(backup)
            self.recent = [path for path in self.recent if path != str(target.resolve())]
            core.write_json(self.recent_file, self.recent)

    def open_sample(self, key=None, locale="en", reset=False):
        entry = self.samples.entry(key)
        if reset:
            self.reset_sample(entry["id"])
        target = self.home / "examples" / entry["id"]
        target.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            if (target / "studio.sqlite").exists():
                return self.open(target)
            folder = self.samples.unpacked(entry["id"])
            meta = install.read_json(folder / "sample.json")
            local = lambda text: text.get(locale, text["en"]) if isinstance(text, dict) else text  # noqa: E731
            with shares.staged_project(target, name=local(meta["name"]), locale=locale) as sample:
                # Reference images come from the preset catalog, verified by digest.
                self.presets.populate(sample, meta["preset"], locale, images_only=True)
                nodes = {row["key"]: motion.node(sample, {**row["node"], "id": project.uid(), "name": local(row["node"]["name"])})
                         for row in meta["nodes"]}
                workspace = {"action_nodes": list(nodes.values()),
                             "global_prompt": motion.prompt_layer(meta.get("global_prompt", {})),
                             "template_traits": meta.get("global_prompt", {}).get("retention_analysis")}
                if recipe := meta.get("pixel_recipe"):
                    workspace["canvas_draft"] = canvas.with_action_recipe(sample, list(nodes.values()), recipe)
                sample.save_workspace(workspace)
                masters = sample.get("masters")
                for clip in meta["clips"]:
                    entry_id = project.uid()
                    options = clip.get("pixel_options", {})
                    origin = dict(provider=clip["provider"], sample=True, sample_id=meta["id"],
                                  master=sample.artifact(masters[clip["direction"]], "image"),
                                  **({"background": clip["background"]} if clip.get("background") else {}))
                    if "recipe" in clip:
                        origin["sample_recipe"] = clip["key"]
                    if node := nodes.get(clip.get("node")):
                        origin.update(action=node["common"]["action"], action_id=node["id"], name=node["name"])
                    source = pixels.ingest(sample.root, sample.owned("assets", entry_id),
                        [core.contained(folder, path) for path in clip["frames"]], label=local(clip["label"]),
                        direction=clip["direction"], mode=clip.get("mode", "rgba"), fps=clip.get("fps", "24"),
                        durations=clip.get("durations"), expected=clip["frame_sha256"], provenance=origin)
                    source = sample.put("source", source, entry_id)
                    pixels.validate_options(source, options)
                    # Unmatted raw clips wait for the user to choose ToonOut or an external matting tool.
                    if clip.get("auto_pixels", True):
                        sample.enqueue([("pixels", {"label": source["label"], "source": source, "options": options}, None)])
            return self.open(target)

    def sample_recipe(self, p, source_id, *, editable=False):
        """Rebuild a bundled take: generic motions from their card, special motions from the frozen text."""
        origin = p.artifact(source_id, "source")["provenance"]
        key = origin.get("sample_id")
        if key not in self.samples.entries or not origin.get("sample_recipe"):
            raise ValueError("Choose a clip from the bundled sample")
        meta = self.samples.meta(key)
        clip = next((c for c in meta["clips"] if c["key"] == origin["sample_recipe"] and "recipe" in c), None)
        if clip is None:
            raise ValueError("Choose a clip from the bundled sample")
        direction, recipe = clip["direction"], clip["recipe"]
        master_id = p.get("masters").get(direction)
        master = p.artifact(master_id, "image") if master_id else None
        if not editable and (master is None or master["sha256"] != recipe["master_sha256"]):
            raise Notice("error.sampleMaster", "Use the original sample master with this motion recipe")
        # A sample may already contain recovered RGBA; replaying H3 also needs
        # the matting settings recorded for the original opaque footage.
        options = {**clip.get("pixel_options", {}), **recipe.get("pixel_options", {}), **recipe.get("selection", {})}
        if recipe["kind"] == "node":
            row = next(r["node"] for r in meta["nodes"] if r["key"] == clip["node"])
            if recipe.get("auto_pixels") is False:
                # A workshop-finished sample can replay its original H3 take, but
                # must not pretend that the external matte can be replayed by ToonOut.
                row = {**row, "common": {**row["common"], "auto_pixels": False}}
            name = origin.get("name") or (row["name"]["en"] if isinstance(row["name"], dict) else row["name"])
            node = motion.node(p, {**row, "id": origin.get("action_id") or project.uid(), "name": name,
                                   "directions": [direction]})
            [spec] = motion.compile_node(p, node, pixel_options=options,
                                         global_layer=motion.prompt_layer(meta.get("global_prompt", {})))
            return spec
        if recipe["kind"] != "verbatim":
            raise ValueError("Unknown bundled sample recipe")
        spec = motion.compile_take(p, {**recipe["settings"], "action": clip["action"], "direction": direction,
                                       "prompt": recipe["prompt"], "prompt_mode": "verbatim", "seed": recipe["seed"],
                                       "background": recipe["background"], "identity_id": p.get("identity") or "",
                                       "name": origin.get("name") or clip["action"], "loop": recipe.get("loop", True),
                                       **({"action_id": origin["action_id"]} if origin.get("action_id") else {})})
        spec["pixel_options"] = options
        return spec

    def share_recipe(self, p, source):
        origin = source["provenance"]
        if saved := origin.get("shared_recipe"):
            return shares.freeze_recipe(saved, saved["final_prompt"])
        if key := origin.get("sample_recipe"):
            spec = self.sample_recipe(p, source["id"])
            clip = next(row for row in self.samples.meta(origin["sample_id"])["clips"] if row["key"] == key)
            prompt = spec.get("final_prompt") or spec["prompt"]
            expected = clip["recipe"].get("final_prompt_sha256")
            if expected and hashlib.sha256(prompt.encode("utf-8")).hexdigest() != expected:
                raise Notice("library.promptChanged", "The archived sample prompt no longer reproduces its recorded digest")
            return shares.freeze_recipe(spec, prompt)
        try:
            job = p.job(source["id"])
        except (KeyError, ValueError):
            return None
        if job["kind"] == "h3":
            prompt = self.recorded_prompt(p, job)
            return shares.freeze_recipe(job["spec"], prompt)
        return None

    def mine_example(self, row):
        return self.home / "examples" / "mine" / f"{row['id'][2:18]}-{row['results']['sha256'][:16]}"

    def drop_examples(self, row):
        """Finished copies opened from a case that is gone, or whose finished versions changed, are not opened again."""
        keep = self.mine_example(row) if "results" in row else None
        with self.lock:
            active = self.active.root.resolve() if self.active else None
        for folder in (self.home / "examples" / "mine").glob(f"{row['id'][2:18]}-*"):
            if folder != keep and folder.resolve() != active:
                web_tools.remove_tree(folder, attempts=1)

    def open_library(self, args):
        locale, mode, basic = args.get("locale", "en"), args["mode"], args.get("basic") is True
        if mode not in ("template", "example"):
            raise ValueError("Choose a template or an example")
        if args.get("mine") is True:
            row = self.library.mine.read(project.assert_id(args["id"]))
            if mode == "example":
                if "results" not in row:
                    raise Notice("library.unavailable", "This project has no example results")
                target = self.mine_example(row)
                if (target / "studio.sqlite").is_file():
                    return self.open(target, locale=locale)
            else:
                target = Path(args["path"]).resolve(strict=True)
            self.library.instantiate_mine(row["id"], target, locale=locale, example=mode == "example", basic=basic,
                                          stop=self.stop.is_set)
            return self.open(target, locale=locale)
        ident = shares.object_id(args["id"])
        revision = args["revision"]
        if type(revision) is int and revision == 0:
            row = self.library.builtin(ident)
            if not row or (mode == "example" and not row["sample_id"]):
                raise Notice("library.unavailable", "This built-in project is unavailable")
            if mode == "example":
                return self.open_sample(row["sample_id"], locale)
            return self.new_preset(args["path"], ident, locale, basic=basic)
        row = self.library.online(ident, revision)
        example = mode == "example"
        if example:
            if "results" not in row:
                raise Notice("library.unavailable", "This project has no example results")
            digest = row["results"]["sha256"][:16]
            target = self.home / "examples" / "online" / f"{ident}-r{revision}-{digest}"
            if (target / "studio.sqlite").is_file():
                return self.open(target, locale=locale)
        else:
            target = Path(args["path"]).resolve(strict=True)
        self.library.instantiate(row, target, locale=locale, example=example, basic=basic, stop=self.stop.is_set)
        return self.open(target, locale=locale)

    def start_job(self, p, kind, spec):
        ids = p.enqueue([(kind, spec, None)])
        self.wake.set()
        return ids[0]

    def current(self):
        snapshot = self.active.snapshot() if self.active else None
        if snapshot:
            snapshot["sample"] = self.sample_of(snapshot["root"])
            snapshot["template_left"] = references.template_left(snapshot, self.template_traits(self.active))
            snapshot["figure_sizes"] = self.figure_sizes(self.active, snapshot)
            cadence.describe(snapshot)
            snapshot["postprocess_issue"] = self.post.issue(snapshot["root"], [r["id"] for r in snapshot["renders"]])
        progress = self.job_progress
        if snapshot and progress:
            job = next((row for row in snapshot["jobs"] if row["id"] == progress[0] and row["state"] == "running"), None)
            if job:
                job["progress"] = progress[1].message()
        active = self.active
        if snapshot and active:
            etas = self.estimating("etas", snapshot["jobs"], paused=bool(snapshot.get("paused")),
                                   spec_of=lambda id: active.job(id)["spec"], engine=self.engine.get()["engine"],
                                   running=self.queue_running(), can_start=self.startable()) or {}
            for job in snapshot["jobs"]:
                if job["id"] in etas:
                    job["eta"] = etas[job["id"]]
        location = self.runtime.locations.locate()
        models = self.models.inspect()
        models["issue"] = self.model_issue(models)
        native_active = self.runtime.native_active()
        models["selectable"] = not (self.setup_lock.locked() or self.h3_configuration_busy(native_active))
        return dict(project=snapshot, recent=self.recent, release=install.RELEASE.lstrip("v"),
                    presets=self.presets.choices(), samples=self.samples.choices(), library=self.library.state(), directions=runtime.DIRECTIONS,
                    action_templates=self.presets.action_templates(),
                    actions=runtime.ACTIONS,
                    h3_options=dict(defaults=motion.draft(dict(action="walk", direction="S")),
                                    canvas=runtime.CANVAS_SIZES, frames=runtime.FRAME_COUNTS,
                                    samplers=runtime.SAMPLERS, schedulers=runtime.SCHEDULERS),
                    pixel_options={"max_edge_fit_error": dict(default=chroma.DEFAULT_MAX_EDGE_FIT_ERROR,
                                                              min=0, max=chroma.MAX_EDGE_FIT_ERROR),
                                   "edge_finish_defaults": pixels.DEFAULT_EDGE_FINISH,
                                   "dark_edge_repair": dark_edges.CONTROLS},
                    pack={"ready": bool(location and location.layout), "platform": install.platform_id(),
                          "installable": bool(self.pack.manifest_sha256),
                          "local": self.runtime.locations.allows_local, "path": str(location.path) if location else None,
                          "source": location.source if location else None},
                    models=models, model_groups=self.models.groups(), h3=self.current_h3(location, models),
                    setup_progress=self.setup_progress,
                    sources=self.sources.get(), export_progress=self.export_progress, matting=self.matting.status(),
                    cadence_tool=self.cadence_tool.status(),
                    native_active=native_active, native_issue=self.native_issue(location, models),
                    engine=dict(self.engine.get(), tela=self.tela.status(), api=self.api_status(),
                                vram_budgets=install.VRAM_BUDGETS, ram_budgets=list(install.RAM_BUDGETS),
                                tela_samplers=tela.SAMPLERS, tela_schedulers=tela.SCHEDULERS),
                    legacy_shutdown_failed=self.runtime.legacy_shutdown_failed())

    def check_image(self, path, role):
        """Describe a chosen PNG before import; previews live in the Studio home, never in a project."""
        if role not in ("master", "identity", "reference", "motion-reference") or not isinstance(path, str):
            raise ValueError("Choose an image role")
        image = pixels.read_png(path)
        report = intake.assess(image, role, self.canvas_square())
        root = self.home / "intake"
        root.mkdir(parents=True, exist_ok=True)
        for old in sorted(root.iterdir(), key=lambda f: f.stat().st_mtime)[:-7]:
            shutil.rmtree(old, ignore_errors=True)
        report["id"] = project.uid()
        folder = root / report["id"]
        folder.mkdir()
        image.convert("RGBA").save(folder / "original.png")
        if report["fixes"]:
            intake.apply(image, report["fixes"]).save(folder / "fixed.png")
        if any(issue["code"] == "canvasFit" for issue in report["issues"]):
            shown = intake.apply(image, report["fixes"]) if report["fixes"] else image
            for name, frame in intake.first_frames(shown, report["figure_height"]["canvas"]).items():
                frame.save(folder / f"{name}.png")
        return report

    def canvas_square(self):
        """The largest square any motion of the open project draws the character in."""
        nodes = self.active.get("action_nodes") or [] if self.active else []
        return max((min(row["common"]["width"], row["common"]["height"]) for row in nodes
                    if type(row["common"]["width"]) is int and type(row["common"]["height"]) is int
                    and min(row["common"]["width"], row["common"]["height"]) in runtime.CANVAS_SIZES), default=768)

    def figure_sizes(self, p, snapshot):
        """Width and height of the character in every direction picture the motions may send, read once per file."""
        images = {row["id"]: row for row in snapshot["images"]}
        views = {view["id"]: view for node in snapshot["action_nodes"] or [] for view in
                 references.direction_views(images, snapshot, node).values()}
        views.update({view["id"]: view for id in snapshot["masters"].values() if (view := references.original(images, id))})
        sizes = {}
        for id, view in views.items():
            if view["sha256"] not in self.figures:
                try:
                    with pixels.read_png(core.contained(p.root, view["path"])) as image:
                        box = reference.subject_bounds(image)
                except (OSError, ValueError):
                    continue  # generation names the missing or changed file
                self.figures[view["sha256"]] = [box[2] - box[0], box[3] - box[1]] if box else None
            if size := self.figures[view["sha256"]]:
                sizes[id] = size
        return sizes

    def import_checked(self, p, args, provenance):
        """Import the chosen PNG with the user's choices: fixes go into a copy, the canvas fit is only noted."""
        if args.get("fit") not in (None, *references.FITS):
            raise ValueError("Choose canvas or original")
        image = self.import_copy(p, args, provenance)
        if args.get("fit"):
            p.fit_images([image["id"]], args["fit"])
        return image

    def import_copy(self, p, args, provenance):
        fixes = args.get("fixes") or []
        if not fixes:
            return p.import_png(args["path"], provenance=provenance)
        source = Path(args["path"])
        staged = self.home / "intake" / f"import-{project.uid()}.png"
        staged.parent.mkdir(parents=True, exist_ok=True)
        try:
            intake.apply(pixels.read_png(source), fixes).save(staged)
            return p.import_png(staged, name=source.stem, provenance={
                **provenance, "intake": {"source_sha256": core.digest(source), "fixes": fixes}})
        finally:
            staged.unlink(missing_ok=True)

    def attach_reference(self, p, asset):
        with p.lock:
            p.set("references", p.get("references") + [asset["id"]])

    def native(self, p, job_id):
        if not self.gpu.acquire(blocking=False):
            raise ValueError("Wait for the current Studio GPU task before opening the native workspace")
        try:
            if not job_id:
                return self.runtime.native(cancelled=self.stop.is_set)
            job = p.job(job_id)
            if job["kind"] != "h3":
                raise ValueError("Choose a generated H3 action to open its native workflow")
            attempt = p.owned("runs", job["id"])
            existing = core.contained(attempt, "workflow.api.json")
            graph = install.read_json(existing)
            state = self.runtime.ensure(cancelled=self.stop.is_set)
            native_id = "native-" + project.uid()
            receipt = install.read_json(attempt / "job.json")
            name = "direction-input.png" if receipt.get("direction_input_sha256") else "master.png"
            local = core.contained(attempt, name)
            if core.digest(local) != (receipt.get("direction_input_sha256") or receipt["master_sha256"]):
                raise ValueError("Frozen H3 direction input has changed")
            image = generation.upload(state["url"], local, native_id + ".png")
            graph["1"]["inputs"]["image"] = image
            identity = job["spec"].get("identity_reference")
            if identity:
                local = core.contained(attempt, "identity.png")
                if core.digest(local) != identity["sha256"]:
                    raise ValueError("Frozen H3 identity reference has changed")
                graph[workflow.IDENTITY_LOADER]["inputs"]["image"] = generation.upload(
                    state["url"], local, native_id + "-identity.png")
            for row in job["spec"].get("poses", []):
                frame = row["frame"]
                pose = core.contained(attempt, runtime.frozen_pose_name(frame))
                if core.digest(pose) != row["sha256"]:
                    raise ValueError("Frozen H3 pose guide has changed")
                graph[workflow.pose_loader(frame)]["inputs"]["image"] = generation.upload(
                    state["url"], pose, f"{native_id}-pose-{frame:03d}.png")
            graph["15"]["inputs"]["run_id"] = native_id
            info = generation.request(state["url"], "/object_info")
            target = attempt / native_id / "workflow.json"
            core.write_json(target, workflow.api_to_ui(graph, info))
            core.write_json(target.with_name("workflow.api.json"), graph)
            return self.runtime.native(target, cancelled=self.stop.is_set)
        finally:
            self.gpu.release()

    def dispatch(self, method, args):
        if self.strict_params:
            cli_parity.check_request(method, args)
        result = self.handle(method, args)
        if self.own_jobs is not None and isinstance(result, dict):
            self.own_jobs.update(result.get("enqueued") or ())
            self.wake.set()
        return result

    def handle(self, method, args):
        if method == "state":
            return self.current()
        if method == "update.check":
            max_age = args.get("max_age")
            return self.updates.check(max_age=max_age if type(max_age) is int and max_age >= 0 else None)
        if method == "library.refresh":
            self.library.refresh(force=args.get("force") is True)
            return self.library.state()
        if method == "library.preview":
            return str(self.library.preview(args["id"], args.get("revision"), mine=args.get("mine") is True))
        if method == "library.cancel":
            self.library.cancel.set()
            return True
        if method == "library.open":
            self.open_library(args)
            return True
        if method == "library.export":
            with self.lock:
                store = self.active
            if not store or store.get("id") != args.get("project"):
                raise ValueError("Open and save the project to share")
            with self.library.operation(self.stop.is_set, "library.packing") as cancelled:
                return shares.export_share(store, args["folder"], args["entry"], self.share_recipe, cancelled=cancelled)
        if method == "library.save":
            with self.lock:
                store = self.active
            if not store or store.get("id") != args.get("project"):
                raise ValueError("Open and save the project first")
            info = args["case"]
            if not isinstance(info, dict) or set(info) - {"name", "summary", "example", "replace", "export_options", "locale"}:
                raise ValueError("Invalid case")
            with self.library.operation(self.stop.is_set, "library.saving") as cancelled:
                row = self.library.mine.save(store, info, self.share_recipe, traits=self.template_traits(store),
                                             cancelled=cancelled)
            self.drop_examples(row)
            return row["id"]
        if method == "library.import":
            try:
                with self.library.operation(self.stop.is_set, "library.importing") as cancelled:
                    return self.library.mine.import_share(Path(args["path"]), cancelled=cancelled)["id"]
            except Notice:
                raise
            except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as error:
                raise Notice("library.badShare", f"This file is not a valid Studio share: {error}") from error
        if method == "library.update":
            with self.library.operation(self.stop.is_set, "library.saving"):
                return self.library.mine.rename(project.assert_id(args["id"]), args.get("name"), args.get("summary"),
                                                locale=args.get("locale", "en"))["id"]
        if method == "library.remove":
            ident = project.assert_id(args["id"])
            with self.library.operation(self.stop.is_set, "library.removing"):
                self.library.mine.remove(ident)
            self.drop_examples({"id": ident})
            return True
        if method == "h3.check":
            status = self.h3_status
            if status and status["phase"] not in ("checking", "starting"):
                self.request_h3_preparation()
            return self.current()
        if method in ("project.open", "project.new", "project.sample"):
            if method == "project.new" and args.get("template") not in (None, "basic"):
                raise ValueError("Unknown project motion template")
            if method == "project.sample":
                self.open_sample(args.get("id"), args.get("locale", "en"), reset=args.get("reset") is True)
            elif method == "project.new" and (args.get("preset") or args.get("template") == "basic"):
                self.new_preset(args["path"], args.get("preset"), args.get("locale", "en"),
                                basic=args.get("template") == "basic")
            else:
                locale = args.get("locale", "en")
                self.open(args["path"], create=method == "project.new", locale=locale,
                          name=args.get("name", "未命名角色" if locale == "zh-CN" else "Untitled character"))
            if self.active:
                self.post.reset(self.active.root)  # failures were recorded for frames of the previous session
            return self.current()
        if method == "sample.asset":
            return self.sample_preview(args.get("id"))
        if method == "image.check":
            return self.check_image(args.get("path"), args.get("role"))
        if method == "intake.asset":
            folder = self.home / "intake" / project.assert_id(args.get("id"))
            if args.get("kind") not in ("original", "fixed", "canvas", "natural") or not (folder / f'{args["kind"]}.png').is_file():
                raise ValueError("Unknown image check preview")
            return str(folder / f'{args["kind"]}.png')
        if method == "preset.asset":
            return str(self.presets.asset(args["id"], args["role"])[0])
        if method in ("asset.path", "post.asset"):
            with self.lock:
                p = self.active
                if not p or p.get("id") != args["project"]:
                    p = next((p for p in self.opened.values() if p.get("id") == args["project"]), None)
            if not p:
                raise ValueError("Project preview is not open")
            return p.asset_path(args["path"]) if method == "asset.path" else self.post.frame(p, args["path"])
        if method in postprocess.GLOBAL_OPS:
            return self.post.call(method, args)
        if method == "setup.cancel":
            if self.setup_lock.locked() and (self.setup_progress or {}).get("cancellable", True):
                self.setup_cancel.set()
            return self.current()
        if method == "setup.sources":
            if self.setup_lock.locked():
                raise Notice("error.setupBusy", "A setup operation is already running")
            self.sources.set(args.get("models"), args.get("runtime"))
            return self.current()
        if method in ("matting.path", "cadence.path"):
            tool = (self.matting if method == "matting.path" else self.cadence_tool).current()
            if not tool:
                raise Notice("matting.missing", "The workshop is not installed yet")
            return {key: tool[key] for key in ("path", "version", "name")}
        if method in ("matting.update", "cadence.update"):
            max_age = args.get("max_age")
            try:
                (self.matting if method == "matting.update" else self.cadence_tool).update(max_age=max_age if type(max_age) is int and max_age >= 0 else None)
            except Notice:
                # A quiet check before opening may fail offline; the cached workshop still opens.
                if not args.get("quiet"):
                    raise
            return self.current()
        if method == "bundle.inspect":
            return bundle.Bundle(args["path"]).inspect(self.models, self.pack, self.tela)
        if method == "engine.select":
            with self.gpu:
                if self.h3_configuration_busy(self.runtime.native_active()):
                    raise Notice("h3Setup.configurationBusy",
                                 "Wait for H3 to start or the current task to finish, or return from ComfyUI")
                self.engine.set(args.get("engine"), args.get("vram_budget"), args.get("spark"), args.get("ram_budget"),
                                args.get("api_provider"), args.get("api_publish"))
            self.request_h3_preparation()
            return self.current()
        if method == "api.key":
            self.api_keys.set(args.get("provider"), args.get("key"))
            self.request_h3_preparation()
            return self.current()
        if method == "models.groups":
            return self.models.groups()
        if method in ("models.select", "models.download", "pack.install", "runtime.select", "runtime.auto",
                      "bundle.install", "h3.prepare", "tela.install", "api.tools", "models.optionalDownload", "models.optionalChoose"):
            if not self.setup_lock.acquire(blocking=False):
                raise Notice("error.setupBusy", "A setup operation is already running")
            self.setup_cancel.clear()
            cancelled = lambda: self.stop.is_set() or self.setup_cancel.is_set()
            locked_gpu = False
            try:
                # Choosing or importing weights in place changes what a running H3 would load.
                if method in ("models.select", "runtime.select", "runtime.auto", "models.optionalChoose") or (
                        method == "bundle.install" and args.get("mode") == "reference"):
                    locked_gpu = self.gpu.acquire(blocking=False)
                    if not locked_gpu or self.h3_configuration_busy(self.runtime.native_active()):
                        raise Notice("h3Setup.configurationBusy",
                                     "Wait for H3 to start or the current task to finish, or return from ComfyUI")
                if method not in ("models.select", "runtime.select", "runtime.auto", "models.optionalChoose"):
                    self.setup_progress = {"key": "progress.prepareDownload"}
                if method == "models.select":
                    result = self.models.select(args["path"])
                elif method == "models.optionalChoose":
                    result = self.models.choose_file(args.get("model"), args.get("path"))
                elif method == "models.optionalDownload":
                    result = self.models.obtain_group(args.get("group"), self.update_setup, cancelled=cancelled,
                                                      sources=self.sources.models())
                elif method in ("runtime.select", "runtime.auto"):
                    result = self.runtime.locations.select(args["path"] if method == "runtime.select" else None)
                elif method == "models.download":
                    result = self.models.obtain(self.update_setup, cancelled=cancelled, sources=self.sources.models())
                elif method == "bundle.install":
                    offline = bundle.Bundle(args["path"])
                    result = offline.install(self.models, self.pack, self.update_setup, tela=self.tela,
                                             mode=args.get("mode", "copy"), expected_target=args.get("expected_target"),
                                             cancelled=cancelled)
                    # The workshops are optional. Its result cannot invalidate or skip starting the imported H3 setup.
                    self.update_setup({"key": "progress.finishBundle", "cancellable": False})
                    self.request_h3_preparation()
                    for tool in (self.matting, self.cadence_tool):
                        try:
                            tool.install_from(offline.folder / tool.kind.folder, optional=True)
                        except Notice as error:
                            result["warning"] = {"key": error.key, "values": error.values, "detail": str(error)[:650]}
                    return result
                elif method == "h3.prepare":
                    result = self.prepare_online(cancelled)
                elif method == "tela.install":
                    result = self.tela.install(None, self.update_setup, cancelled=cancelled)
                elif method == "api.tools":
                    if not self.tela.tools_ready():
                        self.tela.install_tools(None, self.update_setup, cancelled, 1, 1)
                    result = self.api_status()
                else:
                    result = self.pack.install(args.get("path"), self.update_setup, cancelled=cancelled,
                                               sources=self.sources.runtime())
                self.request_h3_preparation()
                return result
            except InterruptedError as error:
                if self.stop.is_set():
                    raise
                raise Notice("setup.cancelled", "Setup stopped. Downloaded parts are kept for resuming.") from error
            except urllib.error.URLError as error:
                detail = install.network_detail(error)
                raise Notice("setup.network", f"Download failed: {detail}", {"detail": detail}) from error
            finally:
                self.setup_progress = None
                self.setup_cancel.clear()
                if locked_gpu:
                    self.gpu.release()
                self.setup_lock.release()
        p = self.active
        if method == "native.resume":
            with self.gpu:
                self.runtime.switch("studio")
            self.wake.set()
            return self.current()
        if not p or p.get("id") != args.get("project"):
            raise Notice("error.projectRequired", "Open a Studio project first, or refresh the active project")
        enqueued = None
        if method == "project.save":
            before = p.get("action_nodes")
            p.save_workspace(self.workspace(p, args))
            cadence.regroup(p, before)
        elif method == "cadence.set":
            cadence.set_global(p, args["settings"])
        elif method == "cadence.override":
            cadence.override(p, args["groups"], args["settings"])
        elif method == "cadence.frames":
            cadence.edit(p, args["render"], args.get("frames"), args.get("copy"))
        elif method == "cadence.scores":
            return cadence.score(p, args)
        elif method == "cadence.export":
            return {"zip": cadence_exchange.export_clip(p, args["render"], args.get("size"), args["folder"], self.post.exporter(p))}
        elif method == "cadence.import":
            cadence_exchange.import_clip(p, args["render"], args["path"])
        elif method in postprocess.PROJECT_OPS:
            result = self.post.call(method, args, p)
            if method not in postprocess.SAVES:
                return result
        elif method == "h3.enqueueNodes":
            return self.queue_nodes(p, args)
        elif method == "motionRef.import":
            row = reference_motion.import_clip(p, args["path"])
            job = self.start_job(p, "motion-preview", reference_motion.preview_job(row))
            return dict(self.current(), reference_motion=row["id"], enqueued=[job])
        elif method == "motionRef.update":
            reference_motion.update(p, args.get("id"), args.get("fields"))
        elif method == "motionRef.extract":
            spec = reference_motion.extraction_job(p, args.get("id"))
            if not self.models.groups()["reference-motion"]["ready"]:
                raise Notice("motionRef.modelsMissing", "Download or choose the reference motion models in Settings first",
                             {"group": "reference-motion"})
            if not self.runtime.available():
                raise Notice("h3Setup.notReady", "Prepare H3 before reading poses")
            enqueued = [self.start_job(p, "motion-extract", spec)]
        elif method == "motionRef.approve":
            reference_motion.approve(p, args.get("id"), args.get("approved"))
        elif method == "motionRef.remove":
            reference_motion.remove(p, args.get("id"), p.get("action_nodes"))
        elif method == "motionRef.retryPreview":
            row = reference_motion.entry(p, args.get("id"))
            enqueued = [self.start_job(p, "motion-preview", reference_motion.preview_job(row))]
        elif method == "h3.previewPrompt":
            return motion.preview_node(p, args["action"], args["direction"],
                                       motion.prompt_layer(args.get("global_prompt", p.get("global_prompt"))))
        elif method == "project.template":
            choices = [*project.built_in_templates(args.get("locale")), *p.get("saved_templates")]
            template = next((t for t in choices if t["id"] == args["id"]), None)
            if template is None:
                raise ValueError("Unknown character template")
            p.set("draft", template)
        elif method == "project.edit":
            draft = {k: str(args["draft"].get(k, ""))[:1800] for k in project.EDITABLE}
            draft["id"] = p.get("draft")["id"]
            p.set("draft", draft)
            if args.get("name"):
                p.set("name", str(args["name"])[:120])
        elif method == "project.saveTemplate":
            title = str(args.get("title", "")).strip()[:80]
            if not title:
                raise ValueError("Name the template copy")
            with p.lock:
                p.set("saved_templates", [*p.get("saved_templates"), {**p.get("draft"), "title": title, "id": project.uid()}])
        elif method == "project.position":
            id = args["id"]
            x, y = args["x"], args["y"]
            if args.get("canvas") is True:
                if not isinstance(id, str):
                    raise ValueError("Invalid canvas card")
                if id not in {"design", "motion-refs", "actions", "postprocess", "cadence", "export"}:
                    project.assert_id(id.removeprefix("pixel-"))
                if not (-250000 < x < 250000 and -250000 < y < 250000):
                    raise ValueError("Invalid canvas position")
                with p.lock:
                    positions = p.get("canvas_positions")
                    positions.pop(id, None)
                    if len(positions) >= 2048:
                        positions.pop(next(iter(positions)))
                    p.set("canvas_positions", {**positions, id: {"x": x, "y": y}})
                return None
            if id not in {"design", "masters", "actions", "pixel", "export"}:
                project.assert_id(id)
            if not (-10000 < x < 10000 and -10000 < y < 10000):
                raise ValueError("Invalid canvas position")
            with p.lock:
                positions = p.get("positions")
                if id not in positions and len(positions) >= 80:
                    keep = {"design", "masters", "actions", "pixel", "export", *(row["id"] for row in p.get("action_nodes"))}
                    positions = {key: value for key, value in positions.items() if key in keep}
                p.set("positions", {**positions, id: {"x": x, "y": y}})
            return None
        elif method == "project.branch":
            branch_id = args.get("id")
            with p.lock:
                branches = p.get("branches")
                index = next((i for i, row in enumerate(branches) if row["id"] == branch_id), None)
                if branch_id and index is None:
                    raise ValueError("Action branch not found")
                if args.get("remove") is True:
                    if index is None:
                        raise ValueError("Select an action branch to remove")
                    branches.pop(index)
                    positions = p.get("positions")
                    positions.pop(branch_id, None)
                    p.set("positions", positions)
                else:
                    value = dict(id=branch_id or project.uid(), **motion.draft(args))
                    for reference_id in (value["view_id"], value["identity_id"]):
                        motion.checked_reference(p, reference_id)
                    if index is None:
                        if len(branches) >= 32:
                            raise ValueError("Use at most 32 action branches")
                        branches.append(value)
                    else:
                        branches[index] = value
                p.set("branches", branches)
        elif method == "image.import":
            role = args.get("role")
            if role == "motion-reference":
                image = self.import_checked(p, args, {"provider": "motion-reference"})
                return {"image": image["id"]}
            image = self.import_checked(p, args, {"provider": "imported-png"})
            if role == "reference":
                self.attach_reference(p, image)
            elif role == "identity":
                p.set("identity", image["id"])
            elif role == "master":
                try:
                    if args["direction"] not in runtime.DIRECTIONS:
                        raise ValueError("Choose a master direction")
                    p.accept_master(image["id"], args["direction"])
                except Exception:
                    p.discard_image(image["id"])
                    raise
        elif method == "image.select":
            p.select_design(args["id"])
        elif method == "image.identity":
            if args.get("id"):
                p.artifact(args["id"], "image")
            p.set("identity", args.get("id") or None)
        elif method == "image.master":
            if args["direction"] not in runtime.DIRECTIONS:
                raise ValueError("Choose a master direction")
            p.accept_master(args["id"], args["direction"])
        elif method == "image.fit":
            p.fit_images(self.selected_ids(args["ids"]), args["fit"])
        elif method == "image.clearMaster":
            if args["direction"] not in runtime.DIRECTIONS:
                raise ValueError("Choose a master direction")
            p.clear_master(args["direction"])
        elif method == "image.ownCharacter":
            p.save_workspace(references.without_template(p, self.workspace(p, args["workspace"]), self.template_traits(p)))
        elif method == "queue.restart":
            return self.restart(p, args)
        elif method == "h3.details":
            task = p.job(args["job"])
            if task["kind"] != "h3":
                raise ValueError("Choose an H3 motion task")
            attempt = p.owned("runs", task["id"])
            prompt = task["spec"].get("final_prompt")
            direction_input = None
            receipt = attempt / "job.json"
            if receipt.is_file():
                receipt = install.read_json(receipt)
                prompt_path = attempt / "prompt.txt"
                if not prompt_path.is_file() or core.digest(prompt_path) != receipt["prompt_sha256"]:
                    raise ValueError("The recorded H3 prompt has changed")
                prompt = prompt_path.read_bytes().decode("utf-8")
                if "direction_input_sha256" in receipt:
                    path = attempt / "direction-input.png"
                    if core.digest(path) != receipt["direction_input_sha256"]:
                        raise ValueError("The recorded H3 canvas has changed")
                    direction_input = {"path": pixels.relative(p.root, path), "sha256": receipt["direction_input_sha256"]}
            return {"spec": task["spec"], "prompt": prompt, "detail": task["detail"], "direction_input": direction_input}
        elif method == "h3.recipe":
            if bool(args.get("job")) == bool(args.get("source")):
                raise ValueError("Choose one H3 task or bundled sample")
            if args.get("job"):
                task = p.job(args["job"])
                if task["kind"] != "h3":
                    raise ValueError("Choose an H3 motion task")
                return motion.from_take(p, task["spec"], attempt=p.owned("runs", task["id"]))
            shared = p.artifact(args["source"], "source")["provenance"].get("shared_recipe")
            return motion.from_take(p, shared or self.sample_recipe(p, args["source"], editable=True))
        elif method == "sample.regenerate":
            spec = self.sample_recipe(p, args["source"])
            self.require_h3()
            self.start_job(p, "h3", spec)
        elif method == "h3.enqueue":
            tasks = args.get("clips", [])
            if not isinstance(tasks, list) or not 1 <= len(tasks) <= 32:
                raise ValueError("Choose 1–32 actions")
            specs, seen = [], set()
            for row in tasks:
                spec = motion.compile_take(p, {**args, **row})
                key = spec["action"], spec["direction"]
                if key in seen:
                    raise ValueError("Choose distinct actions and directions")
                seen.add(key)
                if spec["auto_pixels"]:
                    spec["pixel_options"] = pixels.freeze_options({"mode": "toonout"}, {"loop": spec.get("loop", True)}, new_job=True)
                specs.append(("h3", spec, None))
            self.require_h3()
            p.enqueue(specs)
        elif method == "source.import":
            direction = args.get("direction", "S")
            if direction not in runtime.DIRECTIONS:
                raise ValueError("Choose an animation direction")
            entry = project.uid()
            target = p.owned("assets", entry)
            origin = {"provider": "imported-png"}
            if args.get("workflow"):
                work = Path(args["workflow"])
                if not work.is_file() or work.stat().st_size > 8 * 1024**2:
                    raise ValueError("Choose a valid ComfyUI JSON graph")
                payload = install.read_json(work)
                if not isinstance(payload, dict) or not payload:
                    raise ValueError("Invalid native workflow JSON")
                origin = {"provider": "custom-comfy", "workflow": pixels.relative(p.root, target / "workflow.json"),
                          "workflow_sha256": core.digest(work)}
            mode = args.get("mode", "rgba")
            if mode == "toonout":
                master = p.get("masters").get(direction)
                if not master:
                    raise ValueError("Confirm a transparent direction master for ToonOut foreground protection")
                origin.update(master=p.artifact(master, "image"), background="auto")
            source = pixels.ingest(p.root, target, args["paths"], label=str(args.get("label", "Imported animation"))[:120],
                direction=direction, fps=args.get("fps", "24"), durations=args.get("durations"), mode=mode, provenance=origin)
            if args.get("workflow"):
                (target / "workflow.json").write_bytes(work.read_bytes())
                if core.digest(target / "workflow.json") != origin["workflow_sha256"]:
                    raise ValueError("ComfyUI graph changed during import")
            return {"source": p.put("source", source, entry)["id"]}
        elif method == "source.matte_export":
            source = p.artifact(args["source"], "source")
            return {"zip": matte_exchange.export_frames(p.root, source, args["folder"])}
        elif method == "source.matte_import":
            source = p.artifact(args["source"], "source")
            return {"source": matte_exchange.import_frames(p, source, args["path"], args.get("tool"))["id"]}
        elif method == "pixels.enqueue":
            source = p.artifact(args["source"], "source")
            options = (pixels.options_from_draft(source["mode"], args["recipe"], loop=source.get("provenance", {}).get("loop", True))
                       if "recipe" in args else pixels.freeze_options(source, args.get("options", {}), new_job=True))
            pixels.validate_options(source, options)
            enqueued = [self.start_job(p, "pixels", dict(label=source["label"], source=source, options=options))]
        elif method == "pixels.edge_failure":
            job = p.job(args["id"])
            if job["kind"] != "pixels" or job["state"] != "failed":
                return None
            return pixels.edge_failure(p.owned("runs", job["id"]), job["spec"].get("options", {}))
        elif method == "sprites.export":
            def progress(message):
                self.export_progress = message
            try:
                return p.export(args["folder"], args["ids"], args.get("sizes", pixels.DEFAULT_SIZES),
                                tuple(args.get("formats") or project.EXPORT_FORMATS), archive=args.get("zip") is True,
                                metadata=(lambda render: self.clip_metadata(p, render)) if args.get("metadata", True) else None,
                                progress=progress, cancelled=self.stop.is_set, post=self.post.exporter(p),
                                cadence=cadence.Exporter(p),
                                original=args.get("original") is True)
            finally:
                self.export_progress = None
        elif method == "queue.pause":
            p.set("paused", args["paused"] is True)
        elif method == "queue.history":
            if "ids" in args:
                return {"jobs": p.task_statuses(args["ids"])}
            return p.task_page(args["before"], failed=args.get("failed") is True)
        elif method == "queue.archive":
            p.archive_tasks(None if args.get("finished") is True else args["ids"])
        elif method == "take.delete":
            wanted = dict(failed=args.get("failed") is True,
                          **{key: self.selected_ids(args[key]) for key in ("tasks", "sources", "renders") if args.get(key)})
            if not any(wanted.values()) or wanted["failed"] and len(wanted) > 1:
                raise ValueError("Choose tasks, raw clips, finished versions or all failed tasks")
            if args.get("preview") is True:
                going = takes.plan(p, **wanted)
                report = going.summary(p.root)
                report["bytes"] += sum(takes.size(path) for path in takes.service_files(self.home, going.tasks))
                return report
            return dict(self.current(), deleted=self.delete_takes(p, wanted))
        elif method == "project.hide":
            p.hide(args["kind"], args["ids"], args.get("hidden", True))
        elif method == "queue.cancel":
            p.cancel(p.job(args["id"])["id"])
        elif method == "queue.retry":
            job = p.job(args["id"])
            if job["kind"] == "image":
                raise ValueError("Image generation is no longer available")
            if job["state"] == "unknown" and job["kind"] == "h3":
                p.update(job["id"], "reconcile")
                enqueued = [job["id"]]
            elif job["state"] in ("failed", "interrupted", "cancelled"):
                enqueued = p.enqueue([(job["kind"], job["spec"], job["id"])])
            else:
                raise ValueError("This task cannot be retried now")
        elif method == "native.open":
            self.require_native()
            return self.native(p, args.get("job"))
        else:
            raise ValueError("Unsupported Studio operation")
        self.wake.set()
        # The command line waits for exactly the tasks its request created.
        return dict(self.current(), enqueued=enqueued) if enqueued else self.current()

    @staticmethod
    def selected_ids(ids):
        if not isinstance(ids, list) or len(ids) > 2048:
            raise ValueError("Select up to 2048 items")
        return [project.assert_id(id) for id in ids]

    def delete_takes(self, p, wanted):
        going, left = takes.plan(p, **wanted), []
        for id in sorted(going.tasks):
            try:
                self.withdraw_picture(p, id)
            except Notice:
                if not wanted.get("failed"):
                    raise
                left.append(id)
        if left:  # clearing all failures goes on without the ones that have to wait
            wanted = {"tasks": [id for id in going.tasks if id not in left]}
            going = takes.plan(p, **wanted)
        copies = sum(takes.size(path) for path in takes.service_files(self.home, going.tasks))
        going, report = takes.delete(p, **wanted)
        takes.remove_service_files(self.home, going.tasks)
        report.update(bytes=report["bytes"] + copies, left=len(left))
        return report

    def withdraw_picture(self, p, id):
        """Only the task folder names a picture still published for an H3 service, so it is taken back first."""
        receipt = p.owned("runs", id) / "job.json"
        state = install.read_json(receipt) if receipt.is_file() else {}
        if not state.get("repository"):
            return
        try:
            h3_api.PROVIDERS[state["provider"]].clean(self.api_keys.get(state["provider"]), state)
        except (*h3_api.NETWORK, ValueError, TypeError) as error:
            raise Notice("take.pictureLeft", "The reference picture published for this task could not be removed, so its task "
                         f"stays: {str(error)[:200]}", {"repository": state["repository"]}) from error
        core.write_json(receipt, state)

    def update_setup(self, message):
        self.setup_progress = message

    def recorded_prompt(self, p, job):
        """The exact prompt sent to H3, checked against the job receipt."""
        attempt = p.owned("runs", job["id"])
        receipt = attempt / "job.json"
        if receipt.is_file():
            receipt = install.read_json(receipt)
            path = attempt / "prompt.txt"
            if path.is_file() and core.digest(path) == receipt.get("prompt_sha256"):
                return path.read_bytes().decode("utf-8")
            return None
        return job["spec"].get("final_prompt")

    def clip_metadata(self, p, render):
        """Everything needed to trace an exported clip back to its generation, matting and finishing."""
        source = p.artifact(render["source"], "source") if render.get("source") else None
        origin = (source or {}).get("provenance", {})
        info = dict(schema="h3-studio-clip-metadata", schema_version=1, studio=install.RELEASE,
                    clip=dict(id=render["id"], label=render["label"], direction=render["direction"],
                              version=render.get("version"), frame_count=render.get("frame_count"),
                              loop=render.get("options", {}).get("loop", True)),
                    source=None, generation=None, matting=None,
                    finishing=dict(options=render.get("options", {}), result=render.get("finishing")))
        if not source:
            return info
        info["source"] = dict(id=source["id"], provider=origin.get("provider"), mode=source["mode"],
                              size=source.get("size"), frames=len(source["frames"]),
                              **{key: origin[key] for key in ("action", "name", "sample", "sample_recipe", "prompt_id",
                                                              "background", "workflow", "derived_from", "tool")
                                 if origin.get(key) is not None})
        try:
            job = p.job(source["id"])
        except (KeyError, ValueError):
            job = None
        if job and job["kind"] == "h3":
            spec = job["spec"]
            settings = spec.get("settings", {})
            info["generation"] = dict(model="MiniMax H3", seed=spec.get("seed"), prompt=self.recorded_prompt(p, job),
                                      settings={key: settings[key] for key in ("frames", "steps", "fps", "width", "height",
                                                "sampler", "scheduler", "denoise") if key in settings},
                                      weights=[row["id"] for row in install.setup.models() if row["id"] != "toonout"])
            info["generation"]["engine"] = dict(name=origin.get("engine", "comfyui"),
                                                version=origin.get("engine_version"))
        elif recipe := origin.get("shared_recipe"):
            info["generation"] = dict(model="MiniMax H3", seed=recipe["seed"], prompt=recipe["final_prompt"],
                                      settings=recipe["settings"])
        if source["mode"] == "toonout":
            info["matting"] = dict(method="toonout", label="ToonOut (built-in)",
                                   max_edge_fit_error=render.get("options", {}).get("max_edge_fit_error"),
                                   edge_finish=render.get("options", {}).get("edge_finish"))
        elif origin.get("provider") == "external-matte":
            info["matting"] = dict(method="external", tool=origin.get("tool"))
        else:
            info["matting"] = dict(method="already-transparent", provider=origin.get("provider"))
        return info

    def prepare_online(self, cancelled):
        """Runtime first, then weights: the runtime is small and lets ToonOut-only work start sooner."""
        location = self.runtime.locations.locate()
        need_runtime = not (location and location.layout) and bool(self.pack.manifest_sha256)
        need_models = not self.models.inspect()["ready"]
        need_tela = self.engine.get()["engine"] == "tela" and not self.tela.ready()
        steps, step = int(need_runtime) + int(need_models) + int(need_tela), 0
        if need_tela:
            step += 1
            self.tela.install(None, self.update_setup, cancelled=cancelled, step=step, steps=steps)
        if need_runtime:
            step += 1
            self.pack.install(None, self.update_setup, cancelled=cancelled, sources=self.sources.runtime(), step=step, steps=steps)
        if need_models:
            step += 1
            self.models.obtain(self.update_setup, cancelled=cancelled, sources=self.sources.models(), step=step, steps=steps)
        return {"runtime": self.pack.ready(), "models": self.models.inspect()["ready"], "tela": self.tela.ready()}

    def matte(self, p, attempt, source, cancelled, progress, *, max_edge_fit_error, needs_masks=False):
        origin = source["provenance"]
        master = origin.get("master")
        if master is None:
            raise ValueError("Use a confirmed direction master for ToonOut")
        model = self.models.paths()["toonout"]
        layout = self.runtime.layout()
        recipe = {"source": [f["sha256"] for f in source["frames"]], "background": origin.get("background", "auto"),
                  "master": master["sha256"], "model": model, "runtime": layout.record(),
                  "max_edge_fit_error": max_edge_fit_error,
                  # Export-only changes do not invalidate a compatible foreground cache.
                  "core": install.read_json(workflow.DATA / "desktop-pixel-source.json")["matte_cache_revision"]}
        fingerprint = hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()
        key = "recovery-masks-" + fingerprint
        try:
            recovery = p.artifact(key, "recovery")
        except ValueError:
            pass
        else:
            pixels.verified(p.root, recovery["frames"])
            try:
                if needs_masks:
                    edge_worker.verified_masks(p.root, source, recovery)
                return recovery
            except FileNotFoundError:
                pass  # Recompute a missing mask, never treat a changed mask as valid.
        target = attempt / "foreground"
        conf = attempt / "foreground-request.json"
        core.write_json(conf, dict(root=str(p.root), target=str(target), source=source, master=master, model=model,
            birefnet=str(layout.birefnet), background=recipe["background"],
            max_edge_fit_error=max_edge_fit_error))
        if self.runtime.state() and runtime.identify(self.runtime.state()):
            status = generation.request(self.runtime.state()["url"], "/queue")
            if status.get("queue_running") or status.get("queue_pending"):
                raise ValueError("Wait for the native ComfyUI queue before running ToonOut")
        self.foreground_stage(attempt, layout.python, conf, "matte_worker", "toonout", "ToonOut",
                              target, "rgba-hard/*.png", len(source["frames"]), cancelled, progress)
        recovery = install.read_json(target / "recovered.json")
        pixels.verified(p.root, recovery["frames"])
        edge_worker.verified_masks(p.root, source, recovery)
        return p.cache_recovery(key, recovery)

    def repair_edges(self, p, attempt, source, recovery, family, settings, cancelled, progress):
        target, conf = attempt / "edge-repair", attempt / "edge-repair-request.json"
        core.write_json(conf, dict(root=str(p.root), target=str(target), source=source, recovery=recovery,
                                   family=family, settings=settings))
        self.foreground_stage(attempt, self.runtime.layout().python, conf, "edge_worker", "edgeRepair", "Edge repair",
                              target, "*/report.json", len(source["frames"]), cancelled, progress)
        return install.read_json(target / "repaired.json")

    def foreground_stage(self, attempt, python, conf, module, stage, title, target, outputs, total, cancelled, progress):
        with (attempt / f"{stage}.log").open("xb") as log:
            proc = subprocess.Popen([str(python), "-m", f"rift_frame.studio.{module}", str(conf)],
                # Expandable segments hand back fragmented blocks, which lets ToonOut fit beside a desktop on 6 GB cards.
                cwd=attempt, env=dict(runtime.env_for(self.home, self.runtime.source),
                                      PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"), stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, creationflags=runtime.FLAGS)
            end = time.monotonic() + 60 * 60
            try:
                while proc.poll() is None:
                    if cancelled():
                        raise InterruptedError("Foreground processing cancelled")
                    if time.monotonic() > end:
                        raise TimeoutError(f"{title} exceeded its runtime limit")
                    count = len(list(target.glob(outputs)))
                    progress(Progress(f"progress.{stage}", f"{title} {count}/{total}", {"count": count, "total": total}))
                    time.sleep(.6)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
        if proc.returncode:
            failure = target / "quality-failure.json"
            report = install.read_json(failure) if failure.is_file() else {}
            raise pixels.failure_notice(report, title, f"{title} could not process the foreground. See {stage}.log in the task folder.")

    def execute(self, p, task):
        id, spec, kind = task["id"], task["spec"], task["kind"]
        attempt = p.owned("runs", id)
        attempt.mkdir(parents=True, exist_ok=True)
        core.write_json(attempt / "frozen-request.json", spec)
        cancelled = lambda: self.stop.is_set() or p.job(id)["state"] == "cancelling"
        send_gate = lambda: self.submission_gate(cancelled)
        def progress(update):
            self.job_progress = (id, update)
            self.estimating("update", id, update.key, update.values)
            p.progress(id, update.detail)
        if kind != "h3":
            self.estimating("begin", id, kind, spec, None)
        if kind == "h3":
            with self.gpu:
                receipt = attempt / "job.json"
                started = install.read_json(receipt) if receipt.exists() else {}
                # A started task finishes on the engine that took it; a new one uses the current choice.
                engine = started.get("engine") or ("comfyui" if started.get("submission_attempts")
                                                   else self.engine.get()["engine"])
                self.estimating("begin", id, kind, spec, engine, learn=not started)
                if engine == "api":
                    source = runtime.h3_api(self.tela, self.engine.get()["api_provider"], self.api_keys, p.root, attempt,
                                            spec, cancelled=cancelled, progress=progress, closing=self.stop.is_set,
                                            send_gate=send_gate)
                elif engine == "tela":
                    source = runtime.h3_tela(self.tela, self.engine.get(), self.models.paths(), p.root, attempt, spec,
                                             cancelled=cancelled, progress=progress, closing=self.stop.is_set)
                else:
                    source = runtime.h3(self.runtime, p.root, attempt, spec, cancelled=cancelled, progress=progress,
                                        closing=self.stop.is_set, send_gate=send_gate,
                                        tools=lambda: self.video_tools(cancelled, progress))
            p.complete_h3(id, source, spec.get("auto_pixels"), pixel_options=spec.get("pixel_options"))
            return None
        if kind == "motion-preview":
            return self.motion_preview(p, attempt, spec, cancelled, progress)
        if kind == "motion-extract":
            with self.gpu:
                service = self.runtime.ensure(cancelled=cancelled)
                clip = self.verified_clip(p, spec["clip"])
                folder, name = Path(service["base"]) / "input", f"{id}-clip"
                tools = self.video_tools(cancelled, progress)
                progress(Progress("progress.motionExtract", "Reading poses from the reference clip", {}))
                sampled = timeline.prepare(clip, folder, name, spec["start"], spec["end"], spec["speed"], tools=tools,
                                           pad=spec["area"] == "full", cancelled=cancelled)
                graph = motion_graphs.extraction(sampled, id, subject_box=spec["subject_box"],
                                                 area="track" if spec["area"] == "track" else "fixed")
                try:
                    out = runtime.run_motion_graph(service, id, graph, cancelled=cancelled)
                finally:
                    try:  # uncompressed frames; a cancelled ComfyUI on Windows may still hold them
                        (folder / f"{name}.npy").unlink(missing_ok=True)
                    except OSError:
                        pass
            record = reference_motion.finish_extraction(p, spec["reference_motion"], spec, out)
            return {"motion": record["id"]}
        if kind == "pixels":
            source = spec["source"]
            options = pixels.freeze_options(source, spec["options"])
            recovered = repaired = None
            if source["mode"] == "toonout":
                family = edge_worker.repair_family(p.root, source, cancelled) if options["edge_finish"] else None
                if not family:
                    self.estimating("skip", id, "edgeRepair")
                with self.gpu:
                    recovery = self.matte(p, attempt, source, cancelled, progress,
                                          max_edge_fit_error=options["max_edge_fit_error"], needs_masks=bool(family))
                recovered = recovery["frames"]
                if family:
                    repaired = self.repair_edges(p, attempt, source, recovery, family, options["dark_edge_repair"], cancelled, progress)
            render = pixels.process(p.root, attempt / "sprites", source, options, recovered=recovered, repaired=repaired,
                                    cancelled=cancelled, progress=progress)
            return {"render": p.put("render", render, id)["id"]}
        raise ValueError("Unsupported task type")

    @staticmethod
    def verified_clip(p, clip):
        path = core.contained(p.root, clip["path"])
        if core.digest(path) != clip["sha256"]:
            raise ValueError("The reference clip has changed")
        return path

    def video_tools(self, cancelled, progress):
        """The ffprobe and ffmpeg that read clips. The pinned build is fetched once, like the runtime, when it is missing."""
        try:
            return h3_api.tools(self.tela)
        except Notice:
            pass
        # Never wait here: a setup operation may itself be waiting for the GPU this task holds.
        if not self.setup_lock.acquire(blocking=False):
            raise Notice("error.setupBusy", "A setup operation is already running")
        try:
            self.tela.install_tools(None, lambda _: progress(Progress("progress.videoTools", "Downloading the FFmpeg tools", {})),
                                    cancelled, 1, 1)
        except OSError as error:
            if isinstance(error, InterruptedError):
                raise
            raise Notice("h3Setup.apiToolsMissing", f"Download the FFmpeg tools in Settings first ({error})") from error
        finally:
            self.setup_lock.release()
        return h3_api.tools(self.tela)

    def motion_preview(self, p, attempt, spec, cancelled, progress):
        """Probe the clip and make a playable preview with the FFmpeg programs."""
        clip = self.verified_clip(p, spec["clip"])
        out = attempt / "preview"
        tools = self.video_tools(cancelled, progress)
        try:
            preview.make(clip, out, tools=tools, cancelled=cancelled, progress=lambda percent: progress(
                Progress("progress.motionPreview", f"Preparing the clip preview {percent}%", {"percent": percent})))
        except (ValueError, KeyError) as error:
            raise Notice("motionRef.unreadable", f"Studio could not read this video: {error}") from error
        reference_motion.finish_preview(p, spec["reference_motion"], out)
        return {"reference_motion": spec["reference_motion"]}

    def schedule(self):
        while not self.stop.is_set():
            with self.gpu:
                with self.admission:
                    p = self.active
                    task = (p.next_job(can_run=lambda job: self.can_run(p, job))
                            if p and not self.stop.is_set() and not self.preparing_exit
                            and not self.runtime.native_active() else None)
                    self.running_job = bool(task)
                if task:
                    try:
                        self.finish(p, task)
                    finally:
                        with self.admission:
                            self.running_job = False
            if not task:
                self.wake.wait(.5)
                self.wake.clear()

    def finish(self, p, task):
        id = task["id"]
        succeeded = False
        try:
            result = self.execute(p, task)
            if result is not None:
                p.update(id, "done", result=result)
            succeeded = True
        except runtime.PendingSubmission as error:
            p.update(id, "unknown", str(error))
        except (InterruptedError, TimeoutError) as error:
            state = "cancelled" if p.job(id)["state"] == "cancelling" else "interrupted"
            p.update(id, state, str(error))
        except Notice as error:
            p.update(id, "failed", str(error), result={"issue": {"key": error.key, "values": error.values or {}}})
        except Exception as error:
            p.update(id, "failed", str(error))
            traceback.print_exc(file=sys.stderr)
        finally:
            self.job_progress = None
            self.estimating("finish", id, succeeded)

    def admit(self, method):
        with self.admission:
            if self.preparing_exit or self.stop.is_set():
                return False
            if method not in BACKGROUND_READS:
                self.active_requests += 1
            return True

    def request_finished(self, method):
        if method not in BACKGROUND_READS:
            with self.admission:
                self.active_requests -= 1

    def prepare_exit(self):
        with self.admission:
            self.preparing_exit = True
            busy = self.running_job or self.active_requests > 0
        native_busy = self.runtime.exit_admission(True)
        return {"busy": busy or native_busy}

    @contextmanager
    def submission_gate(self, cancelled=lambda: False):
        with self.admission:
            self.admission.wait_for(lambda: not self.preparing_exit or self.stop.is_set())
            if self.stop.is_set() or cancelled():
                raise InterruptedError("Stopped before provider submission")
            yield

    def abort_exit(self):
        try:
            self.runtime.exit_admission(False)
        finally:
            with self.admission:
                self.preparing_exit = False
                self.admission.notify_all()
            self.wake.set()

    def close(self, *, legacy_confirmed=False, drain_requests=None):
        with self.admission:
            self.stop.set()
            self.admission.notify_all()
        self.wake.set()
        self.h3_wake.set()
        if self.scheduler.ident:
            self.scheduler.join(timeout=1)
        if self.h3_preparer:
            self.h3_preparer.join(timeout=2)
        try:
            if self.runtime.close(studio_exit=True, legacy_confirmed=legacy_confirmed) is False:
                print("A legacy ComfyUI instance did not accept shutdown", file=sys.stderr)
        except Exception:
            traceback.print_exc(file=sys.stderr)
        if self.scheduler.ident:
            self.scheduler.join(timeout=1)
        # In the desktop worker, dispatch threads can still be reading a
        # project after stop was set. Drain them before releasing SQLite.
        if drain_requests is not None:
            drain_requests()
        if not self.scheduler.is_alive():
            with self.lock:
                stores = list(self.opened.values())
                self.opened.clear()
                self.active = None
            for store in stores:
                store.close()


def startup_failed(error):
    """Tell the parent why no request will be answered; the full trace goes to its log."""
    if isinstance(error, Notice):
        body = {"key": error.key, "values": error.values or {}}
    else:
        traceback.print_exc(file=sys.stderr)
        body = {"key": "startup.failed", "values": {}}
    print(json.dumps({"event": "startup_failed", "detail": str(error)[:650], **body}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--sample", required=True)
    parser.add_argument("--presets", type=Path)
    parser.add_argument("--runtime-pin", type=Path)
    parser.add_argument("--dev-root", type=Path)
    parser.add_argument("--dev-runtime", type=Path)
    parser.add_argument("--owned-process-tree", action="store_true")
    parser.add_argument("--matting-tool", type=Path, help="Folder with the bundled studio-manifest.json and ZIP")
    parser.add_argument("--matting-url")
    parser.add_argument("--cadence-tool", type=Path, help="The same for the timing editor")
    parser.add_argument("--cadence-url")
    parser.add_argument("--no-online-library", action="store_true")
    parser.add_argument("--update-url", default=updates.UPDATE_URL)
    parser.add_argument("--open", type=Path, help="Project to open instead of the most recent one")
    parser.add_argument("--queue", choices=("all", "own", "none"), default="all",
                        help="Which waiting tasks to run: all, only those requested from this worker, or none")
    parser.add_argument("--no-prepare-h3", action="store_true", help="Do not check or start the local H3 service")
    parser.add_argument("--strict-params", action="store_true", help="Refuse request fields cli_parity.py does not list")
    parser.add_argument("--cli-command", help="The command that started this worker; without it the desktop app did")
    args = parser.parse_args()
    tree = OwnedTree() if args.owned_process_tree else None
    pin = args.runtime_pin.read_text(encoding="utf-8").strip() if args.runtime_pin and args.runtime_pin.is_file() else None
    checkout = None
    if args.runtime_pin is None:
        checkout = args.dev_root
        if checkout is None and args.dev_runtime:
            checkout = Path(__file__).resolve().parents[3]
    lock = home_lock.HomeLock(args.home, kind="cli" if args.cli_command else "gui", command=args.cli_command)
    try:
        # Before Studio opens a project: opening marks running work as interrupted.
        lock.acquire()
        app = Studio(args.home, args.sample, manifest_sha256=pin, preset_folder=args.presets,
                     prepare_h3=not args.no_prepare_h3, checkout=checkout, dev_runtime=args.dev_runtime, matting=args.matting_tool,
                     matting_url=args.matting_url, cadence_tool=args.cadence_tool, cadence_url=args.cadence_url,
                     online_library=not args.no_online_library, update_url=args.update_url,
                     open_root=args.open, queue=args.queue, strict_params=args.strict_params)
    except Exception as error:
        startup_failed(error)
        lock.release()
        return 3
    print(json.dumps({"event": "ready"}), flush=True)
    writing = threading.Lock()

    def reply(message, **body):
        with writing:
            print(json.dumps({"id": message.get("id"), **body}, ensure_ascii=True, separators=(",", ":")), flush=True)

    def respond(message, method):
        try:
            reply(message, result=app.dispatch(method, message.get("params", {})))
        except BrokenPipeError:
            pass  # Electron is already gone. Stdin EOF owns cleanup.
        except Notice as error:
            notice = {"key": error.key, **({"values": error.values} if error.values else {})}
            reply(message, error=str(error)[:650], notice=notice)
        except Exception as error:
            reply(message, error=str(error)[:650])
        finally:
            app.request_finished(method)

    pool = ThreadPoolExecutor(max_workers=4)
    legacy_confirmed = False
    try:
        for line in sys.stdin:
            message = json.loads(line)
            if len(line) > 4 * 1024**2:
                reply(message, error="Studio request is too large", notice={"key": "error.requestTooLarge"})
                continue
            method = message["method"]
            if method == "shutdown.commit":
                legacy_confirmed = message.get("confirmed") is True
                break
            if method == "shutdown.prepare":
                reply(message, result=app.prepare_exit())
            elif method == "shutdown.renew":
                if app.preparing_exit:
                    app.runtime.exit_admission(True)
                reply(message, result=None)
            elif method == "shutdown.abort":
                app.abort_exit()
                reply(message, result=None)
            elif app.admit(method):
                pool.submit(respond, message, method)
            else:
                reply(message, error="Studio is preparing to exit")
    finally:
        if tree:
            tree.arm_deadline()
        try:
            app.close(legacy_confirmed=legacy_confirmed, drain_requests=lambda: pool.shutdown(cancel_futures=True))
        finally:
            lock.release()
            if tree:
                tree.reap()


if __name__ == "__main__":
    sys.exit(main())
