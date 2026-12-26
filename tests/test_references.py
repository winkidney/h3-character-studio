"""Changing or removing a reference picture reaches every place that would send the old one to H3."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from PIL import Image

from rift_frame.studio import presets, project, references, shares, workspace_ops as ops
from rift_frame.studio.messages import Notice
from rift_frame.studio.worker import Studio

import character_fixture


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ReferenceCase(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="studio-references-")
        self.addCleanup(t.cleanup)
        self.temp = Path(t.name).resolve()
        self.studio = Studio(self.temp / "home", online_library=False)
        self.addCleanup(self.studio.close)
        ready = mock.patch.object(self.studio, "require_h3")
        ready.start()
        self.addCleanup(ready.stop)
        self.count = 0

    def picture(self, *, opaque=False):
        self.count += 1
        image = Image.new("RGBA", (800, 900), (0, 0, 0, 0) if not opaque else (9, 200, 9, 255))
        image.paste((200, 20 + self.count * 9, 40, 255), (250, 60, 520 + self.count, 860))
        path = self.temp / f"picture-{self.count}.png"
        image.save(path)
        return path

    def call(self, method, **args):
        return self.studio.dispatch(method, {"project": self.p.get("id"), **args})

    def create(self):
        root = self.temp / f"project-{self.count}"
        root.mkdir()
        self.count += 1
        self.studio.dispatch("project.new", {"path": str(root), "name": "Hero", "template": "basic"})
        self.p = self.studio.active
        self.p.set("paused", True)

    def from_template(self, traits=character_fixture.TRAITS):
        """A project started from someone else's shared character, as from the case library."""
        (self.temp / "author").mkdir()
        author = project.Project(self.temp / "author", create=True)
        try:
            character_fixture.make_project(author, self.temp / "author-pictures", traits=traits)
            share = shares.export_share(author, self.temp, {"id": "test-hero", "revision": 1, "name": "Test Hero",
                                                            "author": "Studio tests", "license": "Test fixture"},
                                        lambda store, row: None)
        finally:
            author.close()
        case = self.studio.dispatch("library.import", {"path": share})
        root = self.temp / "from-template"
        root.mkdir()
        self.studio.dispatch("library.open", {"id": case, "mine": True, "mode": "template", "path": str(root)})
        self.p = self.studio.active
        self.p.set("paused", True)

    def put(self, direction, path=None):
        path = path or self.picture()
        self.call("image.import", role="master", direction=direction, path=str(path))
        return digest(path)

    def design(self):
        path = self.picture()
        self.call("image.import", role="identity", path=str(path))
        return digest(path)

    @property
    def draft(self):
        return ops.workspace(self.p.snapshot())

    def node(self, action):
        return next(row for row in self.p.get("action_nodes") if row["common"]["action"] == action)

    def edit(self, id, change):
        draft = self.draft
        self.call("project.save", **{**draft, "action_nodes": [change(row) if row["id"] == id else row for row in draft["action_nodes"]]})

    def generate(self, action="walk", direction="S"):
        """Queue one take; returns the task and the digests of the pictures it sends."""
        state = self.call("h3.enqueueNodes", workspace=self.draft, actions=[
            {"id": self.node(action)["id"], "directions": [direction], "process": False}])
        return state["enqueued"][0], self.sent(state["enqueued"][0])

    def sent(self, id):
        spec = self.p.job(id)["spec"]
        return spec["generation_reference"]["sha256"], (spec.get("identity_reference") or {}).get("sha256")

    def row(self, id):
        return next(row for row in self.p.snapshot()["jobs"] if row["id"] == id)

    def restart(self, *ids):
        return self.call("queue.restart", ids=list(ids), workspace=self.draft)


