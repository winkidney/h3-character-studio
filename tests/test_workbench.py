import json
from hashlib import sha256
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from rift_frame import core, prompts, reference, workflow
from rift_frame.studio import motion, pixels, presets, project
from rift_frame.studio.worker import Studio

import character_fixture

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("subject_definitions", "summary", "retention_analysis", "detailed_description",
          "overall_soundscape", "non_diegetic_music")


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.studio = Studio(self.temp / "profile")
        self.addCleanup(self.studio.close)

    def create(self, name="hero", *, basic=False, traits=character_fixture.TRAITS):
        folder = self.temp / name
        folder.mkdir()
        self.studio.dispatch("project.new", {"path": str(folder), "name": name, "locale": "zh-CN"})
        return character_fixture.make_project(self.studio.active, self.temp / f"{name}-pictures", basic=basic, traits=traits)

    def assets(self, p):
        """The imported pictures each take must send, by direction and `design`."""
        refs = {direction: p.artifact(p.artifact(ident, "image")["provenance"]["source"], "image")
                for direction, ident in p.get("masters").items()}
        refs["design"] = p.artifact(p.get("identity"), "image")
        return refs

    def test_authored_cards_send_eight_original_views_in_chinese_graphs(self):
        p = self.create()
        assets = self.assets(p)
        recipe_count = 0
        authored = p.get("action_nodes")
        self.assertEqual(set(p.get("masters")), set(prompts.DIRECTION_TEXT))
        self.assertEqual([a["common"]["action"] for a in authored], ["walk", "run", "idle-breathe", "custom"])
        for action in authored:
            specs = motion.compile_node(p, action)
            self.assertEqual(len(specs), 8 if action["common"]["action"] in ("walk", "run") else 1)
            recipe_count += len(specs)
            if action["common"]["action"] == "custom":
                self.assertEqual((specs[0]["direction"], specs[0]["seed"]), ("S", "2026102905"))
                self.assertFalse(action["loop"])
            heights, grounds = set(), set()
            for s in specs:
                d = s["direction"]
                bg = s["background"].upper()
                prompt = s["final_prompt"]
                self.assertEqual(tuple(re.findall(r"^([a-z_]+):", prompt, flags=re.M)), FIELDS)
                self.assertEqual(re.findall(r"#[\da-fA-F]{6}", prompt), [bg])
                self.assertRegex(prompt, r"[\u4e00-\u9fff]")
                self.assertEqual(s["generation_reference"]["sha256"], assets[d]["sha256"])
                self.assertEqual(s["identity_reference"]["sha256"], assets["design"]["sha256"])
                self.assertFalse(s["poses"])
                self.assertEqual(s["settings"]["steps"], 40)
                graph = workflow.graph("view.png", "test", s["settings"], prompt, int(s["seed"]),
                                       identity_reference="design.png", background=s["background"])
                self.assertEqual(graph["6"]["class_type"], "MiniMaxH3ReferenceToVideo")
                self.assertEqual([n["inputs"]["frame_idx"] for n in graph.values()
                                  if n["class_type"] == "MiniMaxH3AddGuide"], [0, s["settings"]["frames"] - 1])
                layout = s["reference_layout"]
                with Image.open(core.contained(p.root, assets[d]["path"])) as im:
                    x0, y0, x1, y1 = layout["source_bounds"]
                    self.assertLessEqual(layout["figure_height"], y1 - y0)
                    frame = reference.frame_motion_reference(im, (x0, y0, x1, y1), layout)
                    box = reference.subject_bounds(frame)
                heights.add(box[3] - box[1])
                grounds.add(box[3])
                self.assertEqual(s["pixel_options"]["loop"], action["loop"])
                # The leaf and the flower rule out both key colours there.
                self.assertEqual(bg, "#808080" if d in ("SE", "SW") else "#00FF00")
            self.assertLessEqual(max(heights) - min(heights), 1)
            self.assertLessEqual(max(grounds) - min(grounds), 1)
            one = motion.compile_node(p, {**action, "directions": [specs[0]["direction"]]})[0]
            self.assertEqual(one["reference_layout"], specs[0]["reference_layout"])
        self.assertEqual(recipe_count, 18)

    def test_shipped_motion_templates_still_write_their_approved_prompts(self):
        # The takes approved for the former built-in DeepSeek character froze this text, with its own description.
        approved = {
            "eat-rice": ("SE", "2110212806", 12, "fc39ca47590360b7fb51a6ff5b2e7623bc05df50de101656a1ffdd1846a14012"),
            "wear-basin": ("SW", "2110212809", 15, "2d8a2c318b1d9ce36fbbc8c4f6882d19c12a9f608c8aeba9f8dd14d62153f160"),
        }
        p = self.create(traits=presets.traits("deepseek"))
        templates = presets.action_templates()
        self.assertEqual({row["id"]: row["direction"] for row in templates}, {"eat-rice": "SE", "wear-basin": "SW"})
        for row in templates:
            with self.subTest(template=row["id"]):
                node = motion.node(p, dict(id=project.uid(), name=row["name"]["zh-CN"], directions=[row["direction"]],
                                           common=row["settings"], overrides={}, prompt_layer=row["prompt_layer"],
                                           loop=row["loop"]))
                [spec] = motion.compile_node(p, node)
                direction, seed, fps, digest = approved[row["id"]]
                self.assertEqual((spec["direction"], spec["seed"], spec["settings"]["fps"]), (direction, seed, fps))
                self.assertEqual(spec["settings"]["frames"], 107)
                self.assertEqual(sha256(spec["final_prompt"].encode()).hexdigest(), digest)
                self.assertFalse(node["loop"])

    def test_edited_reference_names_its_direction_until_replaced(self):
        p = self.create()
        walk = next(a for a in p.get("action_nodes") if a["common"]["action"] == "walk")
        idle = {**walk, "directions": ["S"]}
        view = p.artifact(p.artifact(p.get("masters")["E"], "image")["provenance"]["source"], "image")
        path = core.contained(p.root, view["path"])
        backup = self.temp / "east.png"
        backup.write_bytes(path.read_bytes())
        with Image.open(backup) as image:
            image.transpose(Image.Transpose.FLIP_LEFT_RIGHT).save(path)
        # The shared layout reads every direction, so an S-only take is blocked by E too.
        for node in (walk, idle):
            with self.assertRaises(project.Notice) as raised:
                motion.compile_node(p, node)
            self.assertEqual((raised.exception.key, raised.exception.values),
                             ("error.directionReferenceChanged", {"direction": "E"}))
        path.unlink()
        with self.assertRaises(project.Notice):
            motion.compile_node(p, idle)
        p.accept_master(p.import_png(backup)["id"], "E")
        self.assertEqual(len(motion.compile_node(p, walk)), 8)

    def test_edited_action_direction_image_points_to_the_action_card(self):
        p = self.create()
        walk = next(a for a in p.get("action_nodes") if a["common"]["action"] == "walk")
        source = core.contained(p.root, p.artifact(p.get("masters")["W"], "image")["path"])
        image = p.import_png(source, provenance={"provider": "motion-reference"})
        walk["overrides"]["W"] = {**walk["overrides"].get("W", {}), "view_id": image["id"]}
        motion.compile_node(p, walk)
        core.contained(p.root, image["path"]).write_bytes(b"edited")
        with self.assertRaises(project.Notice) as raised:
            motion.compile_node(p, walk)
        self.assertEqual((raised.exception.key, raised.exception.values),
                         ("error.actionReferenceChanged", {"direction": "W"}))

    def test_unknown_template_leaves_new_project_folder_empty(self):
        folder = self.temp / "project"
        folder.mkdir()
        with self.assertRaisesRegex(ValueError, "Unknown project motion template"):
            self.studio.dispatch("project.new", {"path": str(folder), "template": "missing"})
        self.assertEqual(list(folder.iterdir()), [])

    def test_basic_template_uses_shared_prompts_with_each_characters_original_images(self):
        baseline = {}
        for key, looks in (("hero", "保持蓝色短发"), ("rival", "保持红色长发和黑色斗篷")):
            with self.subTest(character=key):
                p = self.create(key, basic=True, traits=looks)
                assets = self.assets(p)
                nodes = p.get("action_nodes")
                self.assertEqual([n["common"]["action"] for n in nodes], ["walk", "run", "idle-breathe"])
                self.assertEqual(nodes[0]["directions"], list(prompts.DIRECTION_TEXT))
                self.assertEqual(nodes[1]["directions"], list(prompts.DIRECTION_TEXT))
                self.assertEqual(nodes[2]["directions"], ["S"])
                self.assertEqual(p.get("global_prompt"), {"retention_analysis": looks})
                for node in nodes:
                    self.assertEqual(node["overrides"], {})
                    for spec in motion.compile_node(p, node):
                        direction = spec["direction"]
                        self.assertEqual(spec["generation_reference"]["sha256"], assets[direction]["sha256"])
                        self.assertEqual(spec["identity_reference"]["sha256"], assets["design"]["sha256"])
                        self.assertIn(looks, spec["final_prompt"])
                        text = spec["final_prompt"].replace(spec["background"].upper(), "<background>").replace(looks, "<looks>")
                        if spec["action"] == "walk":
                            self.assertIn("两脚以很小的步幅交替", text)
                        clip = (spec["action"], direction)
                        self.assertEqual(text, baseline.setdefault(clip, text))
                        # Walk and run leave the card seed empty and use each direction's recommended seed.
                        self.assertEqual(spec["seed"], prompts.default_seed(spec["action"], direction))
                walk = nodes[0]
                with patch.dict(prompts.RECOMMENDED_SEEDS["walk"], {"N": 42}):
                    seeds = lambda node: {s["direction"]: s["seed"] for s in motion.compile_node(p, node)}  # noqa: E731
                    self.assertEqual(seeds(walk)["N"], "42")
                    self.assertEqual(seeds({**walk, "common": {**walk["common"], "seed": "7"}})["N"], "7")
                    self.assertEqual(seeds({**walk, "overrides": {"N": {"seed": "9"}}})["N"], "9")
        self.assertEqual(len(baseline), 17)

    def test_a_new_project_asks_for_a_built_in_character_no_longer(self):
        with self.assertRaisesRegex(ValueError, "no longer built in"):
            self.studio.dispatch("project.new", {"path": str(self.temp / "old-script"), "preset": "acheng"})

    def test_a_clip_made_from_a_former_built_in_sample_still_opens_without_its_recipe(self):
        p = self.create("former-sample")
        walk = p.get("action_nodes")[0]
        ident = project.uid()
        frames = character_fixture.clip_frames(self.temp / "frames", "S", count=4)
        source = pixels.ingest(p.root, p.owned("assets", ident), frames, label="Walk · S", direction="S", mode="rgba", fps="24",
                               provenance={"provider": "studio-sample", "sample": True, "sample_recipe": "walk-S",
                                           "action": "walk", "action_id": walk["id"], "name": walk["name"]})
        p.put("source", source, ident)
        self.studio.dispatch("project.open", {"path": str(p.root)})
        clips = self.studio.dispatch("state", {})["project"]["sources"]
        self.assertEqual([clip["id"] for clip in clips], [ident])
        with self.assertRaisesRegex(ValueError, "no recorded motion recipe"):
            self.studio.dispatch("h3.recipe", {"project": p.get("id"), "source": ident})

    def test_running_direction_override_survives_recipe_recovery(self):
        p = self.create("runner", basic=True)
        # The canvas creates an independent run card with its own prompt layer.
        walk = p.get("action_nodes")[0]
        node = {**walk, "id": project.uid(), "prompt_layer": {}, "common": {**walk["common"], "action": "run"}}
        detail = "后摆手露出袖口，抬膝与对侧手肘同步。"
        node["overrides"] = {"N": {"prompt_layer": {"direction_detail": detail}}}
        takes = motion.compile_node(p, motion.node(p, node, editing=True))
        self.assertEqual(len(takes), 8)
        for take in takes:
            self.assertIn("两脚短暂同时离地", take["final_prompt"])
            north = take["direction"] == "N"
            self.assertEqual(detail in take["final_prompt"], north)
            recipe = motion.from_take(p, take)
            self.assertEqual(recipe["draft"]["action"], "run")
            self.assertEqual(recipe["draft"]["prompt"], take["final_prompt"])
            self.assertEqual(recipe["direction_detail"], detail if north else "")
            self.assertFalse(recipe["legacy_prompt"])

    def test_explicit_chroma_conflict_stops_auto_matting_before_gpu(self):
        p = self.create()
        walk = next(a for a in p.get("action_nodes") if a["common"]["action"] == "walk")
        manual = dict(walk, directions=["SE"], common={**walk["common"], "background": "#00ff00"})
        with self.assertRaisesRegex(ValueError, "SE: Character palette overlaps"):
            motion.compile_node(p, manual)
        manual["common"]["auto_pixels"] = False
        self.assertTrue(all(row["background"] == "#00ff00" for row in motion.compile_node(p, manual)))

    def test_walk_drafts_override_one_direction_and_freeze_each_attempt(self):
        p = self.create()
        initial = p.get("action_nodes")
        edited = {**initial[0], "name": "短步行走", "directions": ["S", "N"],
                  "common": {**initial[0]["common"], "seed": "17"},
                  "prompt_layer": {"detailed_description": "缓慢交换支撑脚。"},
                  "overrides": {"N": {"seed": "40", "prompt_layer": {"direction_detail": "手背在髋侧露出。"}}}}
        p.set("paused", True)
        args = dict(workspace={"name": "试跑", "action_nodes": [edited], "pixel_draft": {}},
                    actions=[{"id": edited["id"]}])
        with patch.object(self.studio.runtime, "layout"), patch.object(self.studio.models, "paths"):
            self.studio.queue_nodes(p, args)
            args["actions"][0]["directions"] = ["N"]
            self.studio.queue_nodes(p, args)
        snapshot = p.snapshot()
        n = [j for j in snapshot["jobs"] if j["direction"] == "N"]
        s = next(j for j in snapshot["jobs"] if j["direction"] == "S")
        self.assertEqual([j["version"]["number"] for j in n], [2, 1])
        self.assertEqual(s["version"]["number"], 1)
        self.assertEqual(p.job(n[0]["id"])["spec"]["seed"], "40")
        self.assertEqual(p.job(s["id"])["spec"]["seed"], "17")
        frozen = p.job(n[0]["id"])["spec"]
        workspace = {**args["workspace"], "global_prompt": {"retention_analysis": "新版造型"},
                     "action_nodes": [{**edited, "name": "新版行走", "prompt_layer": {}}]}
        p.save_workspace(self.studio.workspace(p, workspace))
        with_reopened = project.Project(p.root)
        try:
            self.assertEqual(with_reopened.get("action_nodes")[0]["name"], "新版行走")
            self.assertEqual(with_reopened.job(n[0]["id"])["spec"], frozen)
            self.assertEqual(with_reopened.snapshot()["jobs"][0]["version"], n[0]["version"])
        finally:
            with_reopened.close()

    def test_layered_preview_is_read_only_and_freezes_exact_h3_formats(self):
        p = self.create()
        p.set("paused", True)
        actions = {a["common"]["action"]: a for a in p.get("action_nodes")}
        walk, idle = actions["walk"], actions["idle-breathe"]
        global_layer = {"subject_definitions": "银扣始终留在衣领。", "retention_analysis": "保留蓝白配色",
                        "summary": "实验摘要", "overall_soundscape": "鞋声很轻。"}
        walk["directions"] = ["N", "S"]
        walk["prompt_layer"] = {"detailed_description": "短步换重，保留本动作的节奏。"}
        walk["overrides"] = {"N": {"prompt_layer": {"direction_detail": "远侧手不越出肩部。", "summary": "北向摘要"}}}

        def preview(node, direction):
            return self.studio.dispatch("h3.previewPrompt", {"project": p.get("id"), "action": node,
                                        "direction": direction, "global_prompt": global_layer})

        before = p.snapshot()
        with patch.object(self.studio.runtime, "layout", side_effect=AssertionError("Preview started the runtime")):
            n, s = preview(walk, "N"), preview(walk, "S")
            idle_s = preview(idle, "S")
            single = preview({**walk, "use_identity": False, "common": {**walk["common"], "frames": 73, "fps": 12}}, "N")
            first = preview({**walk, "use_identity": False, "common": {**walk["common"], "anchor_end": False}}, "N")
        self.assertEqual(before, p.snapshot())
        self.assertEqual(n["parts"]["detailed_description"]["source"], "action")
        self.assertEqual(n["parts"]["summary"], {"text": "北向摘要", "source": "direction"})
        self.assertEqual(n["parts"]["retention_analysis"]["source"], "global")
        self.assertIn("短步换重，保留本动作的节奏。\n\n远侧手不越出肩部。", n["prompt"])
        self.assertNotIn("direction_detail:", n["prompt"])
        self.assertNotIn("远侧手不越出肩部", s["prompt"])
        self.assertIn(prompts.walk_direction_detail("S"), s["prompt"])
        self.assertIn("实验摘要", s["prompt"])
        self.assertNotIn("北向摘要", idle_s["prompt"])
        self.assertNotIn("短步换重", idle_s["prompt"])
        self.assertNotIn("direction_detail", idle_s["parts"])
        self.assertIn("3.04-second mark", single["prompt"])
        self.assertIn("at 0.00 seconds", first["prompt"])
        self.assertNotIn("Picture 2", first["prompt"])
        self.assertIn("鞋声很轻。", first["prompt"])
        self.assertIn("银扣始终留在衣领。", single["prompt"])
        self.assertNotIn("北向摘要", single["prompt"])
        self.assertEqual(n["background"], "#00ff00")

        cleared = {**walk, "overrides": {"N": {"prompt_layer": {"summary": "   "}}}}
        self.assertEqual(preview(cleared, "N")["parts"]["summary"]["source"], "global")
        with self.assertRaisesRegex(ValueError, "supported H3 parts"):
            motion.prompt_layer({"direction_detail": "不允许在全局写入"})
        with self.assertRaisesRegex(ValueError, "at most 16,000"):
            motion.prompt_layer({"summary": "字" * 16001})

        workspace = {"name": p.get("name"), "action_nodes": [walk, idle], "global_prompt": global_layer}
        with patch.object(self.studio.runtime, "layout"), patch.object(self.studio.models, "paths"):
            self.studio.queue_nodes(p, {"workspace": workspace, "actions": [{"id": walk["id"], "process": False}]})
        for job in p.snapshot()["jobs"]:
            details = self.studio.dispatch("h3.details", {"project": p.get("id"), "job": job["id"]})
            self.assertEqual(details["prompt"], (n if job["direction"] == "N" else s)["prompt"])
            if job["direction"] == "N":
                editable = motion.from_take(p, details["spec"])
                self.assertEqual(editable["direction_detail"], "远侧手不越出肩部。")
                self.assertEqual(editable["legacy_prompt"], "")
        self.assertEqual(p.get("global_prompt"), global_layer)
        with self.assertRaisesRegex(ValueError, "one reference direction"):
            motion.node(p, {**idle, "directions": ["N", "S"]}, editing=True)

    def test_old_project_wide_parts_move_onto_cards_without_changing_prompts(self):
        p = self.create()
        p.set("paused", True)
        nodes = p.get("action_nodes")
        walk = next(n for n in nodes if n["common"]["action"] == "walk")
        walk["prompt_layer"] = {"summary": "卡片自己的摘要"}
        older = {"retention_analysis": "保留蓝色外套", "summary": "旧的全局摘要", "overall_soundscape": "鞋声很轻。"}
        p.save_workspace({"global_prompt": older, "action_nodes": nodes})

        def prompts_now():
            layer = p.get("global_prompt")
            return {(n["id"], d): motion.preview_node(p, n, d, layer).get("prompt")
                    for n in p.get("action_nodes") for d in n["directions"]}

        before = prompts_now()
        self.studio.initialize_actions(p, "zh-CN")
        self.assertEqual(p.get("global_prompt"), {"retention_analysis": "保留蓝色外套"})
        lifted = {n["id"]: n["prompt_layer"] for n in p.get("action_nodes")}
        self.assertEqual(lifted[walk["id"]], {"summary": "卡片自己的摘要", "overall_soundscape": "鞋声很轻。"})
        self.assertTrue(all(layer.get("overall_soundscape") == "鞋声很轻。" for layer in lifted.values()))
        self.assertEqual(prompts_now(), before)
        self.assertIsNone(motion.lift_character_parts(p.get("global_prompt"), p.get("action_nodes")))

    def test_migration_keeps_old_action_ids_choices_and_frozen_verbatim(self):
        p = self.create()
        p.set("paused", True)
        actions = {a["common"]["action"]: a for a in p.get("action_nodes")}
        walk, idle = actions["walk"], actions["idle-breathe"]
        view = p.artifact(p.get("masters")["S"], "image")["provenance"]["source"]
        legacy_walk = {key: value for key, value in walk.items() if key != "prompt_layer"}
        legacy_walk["common"]["prompt"] = "原来共用的步态。"
        legacy_walk["overrides"] = {"N": {"prompt": "以前北向整段替换。"}}
        legacy_idle = {key: value for key, value in idle.items() if key != "prompt_layer"}
        legacy_idle.update(directions=["NE", "S", "N"], overrides={
            "S": {"seed": "17", "view_id": view, "prompt": "站立，轻轻呼吸。"},
            "NE": {"seed": "19", "prompt": "旧的东北动作。"},
        })
        precise = "  原有完整提示词。\r\n不要改写。\n"
        legacy_verbatim = {**legacy_idle, "id": project.uid(), "directions": ["N"],
                           "overrides": {}, "common": {**legacy_idle["common"], "prompt_mode": "verbatim", "prompt": precise}}
        job_spec = motion.compile_take(p, {**legacy_verbatim["common"], "direction": "N",
                                          "action_id": legacy_verbatim["id"], "background": "#00ff00"})
        [job] = p.enqueue([("h3", job_spec, None)])
        p.update(job, "failed")
        original_version = p.snapshot()["jobs"][0]["version"]
        p.set("action_nodes", [legacy_walk, legacy_idle, legacy_verbatim])
        self.studio.initialize_actions(p, "zh-CN")
        migrated_walk, migrated_idle, archived = p.get("action_nodes")
        self.assertEqual(migrated_idle["id"], idle["id"])
        self.assertEqual(migrated_idle["directions"], ["S"])
        self.assertEqual(migrated_idle["common"]["seed"], "17")
        self.assertEqual(migrated_idle["view_id"], view)
        self.assertEqual(migrated_idle["prompt_layer"], {"detailed_description": "站立，轻轻呼吸。"})
        self.assertEqual(p.get("action_migration_archive")[idle["id"]]["overrides"]["NE"]["seed"], "19")
        north = motion.preview_node(p, migrated_walk, "N", {})["prompt"]
        self.assertIn("以前北向整段替换。", north)
        self.assertNotIn("原来共用的步态。", north)
        self.assertNotIn(prompts.walk_direction_detail("N"), north)
        self.assertEqual(archived["directions"], ["N"])
        self.assertEqual(archived["legacy_prompt"], precise)
        self.assertEqual(motion.preview_node(p, archived, "N", {})["issue"]["key"], "prompt.legacyBlocked")
        self.assertEqual(motion.from_take(p, job_spec)["legacy_prompt"], precise)
        self.assertEqual(p.job(job)["spec"], job_spec)
        self.assertEqual(p.snapshot()["jobs"][0]["version"], original_version)
        self.studio.initialize_actions(p, "zh-CN")
        self.assertEqual(p.get("action_nodes"), [migrated_walk, migrated_idle, archived])
        p.set("masters", {})
        no_masters = motion.node(p, {**legacy_idle, "directions": ["N", "S"]}, editing=True)
        self.assertEqual(no_masters["directions"], ["N"])

    def test_legacy_results_are_numbered_and_export_can_choose_one_size(self):
        root = self.temp / "old"
        root.mkdir()
        p = project.Project(root, create=True)
        try:
            files = []
            for i in range(2):
                image = Image.new("RGBA", (256, 256))
                image.paste((110, 30 + i, 10, 255), (60, 20, 160, 198))
                path = self.temp / f"{i}.png"
                image.save(path)
                files.append(path)
            id = project.uid()
            source = p.put("source", pixels.ingest(root, p.owned("assets", id), files, label="Walk",
                                                  direction="S", mode="rgba"), id)
            render = p.put("render", pixels.process(root, p.owned("runs", project.uid()), source, {}))
            image_job = p.enqueue([("image", {"label": "Old concept"}, None)])[0]
            p.db.execute("DROP TABLE version")
            p.db.commit()
        finally:
            p.close()
        opened = self.studio.open(root)
        self.assertEqual(opened.job(image_job)["state"], "cancelled")
        self.assertEqual(opened.snapshot()["sources"][0]["version"]["number"], 1)
        self.assertEqual(opened.snapshot()["renders"][0]["version"]["number"], 1)
        target = opened.export(self.temp, [render["id"]], [256])["folder"]
        manifest = json.loads((Path(target) / "character.json").read_text(encoding="utf-8"))
        self.assertEqual([v["size"] for v in manifest["clips"][0]["variants"]], [256])
        self.assertTrue((Path(target) / manifest["clips"][0]["folder"] / "256").is_dir())
        self.assertFalse((Path(target) / manifest["clips"][0]["folder"] / "128").exists())
        self.assertEqual(core.digest(opened.root / source["frames"][0]["path"]), source["frames"][0]["sha256"])
