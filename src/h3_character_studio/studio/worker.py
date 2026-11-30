"""Stdio JSON-RPC worker for the packaged desktop app and integration tests."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import traceback

from .. import core, generation, workflow
from . import install, pixels, project, runtime
from .codex import Codex


class Studio:
    def __init__(self, home, sample, codex=None, development=None, manifest_sha256=None):
        self.home, self.sample = Path(home).resolve(), Path(sample).resolve()
        self.home.mkdir(parents=True, exist_ok=True)
        self.models = install.Models(self.home)
        self.pack = install.RuntimePack(self.home, manifest_sha256)
        self.runtime = runtime.Runtime(self.home, Path(__file__).resolve().parents[2], self.models, self.pack,
                                       development=development)
        self.codex = Codex(self.home / "codex", codex)
        self.lock = threading.RLock()
        self.gpu = threading.RLock()
        self.setup_lock = threading.Lock()
        self.setup_progress = ""
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.opened = {}
        self.active = None
        self.recent_file = self.home / "recent.json"
        # Only re-open the last project. Queued work in other projects waits until opened.
        self.recent = install.read_json(self.recent_file) if self.recent_file.exists() else []
        if self.recent:
            try:
                self.open(self.recent[0])
            except (OSError, ValueError):
                pass
        self.scheduler = threading.Thread(target=self.schedule, name="studio-queue", daemon=True)
        self.scheduler.start()

    def open(self, root, create=False, name="Untitled character"):
        candidate = Path(root).resolve(strict=True)
        with self.lock:
            project_store = self.opened.get(str(candidate))
            if create or project_store is None:
                project_store = project.Project(candidate, create=create, name=name)
                project_store.recover()
                self.opened[str(candidate)] = project_store
            self.active = project_store
            self.recent = [str(candidate), *(p for p in self.recent if p != str(candidate))][:12]
            core.write_json(self.recent_file, self.recent)
        self.wake.set()
        return project_store

    def open_sample(self):
        meta = install.read_json(self.sample / "sample.json")
        target = self.home / "examples" / meta["id"]
        target.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            if (target / "studio.sqlite").exists():
                return self.open(target)
            with tempfile.TemporaryDirectory(prefix=".sample-", dir=target.parent) as directory:
                staging = Path(directory) / "project"
                staging.mkdir()
                sample = project.Project(staging, create=True, name=meta["name"])
                try:
                    assets = {letter: sample.import_png(core.contained(self.sample, name), name=letter + " · " + meta["name"],
                              provenance={"provider": meta["image_provider"], "sample": True}) for letter, name in meta["masters"].items()}
                    sample.select_design(assets["S"]["id"])
                    for letter, entry in assets.items():
                        sample.accept_master(entry["id"], letter)
                    for clip in meta["clips"]:
                        entry = project.uid()
                        source = pixels.ingest(sample.root, sample.owned("assets", entry),
                            [core.contained(self.sample, p) for p in clip["frames"]], label=clip["label"],
                            direction=clip["direction"], mode=clip.get("mode", "rgba"), fps=clip.get("fps", "24"),
                            durations=clip.get("durations"), provenance={"provider": clip["provider"], "sample": True})
                        source = sample.put("source", source, entry)
                        sample.enqueue([("pixels", {"label": source["label"], "source": source, "options": {}}, None)])
                finally:
                    sample.db.close()
                staging.replace(target)
            return self.open(target)

    def start_job(self, p, kind, spec):
        ids = p.enqueue([(kind, spec, None)])
        self.wake.set()
        return ids[0]

    def current(self):
        return dict(project=self.active.snapshot() if self.active else None, recent=self.recent,
                    templates=project.TEMPLATES, directions=runtime.DIRECTIONS,
                    actions={k: v[0] for k, v in runtime.ACTIONS.items()},
                    pack={"ready": bool(self.runtime.development or self.pack.ready()), "platform": install.platform_id()},
                    models=self.models.inspect(), setup_progress=self.setup_progress,
                    codex_version="0.170.0", native_active=self.runtime.native_active())

    def attach_reference(self, p, asset):
        with p.lock:
            p.set("references", p.get("references") + [asset["id"]])

    def image_prompt(self, p, kind, letter):
        d = p.get("draft")
        refs = [p.artifact(a, "image") for a in p.get("references")][:3]
        if kind == "direction":
            if letter not in runtime.DIRECTIONS or not p.get("selected"):
                raise ValueError("Choose a design and direction first")
            refs = [p.artifact(p.get("selected"), "image"), *refs[:2]]
            who = ("Rotate the exact attached character to a fixed " + runtime.DIRECTIONS[letter] + ". "
                   "Keep proportions, face, colors, outfit and the anatomical side of asymmetric accessories.")
        else:
            who = "Create one new game character in a downward-facing, full-body standing pose."
        return (who + " Use a fixed mildly elevated orthographic camera. Show the whole figure with generous margins. "
                "One PNG with genuine transparent background. No floor, contact shadow, text or panels.\n"
                + "\n".join(f"{key}: {d.get(key, '')}" for key in sorted(project.DRAFT_FIELDS)), refs)

    def native(self, p, job_id):
        if not self.gpu.acquire(blocking=False):
            raise ValueError("Wait for the current Studio GPU task before opening the native workspace")
        try:
            if not job_id:
                return self.runtime.native()
            job = p.job(job_id)
            if job["kind"] != "h3":
                raise ValueError("Choose a generated H3 action to open its native workflow")
            attempt = p.owned("runs", job["id"])
            existing = core.contained(attempt, "workflow.api.json")
            graph = install.read_json(existing)
            state = self.runtime.ensure()
            native_id = "native-" + project.uid()
            image = generation.upload(state["url"], core.contained(attempt, "master.png"), native_id + ".png")
            graph["1"]["inputs"]["image"] = image
            graph["15"]["inputs"]["run_id"] = native_id
            info = generation.request(state["url"], "/object_info")
            target = attempt / native_id / "workflow.json"
            core.write_json(target, workflow.api_to_ui(graph, info))
            core.write_json(target.with_name("workflow.api.json"), graph)
            return self.runtime.native(target)
        finally:
            self.gpu.release()

    def dispatch(self, method, args):
        if method == "state":
            return self.current()
        if method in ("project.open", "project.new", "project.sample"):
            if method == "project.sample":
                self.open_sample()
            else:
                self.open(args["path"], create=method == "project.new", name=args.get("name", "Untitled character"))
            return self.current()
        if method == "asset.path":
            with self.lock:
                p = next((p for p in self.opened.values() if p.get("id") == args["project"]), None)
            if not p:
                raise ValueError("Project preview is not open")
            return p.asset_path(args["path"])
        if method == "codex.status":
            return self.codex.status()
        if method == "codex.login":
            return self.codex.login()
        if method in ("models.register", "models.download", "pack.install"):
            if not self.setup_lock.acquire(blocking=False):
                raise ValueError("A setup operation is already running")
            try:
                self.setup_progress = "Verifying local files"
                if method == "models.register":
                    return self.models.register(args.get("path") or self.models.inspect()["root"])
                if method == "models.download":
                    return self.models.obtain(self.update_setup)
                return self.pack.install(args.get("path"), self.update_setup)
            finally:
                self.setup_progress = ""
                self.setup_lock.release()
        p = self.active
        if method == "native.resume":
            with self.gpu:
                self.runtime.switch("studio")
            self.wake.set()
            return self.current()
        if not p or p.get("id") != args.get("project"):
            raise ValueError("Open a Studio project first, or refresh the active project")
        if method == "project.template":
            choices = [*project.TEMPLATES, *p.get("saved_templates")]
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
            valid = {"design", "masters", "actions", "pixel", "export", *(branch["id"] for branch in p.get("branches"))}
            if id not in valid or not (-10000 < x < 10000 and -10000 < y < 10000):
                raise ValueError("Invalid canvas position")
            with p.lock:
                p.set("positions", {**p.get("positions"), id: {"x": x, "y": y}})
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
                    action, direction = args.get("action"), args.get("direction")
                    if action not in runtime.ACTIONS or direction not in runtime.DIRECTIONS:
                        raise ValueError("Choose an action and direction for the branch")
                    settings = runtime.action_settings(args)
                    background = args.get("background", "auto")
                    if background not in ("auto", "neutral"):
                        raise ValueError("Unknown background mode")
                    value = dict(id=branch_id or project.uid(), action=action, direction=direction,
                                 prompt=str(args.get("prompt", ""))[:4000], seed=str(args.get("seed", "41")),
                                 background=background, **settings)
                    if index is None:
                        if len(branches) >= 32:
                            raise ValueError("Use at most 32 action branches")
                        branches.append(value)
                    else:
                        branches[index] = value
                p.set("branches", branches)
        elif method == "image.import":
            image = p.import_png(args["path"])
            if args.get("role") == "reference":
                self.attach_reference(p, image)
            elif args.get("role") == "master":
                if args["direction"] not in runtime.DIRECTIONS:
                    raise ValueError("Choose a master direction")
                p.accept_master(image["id"], args["direction"])
        elif method == "image.select":
            p.select_design(args["id"])
        elif method == "image.master":
            if args["direction"] not in runtime.DIRECTIONS:
                raise ValueError("Choose a master direction")
            p.accept_master(args["id"], args["direction"])
        elif method == "image.generate":
            kind = args.get("kind", "concept")
            letters = args.get("directions", []) if kind == "direction" else [None]
            if not letters or len(letters) > 8 or len(letters) != len(set(letters)):
                raise ValueError("Choose distinct image directions")
            if not self.codex.status()["signed_in"]:
                raise ValueError("Sign in to Codex in Setup first")
            jobs = []
            for letter in letters:
                asked, refs = self.image_prompt(p, kind, letter)
                jobs.append(("image", dict(label=f"{letter} master candidate" if letter else "Concept candidate",
                            direction=letter, prompt=asked, refs=refs, design=refs[0]["id"] if letter else None), None))
            p.enqueue(jobs)
        elif method == "h3.enqueue":
            self.runtime.layout()
            self.models.paths()
            tasks = args.get("clips", [])
            if not 1 <= len(tasks) <= 32:
                raise ValueError("Choose 1–32 actions")
            settings = runtime.action_settings(args)
            background = str(args.get("background", "auto"))
            if background not in ("auto", "neutral"):
                raise ValueError("Choose Automatic or Neutral ToonOut background")
            seed = str(args.get("seed", "41"))
            if not seed.isascii() or not seed.isdecimal() or len(seed) > 20 or int(seed) >= 2**64:
                raise ValueError("Seed must be an unsigned 64-bit integer")
            masters = p.get("masters")
            specs, seen = [], set()
            for row in tasks:
                action, direction = row.get("action"), row.get("direction")
                key = (action, direction)
                if action not in runtime.ACTIONS or direction not in masters or key in seen:
                    raise ValueError("Each distinct action requires an approved direction master")
                seen.add(key)
                specs.append(("h3", dict(label=runtime.ACTIONS[action][0] + " · " + direction, action=action,
                    direction=direction, prompt=str(row.get("prompt", ""))[:4000], seed=seed, settings=settings,
                    background="#808080" if background == "neutral" else None,
                    master=p.artifact(masters[direction], "image"), auto_pixels=args.get("auto_pixels", True) is True), None))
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
            p.put("source", source, entry)
        elif method == "pixels.enqueue":
            source = p.artifact(args["source"], "source")
            options = args.get("options", {})
            pixels.validate_options(source, options)
            self.start_job(p, "pixels", dict(label=source["label"], source=source, options=options))
        elif method == "sprites.export":
            return p.export(args["folder"], args["ids"])
        elif method == "queue.pause":
            p.set("paused", args["paused"] is True)
        elif method == "queue.cancel":
            p.cancel(p.job(args["id"])["id"])
        elif method == "queue.retry":
            job = p.job(args["id"])
            if job["state"] == "unknown" and job["kind"] == "h3":
                p.update(job["id"], "reconcile")
            elif job["state"] in ("failed", "interrupted", "cancelled"):
                p.enqueue([(job["kind"], job["spec"], job["id"])])
            else:
                raise ValueError("This task cannot be retried now")
        elif method == "native.open":
            return self.native(p, args.get("job"))
        else:
            raise ValueError("Unsupported Studio operation")
        self.wake.set()
        return self.current()

    def update_setup(self, message):
        self.setup_progress = message

    def matte(self, p, attempt, source, cancelled, progress):
        origin = source["provenance"]
        master = origin.get("master")
        if master is None:
            raise ValueError("Use a confirmed direction master for ToonOut")
        model = self.models.paths()["toonout"]
        recipe = {"source": [f["sha256"] for f in source["frames"]], "background": origin.get("background", "auto"),
                  "master": master["sha256"], "model": model["sha256"],
                  "core": core.digest(workflow.DATA / "desktop-pixel-source.json")}
        key = "recovery-" + hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()
        try:
            recovery = p.artifact(key, "recovery")
        except ValueError:
            recovery = None
        if recovery:
            pixels.verified(p.root, recovery["frames"])
            return recovery["frames"]
        layout = self.runtime.layout()
        target = attempt / "foreground"
        conf = attempt / "foreground-request.json"
        core.write_json(conf, dict(root=str(p.root), target=str(target), source=source, master=master, model=model["path"],
            model_sha256=model["sha256"], birefnet=str(layout.birefnet), comfy=str(layout.comfy), background=recipe["background"]))
        if self.runtime.state() and runtime.identify(self.runtime.state()):
            status = generation.request(self.runtime.state()["url"], "/queue")
            if status.get("queue_running") or status.get("queue_pending"):
                raise ValueError("Wait for the native ComfyUI queue before running ToonOut")
        with (attempt / "toonout.log").open("xb") as log:
            proc = subprocess.Popen([str(layout.python), "-m", "h3_character_studio.studio.matte_worker", str(conf)],
                cwd=attempt, env=runtime.env_for(self.home, self.runtime.source), stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, creationflags=runtime.FLAGS)
            end = time.monotonic() + 60 * 60
            try:
                while proc.poll() is None:
                    if cancelled():
                        raise InterruptedError("Foreground processing cancelled")
                    if time.monotonic() > end:
                        raise TimeoutError("ToonOut exceeded its runtime limit")
                    count = len(list((target / "rgba-hard").glob("*.png")))
                    progress(f"ToonOut {count}/{len(source['frames'])}")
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
            message = install.read_json(failure).get("error", "") if failure.exists() else ""
            raise ValueError(message or "ToonOut could not recover the foreground. See toonout.log in the task folder.")
        recovery = install.read_json(target / "recovered.json")
        pixels.verified(p.root, recovery["frames"])
        return p.put("recovery", recovery, key)["frames"]

    def execute(self, p, task):
        id, spec, kind = task["id"], task["spec"], task["kind"]
        attempt = p.owned("runs", id)
        attempt.mkdir(parents=True, exist_ok=True)
        core.write_json(attempt / "frozen-request.json", spec)
        cancelled = lambda: self.stop.is_set() or p.job(id)["state"] == "cancelling"
        progress = lambda message: p.progress(id, message)
        if kind == "image":
            receipt = self.codex.generate(spec["prompt"], pixels.verified(p.root, spec["refs"]), attempt, cancelled=cancelled)
            result = []
            for row in receipt["images"]:
                result.append(p.import_png(attempt / row["path"], name=spec["label"],
                    provenance={**row, "provider": receipt["backend"], "direction": spec["direction"],
                                "design": spec.get("design"), "job": id}))
            return {"images": [item["id"] for item in result]}
        if kind == "h3":
            with self.gpu:
                source = runtime.h3(self.runtime, p.root, attempt, spec, cancelled=cancelled, progress=progress)
            p.complete_h3(id, source, spec.get("auto_pixels"))
            return None
        if kind == "pixels":
            source = spec["source"]
            recovered = None
            if source["mode"] == "toonout":
                with self.gpu:
                    recovered = self.matte(p, attempt, source, cancelled, progress)
            render = pixels.process(p.root, attempt / "sprites", source, spec["options"], recovered=recovered,
                                    cancelled=cancelled, progress=progress)
            return {"render": p.put("render", render, id)["id"]}
        raise ValueError("Unsupported task type")

    def schedule(self):
        while not self.stop.is_set():
            with self.gpu:
                p = self.active
                task = p.next_job() if p and not self.runtime.native_active() else None
                if task:
                    self.finish(p, task)
            if not task:
                self.wake.wait(.5)
                self.wake.clear()

    def finish(self, p, task):
        id = task["id"]
        try:
            result = self.execute(p, task)
            if result is not None:
                p.update(id, "done", result=result)
        except runtime.PendingSubmission as error:
            p.update(id, "unknown", str(error))
        except (InterruptedError, TimeoutError) as error:
            state = "cancelled" if p.job(id)["state"] == "cancelling" else "interrupted"
            p.update(id, state, str(error))
        except Exception as error:
            p.update(id, "failed", str(error))
            traceback.print_exc(file=sys.stderr)

    def close(self):
        self.stop.set()
        self.wake.set()
        self.scheduler.join(timeout=30)
        self.codex.close()
        self.runtime.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--sample", required=True)
    parser.add_argument("--codex")
    parser.add_argument("--runtime-pin", type=Path)
    parser.add_argument("--dev-runtime", type=Path)
    args = parser.parse_args()
    dev = None
    if args.dev_runtime:
        info = install.read_json(args.dev_runtime)
        dev = runtime.Layout(*[Path(info[key]).resolve(strict=True) for key in ("python", "comfy", "birefnet")])
    pin = args.runtime_pin.read_text(encoding="utf-8").strip() if args.runtime_pin and args.runtime_pin.is_file() else None
    app = Studio(args.home, args.sample, args.codex, dev, pin)
    writing = threading.Lock()

    def respond(message):
        try:
            reply = {"id": message["id"], "result": app.dispatch(message["method"], message.get("params", {}))}
        except Exception as error:
            reply = {"id": message.get("id"), "error": str(error)[:650]}
        with writing:
            print(json.dumps(reply, ensure_ascii=True, separators=(",", ":")), flush=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        try:
            for line in sys.stdin:
                if len(line) > 4 * 1024**2:
                    raise ValueError("Studio request is too large")
                message = json.loads(line)
                if message.get("method") == "shutdown":
                    break
                pool.submit(respond, message)
        finally:
            app.close()


if __name__ == "__main__":
    main()