class NewProject(ReferenceCase):
    def setUp(self):
        super().setUp()
        self.create()
        self.old = self.put("S"), self.design()

    def test_new_takes_use_replaced_pictures_and_no_removed_design(self):
        self.assertEqual(self.generate()[1], self.old)
        new = self.put("S"), self.design()
        self.assertEqual(self.generate()[1], new)
        self.call("image.identity", id="")
        self.assertEqual(self.generate()[1], (new[0], None))
        self.assertIsNone(self.studio.current()["project"]["template_left"])

    def test_a_removed_direction_is_never_replaced_by_the_old_picture(self):
        master = self.p.get("masters")["S"]
        self.call("image.clearMaster", direction="S")
        self.assertEqual(self.p.get("masters"), {})
        with self.assertRaises(Notice) as raised:
            self.generate()
        self.assertEqual(raised.exception.key, "error.masterRequired")
        source = self.p.artifact(master, "image")["provenance"]["source"]
        self.assertNotIn(source, self.p.images_in_use())
        self.call("image.master", direction="S", id=source)  # it can be chosen again
        self.assertEqual(self.generate()[1], self.old)

    def test_a_reused_recipe_follows_the_project(self):
        job, _ = self.generate()
        recipe = self.call("h3.recipe", job=job)
        self.assertEqual((recipe["draft"]["view_id"], recipe["draft"]["identity_id"]), ("", ""))
        self.assertEqual((recipe["use_identity"], recipe["own_references"]), (True, False))
        node = ops.action_from_recipe(recipe)
        self.call("project.save", **ops.add_action(self.draft, node))
        new = self.put("S"), self.design()
        state = self.call("h3.enqueueNodes", workspace=self.draft, actions=[{"id": node["id"], "process": False}])
        self.assertEqual(self.sent(state["enqueued"][0]), new)

    def test_a_recipe_with_other_pictures_pins_them_until_the_motion_follows_the_project(self):
        job, _ = self.generate()
        new = self.put("S"), self.design()
        recipe = self.call("h3.recipe", job=job)
        self.assertTrue(recipe["own_references"])
        node = ops.action_from_recipe(recipe)
        self.assertEqual(len(ops.own_references(node)), 2)
        self.call("project.save", **ops.add_action(self.draft, node))
        queue = lambda: self.sent(self.call("h3.enqueueNodes", workspace=self.draft, actions=[  # noqa: E731
            {"id": node["id"], "process": False}])["enqueued"][0])
        self.assertEqual(queue(), self.old)
        self.edit(node["id"], references.follow_project)
        self.assertEqual(queue(), new)

    def test_a_recipe_without_a_design_stays_without_one(self):
        self.edit(self.node("walk")["id"], lambda row: {**row, "use_identity": False})
        job, sent = self.generate()
        self.assertIsNone(sent[1])
        self.assertFalse(ops.action_from_recipe(self.call("h3.recipe", job=job))["use_identity"])

    def test_a_waiting_task_says_its_pictures_changed_and_can_take_the_new_ones(self):
        waiting, _ = self.generate()
        untouched, _ = self.generate("idle-breathe")
        self.edit(self.node("idle-breathe")["id"], lambda row: {**row, "use_identity": False})
        self.assertFalse(self.row(waiting)["outdated"])
        new = self.put("S"), self.design()
        self.assertTrue(self.row(waiting)["outdated"])
        self.assertTrue(self.p.task_statuses([waiting])[0]["outdated"])
        self.assertEqual(self.sent(waiting), self.old)  # what is queued never changes silently
        state = self.restart(waiting)
        self.assertEqual((self.p.job(waiting)["state"], state["dropped"]), ("cancelled", []))
        self.assertEqual(self.sent(state["enqueued"][0]), new)
        self.assertEqual(self.p.job(untouched)["state"], "queued")

    def test_a_waiting_task_whose_picture_is_gone_is_only_cancelled(self):
        waiting, _ = self.generate()
        self.call("image.clearMaster", direction="S")
        self.assertTrue(self.row(waiting)["outdated"])
        state = self.restart(waiting)
        self.assertEqual((state["enqueued"], state["dropped"], self.p.job(waiting)["state"]), ([], [waiting], "cancelled"))

    def test_a_retry_offers_the_old_or_the_current_pictures(self):
        failed, _ = self.generate()
        self.p.update(failed, "failed", "x")
        self.assertFalse(self.row(failed)["outdated"])
        new = self.put("S"), self.old[1]
        self.assertTrue(self.row(failed)["outdated"])
        self.assertEqual(self.sent(self.call("queue.retry", id=failed)["enqueued"][0]), self.old)
        again = self.restart(failed)["enqueued"][0]
        self.assertEqual((self.sent(again), self.p.job(again)["retry_of"]), (new, failed))

    def test_a_task_that_started_or_lost_its_motion_is_not_restarted(self):
        id, _ = self.generate()
        self.p.update(id, "running")
        with self.assertRaises(Notice) as raised:
            self.restart(id)
        self.assertEqual(raised.exception.key, "reference.started")
        self.p.update(id, "failed")
        self.call("project.save", **{**self.draft, "action_nodes": []})
        with self.assertRaises(Notice) as raised:
            self.restart(id)
        self.assertEqual(raised.exception.key, "reference.noMotion")
        self.assertNotIn("outdated", self.row(id))

    def test_a_refused_picture_leaves_no_trace(self):
        images, folders = self.p.items("image"), sorted((self.p.root / "assets").iterdir())
        with self.assertRaises(Notice):
            self.put("S", self.picture(opaque=True))
        with self.assertRaises(Notice) as raised:  # the same picture for two directions
            source = self.p.artifact(self.p.get("masters")["S"])["provenance"]["source"]
            self.put("N", self.p.root / self.p.artifact(source)["path"])
        self.assertEqual(raised.exception.key, "master.sameSource")
        self.assertEqual(self.p.items("image"), images)
        self.assertEqual(sorted((self.p.root / "assets").iterdir()), folders)


