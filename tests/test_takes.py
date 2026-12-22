"""Deleting tasks, clips and finished versions for good: records and files, and nothing others still use."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

from PIL import Image

from rift_frame import core
from rift_frame.studio import canvas, pixels, project, shares, takes
from rift_frame.studio.messages import Notice
from rift_frame.studio.worker import Studio


class DeletionTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="studio-takes-")
        self.addCleanup(t.cleanup)
        self.temp = Path(t.name).resolve()
        self.home = self.temp / "home"
        self.studio = Studio(self.home, self.temp / "missing-sample")
        self.addCleanup(self.studio.close)
        self.root = self.temp / "project"
        self.root.mkdir()
        self.p = self.studio.open(self.root, create=True, name="Takes")
        self.p.set("paused", True)
        self.files = []
        for i in range(2):
            image = Image.new("RGBA", (256, 256))
            image.paste((110, 30 + i * 9, 10, 255), (60 + i, 20, 160, 198))
            self.files.append(self.temp / f"{i}.png")
            image.save(self.files[-1])

    def job(self, state, kind="h3", spec=None, prior=None, files=("job.json", "logs/run.log")):
        id, = self.p.enqueue([(kind, {"label": "Walk · S", **(spec or {})}, prior)])
        self.p.update(id, state)
        for name in files:
            path = self.root / "runs" / id / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("{}")
        return id

    def source(self, id=None, group="assets", **provenance):
        id = id or project.uid()
        return self.p.put("source", pixels.ingest(self.root, self.p.owned(group, id) / "raw", self.files, label="Walk", direction="S",
                          mode="rgba", provenance={"provider": "imported-png", **provenance}), id)

    def render(self, source):
        id = self.job("done", "pixels", {"source": source}, files=())
        return self.p.put("render", pixels.process(self.root, self.p.owned("runs", id) / "sprites", source, {}), id)

    def recovery(self, owner, source):
        """A matte kept in the folder of the task that made it."""
        folder = self.root / "runs" / owner / "foreground"
        folder.mkdir(parents=True)
        shutil.copy(self.files[0], folder / "0.png")
        return self.p.cache_recovery("recovery-masks-" + owner, {
            "source": source["id"], "frames": [{"path": f"runs/{owner}/foreground/0.png"}]})

    def delete(self, **wanted):
        return self.studio.dispatch("take.delete", {"project": self.p.get("id"), **wanted})["deleted"]

    def preview(self, **wanted):
        return self.studio.dispatch("take.delete", {"project": self.p.get("id"), "preview": True, **wanted})

    def refused(self, key, **wanted):
        before = sorted(self.root.rglob("*"))
        with self.assertRaises(Notice) as raised:
            self.delete(**wanted)
        self.assertEqual(raised.exception.key, key)
        self.assertEqual([p for p in sorted(self.root.rglob("*")) if p.suffix != ".sqlite-journal"], before)

    def folder(self, group, id):
        return self.root / group / id

    def export(self, render, name):
        out = self.temp / name
        out.mkdir()
        folder = Path(self.p.export(out, [render["id"]], original=True)["folder"])
        return {path.relative_to(folder).as_posix(): core.digest(path) for path in folder.rglob("*.png")}

    def test_all_failed_tasks_go_with_their_files_and_nothing_else(self):
        failed, archived, cancelled = self.job("failed"), self.job("failed", "pixels"), self.job("cancelled")
        waiting, lost = self.job("queued"), self.job("unknown")
        source = self.source()
        self.p.archive_tasks([archived])
        expected = self.preview(failed=True)
        self.assertEqual({k: expected[k] for k in ("tasks", "sources", "renders")}, {"tasks": 2, "sources": 0, "renders": 0})
        self.assertGreater(expected["bytes"], 0)
        self.assertTrue(self.folder("runs", failed).is_dir())  # looking changes nothing
        self.assertEqual(self.delete(failed=True), {**expected, "left": 0})
        self.assertEqual({row["id"] for row in self.p.snapshot()["jobs"]}, {cancelled, waiting, lost})
        for id in (failed, archived):
            self.assertFalse(self.folder("runs", id).exists())
            with self.assertRaises(ValueError):
                self.p.job(id)
        for id in (cancelled, waiting, lost):
            self.assertTrue(self.folder("runs", id).is_dir())
        self.assertTrue(self.folder("assets", source["id"]).is_dir())
        self.assertFalse((self.root / "trash").exists())
        self.delete(tasks=[cancelled])
        self.assertFalse(self.folder("runs", cancelled).exists())
        self.assertEqual(self.delete(failed=True)["tasks"], 0)

    def test_a_clip_goes_with_every_version_task_and_choice(self):
        id = self.job("done")
        source = self.source(id, "runs")
        first, second = self.render(source), self.render(source)
        failed = self.job("failed", "pixels", {"source": source})
        self.recovery(failed, source)
        kept = self.source()
        other = self.render(kept)
        before = self.export(other, "before")
        self.p.hide("render", [first["id"]])
        self.p.set("canvas_draft", {"inputs": {source["id"]: source["id"], kept["id"]: kept["id"]}, "recipes": {source["id"]: {}},
                                    "export_ids": [second["id"], other["id"]], "export_skip": [source["id"] + "/S"]})
        self.p.set("pixel_draft", {source["id"]: {}, kept["id"]: {}})
        report = self.delete(sources=[source["id"]])
        self.assertEqual((report["sources"], report["renders"], report["tasks"]), (1, 2, 4))
        for gone in (id, first["id"], second["id"], failed):
            self.assertFalse(self.folder("runs", gone).exists())
        snapshot = self.p.snapshot()
        self.assertEqual([row["id"] for row in snapshot["sources"]], [kept["id"]])
        self.assertEqual([row["id"] for row in snapshot["renders"]], [other["id"]])
        self.assertEqual((snapshot["removed"], snapshot["hidden"]["render"], self.p.items("recovery")), ([], [], []))
        self.assertEqual(snapshot["canvas_draft"], {"inputs": {kept["id"]: kept["id"]}, "recipes": {}, "export_ids": [other["id"]],
                                                    "export_skip": []})
        self.assertEqual(list(snapshot["pixel_draft"]), [kept["id"]])
        self.assertEqual(self.export(other, "after"), before)
        # An unsaved draft in the window may still name what was deleted.
        saved = canvas.workspace(self.p, {"inputs": {source["id"]: source["id"]}, "export_ids": [second["id"]]}, [])
        self.assertEqual((saved["inputs"], saved["export_ids"]), ({}, []))
        self.p.close()
        reopened = project.Project(self.root)
        self.addCleanup(reopened.close)
        reopened.recover()
        self.assertEqual([row["id"] for row in reopened.snapshot()["sources"]], [kept["id"]])

    def test_a_done_task_takes_its_clip_and_one_version_leaves_the_clip(self):
        id = self.job("done")
        source = self.source(id, "runs")
        first, second = self.render(source), self.render(source)
        numbers = {row["id"]: row["version"]["number"] for row in self.p.snapshot()["renders"]}
        before = self.export(first, "before")
        self.delete(renders=[second["id"]])
        self.assertFalse(self.folder("runs", second["id"]).exists())
        self.assertEqual(self.export(first, "after"), before)
        third = self.render(source)
        self.assertGreater(next(r["version"]["number"] for r in self.p.snapshot()["renders"] if r["id"] == third["id"]),
                           numbers[second["id"]])  # a number never comes to mean another version
        report = self.delete(tasks=[id])
        self.assertEqual((report["sources"], report["renders"]), (1, 2))
        self.assertEqual(self.p.snapshot()["sources"], [])

    def test_a_matte_another_version_uses_stays_until_that_version_goes(self):
        source = self.source()
        failed = self.job("failed", "pixels", {"source": source})
        record = self.recovery(failed, source)
        render = self.render(source)
        with self.p.transaction() as db:
            row = {**self.p.artifact(render["id"]), "inputs": [record["frames"][0]["path"]] * 2}
            db.execute("UPDATE artifact SET data=? WHERE id=?", (json.dumps(row), render["id"]))
        self.delete(failed=True)
        self.assertEqual([p.name for p in self.folder("runs", failed).iterdir()], ["foreground"])
        self.assertEqual([row["id"] for row in self.p.items("recovery")], [record["id"]])
        self.delete(renders=[render["id"]])
        self.assertFalse(self.folder("runs", failed).exists())
        self.assertEqual(self.p.items("recovery"), [])
        self.assertTrue(self.folder("assets", source["id"]).is_dir())

    def test_an_older_version_without_recorded_inputs_keeps_the_matte(self):
        source = self.source()
        failed = self.job("failed", "pixels", {"source": source})
        self.recovery(failed, source)
        render = self.render(source)
        with self.p.transaction() as db:
            row = {k: v for k, v in self.p.artifact(render["id"]).items() if k != "inputs"}
            db.execute("UPDATE artifact SET data=? WHERE id=?", (json.dumps(row), render["id"]))
        self.delete(tasks=[failed])
        self.assertTrue((self.folder("runs", failed) / "foreground/0.png").is_file())

    def test_a_matte_nobody_uses_goes_with_its_failed_task_unless_a_waiting_task_may(self):
        source = self.source()
        first, second = (self.job("failed", "pixels", {"source": source}) for _ in range(2))
        self.recovery(first, source)
        self.recovery(second, source)
        self.delete(tasks=[first])
        self.assertFalse(self.folder("runs", first).exists())
        self.job("queued", "pixels", {"source": source}, prior=second)
        self.delete(tasks=[second])
        self.assertTrue((self.folder("runs", second) / "foreground/0.png").is_file())

    def test_tasks_that_run_wait_or_may_still_finish_are_refused(self):
        source = self.source()
        for state in ("queued", "running", "cancelling", "reconcile"):
            with self.subTest(state=state):
                id = self.job(state, "pixels", {"source": source})
                self.refused("take.busy", tasks=[id])
                self.refused("take.busy", sources=[source["id"]])
                self.p.update(id, "failed")
        self.refused("take.unknown", tasks=[self.job("unknown")])
        self.refused("take.gone", tasks=[project.uid()])
        for wanted in ({}, {"tasks": ["../../etc"]}, {"tasks": [source["id"]], "failed": True}):
            with self.subTest(wanted=wanted), self.assertRaises(ValueError):
                self.delete(**wanted)

    def test_a_retry_of_a_deleted_task_still_completes(self):
        failed = self.job("failed")
        retry = self.job("running", prior=failed)
        self.delete(tasks=[failed])
        self.p.complete_h3(retry, self.p.artifact(self.source()["id"]), False)
        self.assertEqual(self.p.job(retry)["state"], "done")

    def test_a_clip_made_from_a_deleted_one_can_still_be_shared(self):
        original = self.source()
        derived = self.source(derived_from=original["id"])
        self.render(derived)
        self.delete(sources=[original["id"]])
        result = shares.sample_result(self.p, self.p.snapshot(), lambda store, row: None)
        self.assertEqual([row["id"] for row in result["sources"]], [derived["id"]])
        self.assertNotIn("derived_from", result["sources"][0]["provenance"])

    @unittest.skipIf(os.name == "nt", "symbolic links need a privilege on Windows")
    def test_links_never_lead_a_deletion_out_of_the_project(self):
        outside = self.temp / "outside"
        outside.mkdir()
        (outside / "mine.txt").write_text("keep")
        linked = self.job("failed", files=())
        (self.root / "runs").mkdir(exist_ok=True)
        (self.root / "runs" / linked).symlink_to(outside)
        with self.assertRaises(ValueError):
            self.delete(tasks=[linked])
        inside = self.job("failed")
        (self.root / "runs" / inside / "link").symlink_to(outside)
        self.delete(tasks=[inside])
        self.assertEqual((outside / "mine.txt").read_text(), "keep")

    def test_a_locked_file_leaves_everything_in_place(self):
        failed = self.job("failed")
        real, calls = os.rename, []

        def rename(source, target):
            calls.append(source)
            if Path(source).name == "logs" and "trash" not in Path(source).parts:
                raise PermissionError("in use")
            return real(source, target)
        with mock.patch.object(takes.os, "rename", rename), mock.patch.object(takes.time, "sleep"):
            self.refused("take.filesInUse", tasks=[failed])
        self.assertGreater(len(calls), 3)
        self.assertEqual(self.p.job(failed)["state"], "failed")

    def test_a_crash_leaves_everything_or_nothing(self):
        for committed in (False, True):
            with self.subTest(committed=committed):
                failed = self.job("failed")
                before = sorted(p.name for p in self.folder("runs", failed).rglob("*"))
                trash = self.p.owned_trash()
                (trash / "runs").mkdir(parents=True)
                core.write_json(trash / takes.PLAN, {"ids": [failed]})
                (trash / "runs" / failed).mkdir()
                os.rename(self.folder("runs", failed) / "logs", trash / "runs" / failed / "logs")
                if committed:
                    with self.p.transaction() as db:
                        db.execute("DELETE FROM job WHERE id=?", (failed,))
                self.p.recover()
                self.assertFalse((self.root / "trash").exists())
                if not committed:
                    self.assertEqual(sorted(p.name for p in self.folder("runs", failed).rglob("*")), before)

    def test_copies_in_the_comfyui_folders_go_too(self):
        failed, other = self.job("failed"), self.job("done")
        base = self.home / "comfy/instance"
        for id in (failed, other):
            (base / "output/rift-frame" / id).mkdir(parents=True)
            (base / "output/rift-frame" / id / "raw.json").write_text("{}")
            (base / "input").mkdir(exist_ok=True)
            for name in (f"{id}.png", f"{id}-identity.png"):
                (base / "input" / name).write_text("x")
        self.delete(tasks=[failed])
        self.assertEqual({p.name for p in (base / "input").iterdir()}, {f"{other}.png", f"{other}-identity.png"})
        self.assertEqual([p.name for p in (base / "output/rift-frame").iterdir()], [other])

    def test_a_published_picture_is_taken_back_before_its_task_goes(self):
        stuck, plain = self.job("failed"), self.job("failed")
        core.write_json(self.folder("runs", stuck) / "job.json",
                        {"engine": "api", "provider": "modelscope", "repository": "someone/rift-frame-ref-1"})
        service = "rift_frame.studio.h3_api.ModelScope.hub_call"
        with mock.patch(service, side_effect=OSError("offline")):
            self.refused("take.pictureLeft", tasks=[stuck])
            report = self.delete(failed=True)
            self.assertEqual((report["tasks"], report["left"]), (1, 1))
            with self.assertRaises(ValueError):
                self.p.job(plain)
        with mock.patch(service, return_value={}) as hub:
            self.delete(failed=True)
        self.assertEqual(hub.call_args.args[:2], ("DELETE", "/api/v1/models/someone/rift-frame-ref-1"))
        self.assertFalse(self.folder("runs", stuck).exists())


if __name__ == "__main__":
    unittest.main()
