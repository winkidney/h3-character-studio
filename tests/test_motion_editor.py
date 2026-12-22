from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from rift_frame import core, workflow
from rift_frame.studio import motion, runtime
from rift_frame.studio.messages import Notice
from rift_frame.studio.worker import Studio


class MotionEditorTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        (folder / "project").mkdir()
        self.studio = Studio(folder / "home", folder)
        self.addCleanup(self.studio.close)
        self.project = self.studio.open(folder / "project", create=True)
        self.project.set("paused", True)
        self.view = self.image(folder / "direction.png", (1254, 1254), "navy")
        self.design = self.image(folder / "identity.png", (1448, 1086), "yellow")
        self.master = self.project.accept_master(self.view["id"], "S")
        self.inputs = dict(action="walk", direction="S", seed="18446744073709551615", width=640, height=512,
                           frames=73, steps=44, fps=30, sampler="euler", scheduler="normal", denoise=.8,
                           tile_size=512, overlap=96, temporal_size=96, temporal_overlap=12,
                           background="#00ff00", view_id=self.view["id"], identity_id=self.design["id"],
                           prompt_mode="verbatim", prompt="  Exact source motion.\n不要改提示词。\n", auto_pixels=False,
                           anchor_end=False, allow_upscale=False)

    def image(self, path, size, color):
        im = Image.new("RGBA", size)
        ImageDraw.Draw(im).ellipse((128, 80, 720, 980), fill=color)
        im.save(path)
        return self.project.import_png(path)

    def call(self, method, **args):
        return self.studio.dispatch(method, {"project": self.project.get("id"), **args})

    def test_visible_editors_submit_the_frozen_graph_values(self):
        with patch.object(self.studio.runtime, "layout"), patch.object(self.studio.models, "paths"):
            self.call("h3.enqueue", **self.inputs, clips=[dict(action="walk", direction="S")])
        [job] = self.project.snapshot()["jobs"]
        spec = self.project.job(job["id"])["spec"]
        self.assertEqual(spec["generation_reference"]["sha256"], self.view["sha256"])
        self.assertEqual(spec["identity_reference"]["sha256"], self.design["sha256"])
        self.assertNotEqual(spec["master"]["sha256"], self.view["sha256"])
        self.assertEqual(spec["poses"], [])
        self.assertFalse(spec["auto_pixels"])
        prompt = runtime.generation_prompt(spec, spec["background"])
        self.assertEqual(prompt, self.inputs["prompt"])
        g = workflow.graph("view.png", job["id"], spec["settings"], prompt, int(spec["seed"]),
                           background=spec["background"], identity_reference="identity.png")
        self.assertEqual(g["2"]["inputs"]["allow_upscale"], False)
        self.assertEqual(g["8"]["inputs"], dict(model=["3", 0], denoise=.8, scheduler="normal", steps=44))
        self.assertEqual(g["9"]["inputs"]["sampler_name"], "euler")
        self.assertEqual(g["6"]["inputs"]["width"], 640)
        self.assertEqual(g["6"]["inputs"]["height"], 512)
        self.assertEqual(g["6"]["inputs"]["length"], 73)
        self.assertEqual(g["10"]["inputs"]["noise_seed"], 2**64 - 1)
        self.assertEqual(g["15"]["inputs"]["fps"], 30)
        self.assertEqual([g["12"]["inputs"][k] for k in workflow.DECODE_DEFAULTS], [512, 96, 96, 12])
        self.assertEqual([n["inputs"]["frame_idx"] for n in g.values() if n["class_type"] == "MiniMaxH3AddGuide"], [0])
        edit = self.call("h3.recipe", job=job["id"])
        self.assertEqual(edit["omitted_guides"], 0)
        # The view is the project's own S picture, so it is not pinned; the design is not the project's.
        for key, value in {**self.inputs, "view_id": ""}.items():
            self.assertEqual(edit["draft"][key], value, key)
        self.assertEqual(len(self.project.snapshot()["jobs"]), 1)

    def test_new_h3_auto_finishing_is_frozen_before_generation(self):
        with patch.object(self.studio.runtime, "layout"), patch.object(self.studio.models, "paths"):
            self.call("h3.enqueue", **{**self.inputs, "auto_pixels": True}, clips=[dict(action="walk", direction="S")])
        [job] = self.project.snapshot()["jobs"]
        opts = self.project.job(job["id"])["spec"]["pixel_options"]
        self.assertEqual(opts["dark_edge_repair"]["seed_distance"], 2)
        self.assertEqual(opts["max_edge_fit_error"], .04)
        source = dict(label="S take", mode="toonout")
        self.project.complete_h3(job["id"], source, True, pixel_options=opts)
        self.assertTrue(self.project.snapshot()["jobs"][0]["edge_finish"])

    def test_original_reference_and_job_prompt_are_loaded_without_queueing(self):
        spec = motion.compile_take(self.project, {**self.inputs, "view_id": ""})
        self.assertEqual(spec["generation_reference"]["id"], self.view["id"])
        # Legacy exact text was stored after adding Studio's template at generation time.
        spec["prompt_mode"] = "studio"
        spec["poses"] = [{"frame": 4}]
        [task] = self.project.enqueue([("h3", spec, None)])
        attempt = self.project.owned("runs", task)
        attempt.mkdir(parents=True)
        exact = b"Original effective prompt.\r\n"
        (attempt / "prompt.txt").write_bytes(exact)
        core.write_json(attempt / "job.json", dict(prompt_sha256=core.digest(attempt / "prompt.txt"), background="#808080"))
        loaded = self.call("h3.recipe", job=task)
        self.assertEqual(loaded["omitted_guides"], 1)
        self.assertEqual(loaded["draft"]["prompt"].encode(), exact)
        self.assertEqual(loaded["draft"]["prompt_mode"], "verbatim")
        self.assertEqual(loaded["draft"]["background"], "#808080")
        self.assertEqual(self.project.job(task)["state"], "queued")
        self.assertEqual(len(self.project.snapshot()["jobs"]), 1)

    def test_malformed_inputs_are_rejected_before_queueing(self):
        with self.assertRaisesRegex(Notice, "different"):
            motion.compile_take(self.project, {**self.inputs, "identity_id": self.view["id"]})
        for bad in ({"steps": 0}, {"frames": 55}, {"fps": 61}, {"overlap": 192},
                    {"seed": str(2**64)}, {"background": "lime"}, {"sampler": "unknown"}, {"denoise": 0}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                motion.compile_take(self.project, {**self.inputs, **bad})
        self.assertFalse(self.project.snapshot()["jobs"])


if __name__ == "__main__":
    unittest.main()
