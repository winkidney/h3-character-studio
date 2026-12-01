import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from h3_character_studio import core, reference, workflow
from h3_character_studio.studio import motion, pixels, project
from h3_character_studio.studio.worker import Studio

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("subject_definitions", "summary", "retention_analysis", "detailed_description",
          "overall_soundscape", "non_diegetic_music")


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.studio = Studio(self.temp / "profile", ROOT / "examples/desktop")
        self.addCleanup(self.studio.close)

    def create(self, preset):
        folder = self.temp / preset
        folder.mkdir()
        return self.studio.new_preset(folder, preset, "zh-CN")

    def test_shipped_presets_have_eight_original_views_and_chinese_graphs(self):
        base_count = 0
        special_count = 0
        for key in ("acheng", "deepseek", "moon"):
            with self.subTest(preset=key):
                p = self.create(key)
                assets = self.studio.presets.verify(key)
                for action in p.get("action_nodes"):
                    specs = motion.compile_node(p, action)
                    if action["common"]["action"] in ("walk", "idle-breathe", "idle-tail"):
                        self.assertEqual(len(specs), 8)
                        base_count += len(specs)
                    if action["common"]["action"] == "custom":
                        self.assertEqual({s["direction"] for s in specs}, {"SE", "SW"})
                        special_count += len(specs)
                    heights, grounds = set(), set()
                    for s in specs:
                        d = s["direction"]
                        bg = s["background"].upper()
                        prompt = s["final_prompt"]
                        self.assertEqual(tuple(re.findall(r"^([a-z_]+):", prompt, flags=re.M)), FIELDS)
                        self.assertEqual(re.findall(r"#[\da-fA-F]{6}", prompt), [bg])
                        self.assertRegex(prompt, r"[\u4e00-\u9fff]")
                        self.assertEqual(s["generation_reference"]["sha256"], assets[d][1]["sha256"])
                        self.assertEqual(s["identity_reference"]["sha256"], assets["design"][1]["sha256"])
                        self.assertFalse(s["poses"])
                        self.assertEqual(s["settings"]["steps"], 40)
                        graph = workflow.graph("view.png", "test", s["settings"], prompt, int(s["seed"]),
                                               identity_reference="design.png", background=s["background"])
                        self.assertEqual(graph["6"]["class_type"], "MiniMaxH3ReferenceToVideo")
                        self.assertEqual([n["inputs"]["frame_idx"] for n in graph.values()
                                          if n["class_type"] == "MiniMaxH3AddGuide"], [0, s["settings"]["frames"] - 1])
                        layout = s["reference_layout"]
                        with Image.open(assets[d][0]) as im:
                            x0, y0, x1, y1 = layout["source_bounds"]
                            self.assertLessEqual(layout["figure_height"], y1 - y0)
                            frame = reference.frame_motion_reference(im, (x0, y0, x1, y1), layout)
                            box = reference.subject_bounds(frame)
                        heights.add(box[3] - box[1])
                        grounds.add(box[3])
                        self.assertEqual(s["pixel_options"]["loop"], action["loop"])
                        if key == "deepseek" and d in ("SE", "SW"):
                            self.assertEqual(bg, "#808080")
                        if key == "deepseek" and d == "N":
                            self.assertEqual(bg, "#00FF00")
                    self.assertLessEqual(max(heights) - min(heights), 1)
                    self.assertLessEqual(max(grounds) - min(grounds), 1)
                    one = motion.compile_node(p, {**action, "directions": [specs[0]["direction"]]})[0]
                    self.assertEqual(one["reference_layout"], specs[0]["reference_layout"])
        self.assertEqual(base_count, 48)
        self.assertEqual(special_count, 4)

    def test_explicit_chroma_conflict_stops_auto_matting_before_gpu(self):
        p = self.create("deepseek")
        rice = next(a for a in p.get("action_nodes") if a["name"] == "吃白饭")
        manual = dict(rice, common={**rice["common"], "background": "#00ff00"})
        with self.assertRaisesRegex(ValueError, "SE: Character palette overlaps"):
            motion.compile_node(p, manual)
        manual["common"]["auto_pixels"] = False
        self.assertTrue(all(row["background"] == "#00ff00" for row in motion.compile_node(p, manual)))

    def test_custom_drafts_override_one_direction_and_freeze_each_attempt(self):
        p = self.create("acheng")
        initial = p.get("action_nodes")
        edited = {**initial[0], "name": "挥手", "directions": ["S", "N"],
                  "common": {**initial[0]["common"], "action": "custom", "seed": "17", "prompt": "抬起右手挥手。"},
                  "overrides": {"N": {"seed": "40", "prompt": "背对镜头抬右手，随后放下。"}}}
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
        workspace = {**args["workspace"], "action_nodes": [{**edited, "name": "新版挥手"}]}
        p.save_workspace(self.studio.workspace(p, workspace))
        with_reopened = project.Project(p.root)
        try:
            self.assertEqual(with_reopened.get("action_nodes")[0]["name"], "新版挥手")
            self.assertEqual(with_reopened.job(n[0]["id"])["spec"], frozen)
            self.assertEqual(with_reopened.snapshot()["jobs"][0]["version"], n[0]["version"])
        finally:
            with_reopened.close()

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
        target = opened.export(self.temp, [render["id"]], [256])
        manifest = json.loads((Path(target) / "character.json").read_text(encoding="utf-8"))
        self.assertEqual([v["size"] for v in manifest["clips"][0]["variants"]], [256])
        self.assertFalse((Path(target) / render["id"] / "128").exists())
        self.assertEqual(core.digest(opened.root / source["frames"][0]["path"]), source["frames"][0]["sha256"])
