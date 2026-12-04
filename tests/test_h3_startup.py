import hashlib
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from h3_character_studio import core
from h3_character_studio.studio import install, project, runtime, worker


REPO = Path(__file__).resolve().parents[1]


class H3StartupTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.model_root = self.root / "models"
        self.model_bytes = b"verified local H3 model fixture"
        self.model_manifest = [dict(id="h3-model", subdir="weights", file="h3.bin", size=len(self.model_bytes),
                                    sha256=hashlib.sha256(self.model_bytes).hexdigest())]
        self.patch(install.setup, "model_root", return_value=self.model_root)
        self.patch(install.setup, "models", return_value=self.model_manifest)
        self.patch(install.urllib.request, "urlopen", side_effect=AssertionError("startup must stay offline"))
        self.ensure = self.patch(runtime.Runtime, "ensure", return_value={})
        self.patch(runtime.Runtime, "running", return_value=True)

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def write_weights(self, root, data=None):
        model = root / "weights/h3.bin"
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(self.model_bytes if data is None else data)

    def launch(self, *, development=True):
        studio = worker.Studio(self.root / "profile", REPO / "examples/desktop", prepare_h3=True,
                               development=object() if development else None,
                               manifest_sha256=None if development else "0" * 64)
        self.addCleanup(studio.close)
        return studio

    def wait_for_phase(self, studio, phase):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = studio.current()
            if state["h3"]["phase"] == phase:
                return state
            time.sleep(.02)
        self.fail(f"Expected H3 {phase}, last state was {studio.current()['h3']}")

    def wait_for_job(self, store, job, state):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if store.job(job)["state"] == state:
                return
            time.sleep(.02)
        self.fail(f"Expected job {state}, last state was {store.job(job)['state']}")

    def test_verified_weights_start_h3_and_are_reused_after_restart(self):
        self.write_weights(self.model_root)
        digest = self.patch(core, "digest", wraps=core.digest)
        first = self.launch()
        self.assertTrue(self.wait_for_phase(first, "ready")["models"]["ready"])
        self.ensure.assert_called_once()
        digest.assert_called_once()
        first.close()

        second = self.launch()
        self.assertTrue(self.wait_for_phase(second, "ready")["models"]["ready"])
        self.assertEqual(self.ensure.call_count, 2)
        digest.assert_called_once()

    def test_missing_runtime_is_reported_without_touching_local_weights(self):
        self.write_weights(self.model_root)
        digest = self.patch(core, "digest", side_effect=AssertionError("cannot start without the runtime"))
        studio = self.launch(development=False)
        state = self.wait_for_phase(studio, "blocked")
        self.assertEqual(state["h3"]["issue"]["key"], "h3Setup.runtimeMissing")
        self.assertEqual(state["models"]["files"][0]["status"], "unverified")
        self.ensure.assert_not_called()
        digest.assert_not_called()

    def test_known_missing_weights_are_reported_before_hashing(self):
        self.model_manifest.append({**self.model_manifest[0], "id": "missing-model", "file": "missing.bin"})
        self.write_weights(self.model_root)
        digest = self.patch(core, "digest", side_effect=AssertionError("a missing file must be shown first"))
        studio = self.launch()
        self.assertEqual(self.wait_for_phase(studio, "blocked")["h3"]["issue"],
                         {"key": "h3Setup.modelsMissing", "values": {"count": 1}})
        digest.assert_not_called()
        self.ensure.assert_not_called()

    def test_selecting_existing_models_rechecks_and_starts_h3(self):
        studio = self.launch()
        status = self.wait_for_phase(studio, "blocked")["h3"]
        self.assertEqual(status["issue"]["key"], "h3Setup.modelsMissing")
        self.ensure.assert_not_called()

        selected = self.root / "previously downloaded"
        self.write_weights(selected)
        studio.dispatch("models.select", {"path": str(selected)})
        self.assertEqual(self.wait_for_phase(studio, "ready")["models"]["root"], str(selected.resolve()))
        self.ensure.assert_called_once()

    def test_start_failure_can_retry_with_verified_models(self):
        self.write_weights(self.model_root)
        self.ensure.side_effect = [ValueError("fixture driver error"), {}]
        digest = self.patch(core, "digest", wraps=core.digest)
        studio = self.launch()
        status = self.wait_for_phase(studio, "failed")["h3"]
        self.assertEqual(status["issue"], {"key": "h3Setup.startFailed", "detail": "fixture driver error"})

        studio.dispatch("h3.check", {})
        self.wait_for_phase(studio, "ready")
        self.assertEqual(self.ensure.call_count, 2)
        digest.assert_called_once()

    def test_close_cancels_automatic_verification_without_starting_runtime(self):
        self.write_weights(self.model_root)
        verifying = threading.Event()

        def digest(_file, *, cancelled):
            verifying.set()
            while not cancelled():
                time.sleep(.01)
            raise InterruptedError("verification cancelled")

        self.patch(core, "digest", side_effect=digest)
        studio = self.launch()
        self.assertTrue(verifying.wait(5))
        self.assertEqual(studio.current()["h3"]["phase"], "verifying")
        self.assertEqual(studio.prepare_exit(), {"busy": False})
        studio.close()
        self.assertFalse(studio.h3_preparer.is_alive())
        self.ensure.assert_not_called()

    def test_waiting_gpu_jobs_stay_queued_while_recovery_and_rgba_continue(self):
        folder = self.root / "project"
        folder.mkdir()
        store = project.Project(folder, create=True)
        try:
            unsubmitted, submitted, toonout, rgba = store.enqueue([
                ("h3", {"label": "unsubmitted"}, None),
                ("h3", {"label": "submitted"}, None),
                ("pixels", {"label": "ToonOut", "source": {"mode": "toonout"}}, None),
                ("pixels", {"label": "RGBA", "source": {"mode": "rgba"}}, None),
            ])
            store.update(unsubmitted, "running")
            store.update(submitted, "running")
            core.write_json(store.owned("runs", submitted) / "job.json", {"submission_attempts": 1})
        finally:
            store.close()
        core.write_json(self.root / "profile" / "recent.json", [str(folder)])
        self.write_weights(self.model_root)
        release_hash = threading.Event()
        digest = core.digest

        def wait_before_hash(path, *, cancelled):
            while not release_hash.wait(.02):
                install.check_stop(cancelled)
            return digest(path, cancelled=cancelled)

        self.patch(core, "digest", side_effect=wait_before_hash)
        self.patch(worker.Studio, "execute", return_value={})
        studio = self.launch()
        opened = studio.active
        self.wait_for_phase(studio, "verifying")
        self.wait_for_job(opened, submitted, "done")
        self.wait_for_job(opened, rgba, "done")
        self.assertEqual(opened.job(unsubmitted)["state"], "reconcile")
        self.assertEqual(opened.job(toonout)["state"], "queued")

        release_hash.set()
        self.wait_for_phase(studio, "ready")
        self.wait_for_job(opened, unsubmitted, "done")
        self.wait_for_job(opened, toonout, "done")

        self.write_weights(self.model_root, b"changed since verification")
        self.wait_for_phase(studio, "blocked")
        waiting = studio.start_job(opened, "h3", {"label": "wait for verified weights"})
        offline = studio.start_job(opened, "pixels", {"label": "RGBA", "source": {"mode": "rgba"}})
        self.wait_for_job(opened, offline, "done")
        self.assertEqual(opened.job(waiting)["state"], "queued")

    def test_owned_runtime_not_yet_listening_does_not_count_as_busy(self):
        home = self.root / "startup-profile"
        service = runtime.Runtime(home, self.root, install.Models(home), install.RuntimePack(home))
        instance = "a" * 32
        service.instance = service.starting_instance = instance
        service.process = mock.Mock()
        with mock.patch.object(service, "state", return_value=dict(instance=instance, key="fixture",
                               base=str(home / "comfy" / instance), url="http://127.0.0.1:14081")), \
                mock.patch.object(runtime.generation, "request") as request:
            self.assertFalse(service.exit_admission(True))
            request.assert_not_called()

    def test_temporary_weight_read_failure_leaves_scheduler_alive(self):
        self.write_weights(self.model_root)
        studio = self.launch()
        self.wait_for_phase(studio, "ready")
        folder = self.root / "project"
        folder.mkdir()
        opened = studio.open(folder, create=True)
        inspect = studio.models.inspect
        transient = True

        def inspect_after_error():
            nonlocal transient
            if transient:
                transient = False
                raise FileNotFoundError("model file moved during inspection")
            return inspect()

        with mock.patch.object(studio.models, "inspect", side_effect=inspect_after_error), \
                mock.patch.object(studio, "execute", return_value={}):
            job = studio.start_job(opened, "h3", {"label": "wait for model inspection"})
            self.wait_for_job(opened, job, "done")
        self.assertFalse(transient)
        self.assertTrue(studio.scheduler.is_alive())

    def test_paths_return_the_registry_snapshot_that_was_verified(self):
        self.write_weights(self.model_root)
        models = install.Models(self.root / "profile")
        self.assertTrue(models.register(self.model_root)["ready"])
        old = models.stored()
        replaced = {"root": str(self.root / "replacement"), "files": {}}
        with mock.patch.object(models, "stored", side_effect=[old, replaced]) as stored:
            self.assertEqual(models.paths(), old["files"])
        stored.assert_called_once()

    def test_model_folder_cannot_change_during_a_task(self):
        self.write_weights(self.model_root)
        studio = self.launch()
        self.wait_for_phase(studio, "ready")
        folder = self.root / "project"
        folder.mkdir()
        opened = studio.open(folder, create=True)
        replacement = self.root / "replacement"
        replacement.mkdir()
        started, finish = threading.Event(), threading.Event()

        def execute(_project, _task):
            started.set()
            finish.wait(5)
            return {}

        with mock.patch.object(studio, "execute", side_effect=execute):
            job = studio.start_job(opened, "h3", {"label": "using the old model folder"})
            try:
                self.assertTrue(started.wait(5))
                self.assertFalse(studio.current()["models"]["selectable"])
                with self.assertRaisesRegex(ValueError, "current task"):
                    studio.dispatch("models.select", {"path": str(replacement)})
                self.assertEqual(studio.models.stored()["root"], str(self.model_root.resolve()))
            finally:
                finish.set()
            self.wait_for_job(opened, job, "done")
