"""Removing clips, finished versions and images from view, and clearing finished task records."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from PIL import Image

from h3_character_studio.studio import canvas, motion, pixels, project, shares
from h3_character_studio.studio.messages import Notice
from h3_character_studio.studio.postprocess import project as post_project
from h3_character_studio.studio.worker import Studio


class RemovalTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="studio-removal-")
        self.addCleanup(t.cleanup)
        self.temp = Path(t.name)
        self.studio = Studio(self.temp / "home", self.temp / "missing-sample")
        self.addCleanup(self.studio.close)
        self.root = self.temp / "project"
        self.root.mkdir()
        self.p = self.studio.open(self.root, create=True, name="Removal")
        self.p.set("paused", True)
        self.files = []
        for i in range(2):
            image = Image.new("RGBA", (256, 256))
            image.paste((110, 30 + i * 9, 10, 255), (60 + i, 20, 160, 198))
            path = self.temp / f"{i}.png"
            image.save(path)
            self.files.append(path)
        self.out = self.temp / "out"
        self.out.mkdir()

    def take(self, **provenance):
        id = project.uid()
        source = self.p.put("source", pixels.ingest(self.root, self.p.owned("assets", id), self.files, label="Walk",
                            direction="S", mode="rgba", provenance={"provider": "imported-png", **provenance}), id)
        render = self.p.put("render", pixels.process(self.root, self.p.owned("runs", project.uid()), source, {}))
        return source, render

    def call(self, method, **args):
        return self.studio.dispatch(method, {"project": self.p.get("id"), **args})

    def ids(self, kind):
        return [row["id"] for row in self.p.snapshot()[kind]]

    def test_a_removed_version_leaves_lists_pins_and_export_until_restored(self):
        source, render = self.take()
        self.p.set("canvas_draft", {"inputs": {source["id"]: source["id"]}, "export_ids": [render["id"]]})
        self.call("project.hide", kind="render", ids=[render["id"]])
        snapshot = self.p.snapshot()
        self.assertEqual(self.ids("renders"), [])
        self.assertEqual(self.ids("sources"), [source["id"]])
        self.assertEqual([(row["kind"], row["id"]) for row in snapshot["removed"]], [("render", render["id"])])
        self.assertEqual(snapshot["canvas_draft"]["export_ids"], [])
        self.assertEqual(snapshot["canvas_draft"]["inputs"], {source["id"]: source["id"]})
        with self.assertRaises(Notice) as raised:
            self.call("sprites.export", folder=str(self.out), ids=[render["id"]])
        self.assertEqual(raised.exception.key, "error.removedArtifact")
        self.assertEqual(list(self.out.iterdir()), [])
        # A stale draft from the window cannot pin it again.
        saved = canvas.workspace(self.p, {"export_ids": [render["id"]]}, [])
        self.assertEqual(saved["export_ids"], [])
        self.call("project.hide", kind="render", ids=[render["id"]], hidden=False)
        self.assertEqual(self.ids("renders"), [render["id"]])
        self.assertEqual(self.p.snapshot()["removed"], [])
        self.assertTrue(Path(self.call("sprites.export", folder=str(self.out), ids=[render["id"]])["folder"]).is_dir())

    def test_removing_a_clip_takes_its_finished_versions_but_keeps_its_files(self):
        source, render = self.take()
        kept, other = self.take()
        self.p.set("canvas_draft", {"inputs": {source["id"]: source["id"]}, "export_ids": [render["id"], other["id"]]})
        self.p.hide("source", [source["id"]])
        snapshot = self.p.snapshot()
        self.assertEqual(self.ids("sources"), [kept["id"]])
        self.assertEqual(self.ids("renders"), [other["id"]])
        self.assertEqual([(row["kind"], row["renders"]) for row in snapshot["removed"]], [("source", 1)])
        self.assertEqual(snapshot["canvas_draft"], {"inputs": {}, "export_ids": [other["id"]]})
        self.assertTrue((self.root / source["frames"][0]["path"]).is_file())
        self.assertEqual(canvas.workspace(self.p, {"inputs": {source["id"]: source["id"]}}, [])["inputs"], {})
        sampled = post_project.sprite_paths(self.p)
        self.assertTrue(sampled and all(path.startswith("runs/") for path in sampled))
        self.assertFalse(any(row["path"] in sampled for row in render["variants"][0]["frames"]))
        self.p.hide("source", [source["id"]], False)
        self.assertEqual(sorted(self.ids("renders")), sorted([render["id"], other["id"]]))

    def test_a_shared_example_keeps_the_removed_original_of_a_shown_clip(self):
        original, _ = self.take()
        derived, render = self.take(derived_from=original["id"])
        self.p.hide("source", [original["id"]])
        result = shares.sample_result(self.p, self.p.snapshot(), lambda store, row: None)
        self.assertEqual(sorted(row["id"] for row in result["sources"]), sorted([original["id"], derived["id"]]))
        self.assertEqual([row["id"] for row in result["renders"]], [render["id"]])

    def test_a_version_removed_with_its_clip_is_listed_once(self):
        source, render = self.take()
        self.p.hide("render", [render["id"]])
        self.p.hide("source", [source["id"]])
        self.assertEqual([(row["kind"], row["renders"]) for row in self.p.snapshot()["removed"]], [("source", 1)])
        self.p.hide("source", [source["id"]], False)
        self.assertEqual([row["kind"] for row in self.p.snapshot()["removed"]], ["render"])

    def test_a_removed_image_cannot_be_chosen_as_a_reference(self):
        spare = self.p.import_png(self.files[1])
        self.p.hide("image", [spare["id"]])
        with self.assertRaises(Notice) as raised:
            motion.checked_reference(self.p, spare["id"])
        self.assertEqual(raised.exception.key, "error.imageRemoved")
        # Editing a take that used it brings the same image back instead of copying it again.
        reference = {"path": spare["path"], "sha256": spare["sha256"]}
        self.assertEqual(motion.editor_image(self.p, reference, "view"), spare["id"])
        self.assertIn(spare["id"], self.ids("images"))

    def test_images_in_use_cannot_be_removed(self):
        design = self.p.import_png(self.files[0])
        spare = self.p.import_png(self.files[1])
        self.call("image.identity", id=design["id"])
        with self.assertRaises(Notice) as raised:
            self.call("project.hide", kind="image", ids=[design["id"]])
        self.assertEqual(raised.exception.key, "error.imageInUse")
        self.assertIn(design["id"], self.p.snapshot()["images_in_use"])
        self.call("project.hide", kind="image", ids=[spare["id"]])
        self.assertEqual(self.ids("images"), [design["id"]])
        self.call("project.hide", kind="image", ids=[spare["id"]], hidden=False)
        self.assertEqual(self.ids("images"), [design["id"], spare["id"]])
        with self.assertRaises(ValueError):
            self.call("project.hide", kind="motion", ids=[spare["id"]])
        with self.assertRaises(ValueError):
            self.call("project.hide", kind="render", ids=[spare["id"]])


class TaskRecordTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="studio-tasks-")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.p = project.Project(self.root, create=True)
        self.addCleanup(self.p.close)
        self.p.set("paused", True)

    def job(self, state, prior=None, kind="pixels"):
        id, = self.p.enqueue([(kind, {"label": state}, prior)])
        self.p.update(id, state)
        return id

    def test_clearing_keeps_active_tasks_and_failures_count_until_retried_or_cleared(self):
        done, failed, retried = self.job("done"), self.job("failed"), self.job("failed")
        queued = self.job("queued")
        retry = self.job("done", retried)
        snapshot = self.p.snapshot()
        self.assertEqual(snapshot["failed_open"], 1)
        self.assertEqual(snapshot["job_counts"], {"done": 2, "failed": 2, "queued": 1})
        self.assertEqual({row["id"]: row["retried"] for row in snapshot["jobs"]}[retried], True)
        self.p.archive_tasks([failed, queued])
        snapshot = self.p.snapshot()
        self.assertEqual(snapshot["failed_open"], 0)
        self.assertNotIn(failed, [row["id"] for row in snapshot["jobs"]])
        self.assertIn(queued, [row["id"] for row in snapshot["jobs"]])
        self.p.archive_tasks(None)
        snapshot = self.p.snapshot()
        self.assertEqual([row["id"] for row in snapshot["jobs"]], [queued])
        self.assertEqual(snapshot["job_counts"], {"queued": 1})
        self.assertEqual([row["id"] for row in self.p.task_page({"id": queued, "created": 1e11})["jobs"]], [queued])
        self.assertEqual(self.p.job(done)["state"], "done")  # the record stays for retries and receipts
        self.assertEqual(self.p.job(retry)["archived"], 1)
        with self.assertRaises(ValueError):
            self.p.archive_tasks([])

    def test_a_task_with_an_unknown_outcome_can_be_abandoned_or_removed(self):
        abandoned, removed, waiting = (self.job("unknown", kind="h3") for _ in range(3))
        self.p.update(abandoned, "unknown", "Cannot find the original ComfyUI instance.")
        self.p.cancel(abandoned)
        record = self.p.job(abandoned)
        self.assertEqual(record["state"], "cancelled")
        self.assertIn("Cannot find the original ComfyUI instance.", record["detail"])  # the reason stays
        self.p.archive_tasks([removed])
        self.assertEqual((self.p.job(removed)["state"], self.p.job(removed)["archived"]), ("cancelled", 1))
        self.p.archive_tasks(None)  # clearing finished tasks leaves an unanswered one alone
        snapshot = self.p.snapshot()
        self.assertEqual([row["id"] for row in snapshot["jobs"]], [waiting])
        self.assertEqual(snapshot["job_counts"], {"unknown": 1})

    def test_failed_history_lists_only_unresolved_failures(self):
        retried = self.job("failed")
        retry = self.job("failed", retried)
        open_failure = self.job("failed")
        newest = self.job("done")
        page = self.p.task_page({"id": newest, "created": 1e11}, failed=True)["jobs"]
        self.assertEqual(sorted(row["id"] for row in page), sorted([retry, open_failure]))

    def test_projects_from_before_task_clearing_open(self):
        id = self.job("failed")
        self.p.close()
        # closing(): the connection's own context manager only commits, and Windows keeps an open file locked.
        with closing(sqlite3.connect(self.root / "studio.sqlite")) as db, db:
            db.execute("ALTER TABLE job DROP COLUMN archived")
            db.execute("DELETE FROM project WHERE key='hidden'")
        reopened = project.Project(self.root)
        self.addCleanup(reopened.close)
        snapshot = reopened.snapshot()
        self.assertEqual(snapshot["failed_open"], 1)
        self.assertEqual(snapshot["hidden"], {"source": [], "render": [], "image": []})
        self.assertEqual(json.loads(json.dumps(snapshot["removed"])), [])
        plan = reopened.db.execute("EXPLAIN QUERY PLAN SELECT 1 FROM job WHERE retry_of=?", (id,)).fetchall()
        self.assertIn("job_retry", " ".join(str(tuple(row)) for row in plan))


if __name__ == "__main__":
    unittest.main()
