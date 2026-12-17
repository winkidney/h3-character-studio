"""Failures name the problem: worker reports, localized job issues and crop evidence."""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from h3_character_studio import core
from h3_character_studio.studio import matte_worker, pixels, project
from h3_character_studio.studio.aw import chroma
from h3_character_studio.studio.messages import Notice


def figure(path, *, fill=(40, 200, 60, 255), box=(60, 60, 190, 220), size=(256, 256), background=(0, 0, 0, 0)):
    image = Image.new("RGBA", size, background)
    ImageDraw.Draw(image).rectangle(box, fill=fill)
    image.save(path)
    return path


class ToonOutPreflightTests(unittest.TestCase):
    def test_a_check_before_the_first_frame_still_leaves_a_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            # A green character on a green screen fails the palette check before any model loads.
            raw = figure(root / "raw.png", fill=(40, 200, 60, 255), background=(0, 255, 0, 255))
            source = pixels.ingest(root, root / "source", [raw, raw], label="Sit", direction="E", mode="toonout")
            master = figure(root / "master.png", fill=(40, 200, 60, 255))
            target = root / "foreground"
            request = root / "request.json"
            core.write_json(request, dict(root=str(root), target=str(target), source=source, background="#00ff00",
                                          master=dict(path="master.png", sha256=core.digest(master)),
                                          model=dict(path=str(root / "missing.pth")), birefnet="", comfy=""))
            with self.assertRaises(ValueError):
                matte_worker.run(request)
            report = json.loads((target / "quality-failure.json").read_text())
            self.assertEqual(report["error_code"], "background_palette_conflict")
            notice = pixels.failure_notice(report, "ToonOut", "fallback")
            self.assertEqual(notice.key, "foreground.background_palette_conflict")
            self.assertEqual(notice.values["background"], "#00FF00")
            self.assertIn("#28C83C", notice.values["colors"])

    def test_a_crash_is_reported_with_its_error(self):
        notice = pixels.failure_notice({"error_code": "worker_crashed", "error": "RuntimeError: CUDA out of memory"},
                                       "ToonOut", "fallback")
        self.assertEqual((notice.key, str(notice)), ("foreground.crashed", "RuntimeError: CUDA out of memory"))
        self.assertEqual(pixels.failure_notice({}, "ToonOut", "see the log").key, "foreground.failed")
        self.assertEqual(pixels.failure_notice({"frame": 4, "error": "x"}, "Edge repair", "f").values["frame"], 5)


    def test_an_ambiguous_edge_suggests_a_limit_that_clears_it(self):
        # The golden retriever's sitting clip: one pixel at 0.057 against the default 0.04.
        report = {"error_code": "edge_recovery_ambiguous", "frame": 0, "error": "Ambiguous edge requires review",
                  "details": {"uncertain_count": 1, "max_edge_fit_error": 0.04,
                              "pixels": [{"x": 481, "y": 357, "fit_error": 0.05727, "interior_distance": 2.0}]}}
        notice = pixels.failure_notice(report, "ToonOut", "fallback")
        self.assertEqual(notice.key, "foreground.edge_recovery_ambiguous")
        self.assertEqual({k: notice.values[k] for k in ("frame", "count", "error", "limit", "suggest")},
                         {"frame": 1, "count": 1, "error": "0.057", "limit": "0.04", "suggest": "0.06"})
        # Beyond the highest limit, no limit is suggested.
        report["details"]["pixels"][0]["fit_error"] = 3.4
        notice = pixels.failure_notice(report, "ToonOut", "fallback")
        self.assertEqual((notice.key, notice.values["max"]), ("foreground.edgeBeyondMax", "3"))

    def test_a_detached_edge_does_not_suggest_a_limit(self):
        # The fox's blade trail: the faded tip is far from the body and fits well, so no limit clears it.
        report = {"error_code": "edge_recovery_ambiguous", "frame": 13, "error": "Ambiguous edge requires review",
                  "details": {"uncertain_count": 2, "max_edge_fit_error": 0.04, "raisable": False,
                              "pixels": [{"x": 713, "y": 161, "fit_error": 0.00001, "interior_distance": 24.1},
                                         {"x": 712, "y": 162, "fit_error": 0.0003, "interior_distance": 24.2}]}}
        notice = pixels.failure_notice(report, "ToonOut", "fallback")
        self.assertEqual((notice.key, notice.values), ("foreground.edgeDetached", {"tool": "ToonOut", "frame": 14, "count": 2}))
        # Reports written before the flag judge by the worst error against the limit.
        del report["details"]["raisable"]
        self.assertEqual(pixels.failure_notice(report, "ToonOut", "fallback").key, "foreground.edgeDetached")
        with tempfile.TemporaryDirectory() as temp:
            attempt = Path(temp)
            (attempt / "foreground").mkdir()
            path = (attempt / "foreground" / "quality-failure.json").resolve()
            def write():
                path.write_text(json.dumps({**report, "status": "failed", "algorithm_version": chroma.VERSION,
                                            "evidence": str(path)}))
            write()
            # The pixel card offers no one-click limit for it either.
            self.assertIsNone(pixels.edge_failure(attempt, {}))
            report["details"]["raisable"] = True
            report["details"]["pixels"][0]["fit_error"] = 0.057
            write()
            self.assertEqual(pixels.edge_failure(attempt, {})["frame"], 13)

