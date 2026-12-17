from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from h3_character_studio.studio import pixels, project
from h3_character_studio.studio.worker import Studio


ROOT = Path(__file__).resolve().parents[1]


class CanvasTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        folder = root / "project"
        folder.mkdir()
        self.studio = Studio(root / "profile", ROOT / "examples/desktop")
        self.addCleanup(self.studio.close)
        self.p = self.studio.open(folder, create=True)
        self.p.set("paused", True)
        self.frames = [root / f"{i}.png" for i in range(2)]
        for i, path in enumerate(self.frames):
            with Image.new("RGBA", (384, 384)) as image:
                image.paste((33, 99, 218, 255), (101 + i, 51, 246 + i, 302))
                image.save(path)
        original = self.p.import_png(self.frames[0])
        self.p.accept_master(original["id"], "S")
        self.action = self.p.get("action_nodes")[0]
        self.id = self.action["id"]

    def workspace(self, **canvas):
        return dict(name="Canvas test", action_nodes=[self.action], pixel_draft={}, canvas_draft=canvas)

    def enqueue(self, process, *, directions=None, workspace=None):
        selection = dict(id=self.id, process=process)
        if directions is not None:
            selection["directions"] = directions
        with patch.object(self.studio.runtime, "layout"), patch.object(self.studio.models, "paths"):
            self.studio.queue_nodes(self.p, dict(workspace=workspace or self.workspace(), actions=[selection]))

    def source(self, *, id=None, action=None, mode="rgba"):
        id = id or project.uid()
        origin = {"action_id": action} if action else {"provider": "imported-png"}
        return pixels.ingest(self.p.root, self.p.owned("assets", id), self.frames, label="Walk · S",
                             direction="S", mode=mode, provenance=origin), id

    def test_generation_mode_and_processing_recipe_are_frozen(self):
        settings = self.workspace(recipes={self.id: {"loop": False, "edge": "0.08", "pivot": "132,240"}})
        self.enqueue(False, workspace=settings)
        self.enqueue(True, workspace=settings)
        newest, older = self.p.snapshot()["jobs"]
        first = self.p.job(older["id"])["spec"]
        chosen = self.p.job(newest["id"])["spec"]
        self.assertFalse(first["auto_pixels"])
        self.assertNotIn("pixel_options", first)
        self.assertTrue(chosen["auto_pixels"])
        self.assertEqual(chosen["pixel_options"]["max_edge_fit_error"], .08)
        self.assertEqual(chosen["pixel_options"]["pivot"], [132, 240])
        self.assertFalse(chosen["pixel_options"]["loop"])
        self.p.save_workspace(self.studio.workspace(self.p, self.workspace(recipes={self.id: {"edge": "0.05"}})))
        source, _ = self.source(id=newest["id"], action=self.id, mode="toonout")
        self.p.complete_h3(newest["id"], source, True, pixel_options=chosen["pixel_options"])
        children = [j for j in self.p.snapshot()["jobs"] if j["kind"] == "pixels"]
        self.assertEqual(len(children), 1)
        self.assertEqual(self.p.job(children[0]["id"])["spec"]["options"], chosen["pixel_options"])

    def test_missing_direction_only_blocks_batches_that_include_it(self):
        self.action["directions"] = ["N", "S"]
        with self.assertRaisesRegex(ValueError, "approved master"):
            self.enqueue(False)
        self.assertEqual(self.p.snapshot()["jobs"], [])
        self.enqueue(False, directions=["S"])
        self.assertEqual([j["direction"] for j in self.p.snapshot()["jobs"]], ["S"])

    def test_explicit_version_and_export_selection_survive_new_sources_and_removal(self):
        raw, old = self.source(action=self.id)
        source = self.p.put("source", raw, old)
        render = self.p.put("render", pixels.process(self.p.root, self.p.owned("runs", project.uid()), source, {}))
        external, external_id = self.source()
        self.p.put("source", external, external_id)
        with self.assertRaisesRegex(ValueError, "does not belong"):
            self.studio.workspace(self.p, self.workspace(inputs={self.id: external_id}))
        settings = self.workspace(inputs={self.id: old, external_id: external_id}, export_sizes=[256], export_ids=[render["id"]])
        self.p.save_workspace(self.studio.workspace(self.p, settings))
        latest, new = self.source(action=self.id)
        self.p.put("source", latest, new)
        reopened = project.Project(self.p.root)
        try:
            self.assertEqual(reopened.get("canvas_draft")["inputs"][self.id], old)
            self.assertEqual(reopened.get("canvas_draft")["export_ids"], [render["id"]])
            self.assertEqual(reopened.get("canvas_draft")["export_sizes"], [256])
        finally:
            reopened.close()
        # Without a choice the export follows the chosen versions, so nothing is filled in.
        self.assertNotIn("export_sizes", self.studio.workspace(self.p, self.workspace())["canvas_draft"])
        settings["action_nodes"] = []
        canvas = self.studio.workspace(self.p, settings)["canvas_draft"]
        self.assertEqual(canvas["inputs"], {old: old, external_id: external_id})
        self.assertEqual(self.p.artifact(render["id"], "render")["source"], old)

    def test_an_imported_clip_can_be_pinned_to_its_matted_version(self):
        raw, original = self.source()
        self.p.put("source", raw, original)
        matted, derived = self.source()
        matted["provenance"].update(branch=original, derived_from=original, provider="external-matte")
        self.p.put("source", matted, derived)
        canvas = self.studio.workspace(self.p, self.workspace(inputs={original: derived}))["canvas_draft"]
        self.assertEqual(canvas["inputs"], {original: derived})
        with self.assertRaisesRegex(ValueError, "does not belong"):
            self.studio.workspace(self.p, self.workspace(inputs={derived: original}))

    def test_groups_left_out_of_export_are_kept_and_checked(self):
        skip = [self.id + "/S", self.id]
        canvas = self.studio.workspace(self.p, self.workspace(export_skip=skip + [self.id]))["canvas_draft"]
        self.assertEqual(canvas["export_skip"], skip)
        self.assertNotIn("export_skip", self.studio.workspace(self.p, self.workspace())["canvas_draft"])
        for bad in (["walk"], [self.id + "/UP"], "r-1", [1]):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Invalid export selection"):
                self.studio.workspace(self.p, self.workspace(export_skip=bad))

    def test_invalid_reusable_recipe_is_rejected_before_generation(self):
        draft = self.workspace(recipes={self.id: {"pivot": "131,240"}})
        with self.assertRaisesRegex(ValueError, "even pivot"):
            self.enqueue(True, workspace=draft)
        self.assertEqual(self.p.snapshot()["jobs"], [])
        self.enqueue(False, workspace=draft)
        self.assertEqual(len(self.p.snapshot()["jobs"]), 1)

    def test_an_incomplete_unrelated_action_can_be_saved_and_does_not_block_submission(self):
        other = {**self.action, "id": project.uid(), "name": "", "common": {**self.action["common"], "steps": None}}
        settings = {**self.workspace(), "action_nodes": [self.action, other]}
        self.enqueue(False, workspace=settings)
        stored = self.p.get("action_nodes")
        self.assertIsNone(stored[1]["common"]["steps"])
        self.assertEqual(stored[1]["name"], "")
        self.assertEqual(len(self.p.snapshot()["jobs"]), 1)

    def test_history_cursor_is_consistent_at_a_shared_timestamp(self):
        ids = sorted(self.p.enqueue([("image", {"label": "Earlier task"}, None)] * 211), reverse=True)
        with self.p.transaction() as db:
            db.execute("UPDATE job SET state='done',created=314")
            db.execute("UPDATE job SET state='queued' WHERE id=?", (ids[-1],))
            db.execute("UPDATE job SET state='failed' WHERE id=?", (ids[-2],))
        snapshot = self.p.snapshot()
        first = snapshot["jobs"][:100]
        second = self.p.task_page(first[-1])
        third = self.p.task_page(second["jobs"][-1])
        self.assertEqual([row["id"] for row in [*first, *second["jobs"], *third["jobs"]]], ids)
        self.assertTrue(second["more"])
        self.assertFalse(third["more"])
        self.assertEqual(snapshot["job_counts"], {"done": 209, "failed": 1, "queued": 1})
        self.assertEqual([row["id"] for row in self.p.task_page(first[-1], failed=True)["jobs"]], [ids[-2]])
        self.p.cancel(ids[-1])
        self.assertNotIn(ids[-1], [row["id"] for row in self.p.snapshot()["jobs"]])
        self.assertEqual(self.p.task_statuses([ids[-1]])[0]["state"], "cancelled")
