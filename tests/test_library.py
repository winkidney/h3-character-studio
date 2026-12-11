import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from PIL import Image, ImageDraw

from h3_character_studio import core
from h3_character_studio.studio import library, motion, pixels, project, shares
from h3_character_studio.studio.messages import Notice
from h3_character_studio.studio.worker import Studio


REPO = Path(__file__).resolve().parents[1]


class StaticFiles:
    def __init__(self):
        self.files, self.requests = {}, []

    def __call__(self, request, timeout):
        path = request.full_url.removeprefix(library.ORIGIN)
        self.requests.append(path)
        if path not in self.files:
            raise OSError("offline fixture")
        return io.BytesIO(self.files[path])

    def publish(self, share):
        with zipfile.ZipFile(share) as package:
            item = json.loads(package.read("share.json"))["entry"]
            for kind, suffix in library.PARTS.items():
                if kind in item:
                    path = library.blob_path(kind, item[kind])
                    self.files[path] = package.read(f"{kind}.{suffix}")
                    item[kind]["path"] = path
        self.set_index([item])
        return item

    def set_index(self, items):
        self.files[library.INDEX] = json.dumps({"schema": library.SCHEMA, "version": 1, "entries": items}).encode()


class ProjectLibraryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="Studio 分享 ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.site = StaticFiles()
        self.home = self.root / "user"
        self.studio = self.launch()
        folder = self.root / "author"
        folder.mkdir()
        self.author = project.Project(folder, create=True)
        self.addCleanup(self.author.close)
        images = []
        for i in range(2):
            image = Image.new("RGBA", (256, 256))
            ImageDraw.Draw(image).rectangle((76 + i, 68, 165 + i, 195), fill=(80, 20, 110, 255))
            path = self.root / f"{i}.png"
            image.save(path)
            images.append(path)
        design, south = [self.author.import_png(path)["id"] for path in images]
        self.author.select_design(design)
        self.author.accept_master(south, "S")
        authored = {"summary": "保留短紫披风"}
        self.node = motion.node(self.author, {"id": project.uid(), "name": "Walk", "directions": ["S"],
            "common": {"action": "walk", "steps": 40, "frames": 56, "seed": "123", "fps": 24},
            "prompt_layer": authored, "overrides": {"S": {"prompt_layer": {"direction_detail": "向镜头快步"}}}})
        source_id = project.uid()
        source = pixels.ingest(folder, self.author.owned("assets", source_id), images, label="S take", direction="S",
                               mode="rgba", durations=["1/24", "1/30"],
                               provenance={"provider": "test-source", "action_id": self.node["id"], "action": "walk",
                                           "master": self.author.artifact(self.author.get("masters")["S"], "image"),
                                           "unshared": "/private/media"})
        self.source = self.author.put("source", source, source_id)
        self.render = self.author.put("render", pixels.process(folder, self.author.owned("runs", project.uid()),
                                      self.source, {"sizes": [64], "loop": True}))
        self.author.save_workspace({"identity": design, "global_prompt": {"retention_analysis": "银色双马尾"},
            "action_nodes": [self.node], "canvas_draft": {"recipes": {self.node["id"]: {"sizes": [64], "loop": True}},
                "export_sizes": [64], "inputs": {self.node["id"]: source_id}, "export_ids": [self.render["id"]]}})

    def test_example_shares_the_pinned_or_newest_finish_of_each_group(self):
        newer = self.author.put("render", pixels.process(self.author.root, self.author.owned("runs", project.uid()),
                                self.source, {"sizes": [64], "loop": True}))
        snapshot = self.author.snapshot()
        chosen = lambda draft: [row["id"] for row in shares.sample_result(
            self.author, dict(snapshot, canvas_draft=draft), lambda store, row: None)["renders"]]
        # The bound raw version no longer decides; export and sharing follow the finishing card.
        self.assertEqual(chosen({"inputs": {self.node["id"]: self.source["id"]}}), [newer["id"]])
        self.assertEqual(chosen({"export_ids": [self.render["id"]]}), [self.render["id"]])
        # A group left out of export is left out of the example too.
        directional = self.node["common"]["action"] in motion.DIRECTIONAL_ACTIONS
        group = f'{self.node["id"]}/{self.render["direction"]}' if directional else self.node["id"]
        with self.assertRaises(Notice) as caught:
            chosen({"export_skip": [group]})
        self.assertEqual(caught.exception.key, "library.noResults")

    def launch(self, online=True):
        app = Studio(self.home, REPO / "examples/desktop", library_opener=self.site, online_library=online)
        self.addCleanup(app.close)
        return app

    def put(self, revision=1, example=True):
        def recipe(store, source):
            spec = motion.compile_node(store, self.node)[0]
            return shares.freeze_recipe(spec, "冻结的提交原文。")

        package = shares.export_share(self.author, self.root, {
            "id": "studio-test", "revision": revision, "name": {"en": "Test knight", "zh-CN": "测试骑士"},
            "author": "Studio tests", "license": "Test fixture", "example": example}, recipe)
        return self.site.publish(package)

    def open(self, mode, rev=1, name="target", app=None):
        app = app or self.studio
        if mode == "template":
            target = self.root / name
            target.mkdir()
        else:
            target = self.root / name
        app.dispatch("library.open", {"id": "studio-test", "revision": rev, "mode": mode, "path": str(target)})
        return app.active

    def test_same_entry_opens_template_and_example_without_downloading_results_for_template(self):
        item = self.put()
        self.studio.dispatch("library.refresh", {})
        template = self.open("template")
        self.assertNotIn(item["results"]["path"], self.site.requests)
        self.assertEqual(template.get("global_prompt"), self.author.get("global_prompt"))
        self.assertEqual(template.get("action_nodes"), self.author.get("action_nodes"))
        self.assertEqual(template.get("canvas_draft")["export_sizes"], [64])
        self.assertEqual(template.get("canvas_draft")["export_ids"], [])
        self.assertEqual(template.items("source"), [])
        self.assertEqual(set(template.get("masters")), {"S"})

        sample = self.open("example")
        self.assertIn(item["results"]["path"], self.site.requests)
        self.assertNotEqual(template.get("id"), sample.get("id"))
        self.assertEqual(sample.snapshot()["jobs"], [])
        self.assertEqual(sample.get("canvas_draft"), self.author.get("canvas_draft"))
        [frame] = sample.items("render")
        src = sample.artifact(frame["source"], "source")
        self.assertEqual(src["frames"], self.source["frames"])
        self.assertNotIn("unshared", src["provenance"])
        self.assertEqual(src["provenance"]["shared_recipe"]["final_prompt"], "冻结的提交原文。")
        self.assertEqual(src["provenance"]["shared_recipe"]["settings"]["steps"], 40)
        self.assertEqual(frame["variants"], self.render["variants"])
        output = self.root / "outputs"
        output.mkdir()
        self.assertIn("folder", sample.export(output, [frame["id"]], [64]))

    def test_update_and_bad_payload_leave_cached_revision_available_offline(self):
        self.put()
        self.studio.dispatch("library.refresh", {})
        cached = self.open("example")
        cached.set("name", "My editable copy")
        self.author.set("global_prompt", {"retention_analysis": "新版角色说明"})
        item = self.put(revision=2)
        self.studio.dispatch("library.refresh", {"force": True})
        valid = self.site.files[item["results"]["path"]]
        self.site.files[item["results"]["path"]] = b"broken"
        with self.assertRaises(Notice) as caught:
            self.open("example", rev=2)
        self.assertEqual(caught.exception.key, "library.corrupt")
        self.assertEqual(self.studio.active.get("name"), "My editable copy")
        self.site.files[item["results"]["path"]] = valid
        upgraded = self.open("example", rev=2)
        self.assertNotEqual(upgraded.root, cached.root)
        self.assertEqual(upgraded.get("global_prompt"), {"retention_analysis": "新版角色说明"})
        self.assertEqual(cached.get("name"), "My editable copy")
        self.studio.close()
        offline = self.launch(online=False)
        downloaded = next(row for row in offline.library.state()["items"] if row["id"] == "studio-test")
        self.assertTrue(next(row for row in downloaded["versions"] if row["revision"] == 1)["example_cached"])
        self.assertEqual(self.open("example", app=offline).get("name"), "My editable copy")
        self.assertEqual(self.open("template", app=offline, name="offline-template").items("render"), [])

    def test_manifest_rejects_assets_that_are_not_content_addressed_same_origin(self):
        row = self.put(example=False)
        row["definition"]["path"] = "https://other.invalid/asset.zip"
        self.site.set_index([row])
        value = self.studio.dispatch("library.refresh", {})
        self.assertEqual(value["status"], "offline")
        self.assertFalse(any(item["id"] == "studio-test" for item in value["items"]))

    def test_builtin_roles_share_one_discovery_entry_and_keep_legacy_projects(self):
        card = next(row for row in self.studio.library.state()["items"] if row["id"] == "gatekeeper-pixel64")
        [builtin] = card["versions"]
        self.assertTrue(builtin["template_cached"] and builtin["example_cached"])
        self.assertEqual(builtin["sample_id"], "gatekeeper-pixel64-v1")

    def test_builtin_without_animated_art_advertises_only_a_still(self):
        cards = {row["id"]: row["versions"][0] for row in self.studio.library.state()["items"]}
        self.assertFalse(cards["deepseek"]["preview"])
        self.assertTrue(cards["acheng"]["preview"])

    def cover_project(self):
        root = self.root / "cover-project"
        root.mkdir()
        p = project.Project(root, create=True)
        self.addCleanup(p.close)
        p.set("action_nodes", [])
        return p

    def cover_take(self, p, direction, size):
        ident = project.uid()
        source = pixels.ingest(p.root, p.owned("assets", ident),
                              [self.root / "0.png", self.root / "1.png"], label=direction, direction=direction, mode="rgba")
        source = p.put("source", source, ident)
        render = p.put("render", pixels.process(p.root, p.owned("runs", project.uid()), source, {"sizes": [size]}))
        return (p.root / render["variants"][0]["preview"]).read_bytes()

    def cover_bytes(self, p, revision):
        filename = shares.export_share(p, self.root, {"id": "cover-test", "revision": revision,
            "name": "Cover test", "author": "Studio tests", "license": "Test fixture", "example": True}, lambda *_: None)
        with zipfile.ZipFile(filename) as share:
            return share.read("preview.webp") if "preview.webp" in share.namelist() else None

    def test_example_cover_prefers_front_and_then_front_diagonal(self):
        p = self.cover_project()
        self.cover_take(p, "N", 64)
        self.cover_take(p, "SW", 64)
        southeast = self.cover_take(p, "SE", 128)
        self.assertTrue(self.cover_bytes(p, 1) == southeast, "The cover should use SE when there is no S render")
        south = self.cover_take(p, "S", 256)
        self.assertTrue(self.cover_bytes(p, 2) == south, "The cover should prefer S over SE and SW")

    def test_back_only_example_cover_uses_approved_front_reference_or_omits_cover(self):
        p = self.cover_project()
        self.cover_take(p, "N", 64)
        self.assertIsNone(self.cover_bytes(p, 1))
        south = p.import_png(self.root / "0.png")
        p.accept_master(south["id"], "S")
        with Image.open(io.BytesIO(self.cover_bytes(p, 2))) as cover:
            self.assertEqual((cover.format, cover.n_frames), ("WEBP", 1))


if __name__ == "__main__":
    unittest.main()