class TemplateProject(ReferenceCase):
    def test_a_template_names_what_is_left_of_its_character_and_drops_it_on_request(self):
        self.from_template()
        left = self.p.get("masters"), self.studio.current()["project"]["template_left"]
        self.assertEqual((len(left[0]), len(left[1]["cells"]), bool(left[1]["traits"])), (8, 9, True))
        kind = self.p.get("action_nodes")[0]["common"]["action"]
        direction = self.p.get("action_nodes")[0]["directions"][0]
        template = self.generate(kind, direction)[1]
        design = self.design()
        # Only the design changed: the first frame still shows the template's character.
        self.assertEqual(self.generate(kind, direction)[1], (template[0], design))
        self.assertEqual(len(self.studio.current()["project"]["template_left"]["cells"]), 8)
        view = self.put(direction)
        motions = [(row["name"], row["common"], row["prompt_layer"]) for row in self.p.get("action_nodes")]
        state = self.call("image.ownCharacter", workspace=self.draft)
        self.assertIsNone(state["project"]["template_left"])
        self.assertEqual((list(self.p.get("masters")), self.p.get("global_prompt")), ([direction], {}))
        self.assertEqual([(row["name"], row["common"], row["prompt_layer"]) for row in self.p.get("action_nodes")], motions)
        self.assertEqual(self.generate(kind, direction)[1], (view, design))

    def test_a_rewritten_description_is_kept(self):
        self.from_template()
        self.call("project.save", **{**self.draft, "global_prompt": {"retention_analysis": "A red scarf."}})
        self.call("image.ownCharacter", workspace=self.draft)
        self.assertEqual(self.p.get("global_prompt"), {"retention_analysis": "A red scarf."})
        self.assertIsNone(self.p.get("identity"))

    def test_a_motion_pinned_to_a_template_picture_is_freed(self):
        self.from_template()
        source = self.p.artifact(self.p.get("masters")["S"])["provenance"]["source"]
        walk = self.p.get("action_nodes")[0]
        self.edit(walk["id"], lambda row: {**row, "common": {**row["common"], "identity_id": source}})
        self.call("image.ownCharacter", workspace=self.draft)
        self.assertEqual(self.p.get("action_nodes")[0]["common"]["identity_id"], "")

    def test_projects_from_a_former_built_in_character_know_its_description(self):
        # Before 0.11 such a project recorded only the character's id; its pictures are inside the project.
        self.create()
        for role, path in character_fixture.pictures(self.temp / "built-in").items():
            ident = self.p.import_png(path, provenance={"provider": "studio-preset", "preset": "acheng", "asset_role": role})["id"]
            if role == "design":
                self.p.select_design(ident)
                self.p.save_workspace({"identity": ident})
            else:
                self.p.accept_master(ident, role)
        self.p.save_workspace({"preset": "acheng", "template_traits": None,
                               "global_prompt": {"retention_analysis": presets.traits("acheng")}})
        left = self.studio.current()["project"]["template_left"]
        self.assertEqual((len(left["cells"]), left["traits"]), (9, presets.traits("acheng")))


if __name__ == "__main__":
    unittest.main()
