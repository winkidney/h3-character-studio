"""A small reference picture enters H3's first frame at the size the user chose."""
import json
import unittest

import numpy as np
from PIL import Image

from rift_frame import core, reference
from rift_frame.studio import intake, references
from test_references import ReferenceCase, digest


def standing(width, height, figure, color=(190, 40, 60, 255)):
    """A figure `figure` = (w, h) px standing on a transparent canvas, with a hard two-colour pattern."""
    image = Image.new("RGBA", (width, height))
    w, h = figure
    pixels = np.zeros((h, w, 4), np.uint8)
    pixels[:] = color
    pixels[(np.indices((h, w)).sum(axis=0) % 2) == 1] = (30, 30, 90, 255)
    image.paste(Image.fromarray(pixels), ((width - w) // 2, height - h - max(1, height // 32)))
    return image


def before(boxes, square):
    """The figure height as it was before anyone could choose."""
    limit = 7 * square // 8
    return min([600 * square // 768, *(min(limit * h // w, h) for w, h in boxes)])


class Layout(unittest.TestCase):
    SIZES = {(64, 64): (20, 56), (256, 256): (90, 230), (512, 512): (200, 460), (512, 768): (300, 700), (1920, 1080): (400, 1000),
             (2048, 2048): (700, 1900), (600, 300): (500, 200), (300, 100): (280, 90)}

    def test_sizes_shapes_and_canvases(self):
        for square in (512, 768, 1024):
            for size, figure in self.SIZES.items():
                with self.subTest(canvas=square, size=size):
                    image = standing(*size, figure)
                    box = reference.subject_bounds(image)
                    self.assertEqual((box[2] - box[0], box[3] - box[1]), figure)
                    usual = min(600 * square // 768, 7 * square // 8 * figure[1] // figure[0])
                    frames = intake.first_frames(image, square)
                    for name, want in (("canvas", usual), ("natural", before([figure], square))):
                        frame = frames[name]
                        x0, y0, x1, y1 = reference.subject_bounds(frame)
                        self.assertEqual((frame.size, y1 - y0, y1), ((square, square), want, 15 * square // 16))
                        self.assertAlmostEqual((x1 - x0) / (y1 - y0), figure[0] / figure[1], delta=1.5 / want + .02)
                        self.assertLessEqual(x1 - x0, 7 * square // 8 + 1)
                        self.assertLessEqual({tuple(c) for c in np.asarray(frame).reshape(-1, 4)[::97]},
                                             {(0, 0, 0, 0), (190, 40, 60, 255), (30, 30, 90, 255)})  # no blended colours

    def test_the_check_asks_only_when_the_size_really_differs(self):
        def codes(size, figure, role="master", square=768):
            return {row["code"]: row["severity"] for row in intake.assess(standing(*size, figure), role, square)["issues"]}
        self.assertEqual(codes((256, 256), (150, 230))["canvasFit"], "choice")
        self.assertEqual(codes((256, 256), (150, 230), "motion-reference")["canvasFit"], "choice")
        self.assertNotIn("canvasFit", codes((256, 256), (150, 230), "identity"))
        self.assertNotIn("canvasFit", codes((700, 700), (300, 590)))
        self.assertEqual(codes((900, 1100), (600, 1000))["scaledDown"], "info")
        self.assertIn("canvasFit", codes((700, 700), (400, 600), square=1024))
        self.assertNotIn("canvasFit", codes((256, 256), (150, 230), square=256))


class Choice(ReferenceCase):
    def setUp(self):
        super().setUp()
        self.create()
        self.big = self.place("S", (400, 700), color=(10, 200, 200, 255))
        self.small = self.place("E", (90, 230))

    def place(self, direction, figure, fit=None, color=(190, 40, 60, 255)):
        self.count += 1
        path = self.temp / f"{self.count}.png"
        standing(figure[0] + 40, figure[1] + 40, figure, color).save(path)
        self.call("image.import", role="master", direction=direction, path=str(path), **({"fit": fit} if fit else {}))
        return digest(path)

    def layout(self, direction="S", action="walk"):
        return self.p.job(self.generate(action, direction)[0])["spec"]["reference_layout"]

    def source(self, direction):
        return references.original({row["id"]: row for row in self.p.items("image")}, self.p.get("masters")[direction])

    def frame(self):
        project = self.studio.current()["project"]
        return references.first_frame({row["id"]: row for row in project["images"]}, project, self.node("walk"), project["figure_sizes"])

    def test_keeping_the_size_is_what_happened_before_the_choice_existed(self):
        old = self.layout()
        self.assertEqual(old["figure_height"], before([(400, 700), (90, 230)], 768))
        self.call("image.fit", ids=[self.source("E")["id"]], fit="original")
        self.assertEqual(self.layout(), old)
        with Image.open(core.contained(self.p.root, self.source("E")["path"])) as image:
            layout = self.layout("E")
            want = reference.frame_motion_reference(image, tuple(layout["source_bounds"]), {**layout, "figure_height": 230})
            self.assertEqual(want.tobytes(), intake.first_frames(image, 768)["natural"].tobytes())

    def test_fitting_the_small_picture_frees_every_direction_and_keeps_its_file(self):
        self.assertEqual(self.frame(), {"height": 230, "standard": 600, "small": ["E"]})
        self.call("image.fit", ids=[self.p.get("masters")["E"]], fit="canvas")  # the master stands for its picture
        self.assertEqual(self.frame(), {"height": 600, "standard": 600, "small": []})
        for direction, sent in (("S", self.big), ("E", self.small)):
            self.assertEqual(self.layout(direction)["figure_height"], 600)
            self.assertEqual(self.generate("walk", direction)[1][0], sent)
        self.assertEqual(digest(core.contained(self.p.root, self.source("E")["path"])), self.small)

    def test_the_canvas_of_each_motion_decides(self):
        self.call("image.fit", ids=[self.source("E")["id"]], fit="canvas")
        for size, height in ((512, 400), (1024, 700)):  # 1024 would allow 800; S has only 700 px and was not fitted
            self.edit(self.node("walk")["id"], lambda row: {**row, "common": {**row["common"], "width": size, "height": size}})
            self.assertEqual(self.layout()["figure_height"], height)
            self.assertEqual(self.frame()["height"], height)

    def test_the_choice_at_import_and_for_a_motions_own_picture(self):
        self.place("E", (91, 231), "canvas", (90, 90, 90, 255))
        self.assertEqual(self.layout()["figure_height"], 600)
        path = self.temp / "own.png"
        standing(80, 80, (30, 60)).save(path)
        own = self.call("image.import", role="motion-reference", path=str(path), fit="canvas")["image"]
        self.edit(self.node("walk")["id"], lambda row: {**row, "overrides": {"S": {"view_id": own}}})
        self.assertEqual(self.layout()["figure_height"], 600)
        self.call("image.fit", ids=[own], fit="original")
        self.assertEqual(self.layout()["figure_height"], 60)
        self.assertEqual(self.frame()["small"], ["S"])

    def test_a_waiting_task_says_that_the_choice_changed(self):
        waiting, _ = self.generate("walk", "E")
        self.assertFalse(self.row(waiting)["outdated"])
        self.call("image.fit", ids=[self.source("E")["id"]], fit="canvas")
        self.assertTrue(self.row(waiting)["outdated"])
        self.assertEqual(self.p.job(waiting)["spec"]["reference_layout"]["figure_height"], 230)
        again = self.restart(waiting)["enqueued"][0]
        self.assertEqual(self.p.job(again)["spec"]["reference_layout"]["figure_height"], 600)
        self.assertFalse(self.row(again)["outdated"])

    def test_an_opaque_picture_is_enlarged_as_a_whole(self):
        path = self.temp / "opaque.png"
        Image.new("RGBA", (80, 80), (90, 90, 90, 255)).save(path)
        own = self.call("image.import", role="motion-reference", path=str(path), fit="canvas")["image"]
        self.edit(self.node("walk")["id"], lambda row: {**row, "overrides": {"S": {"view_id": own}}})
        spec = self.p.job(self.generate()[0])["spec"]
        self.assertNotIn("reference_layout", spec)
        self.assertTrue(spec["settings"]["allow_upscale"])
        self.assertFalse(self.node("walk")["common"]["allow_upscale"])

    def test_the_check_uses_the_projects_canvas_and_shows_both_frames(self):
        path = self.temp / "check.png"
        standing(260, 260, (90, 230)).save(path)
        report = self.call("image.check", path=str(path), role="master")
        self.assertEqual(report["figure_height"], {"height": 230, "standard": 600, "canvas": 768, "first_frame": 230})
        heights = []
        for kind in ("canvas", "natural"):
            with Image.open(self.call("intake.asset", id=report["id"], kind=kind)) as image:
                box = reference.subject_bounds(image)
                heights.append(box[3] - box[1])
        self.assertEqual(heights, [600, 230])

    def test_wrong_choices_change_nothing(self):
        rows = json.dumps(self.p.items("image"))
        with self.assertRaises(ValueError):
            self.call("image.fit", ids=[self.source("E")["id"]], fit="huge")
        with self.assertRaises(ValueError):
            self.call("image.import", role="master", direction="N", path=str(self.picture()), fit="huge")
        self.assertEqual(json.dumps(self.p.items("image")), rows)


class Template(ReferenceCase):
    def test_a_templates_pictures_can_be_fitted_too(self):
        self.create("gatekeeper-pixel64")
        project = self.studio.current()["project"]
        self.assertEqual(set(project["masters"]), set("N NE E SE S SW W NW".split()))
        self.assertEqual(len(project["figure_sizes"]), 8)
        images = {row["id"]: row for row in project["images"]}
        ids = [references.original(images, id)["id"] for id in project["masters"].values()]
        self.call("image.fit", ids=ids, fit="canvas")
        spec = self.p.job(self.generate()[0])["spec"]
        self.assertEqual(spec["reference_layout"]["figure_height"], references.first_frame(
            images, project, self.node("walk"), project["figure_sizes"])["standard"])


if __name__ == "__main__":
    unittest.main()