class JobIssueTests(unittest.TestCase):
    def test_failed_jobs_carry_their_localized_reason(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())  # removed after the project closes
        p = project.Project(Path(directory), create=True, name="Dogs")
        self.addCleanup(p.close)
        [job] = p.enqueue([("pixels", {"label": "Sit · E"}, None)])
        p.update(job, "failed", "Frame 3 touches the crop boundary (left)",
                 result={"issue": {"key": "pixel.touchesCrop", "values": {"frame": 3, "sides": ["left"]}}})
        [row] = [j for j in p.snapshot()["jobs"] if j["id"] == job]
        self.assertEqual(row["issue"], {"key": "pixel.touchesCrop", "values": {"frame": 3, "sides": ["left"]}})


class CropEvidenceTests(unittest.TestCase):
    def test_a_character_on_the_canvas_edge_passes_the_whole_canvas_crop(self):
        # H3 never draws past its canvas, so a crop equal to it cuts nothing.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inside = figure(root / "inside.png")
            edge = figure(root / "edge.png", box=(0, 60, 120, 220))
            source = pixels.ingest(root, root / "source", [inside, edge], label="Sit", direction="E", mode="rgba")
            pixels.process(root, root / "out", source, {})
            last = Image.open(root / "out" / "256" / "frames" / "00001.png").convert("RGBA")
            self.assertTrue(np.asarray(last)[:, 0, 3].any())

    def test_only_crop_edges_inside_the_canvas_are_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            on_canvas_edge = figure(root / "left.png", box=(0, 60, 120, 220), size=(320, 320))
            past_crop = figure(root / "right.png", box=(60, 60, 300, 220), size=(320, 320))
            source = pixels.ingest(root, root / "source", [on_canvas_edge, on_canvas_edge], label="Sit", direction="E",
                                   mode="rgba")
            pixels.process(root, root / "ok", source, {"crop": [0, 0, 256, 256]})
            source = pixels.ingest(root, root / "source2", [on_canvas_edge, past_crop], label="Sit", direction="E",
                                   mode="rgba")
            with self.assertRaises(Notice) as raised:
                pixels.process(root, root / "cut", source, {"crop": [0, 0, 256, 256]})
            self.assertEqual(raised.exception.key, "pixel.touchesCrop")
            self.assertEqual((raised.exception.values["frame"], raised.exception.values["sides"]), (2, ["right"]))


if __name__ == "__main__":
    unittest.main()
