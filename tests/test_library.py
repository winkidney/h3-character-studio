import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock
import warnings
import zipfile

from PIL import Image, ImageDraw

from rift_frame import core
from rift_frame.studio import library, motion, pixels, project, references, shares
from rift_frame.studio.messages import Notice
from rift_frame.studio.worker import Studio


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

    def set_index(self, items, **extra):
        self.files[library.INDEX] = json.dumps({"schema": library.SCHEMA, "version": 1, "entries": items, **extra}).encode()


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

    def test_filters_sit_beside_entries_and_regroup_without_a_new_revision(self):
        item = self.put()
        facets = {"theme": [{"id": "wuxia", "name": {"en": "Wuxia", "zh-CN": "东方武侠"}},
                            {"id": "fantasy", "name": {"en": "Fantasy", "zh-CN": "奇幻"}}],
                  "motion": [{"id": "walk-run", "name": {"en": "Walk and run", "zh-CN": "行走跑步"}},
                             {"id": "idle", "name": {"en": "Idle", "zh-CN": "待机"}}]}
        self.site.set_index([item], facets=facets, placement={"studio-test": {"theme": "wuxia", "motion": ["idle", "walk-run"]},
                                                              "gone": {"theme": "wuxia"}})
        state = self.studio.dispatch("library.refresh", {})
        self.assertEqual(state["status"], "ready")
        self.assertEqual([row["id"] for row in state["facets"]["theme"]], ["wuxia", "fantasy"])
        # Motions come in the site's order; built-in entries are placed by id even when nothing is published for them.
        self.assertEqual(state["facets"]["placement"], {"studio-test": {"theme": "wuxia", "motion": ["walk-run", "idle"]},
                                                        "gone": {"theme": "wuxia", "motion": []}})

        self.site.set_index([item], facets=facets, placement={"studio-test": {"theme": "fantasy", "motion": ["unknown"]}})
        state = self.studio.dispatch("library.refresh", {"force": True})
        self.assertEqual(state["status"], "ready")
        self.assertEqual(state["facets"]["placement"], {})  # an unknown motion drops only that entry's grouping

        self.site.set_index([item], facets=facets, placement={"studio-test": {"theme": "fantasy"}})
        self.studio.dispatch("library.refresh", {"force": True})
        self.studio.close()
        offline = self.launch(online=False)
        self.assertEqual(offline.library.state()["facets"]["placement"], {"studio-test": {"theme": "fantasy", "motion": []}})
        offline.close()

        # A later site may add languages and odd placements; this client keeps what it can follow.
        wider = {kind: [{**row, "name": {**row["name"], "ja": "x"}} for row in rows] for kind, rows in facets.items()}
        parsed = library.parse_facets({"facets": wider, "placement": {"studio-test": {"theme": "wuxia"}, "odd": "wuxia", "none": None}})
        self.assertEqual(parsed["placement"], {"studio-test": {"theme": "wuxia", "motion": []}})
        self.assertEqual(parsed["theme"][0]["name"], {"en": "Wuxia", "zh-CN": "东方武侠"})
        for reserved in ("all", "other"):
            clash = {**facets, "theme": [{"id": reserved, "name": {"en": "x", "zh-CN": "x"}}]}
            self.assertIsNone(library.parse_facets({"facets": clash}))

        app = self.launch()
        self.site.set_index([item], facets={"theme": [{"id": "Bad id", "name": "x"}], "motion": []})
        state = app.dispatch("library.refresh", {"force": True})
        self.assertEqual((state["status"], state["facets"]), ("ready", None))
        self.assertTrue(any(row["id"] == "studio-test" for row in state["items"]))

    def save_case(self, app=None, **case):
        app = app or self.studio
        app.open(self.author.root)
        return app.dispatch("library.save", {"project": self.author.get("id"), "case": {"name": "Knight base", **case}})

    def open_mine(self, ident, mode="template", name="from-case", basic=False):
        target = self.root / name
        if mode == "template":
            target.mkdir()
        self.studio.dispatch("library.open", {"id": ident, "mine": True, "mode": mode, "path": str(target), "basic": basic})
        return self.studio.active

    def test_saved_case_starts_projects_as_the_users_own_character(self):
        self.studio.dispatch("library.refresh", {})
        ident = self.save_case(summary="Purple cape")
        [row] = self.studio.library.state()["mine"]
        self.assertEqual((row["id"], row["origin"], row["example"], row["name"]["zh-CN"], row["summary"]["en"]),
                         (ident, "project", False, "Knight base", "Purple cape"))
        self.assertTrue(row["preview"])
        made = self.open_mine(ident)
        self.assertEqual(made.get("action_nodes"), self.author.get("action_nodes"))
        self.assertEqual(made.get("global_prompt"), self.author.get("global_prompt"))
        self.assertEqual(made.items("source"), [])
        # The user's own pictures and words: no "the template's character is still here" hint.
        self.assertFalse(any(image["provenance"].get("template") for image in made.items("image")))
        self.assertIsNone(references.template_left(made.snapshot(), self.studio.template_traits(made)))
        with self.assertRaises(Notice) as caught:
            self.open_mine(ident, "example")
        self.assertEqual(caught.exception.key, "library.unavailable")

        again = self.save_case(name="Knight finished", example=True, replace=ident)
        self.assertEqual(again, ident)
        [row] = self.studio.library.state()["mine"]
        self.assertEqual((row["name"]["en"], row["example"]), ("Knight finished", True))
        sample = self.open_mine(ident, "example")
        self.assertEqual(len(sample.items("render")), 1)
        self.assertEqual(self.open_mine(ident, "example").root, sample.root)  # opened again, not copied again

        self.studio.dispatch("library.update", {"id": ident, "name": "Renamed", "summary": ""})
        self.assertEqual(self.studio.library.state()["mine"][0]["name"]["zh-CN"], "Renamed")
        other = self.save_case(name="Second")
        self.assertEqual(len(self.studio.library.state()["mine"]), 2)
        self.studio.dispatch("library.remove", {"id": other})
        self.assertEqual([row["id"] for row in self.studio.library.state()["mine"]], [ident])
        self.assertFalse((self.home / "project-library/mine" / other).exists())

        self.studio.dispatch("library.open", {"id": ident, "mine": True, "mode": "example", "path": None})
        stranger = self.studio.active
        self.assertEqual(len(list((self.home / "examples/mine").iterdir())), 1)
        with self.assertRaises(Notice):
            self.studio.dispatch("library.save", {"project": stranger.get("id"), "case": {"name": "x", "replace": ident}})

    def test_saved_case_keeps_pictures_borrowed_from_a_template(self):
        self.put()
        self.studio.dispatch("library.refresh", {})
        target = self.root / "from-online"
        target.mkdir()
        self.studio.dispatch("library.open", {"id": "studio-test", "revision": 1, "mode": "template", "path": str(target)})
        borrowed = self.studio.active
        ident = self.studio.dispatch("library.save", {"project": borrowed.get("id"), "case": {"name": "Borrowed"}})
        made = self.open_mine(ident)
        self.assertTrue(all(image["provenance"].get("template") for image in made.items("image")))
        left = references.template_left(made.snapshot(), self.studio.template_traits(made))
        self.assertEqual(left["traits"], "银色双马尾")

    def test_failed_update_keeps_the_case_and_an_interrupted_one_comes_back(self):
        ident = self.save_case()
        mine = self.studio.library.mine
        real, calls = mine.move, []

        def refuse_second(source, target):
            calls.append(target)
            if len(calls) == 2:
                raise PermissionError("held by another program")
            real(source, target)

        with mock.patch.object(mine, "move", refuse_second), self.assertRaises(PermissionError):
            self.save_case(name="Lost?", replace=ident)
        self.assertEqual([row["name"]["en"] for row in mine.rows()], ["Knight base"])

        # Stopped between the two renames of an update: the old copy is put back at the next start.
        folder = self.home / "project-library/mine"
        aside = folder / ".case-stopped"
        aside.mkdir()
        (folder / ident).rename(aside / "old")
        old = time.time() - 120
        os.utime(aside, (old, old))
        self.assertEqual(library.Mine(folder).rows()[0]["id"], ident)

        # A case written by a later version this one cannot read is skipped, not fatal to the whole list.
        entry = folder / ident / "entry.json"
        entry.write_text(json.dumps({**json.loads(entry.read_text()), "min_studio": "dev"}))
        mine.changed()
        self.assertEqual(self.studio.library.state()["mine"], [])

    def test_basic_motions_replace_any_templates_motions(self):
        draft = self.author.get("canvas_draft")
        options = {"formats": ["atlas"], "zip": True, "metadata": True, "original": False}
        self.author.save_workspace({"canvas_draft": {**draft, "export_sizes": [64, 128], "export_options": options}})
        self.put()
        self.studio.dispatch("library.refresh", {})
        target = self.root / "basic"
        target.mkdir()
        self.studio.dispatch("library.open", {"id": "studio-test", "revision": 1, "mode": "template", "path": str(target),
                                              "basic": True, "locale": "en"})
        made = self.studio.active
        self.assertEqual([row["name"] for row in made.get("action_nodes")], ["Walk", "Run", "Breathing idle"])
        self.assertEqual(made.get("global_prompt")["retention_analysis"], "银色双马尾")
        self.assertEqual(made.get("pixel_draft"), {})
        # Export sizes and formats belong to the template's finishing and stay.
        self.assertEqual((made.get("canvas_draft")["export_sizes"], made.get("canvas_draft")["export_options"]), ([64, 128], options))
        mine = self.open_mine(self.save_case(), name="basic-mine", basic=True)
        self.assertEqual(len(mine.get("action_nodes")), 3)

    def share_file(self, example=True):
        return Path(shares.export_share(self.author, self.root, {
            "id": "studio-test", "revision": 1, "name": {"en": "Test knight", "zh-CN": "测试骑士"},
            "author": "Studio tests", "license": "Test fixture", "example": example}, lambda store, row: None))

    def rewrite(self, package, name, change):
        target = package.with_name("changed-" + package.name)
        with zipfile.ZipFile(package) as source, zipfile.ZipFile(target, "w") as output:
            for member in source.namelist():
                data = change(member, source.read(member))
                if data is not None:
                    output.writestr(member, data)
        return target

    def test_imported_share_becomes_a_case_and_keeps_where_it_came_from(self):
        package = self.share_file()
        ident = self.studio.dispatch("library.import", {"path": str(package)})
        [row] = self.studio.library.state()["mine"]
        self.assertEqual((row["origin"], row["source"], row["author"], row["example"]),
                         ("import", {"id": "studio-test", "revision": 1}, "Studio tests", True))
        with self.assertRaises(Notice) as caught:
            self.studio.dispatch("library.import", {"path": str(package)})
        self.assertEqual(caught.exception.key, "library.mineExists")
        made = self.open_mine(ident)
        self.assertTrue(all(image["provenance"].get("template") for image in made.items("image")))
        self.assertEqual(made.get("library_origin")["id"], "studio-test")
        self.assertEqual(len(self.open_mine(ident, "example").items("render")), 1)
        self.assertTrue(Path(self.studio.dispatch("library.preview", {"id": ident, "mine": True})).is_file())
        # Renamed in one language, the other keeps its own name.
        self.studio.dispatch("library.update", {"id": ident, "name": "铁骑士", "locale": "zh-CN"})
        self.assertEqual(self.studio.library.state()["mine"][0]["name"], {"en": "Test knight", "zh-CN": "铁骑士"})

    def test_import_refuses_shares_that_do_not_match_their_record(self):
        package = self.share_file(example=False)
        flip = lambda data: data[:-1] + bytes([data[-1] ^ 1])  # noqa: E731
        cases = {
            "extra file": (lambda name, data: data, "notes.txt"),
            "changed part": (lambda name, data: flip(data) if name == "definition.zip" else data, None),
            "other format": (lambda name, data: json.dumps({**json.loads(data), "version": 9}).encode()
                             if name == "share.json" else data, None),
            "missing part": (lambda name, data: None if name == "definition.zip" else data, None),
            "repeated file": (lambda name, data: data, "share.json"),
        }
        for label, (change, extra) in cases.items():
            with self.subTest(label):
                bad = self.rewrite(package, label, change)
                if extra:
                    with zipfile.ZipFile(bad, "a") as archive, warnings.catch_warnings():
                        warnings.simplefilter("ignore")  # the repeated name is the point
                        archive.writestr(extra, "hello")
                with self.assertRaises(Notice) as caught:
                    self.studio.dispatch("library.import", {"path": str(bad)})
                self.assertIn(caught.exception.key, ("library.badShare", "library.corrupt"))
        self.assertEqual(self.studio.library.state()["mine"], [])
        self.assertEqual([p.name for p in (self.home / "project-library/mine").iterdir()], [])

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
