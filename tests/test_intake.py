"""Reference image checks name each problem and fix only what the user confirms."""
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from h3_character_studio import core
from h3_character_studio.studio import intake, project, worker


def dog(size=(600, 400), box=(150, 120, 470, 330), background=(0, 0, 0, 0), fill=(150, 150, 160, 255)):
    """A wide side-view figure with an outline, on transparency or a solid color."""
    image = Image.new("RGBA", size, background)
    draw = ImageDraw.Draw(image)
    draw.rectangle(box, fill=(30, 30, 40, 255))
    draw.rectangle((box[0] + 3, box[1] + 3, box[2] - 3, box[3] - 3), fill=fill)
    return image


def codes(report):
    return {issue["code"]: issue["severity"] for issue in report["issues"]}


class AssessTests(unittest.TestCase):
    def test_a_clean_cutout_only_gets_advice(self):
        self.assertEqual(codes(intake.assess(dog(box=(80, 60, 460, 360)), "master")), {"wide": "info"})

    def test_a_solid_background_can_be_removed(self):
        image = dog(background=(180, 230, 235, 255))
        report = intake.assess(image, "master")
        self.assertEqual(codes(report)["solidBackground"], "fixable")
        self.assertEqual(report["issues"][0]["values"]["color"], "#B4E6EB")
        # A master must lose the background; a design image may keep it.
        self.assertTrue(report["needs_fix"])
        self.assertFalse(intake.assess(image, "identity")["needs_fix"])
        fixed = np.asarray(intake.apply(image, report["fixes"]))
        self.assertEqual(fixed[0, 0, 3], 0)
        self.assertEqual(tuple(fixed[200, 300]), (150, 150, 160, 255))

    def test_a_busy_opaque_image_is_blocked_with_its_size(self):
        noise = np.random.default_rng(1).integers(0, 255, (200, 300, 3), dtype=np.uint8)
        report = intake.assess(Image.fromarray(noise), "master")
        self.assertEqual(report["issues"], [dict(code="opaque", severity="blocking", values={"width": 300, "height": 200})])

    def test_margins_and_far_specks_are_offered_but_details_are_kept(self):
        image = dog(size=(1000, 1000), box=(420, 450, 620, 600))
        draw = ImageDraw.Draw(image)
        draw.point((30, 30), fill=(0, 0, 0, 255))           # stray speck far away
        draw.point((500, 500), fill=(0, 0, 0, 0))           # hole inside: not a speck
        draw.point((450, 440), fill=(10, 10, 10, 255))      # a detail inside the box after crop margin
        report = intake.assess(image, "identity")
        self.assertEqual(codes(report), {"specks": "fixable", "margin": "fixable"})
        fixed = intake.apply(image, report["fixes"])
        alpha = np.asarray(fixed)[..., 3]
        self.assertLess(fixed.width, 300)
        self.assertGreater(alpha.sum(), 0)
        self.assertEqual(alpha[0, 0], 0)

    def test_cut_off_and_tiny_figures_are_warnings(self):
        report = intake.assess(dog(size=(300, 200), box=(0, 60, 200, 160)), "master")
        self.assertEqual(codes(report)["touchesEdge"], "warn")
        self.assertEqual(codes(report)["small"], "warn")
        self.assertEqual(report["issues"][0]["values"], {"sides": ["left"]})

    def test_unknown_fixes_are_rejected(self):
        with self.assertRaises(ValueError):
            intake.apply(dog(), ["sharpen"])


class EdgeResidueTests(unittest.TestCase):
    def test_strips_at_the_border_go_but_the_figure_stays(self):
        visible = np.zeros((200, 200), bool)
        visible[50:150, 60:140] = True          # figure
        visible[190:200, 0:20] = True           # unkeyed strip at the border
        residue = intake.edge_residue(visible)
        self.assertTrue(residue[195, 5])
        self.assertFalse(residue[100, 100])
        visible[:, 60:140] = True               # the figure itself touches the edges: keep it
        self.assertFalse(intake.edge_residue(visible)[0, 100])


class ImportWithFixesTests(unittest.TestCase):
    def test_fixed_import_keeps_the_original_and_records_the_fixes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "husky.png"
            dog(background=(180, 230, 235, 255)).save(path)
            before = core.digest(path)
            studio = worker.Studio.__new__(worker.Studio)
            studio.home = root / "home"
            report = studio.check_image(str(path), "master")
            self.assertTrue((studio.home / "intake" / report["id"] / "fixed.png").is_file())
            (root / "project").mkdir()
            p = project.Project(root / "project", create=True, name="Dogs")
            self.addCleanup(p.db.close)
            image = studio.import_checked(p, {"path": str(path), "fixes": report["fixes"]}, {"provider": "imported-png"})
            self.assertEqual(core.digest(path), before)
            self.assertEqual(report["fixes"], ["background", "crop"])
            self.assertEqual(image["provenance"]["intake"], {"source_sha256": before, "fixes": report["fixes"]})
            self.assertEqual(image["label"], "husky")
            master = p.accept_master(image["id"], "E")
            self.assertEqual(master["provenance"]["source"], image["id"])


if __name__ == "__main__":
    unittest.main()
