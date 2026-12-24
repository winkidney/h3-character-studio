"""The border between the application and ComfyUI: GPL-3.0 code, and PyAV, never load into a Rift Frame process."""
import ast
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from comfy_plugin import FOLDER, plugin
from rift_frame import core, matting, reference, setup
from rift_frame.motion_ref import preview, timeline, video
from rift_frame.studio import runtime

SOURCE = Path(__file__).resolve().parents[1] / "src/rift_frame"
COMFY = {"av", "comfy", "comfy_extras", "execution", "folder_paths", "nodes", "server"}


def imports(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module.split(".")[0]


class BorderTest(unittest.TestCase):
    def test_the_application_imports_neither_comfyui_nor_pyav(self):
        for path in SOURCE.rglob("*.py"):
            self.assertFalse(COMFY & set(imports(path)), path)

    def test_the_plugin_imports_nothing_of_the_application(self):
        allowed = set(sys.stdlib_module_names) | {"numpy", "PIL", "torch", "aiohttp", "comfy", "folder_paths", "server"}
        for path in FOLDER.glob("*.py"):
            self.assertFalse(set(imports(path)) - allowed, path)

    def test_comfyui_gets_the_plugin_as_files_and_no_path_to_the_application(self):
        with TemporaryDirectory() as folder, patch.dict("os.environ", {"PYTHONPATH": str(SOURCE.parent)}):
            self.assertNotIn("PYTHONPATH", runtime.env_for(Path(folder)))
            self.assertEqual(runtime.env_for(Path(folder), "x")["PYTHONPATH"], "x")
            target = Path(folder) / "custom_nodes/RiftFrame"
            target.mkdir(parents=True)
            (target / "old.py").write_text("an earlier release")
            setup.write_nodes(target)
            self.assertEqual({p.name for p in target.iterdir()}, {p.name for p in FOLDER.iterdir()} - {"__pycache__"})

    def test_birefnet_loads_without_comfyui(self):
        with TemporaryDirectory() as folder:
            (Path(folder) / "birefnet_fixture_config.py").write_text(
                "import folder_paths\ndef weights():\n    return folder_paths.get_full_path('birefnet', 'swin.pth')\n")
            with patch.object(sys, "path", [folder, *sys.path]):
                with matting.without_comfyui():
                    import birefnet_fixture_config as config
            self.addCleanup(sys.modules.pop, "birefnet_fixture_config")
            # BiRefNet builds its Config after the import, and the stand-in is gone from sys.modules by then.
            self.assertNotIn("folder_paths", sys.modules)
            self.assertIsNone(config.weights())


class SamePictureTest(unittest.TestCase):
    def test_the_node_and_the_other_engines_prepare_the_same_reference(self):
        rng = np.random.default_rng(4)
        for size, upscale in (((40, 90), True), ((40, 90), False), ((900, 300), True)):
            image = Image.fromarray(rng.integers(0, 256, (size[1], size[0], 4), np.uint8))
            want = reference.prepare_reference(image, "#00ff80", 256, 256, allow_upscale=upscale)
            got = plugin("files").prepare_reference(image, "#00ff80", 256, 256, allow_upscale=upscale)
            self.assertEqual(got.tobytes(), want.tobytes())


class InputFileTest(unittest.TestCase):
    def test_inputs_are_checked_against_the_graph(self):
        with TemporaryDirectory() as folder:
            comfy = ModuleType("folder_paths")
            comfy.get_input_directory = lambda: folder
            (Path(folder) / "a.json").write_text("{}")
            sha = core.digest(Path(folder) / "a.json")
            with patch.dict(sys.modules, {"folder_paths": comfy}):
                files = plugin("files")
                self.assertEqual(files.input_file("a.json", sha).name, "a.json")
                with self.assertRaises(ValueError):
                    files.input_file("a.json", "0" * 64)
                with self.assertRaises(ValueError):
                    files.input_file("../a.json", sha)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class ClipTest(unittest.TestCase):
    """A 2 s, 30 fps clip whose picture says which frame it is: frame n has the grey level 4n."""
    TOOLS = (shutil.which("ffprobe"), shutil.which("ffmpeg"))

    def setUp(self):
        directory = TemporaryDirectory(prefix="參考 clip ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.clip = self.root / "clip.nut"  # exact 1/30 s timestamps; Matroska rounds to milliseconds
        raw = np.repeat(np.arange(60, dtype=np.uint8) * 4, 64 * 36 * 3).tobytes()
        self.encode(raw, "-c:v", "ffv1", "-pix_fmt", "bgr0", self.clip)

    def encode(self, raw, *options):
        subprocess.run([self.TOOLS[1], "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "64x36", "-r", "30",
                        "-i", "pipe:0", *options], input=raw, check=True)

    def sample(self, *args, clip=None, **options):
        out = self.root / "frames.npy"
        info = timeline.normalize_video(clip or self.clip, *args, tools=self.TOOLS, output=out, **options)
        return np.load(out), info

    def test_samples_the_frame_on_screen_at_each_output_time(self):
        frames, info = self.sample(0.5, 1.5, 1.0)
        self.assertEqual(frames.shape, (24, 36, 64, 3))
        shown = [row["source_frame"] for row in info["mapping"]]
        self.assertEqual(shown[:5], [15, 16, 17, 18, 20])
        self.assertEqual((frames[:, 0, 0, 0] // 4).tolist(), shown)

    def test_fast_footage_repeats_frames_and_slow_footage_skips_them(self):
        frames, info = self.sample(0.0, 0.5, 4.0)
        self.assertEqual(len(frames), 48)
        self.assertEqual((frames[:, 0, 0, 0] // 4).tolist(), [row["source_frame"] for row in info["mapping"]])
        self.assertEqual(len(self.sample(0.0, 1.9, 0.5)[0]), 22)

    def test_reads_reordered_frames_and_a_start_time_that_is_not_zero(self):
        raw = np.repeat(np.arange(60, dtype=np.uint8) * 4, 64 * 36 * 3).tobytes()
        clip = self.root / "b-frames.mkv"
        self.encode(raw, "-c:v", "mpeg4", "-bf", "2", "-q:v", "2", "-output_ts_offset", "5", clip)
        self.assertGreater(video.probe(self.TOOLS[0], clip)["start"], 4)
        frames, info = self.sample(0.5, 1.5, 1.0, clip=clip)
        shown = np.array([row["source_frame"] for row in info["mapping"]])
        self.assertLessEqual(np.abs(frames[:, 18, 32, 0] / 4 - shown).max(), 1)

    def test_the_whole_frame_is_padded_for_sdpose(self):
        frames, info = self.sample(0.0, 1.0, 1.0, pad=True)
        self.assertEqual(frames.shape, (24, 86, 64, 3))
        self.assertEqual(info["letterbox"], {"left": 0, "top": 25, "width": 64, "height": 86})
        self.assertTrue((frames[:, 0] == 128).all())

    def test_an_interval_past_the_end_is_refused_and_leaves_nothing_behind(self):
        with self.assertRaisesRegex(ValueError, "does not cover"):
            timeline.prepare(self.clip, self.root, "run", 1.0, 3.0, tools=self.TOOLS)
        with self.assertRaises(InterruptedError):
            timeline.prepare(self.clip, self.root, "run", 0.0, 1.0, tools=self.TOOLS, cancelled=lambda: True)
        self.assertEqual([p.name for p in self.root.iterdir()], ["clip.nut"])

    def test_the_node_loads_what_the_application_sampled(self):
        try:
            import torch  # noqa: F401 - only in the GPU runtime
        except ImportError:
            torch = ModuleType("torch")
            torch.from_numpy = lambda array: type("Tensor", (), {"float": lambda self: array.astype(np.float32)})()
            self.enterContext(patch.dict(sys.modules, {"torch": torch}))
        comfy = ModuleType("folder_paths")
        comfy.get_input_directory = lambda: str(self.root)
        inputs = timeline.prepare(self.clip, self.root, "run", 0.0, 1.0, tools=self.TOOLS)
        with patch.dict(sys.modules, {"folder_paths": comfy}):
            images, info = plugin("motion").RiftFrameMotionTimeline().load(**inputs)
        self.assertEqual((len(images), info["frame_count"]), (24, 24))
        self.assertAlmostEqual(float(images[4][0][0][0]), info["mapping"][4]["source_frame"] * 4 / 255, places=5)

    def test_preview_is_vp9_with_a_poster_and_the_clip_facts(self):
        seen = []
        info = preview.make(self.clip, self.root / "out", tools=self.TOOLS, progress=seen.append)
        self.assertEqual((info["width"], info["height"], info["fps"], info["frames"], info["codec"]), (64, 36, 30.0, 60, "ffv1"))
        self.assertAlmostEqual(info["duration"], 2.0, places=1)
        self.assertEqual({p.name for p in (self.root / "out").iterdir()},
                         {"preview.webm", "poster.png", "poster-small.png", "probe.json"})
        self.assertEqual(json.loads((self.root / "out/probe.json").read_text()), info)
        self.assertEqual(video.probe(self.TOOLS[0], self.root / "out/preview.webm")["codec"], "vp9")
        with Image.open(self.root / "out/poster.png") as poster:
            self.assertEqual((poster.size, poster.convert("RGB").getpixel((5, 5))), ((64, 36), (0, 0, 0)))

    def test_a_file_that_is_no_video_is_reported_with_the_programs_own_words(self):
        bad = self.root / "bad.mp4"
        bad.write_bytes(b"\0" * 64)
        with self.assertRaisesRegex(ValueError, "(?i)invalid|moov"):
            preview.make(bad, self.root / "out", tools=self.TOOLS)


if __name__ == "__main__":
    unittest.main()
