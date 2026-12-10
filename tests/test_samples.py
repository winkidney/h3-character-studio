from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch
import zipfile

from PIL import Image

from h3_character_studio import prompts
from h3_character_studio.core import digest
from h3_character_studio.studio import motion, samples
from h3_character_studio.studio.messages import Notice
from h3_character_studio.studio.worker import Studio

ROOT = Path(__file__).resolve().parents[1]


def frame(n, opaque=False):
    image = Image.new("RGBA", (256, 256), (0, 255, 0, 255) if opaque else (0, 0, 0, 0))
    for x in range(10, 30):
        image.putpixel((x, 10 + n), (200, 40, 90, 255))
    return image


class SampleBundleTest(unittest.TestCase):
    def setUp(self):
        # Only the queue contents matter here; keep the scheduler from running pixel jobs.
        quiet = patch.object(Studio, "schedule", lambda self: None)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.folder = base / "bundle"
        (self.folder / "samples").mkdir(parents=True)
        # The approved S master digest of the acheng preset, as a sample build records it.
        probe = Studio(base / "probe", self.folder, preset_folder=ROOT / "examples/presets")
        try:
            (base / "probe-project").mkdir()
            p = probe.new_preset(base / "probe-project", "acheng", "en")
            self.master = p.artifact(p.get("masters")["S"], "image")["sha256"]
        finally:
            probe.close()
        walk = {"name": {"en": "Walk", "zh-CN": "行走"}, "directions": ["S"], "loop": True, "overrides": {},
                "prompt_layer": {}, "use_identity": True, "common": {"action": "walk", "seed": "41", "frames": 56}}
        wave = {"name": {"en": "Wave", "zh-CN": "招手"}, "directions": ["S"], "loop": False, "overrides": {},
                "prompt_layer": {"detailed_description": "抬手招呼一次。"}, "use_identity": True,
                "common": {"action": "custom", "seed": "7", "frames": 56}}
        files, clips = {}, []
        for key, node, recipe, opaque in (
            ("walk-S", "walk", {"kind": "node", "seed": "41", "master_sha256": self.master,
                                "selection": {"start": 0, "end": 2}}, False),
            ("wave-S", "wave", {"kind": "verbatim", "prompt": "冻结的原文。", "seed": "7", "background": "#00ff00",
                                "master_sha256": self.master, "loop": False,
                                "settings": {"frames": 56, "steps": 40, "fps": 28}}, False),
            ("raw-walk-S", None, None, True),
        ):
            names, rgba = [], []
            for n in range(3):
                image = frame(n, opaque)
                name = f"frames/{key}/{n:03d}.webp"
                files[name] = samples.webp_bytes(image)
                names.append(name)
                rgba.append(samples.rgba_digest(image))
            clip = {"key": key, "label": {"en": key, "zh-CN": key}, "direction": "S", "provider": "minimax-h3+toonout",
                    "frames": names, "frame_rgba": rgba, "durations": [42, 41, 42], "fps": "24", "pixel_options": {}}
            if node:
                clip["node"] = node
                clip["action"] = "walk" if node == "walk" else "custom"
                clip["recipe"] = recipe
            else:
                clip.update(mode="toonout", background="#00ff00", auto_pixels=False, provider="minimax-h3")
            clips.append(clip)
        self.meta = {"version": 2, "id": "acheng-test", "preset": "acheng", "name": {"en": "A-Cheng", "zh-CN": "阿澄"},
                     "global_prompt": {"retention_analysis": "保留猫耳。"},
                     "nodes": [{"key": "walk", "node": walk}, {"key": "wave", "node": wave}], "clips": clips}
        self.zip = self.folder / "samples" / "acheng-test.zip"
        samples.build_zip(self.zip, self.meta, files)
        preview = self.folder / "samples" / "acheng-test.webp"
        frame(0).save(preview, "WEBP", lossless=True)
        self.write_index()
        self.studio = Studio(base / "home", self.folder, preset_folder=ROOT / "examples/presets")
        self.addCleanup(self.studio.close)

    def write_index(self):
        preview = self.folder / "samples" / "acheng-test.webp"
        index = {"version": 1, "samples": [{
            "id": "acheng-test", "preset": "acheng", "name": {"en": "A-Cheng", "zh-CN": "阿澄"},
            "summary": {"en": "Walk", "zh-CN": "行走"}, "zip": "acheng-test.zip", "sha256": digest(self.zip),
            "preview": {"path": "acheng-test.webp", "sha256": digest(preview)}}]}
        (self.folder / "samples" / "index.json").write_text(json.dumps(index), encoding="utf-8")

    def test_sample_unpacks_once_and_rebuilds_cards_from_the_preset_images(self):
        # The start cards render name and summary for every sample (SampleChoice in desktop/ui/types.ts).
        self.assertEqual(self.studio.current()["samples"], [{
            "id": "acheng-test", "name": {"en": "A-Cheng", "zh-CN": "阿澄"}, "preset": "acheng",
            "summary": {"en": "Walk", "zh-CN": "行走"}}])
        self.studio.open_sample("acheng-test", "zh-CN")
        p = self.studio.active
        self.assertEqual(self.studio.current()["project"]["sample"], "acheng-test")
        self.assertEqual(p.get("name"), "阿澄")
        self.assertEqual(p.get("preset"), "acheng")
        self.assertEqual(p.get("global_prompt"), {"retention_analysis": "保留猫耳。"})
        self.assertEqual([n["name"] for n in p.get("action_nodes")], ["行走", "招手"])
        sources = {s["provenance"].get("sample_recipe", "raw"): s for s in p.items("source")}
        self.assertEqual(set(sources), {"walk-S", "wave-S", "raw"})
        self.assertEqual(sources["walk-S"]["provenance"]["action_id"], p.get("action_nodes")[0]["id"])
        self.assertEqual(sources["raw"]["mode"], "toonout")
        cached = list((Path(self.temp.name) / "home" / "sample-cache" / "acheng-test").glob("*/frames/walk-S/*.png"))
        self.assertEqual(len(cached), 3)
        self.assertFalse(list(cached[0].parent.glob("*.webp")))
        kinds = [j["kind"] for j in p.snapshot()["jobs"]]
        self.assertEqual(kinds, ["pixels", "pixels"])

    def test_recipes_rebuild_generic_cards_and_replay_special_text_verbatim(self):
        self.studio.open_sample("acheng-test", "en")
        p = self.studio.active
        sources = {s["provenance"].get("sample_recipe"): s for s in p.items("source")}
        walk = self.studio.sample_recipe(p, sources["walk-S"]["id"])
        self.assertIn(prompts.WALK_BODY, walk["final_prompt"])
        self.assertIn("保留猫耳", walk["final_prompt"])
        self.assertEqual((walk["seed"], walk["action_id"]), ("41", sources["walk-S"]["provenance"]["action_id"]))
        self.assertEqual(walk["pixel_options"], {"start": 0, "end": 2})
        wave = self.studio.sample_recipe(p, sources["wave-S"]["id"])
        self.assertEqual((wave["prompt_mode"], wave["prompt"], wave["seed"]), ("verbatim", "冻结的原文。", "7"))
        self.assertEqual(wave["settings"]["fps"], 28)
        self.assertEqual(self.studio.dispatch("h3.recipe", {"project": p.get("id"), "source": sources["walk-S"]["id"]})
                         ["draft"]["action"], "walk")
        with self.assertRaisesRegex(ValueError, "bundled sample"):
            raw = next(s for s in p.items("source") if "sample_recipe" not in s["provenance"])
            self.studio.sample_recipe(p, raw["id"])

    def test_bundled_size_recipe_sets_export_and_survives_reopen(self):
        with zipfile.ZipFile(self.zip) as bundle:
            files = {name: bundle.read(name) for name in bundle.namelist() if name != "sample.json"}
        self.meta["pixel_recipe"] = {"sizes": [64], "finish": True}
        self.meta["clips"][0]["pixel_options"] = {"sizes": [64], "edge_finish": True}
        self.meta["clips"][0]["recipe"]["pixel_options"] = {"max_edge_fit_error": 0.08}
        samples.build_zip(self.zip, self.meta, files)
        self.write_index()
        self.studio.samples = samples.Samples(self.folder, Path(self.temp.name) / "home")
        self.studio.open_sample("acheng-test")
        p = self.studio.active
        job = next(j for j in p.snapshot()["jobs"] if j["label"] == "walk-S")
        self.assertEqual(p.job(job["id"])["spec"]["options"], {"sizes": [64], "edge_finish": True})
        source = next(row for row in p.items("source") if row["label"] == "walk-S")
        replay = self.studio.sample_recipe(p, source["id"])
        self.assertEqual(replay["pixel_options"]["max_edge_fit_error"], 0.08)
        self.studio.open(p.root)
        draft = p.get("canvas_draft")
        self.assertEqual(draft["export_sizes"], [64])
        self.assertEqual(draft["recipes"][p.get("action_nodes")[0]["id"]], {"sizes": [64], "finish": True})

    def test_external_matte_can_replay_h3_without_queueing_toonout(self):
        self.studio.open_sample("acheng-test")
        p = self.studio.active
        source = next(row for row in p.items("source") if row["label"] == "walk-S")
        self.meta["clips"][0]["recipe"]["auto_pixels"] = False
        with patch.object(self.studio.samples, "meta", return_value=self.meta):
            replay = self.studio.sample_recipe(p, source["id"])
        self.assertFalse(replay["auto_pixels"])
        self.assertNotIn("pixel_options", replay)
        self.assertEqual((replay["direction"], replay["settings"]["steps"]), ("S", 40))
        self.assertIn(prompts.WALK_BODY, replay["final_prompt"])

    def test_changed_zip_or_frame_is_refused_before_anything_is_created(self):
        with zipfile.ZipFile(self.zip, "a") as bundle:
            bundle.writestr("extra.txt", "x")
        with self.assertRaises(Notice) as error:
            self.studio.open_sample("acheng-test")
        self.assertEqual(error.exception.key, "sample.corrupt")
        self.assertFalse((Path(self.temp.name) / "home" / "examples" / "acheng-test").exists())

        self.meta["clips"][0]["frame_rgba"][1] = "0" * 64
        samples.build_zip(self.zip, self.meta, {name: samples.webp_bytes(frame(int(name[-8:-5])))
                                               for clip in self.meta["clips"][:2] for name in clip["frames"]}
                          | {name: samples.webp_bytes(frame(int(name[-8:-5]), True)) for name in self.meta["clips"][2]["frames"]})
        self.write_index()
        self.studio.samples = samples.Samples(self.folder, Path(self.temp.name) / "home")
        with self.assertRaises(Notice):
            self.studio.open_sample("acheng-test")
        self.assertFalse(list((Path(self.temp.name) / "home" / "sample-cache").glob("acheng-test/*/sample.json")))

    def test_reset_keeps_a_backup_and_previews_are_catalogued(self):
        self.studio.open_sample("acheng-test")
        self.studio.reset_sample("acheng-test")
        examples = Path(self.temp.name) / "home" / "examples"
        self.assertEqual(len(list(examples.glob("acheng-test-backup-*"))), 1)
        self.assertTrue(self.studio.sample_preview("acheng-test").endswith("acheng-test.webp"))
        with self.assertRaises(ValueError):
            self.studio.sample_preview("../presets")
        self.assertEqual(self.studio.current()["samples"][0]["id"], "acheng-test")

    def test_safe_member_rejects_escaping_paths(self):
        for name in ("../x.png", "/abs.png", "a\\b.png", "a/../b.png"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                samples.safe_member(name)
        self.assertEqual(motion.prompt_layer(self.meta["global_prompt"]), {"retention_analysis": "保留猫耳。"})


if __name__ == "__main__":
    unittest.main()
