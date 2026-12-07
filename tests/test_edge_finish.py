import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw
import numpy as np

from h3_character_studio import core, workflow
from h3_character_studio.studio import edge_worker, pixels, worker
from h3_character_studio.studio.aw import dark_edges


class BoxFinishingTests(unittest.TestCase):
    def test_box_averages_coverage_before_making_alpha_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rgba = Image.new("RGBA", (256, 256))
            ImageDraw.Draw(rgba).rectangle((20, 20, 80, 100), fill=(0, 0, 255, 255))
            rgba.putpixel((0, 0), (255, 0, 0, 1))
            for y in (120, 121):
                for x in (120, 121):
                    rgba.putpixel((x, y), (255, 0, 0, 100))
            rgba.putpixel((120, 120), (255, 0, 0, 255))
            rgba.save(root / "input.png")
            source = pixels.ingest(root, root / "source", [root / "input.png"] * 2,
                                   label="Coverage", direction="N", mode="rgba")
            for requested, rgba128, mode in (
                (True, (255, 0, 0, 255), "box-only"),
                (False, (0, 0, 0, 0), "nearest"),
            ):
                with self.subTest(mode=mode):
                    result = pixels.process(root, root / mode, source, {"edge_finish": requested})
                    frame = result["variants"][0]["frames"][0]
                    with Image.open(root / frame["path"]) as image:
                        self.assertEqual(image.getpixel((60, 60)), rgba128)
                    self.assertEqual(result["finishing"]["mode"], mode)
                    self.assertEqual(frame["duration"], "1/24")

    def test_new_opaque_jobs_default_to_box_without_upgrading_a_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            studio = worker.Studio(base / "profile", base / "sample")
            try:
                root = base / "project"
                root.mkdir()
                project = studio.open(root, create=True)
                project.set("paused", True)
                clip = dict(label="Clip", size=[256, 256], frames=[{"duration": "1/24"}] * 2)
                opaque = project.put("source", {**clip, "mode": "toonout", "provenance": {"background": "#808080"}})
                transparent = project.put("source", {**clip, "mode": "rgba"})
                pid = project.get("id")
                for source, options, expected in (
                    (opaque, {}, True),
                    (opaque, {"edge_finish": False}, False),
                    (transparent, {}, False),
                    (transparent, {"edge_finish": True}, True),
                ):
                    with self.subTest(source=source["mode"], options=options):
                        state = studio.dispatch("pixels.enqueue", dict(project=pid, source=source["id"], options=options))
                        self.assertEqual(state["project"]["jobs"][0]["edge_finish"], expected)
                (legacy,) = project.enqueue([("pixels", {"source": opaque, "options": {}}, None)])
                project.update(legacy, "failed")
                state = studio.dispatch("queue.retry", {"project": pid, "id": legacy})
                self.assertFalse(state["project"]["jobs"][0]["edge_finish"])
            finally:
                studio.close()

    def test_clip_never_switches_repair_family_between_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            green, gray = (root / name for name in ("green.png", "gray.png"))
            Image.new("RGB", (256, 256), "#00ff00").save(green)
            Image.new("RGB", (256, 256), "#808080").save(gray)
            for name, frames, expected in (("green", [green, green], "green"), ("mixed", [green, gray], None)):
                source = pixels.ingest(root, root / name, frames, label=name, direction="N", mode="toonout")
                self.assertEqual(edge_worker.repair_family(root, source, lambda: False), expected)

    def test_aw_sources_match_the_studio_provenance(self):
        manifest = json.loads((workflow.DATA / "desktop-edge-finishing-source.json").read_text(encoding="utf-8"))
        for record in manifest["records"]:
            path = workflow.DATA.parent / "studio" / "aw" / Path(record["target"]).name
            self.assertEqual(core.digest(path), record["target_sha256"])


@unittest.skipUnless(importlib.util.find_spec("scipy"), "requires the runtime pack's SciPy")
class DarkEdgeTests(unittest.TestCase):
    def test_only_restores_nearby_neural_supported_dark_edges(self):
        for family, background, composite in (
            ("green", (0, 240, 0), (9, 33, 9)),
            ("magenta", (240, 0, 240), (33, 9, 33)),
        ):
            with self.subTest(family=family):
                raw = np.full((32, 32, 3), background, np.uint8)
                baseline = np.zeros((32, 32, 4), np.uint8)
                neural = np.zeros((32, 32))
                raw[15, 15] = (10, 10, 10)
                baseline[15, 15] = (10, 10, 10, 255)
                neural[15, 15] = 1
                raw[15, 16] = raw[15, 14] = raw[2, 3] = composite
                neural[15, 16] = neural[2, 3] = .9

                output, _, report = dark_edges.repair_frame(raw, neural, baseline, family=family)
                expected = baseline.copy()
                expected[15, 16] = (10, 10, 10, 230)
                np.testing.assert_array_equal(output, expected)
                self.assertEqual(report["accepted"], 1)
                self.assertEqual(report["foreground_key_spill"], 0)

    def test_magenta_recomposition_bound_and_contamination_still_block(self):
        raw = np.full((48, 48, 3), (240, 20, 240), np.uint8)
        baseline = np.zeros((48, 48, 4), np.uint8)
        neural = np.zeros((48, 48))
        raw[22, 21], raw[22, 22] = (10, 10, 10), (33, 9, 33)
        baseline[22, 21] = (10, 10, 10, 255)
        neural[22, 21], neural[22, 22] = 1, .9
        repaired, _, report = dark_edges.repair_frame(raw, neural, baseline,
            {"max_reconstruction_error": 1 / 255}, family="magenta")
        self.assertEqual(report["candidate"], 1)
        self.assertEqual(report["accepted"], 0)
        np.testing.assert_array_equal(repaired, baseline)
        baseline[6, 6] = (240, 20, 240, 255)
        with self.assertRaisesRegex(ValueError, "Foreground validation failed"):
            dark_edges.repair_frame(raw, neural, baseline, family="magenta")
