"""The Studio commands, run as a user would: one process per command, on a throw-away data folder."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import numpy as np
from PIL import Image

from rift_frame.studio import client, home_lock, project, resources, status
from rift_frame.studio.cli import base, session as sessions, system
from rift_frame.studio.messages import Notice

REPO = Path(__file__).resolve().parents[1]


def figure(path, color=(200, 60, 60), size=512, shift=0):
    image = np.zeros((size, size, 4), np.uint8)
    image[60:460, 180 + shift:330 + shift] = (*color, 255)
    Image.fromarray(image, "RGBA").save(path)
    return path


class CliCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.home = cls.fresh("home")

    @classmethod
    def fresh(cls, name):
        home = cls.root / name
        home.mkdir()
        # Never find or start the developer's own H3 service.
        (home / "models.json").write_text(json.dumps({"root": str(home / "no-models")}))
        return home

    @classmethod
    def start(cls, *args, home=None, stdin=subprocess.DEVNULL, **env):
        return subprocess.Popen([sys.executable, "-m", "rift_frame", *map(str, args), "--home", str(home or cls.home)],
                                cwd=cls.root, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                                env={**os.environ, "PYTHONPATH": str(REPO / "src"), "RIFT_FRAME_NO_ONLINE_LIBRARY": "1",
                                     "RIFT_FRAME_DEV_RUNTIME": str(cls.root / "no-runtime"), "LC_ALL": "C.UTF-8", **env})

    @classmethod
    def finish(cls, process, code=0, input=None):
        out, err = process.communicate(input, timeout=120)
        if process.returncode != code:
            raise AssertionError(f"exit {process.returncode}\n{out[-2000:]}\n{err[-3000:]}")
        return json.loads(out) if code == 0 else json.loads(err.splitlines()[-1])

    @classmethod
    def run_cli(cls, *args, code=0, input=None, **options):
        return cls.finish(cls.start(*args, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL, **options), code, input)

    def frames(self, name, count=6):
        folder = self.root / name
        folder.mkdir()
        for index in range(count):
            figure(folder / f"f{index + 1}.png", shift=index)
        return folder


class FirstLibraryCheck(unittest.TestCase):
    def test_a_home_that_never_checked_the_online_list_checks_it_once(self):
        calls = []

        class Session:
            state = {"library": {"status": "idle", "items": [], "mine": []}}

            def call(self, method, **params):
                calls.append(method)
                self.state = {"library": {"status": "ready", "items": [], "mine": []}}

        session = Session()
        self.assertEqual(system.checked(session)["status"], "ready")
        system.checked(session)
        self.assertEqual(calls, ["library.refresh"])  # not again once it has a list, nor when offline


class SavedCases(CliCase):
    def test_save_list_import_rename_and_remove(self):
        home = self.fresh("cases-home")
        run = lambda *args, **kw: self.run_cli(*args, home=home, **kw)  # noqa: E731
        knight = self.root / "knight"
        run("project", "new", knight, "--name", "Knight")
        run("image", "import", figure(self.root / "knight-front.png"), "--role", "direction", "--direction", "S", "--accept",
            "--fit", "original")
        saved = run("library", "save", "--name", "Knight base", "--summary", "Purple cape")["case"]
        self.assertEqual((saved["origin"], saved["example"], saved["name"]["en"]), ("project", False, "Knight base"))
        self.assertEqual(run("library", "save", "--replace", "Knight base", "--name", "Knight v2")["case"]["id"], saved["id"])
        listed = run("library", "list", "--search", "purple")
        self.assertEqual([row["id"] for row in listed["mine"]], [saved["id"]])
        self.assertEqual(run("library", "list", "--search", "nothing-like-this")["mine"], [])
        self.assertEqual(run("library", "list", "--theme", "wuxia", code=2)["key"], "library.noFilters")

        copy = self.root / "from-case"
        self.assertEqual(run("library", "open", "--mine", "Knight v2", copy)["name"], "Knight")  # the project inside keeps its name
        shared = run("library", "export", self.root, "--author", "Tests", "--license", "CC0", "--id", "cli-knight",
                     "--revision", "1")["file"]
        imported = run("library", "import", shared)["case"]
        self.assertEqual((imported["origin"], imported["source"]), ("import", {"id": "cli-knight", "revision": 1}))
        self.assertEqual(run("library", "import", shared, code=2)["key"], "library.mineExists")

        renamed = run("library", "rename", imported["id"], "--name", "Shared knight")["case"]
        self.assertEqual((renamed["name"]["zh-CN"], renamed["summary"]), ("Shared knight", imported["summary"]))
        self.assertEqual(run("library", "remove", "Shared knight", code=2)["key"], "cli.confirm")
        self.assertTrue(run("library", "remove", "Shared knight", "--yes")["removed"])
        self.assertEqual([row["id"] for row in run("library", "list")["mine"]], [saved["id"]])


class ProjectFlow(CliCase):
    """References, motions, imported frames, sprites and export of one project, in the order a user works."""

    def test_from_references_to_an_export(self):
        run = self.run_cli
        hero = self.root / "hero"
        self.assertEqual(run("project", "show", code=2)["key"], "error.projectRequired")
        self.assertEqual(run("project", "new", hero, "--name", "Hero", "--motions", "original")["name"], "Hero")

        front = figure(self.root / "front.png")
        undecided = run("image", "import", front, "--role", "direction", "--direction", "S", "--accept", code=2)
        self.assertEqual((undecided["key"], undecided["values"]["height"]), ("cli.fitChoice", 400))
        self.assertEqual(run("image", "import", front, "--role", "direction", "--direction", "S", "--accept",
                             "--fit", "original")["directions"], ["S"])
        east = figure(self.root / "east.png", color=(60, 60, 200))
        solid = Image.new("RGBA", (512, 512), (0, 255, 0, 255))
        solid.alpha_composite(Image.open(east))
        solid.save(east)
        issues = run("image", "import", east, "--role", "direction", "--direction", "E", code=2)
        self.assertEqual((issues["key"], issues["values"]["issues"][0]["code"]), ("cli.imageIssues", "solidBackground"))
        self.assertEqual(run("image", "import", east, "--role", "direction", "--direction", "E", "--fix",
                             "--fit", "canvas")["directions"], ["E", "S"])
        self.assertEqual([row["fit"] for row in run("image", "fit", "S", "--to", "canvas")["images"]], ["canvas", "canvas"])

        run("action", "remove", "Walk", "--yes")  # what an empty project starts with
        walk = run("action", "add", "walk", "--seed", "7", "--prompt", "detailed_description=Slow steps")
        self.assertEqual((walk["directions"], walk["settings"]["seed"]), (["E", "S"], "7"))
        walk = run("action", "set", "Walk", "--direction", "E", "--seed", "9", "--prompt", "direction_detail=Lean")
        self.assertEqual(walk["overrides"], {"E": {"seed": "9", "prompt_layer": {"direction_detail": "Lean"}}})
        self.assertEqual(walk["prompt"], {"detailed_description": "Slow steps"})
        self.assertIn("Slow steps", run("action", "prompt", "walk", "--direction", "E")["prompt"])
        self.assertIn("unsigned", run("action", "set", "Walk", "--seed", "1x", code=2)["error"])
        self.assertEqual(run("action", "copy", "Walk")["name"], "Walk (copy)")
        self.assertEqual(run("action", "remove", "Walk (copy)", code=2)["key"], "cli.confirm")
        run("action", "remove", "Walk (copy)", "--yes")
        self.assertEqual([row["name"] for row in run("action", "list")["motions"]], ["Walk"])

        # Nothing here can generate: the command says what is missing and leaves no task behind.
        blocked = run("generate", "Walk", code=2)
        self.assertTrue(blocked["key"].startswith("h3Setup."), blocked)
        self.assertEqual(run("queue", "list")["tasks"], [])

        clip = run("source", "import", self.frames("east-frames"), "--direction", "E", "--fps", "12", "--name", "Slash")
        self.assertEqual((clip["frames"], clip["direction"]), (6, "E"))
        run("pixels", "set", clip["id"], "--sizes", "64,128", "--pivot", "128,240")
        self.assertIn("motion", run("pixels", "set", "Walk", "--start", "1", code=2)["error"])
        done = run("pixels", "run")
        self.assertEqual((done["status"], [v["size"] for v in done["finished"][0]["variants"]]), ("done", [64, 128]))
        self.assertTrue(Path(done["finished"][0]["variants"][0]["preview"]).is_file())
        self.assertEqual(run("pixels", "run")["tasks"], [])

        version = done["finished"][0]["id"]
        sheet = run("clip", "sheet", version, "--out", self.root / "review" / "sheet.png", "--columns", "3")
        self.assertEqual((sheet["shown"], sheet["frame_size"]), ([0, 1, 2, 3, 4, 5], [128, 128]))
        with Image.open(sheet["sheet"]) as image:
            self.assertEqual(image.size, (576, 412))
        self.assertTrue(run("post", "set", "--on", "--profile", "auto")["enabled"])
        self.assertTrue(run("clip", "sheet", version, "--out", self.root / "post.png")["postprocessed"])
        self.assertTrue(all(Path(row["post"]).is_file() for row in run("post", "preview", version)["frames"]))

        self.assertEqual(run("cadence", "show")["global"], {"enabled": False, "speed": 1, "fps": 12})
        self.assertEqual(run("cadence", "set", "--on", "--fps", "6")["clips"][0]["frames"], 3)
        [own] = run("cadence", "set", version, "--speed", "0.5")["clips"]
        self.assertEqual((own["own_settings"], own["fps"], own["frames"]), ({"speed": .5}, 6, 3))
        self.assertEqual(run("cadence", "show", version)["steps"], [{"frame": i, "milliseconds": ms} for i, ms in ((0, 333), (2, 334), (4, 333))])
        self.assertEqual(run("cadence", "set", version, "--reset")["clips"][0]["own_settings"], {})
        chosen = run("cadence", "frames", version, "--frames", "5:250,0:80,5:80")
        self.assertEqual((chosen["custom_frames"], [step["frame"] for step in chosen["steps"]]), (True, [5, 0, 5]))
        self.assertFalse(run("cadence", "frames", version, "--clear")["custom_frames"])
        self.assertEqual(len(run("cadence", "scores", version)["scores"]), 6)
        self.assertIn("Give --on", run("cadence", "set", code=2)["error"])
        self.assertFalse(run("cadence", "set", "--reset")["global"]["enabled"])

        plan = run("export", "plan")
        self.assertEqual((plan["sizes"], plan["versions"][0]["finished"]), ([64, 128], version))
        self.assertTrue(run("export", "skip", version)["versions"][0]["skipped"])
        self.assertEqual(run("export", "run", self.root / "out", code=2)["key"], "export.allSkipped")
        run("export", "skip", version, "--undo")
        result = run("export", "run", self.root / "out", "--sizes", "128", "--formats", "frames,atlas", "--zip")
        written = Path(result["folder"])
        self.assertTrue((written / "SHA256SUMS.txt").is_file() and Path(result["zip"]).is_file())
        self.assertEqual(len(list(written.glob("*/128/**/*.png"))), 7)
        self.assertEqual(list(written.rglob("*.webp")), [])

        self.assertEqual(run("project", "hide", version, "--yes")["removed"], [version])
        self.assertEqual(run("export", "plan")["versions"], [])
        run("project", "restore", version)
        self.assertEqual(run("project", "list")["projects"][0]["name"], "Hero")
        shown = run("project", "show")
        self.assertEqual((sorted(shown["directions"]), len(shown["finished"])), (["E", "S"], 1))

        would = run("project", "delete", clip["id"])
        self.assertEqual((would["deleted"], would["would_delete"]["sources"], would["would_delete"]["renders"]), (False, 1, 1))
        self.assertEqual(len(run("project", "show")["finished"]), 1)
        self.assertEqual(run("queue", "delete", "--failed", "--yes")["deleted"]["tasks"], 0)
        self.assertEqual(run("project", "delete", clip["id"], "--yes")["deleted"]["renders"], 1)
        self.assertEqual(run("project", "show")["finished"], [])
        self.assertEqual(list((self.root / "hero" / "runs").iterdir()) if (self.root / "hero" / "runs").is_dir() else [], [])


class QueueAndStarting(CliCase):
    @unittest.skipIf(os.name == "nt", "Windows cannot send Ctrl+C to one child process")
    def test_a_command_runs_only_its_own_tasks_and_ctrl_c_cancels_them(self):
        run, hero = self.run_cli, self.root / "queue"
        run("project", "new", hero, "--motions", "original")
        first = run("source", "import", self.frames("a"), "--name", "First")["id"]
        second = run("source", "import", self.frames("b"), "--name", "Second")["id"]
        [waiting] = run("pixels", "run", first, "--no-wait")["tasks"]
        self.assertEqual(run("status")["project"]["tasks"][0]["id"], waiting)
        self.assertEqual(run("pixels", "run", second)["status"], "done")
        self.assertEqual({row["id"]: row["state"] for row in run("queue", "list")["tasks"]}[waiting], "queued")

        run("queue", "pause")
        self.assertEqual(run("pixels", "run", second, code=2)["key"], "cli.queuePaused")
        run("queue", "resume")
        self.assertEqual(run("queue", "run")["status"], "done")

        long = run("source", "import", self.frames("c", 200), "--name", "Long")["id"]
        process = self.start("pixels", "run", long)
        for line in process.stderr:
            if json.loads(line).get("state") in ("queued", "running"):
                break
        process.send_signal(signal.SIGINT)
        self.assertEqual(self.finish(process, 130)["status"], "cancelled")
        after = run("status")
        self.assertEqual((after["in_use"], after["project"]["tasks"]), (False, []))

    def test_the_reasons_a_command_cannot_start(self):
        run, home = self.run_cli, self.fresh("starting")
        lock = home_lock.HomeLock(home, kind="gui").acquire()
        try:
            busy = run("project", "list", home=home, code=2)
            self.assertEqual((busy["key"], busy["values"]["pid"]), ("startup.busyGui", os.getpid()))
            self.assertIn("desktop app is open", busy["error"])
        finally:
            lock.release()
        lock = home_lock.HomeLock(home, kind="cli", command="rift-frame generate").acquire()
        try:
            inside = run("status", home=home)
            self.assertEqual((inside["in_use"], inside["used_by"]["command"]), (True, "rift-frame generate"))
            busy = run("project", "list", home=home, code=2)
            self.assertEqual((busy["key"], busy["values"]["command"]), ("startup.busyCli", "rift-frame generate"))
        finally:
            lock.release()
        blocked = self.root / "file"
        blocked.write_text("")
        self.assertEqual(run("project", "list", home=blocked / "home", code=2)["key"], "startup.homeUnusable")
        (home / "recent.json").write_text("{broken")
        crashed = run("project", "list", home=home, code=2)
        self.assertEqual(crashed["key"], "startup.failed")
        self.assertIn("JSONDecodeError", crashed["values"]["log_tail"])
        self.assertEqual(run("project", "show", "--project", self.root, home=home, code=2)["key"], "error.notProject")

    def test_data_of_the_old_app_is_not_shadowed_by_a_new_folder(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(resources, "user_data", lambda: Path(folder)):
            self.assertEqual(resources.default_home(), Path(folder) / "Rift Frame/workshop")
            (Path(folder) / "H3 Character Studio").mkdir()
            with self.assertRaises(Notice) as caught:
                resources.default_home()
            self.assertEqual(caught.exception.key, "startup.legacyData")
            self.assertEqual(os.listdir(folder), ["H3 Character Studio"])

    def test_keys_come_from_stdin_or_the_environment_and_are_not_shown(self):
        home, secret = self.fresh("keys"), "sk-secret-value"
        process = self.start("engine", "api-key", "minimax", home=home, stdin=subprocess.PIPE)
        out, err = process.communicate(secret + "\n", timeout=60)
        self.assertEqual(process.returncode, 0, err)
        self.assertNotIn(secret, out + err + (home / "worker.log").read_text())
        has_key = lambda reply: {row["id"]: row["has_key"] for row in reply["providers"]}["minimax"]  # noqa: E731
        self.assertTrue(has_key(json.loads(out)))
        self.assertFalse(has_key(self.run_cli("engine", "api-key", "minimax", "--remove", home=home)))
        self.assertTrue(has_key(self.run_cli("engine", "api-key", "minimax", home=home, RIFT_FRAME_API_KEY=secret)))

    def test_a_stopped_worker_is_reported_with_its_log(self):
        with mock.patch.dict(os.environ, {"RIFT_FRAME_NO_ONLINE_LIBRARY": "1"}):
            worker = client.Worker(self.fresh("stopped"), "rift-frame test")
        try:
            self.assertEqual(status.report(worker.home)["used_by"]["command"], "rift-frame test")
            worker.kill()
            with self.assertRaises(Notice) as caught:
                worker.call("state")
            self.assertEqual(caught.exception.key, "cli.workerStopped")
        finally:
            worker.close()
        self.assertIsNone(home_lock.holder(worker.home))


class NativeComfyUI(CliCase):
    def test_a_hosted_engine_still_names_what_comfyui_itself_lacks(self):
        home, tools = self.fresh("hosted"), self.root / "tools"
        tools.mkdir()
        for name in ("ffmpeg", "ffprobe"):  # only looked up, never run
            tool = tools / (name + (".exe" if os.name == "nt" else ""))
            tool.touch()
            tool.chmod(0o755)
        environment = {"home": home, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
        self.run_cli("project", "new", self.root / "hosted-hero", **environment)
        self.run_cli("engine", "set", "--engine", "api", "--provider", "minimax", **environment)
        # Without a key the engine is blocked too, but a key would not make ComfyUI open.
        missing = self.run_cli("native", "open", code=2, **environment)
        self.assertEqual(missing["key"], "h3Setup.invalidRuntime", missing)
        self.run_cli("engine", "api-key", "minimax", input="test-key", **environment)
        again = self.run_cli("native", "open", code=2, **environment)
        self.assertEqual(again["key"], "h3Setup.invalidRuntime", again)
        self.assertIn("setup show", again["error"])


class FakeWorker:
    """Answers `state` from a script of task lists."""

    def __init__(self, steps, h3="ready"):
        self.steps, self.h3, self.cancelled = steps, h3, []

    def call(self, method, params=None, **_):
        if method == "queue.cancel":
            self.cancelled.append(params["id"])
            self.steps = [[{**row, "state": "cancelled"} for row in self.steps[0]]]
            return {}
        jobs = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        return {"project": {"id": "p", "root": "/p", "jobs": jobs, "sources": [], "renders": [], "action_nodes": []},
                "h3": {"phase": self.h3, "issue": {"key": "h3Setup.startFailed", "detail": "no GPU"}}}


class Following(unittest.TestCase):
    def setUp(self):
        for target in ("rift_frame.studio.cli.session.time.sleep", "rift_frame.studio.cli.session.report"):
            patch = mock.patch(target)
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def job(id, state, **more):
        return {"id": id, "kind": "h3", "label": id, "state": state, "detail": "", **more}

    def test_processing_that_follows_generation_is_waited_for(self):
        clip = self.job("a", "done")
        worker = FakeWorker([[self.job("a", "running")], [clip, self.job("b", "queued", kind="pixels", retry_of="a")],
                             [clip, self.job("b", "done", kind="pixels", retry_of="a"), self.job("other", "queued")]])
        result = sessions.Session(worker, {}).follow(["a"])
        self.assertEqual((result["status"], [row["id"] for row in result["tasks"]]), ("done", ["a", "b"]))
        self.assertEqual(worker.cancelled, [])

    def test_a_task_nothing_will_start_is_withdrawn_with_the_reason(self):
        worker = FakeWorker([[self.job("a", "queued")]], h3="failed")
        with self.assertRaises(Notice) as caught:
            sessions.Session(worker, {}).follow(["a"])
        self.assertEqual((caught.exception.key, worker.cancelled), ("h3Setup.startFailed", ["a"]))
        self.assertIn("no GPU", str(caught.exception))

    def test_names_ids_and_ambiguity(self):
        rows = [{"id": "r-aaaa1", "name": "Walk"}, {"id": "r-aaaa2", "name": "Run"}, {"id": "r-bbbb1", "name": "walk"}]
        find = sessions.Session.find
        self.assertEqual(find(rows, "run", "motion")["id"], "r-aaaa2")
        self.assertEqual(find(rows, "bbbb", "motion")["id"], "r-bbbb1")
        for text, key in (("Walk", "cli.ambiguous"), ("r-aaaa", "cli.ambiguous"), ("Jump", "cli.notFound")):
            with self.assertRaises(Notice) as caught:
                find(rows, text, "motion")
            self.assertEqual(caught.exception.key, key)


class Encoding(CliCase):
    def test_text_crosses_pipes_as_utf_8_whatever_the_system_uses(self):
        legacy = {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
        self.run_cli("project", "new", self.root / "hero", "--name", "阿澄", **legacy)
        self.run_cli("project", "character", "--prompt", "subject_definitions=-", input="银色短发", **legacy)
        shown = json.dumps(self.run_cli("project", "show", **legacy), ensure_ascii=False)
        self.assertIn("阿澄", shown)
        self.assertIn("银色短发", shown)
        self.assertIn("没有", self.run_cli("project", "open", self.root / "没有", code=2, **legacy)["error"])


class Installations(unittest.TestCase):
    def test_every_layout_is_found(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "app/source").mkdir(parents=True)
            (root / "app/runtime-pin.txt").write_text("x")
            found = resources.locate(root / "app/source")
            self.assertEqual((found.kind, found.skills), ("desktop", root / "app/skills"))
            found = resources.locate(root / "venv/lib/site-packages", root / "venv")
            self.assertEqual((found.kind, found.skills), ("wheel", root / "venv/share/rift-frame/skills"))
            args = client.arguments(found, root / "home", "x")
            self.assertEqual(args[args.index("--dev-root") + 1], str(root / "home"))
            self.assertNotIn("--strict-params", args)
        self.assertEqual(resources.locate(REPO / "src").kind, "checkout")


if __name__ == "__main__":
    unittest.main()
