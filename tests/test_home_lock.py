import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from rift_frame.studio import home_lock, project
from rift_frame.studio.messages import Notice

REPO = Path(__file__).resolve().parents[1]


class HomeLockTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "workshop"
        self.home.mkdir()
        # Never find or start the developer's own H3 service.
        (self.home / "models.json").write_text(json.dumps({"root": str(self.home / "no-models")}))

    def worker(self, *extra):
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "rift_frame.studio.worker", "--home", str(self.home),
             "--sample", str(REPO / "examples/desktop"), "--no-online-library", *extra],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
            env=dict(os.environ, PYTHONPATH=str(REPO / "src")))

        def stop():
            if process.poll() is None:
                process.kill()
            process.wait()
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()
        self.addCleanup(stop)
        return process

    def first(self, process):
        return json.loads(process.stdout.readline())

    def test_a_second_worker_says_who_uses_the_folder_and_leaves_running_work_alone(self):
        folder = self.home.parent / "hero"
        folder.mkdir()
        store = project.Project(folder, create=True)
        (self.home / "recent.json").write_text(json.dumps([str(folder)]))
        app = self.worker()
        self.assertEqual(self.first(app), {"event": "ready"})
        store.set("paused", True)  # or the open app would start the task itself
        [job] = store.enqueue([("pixels", {"label": "walk"}, None)])
        store.update(job, "running")

        second = self.worker("--cli-command", "rift-frame project list")
        failure = self.first(second)
        self.assertEqual(second.wait(timeout=20), 3)
        self.assertEqual((failure["event"], failure["key"]), ("startup_failed", "startup.busyGui"))
        self.assertEqual(failure["values"]["pid"], app.pid)
        self.assertIn(str(app.pid), failure["detail"])
        self.assertEqual(store.job(job)["state"], "running")
        store.close()

        app.stdin.close()
        app.wait(timeout=20)
        self.assertFalse((self.home / home_lock.OWNER).exists())
        self.assertIsNone(home_lock.holder(self.home))

    def test_the_desktop_app_learns_which_command_is_running(self):
        command = self.worker("--cli-command", "rift-frame generate")
        self.first(command)
        self.assertEqual(home_lock.holder(self.home)["command"], "rift-frame generate")
        failure = self.first(self.worker())
        self.assertEqual(failure["key"], "startup.busyCli")
        self.assertEqual(failure["values"]["command"], "rift-frame generate")

    def test_a_killed_owner_leaves_no_lock_behind(self):
        app = self.worker()
        self.first(app)
        app.send_signal(signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        app.wait(timeout=20)
        self.assertTrue((self.home / home_lock.OWNER).exists())
        self.assertIsNone(home_lock.holder(self.home))
        self.assertEqual(self.first(self.worker()), {"event": "ready"})

    def test_a_short_owner_is_waited_for(self):
        lock = home_lock.HomeLock(self.home, kind="cli", command="rift-frame project list").acquire()
        with self.assertRaises(Notice):
            home_lock.HomeLock(self.home, kind="gui").acquire(wait=0)
        lock.release()
        started = time.monotonic()
        home_lock.HomeLock(self.home, kind="gui").acquire().release()
        self.assertLess(time.monotonic() - started, 1)

    def test_an_unusable_folder_is_named(self):
        blocked = self.home.parent / "file"
        blocked.write_text("")
        self.home = blocked / "workshop"
        failure = self.first(self.worker())
        self.assertEqual(failure["key"], "startup.homeUnusable")
        self.assertEqual(failure["values"]["path"], str(self.home))
        self.assertTrue(failure["values"]["reason"])

    def test_an_unexpected_startup_error_keeps_its_reason(self):
        (self.home / "recent.json").write_text("{")
        process = self.worker()
        failure = self.first(process)
        self.assertEqual((failure["event"], failure["key"]), ("startup_failed", "startup.failed"))
        self.assertIn("Expecting", failure["detail"])
        self.assertEqual(process.wait(timeout=20), 3)
        self.assertIsNone(home_lock.holder(self.home))


if __name__ == "__main__":
    unittest.main()
