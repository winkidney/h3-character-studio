from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image, ImageDraw

from h3_character_studio.core import digest
from h3_character_studio.studio.project import Project
from h3_character_studio.studio.tail_sway import retarget


class SampleMotionTest(unittest.TestCase):
    def test_registered_native_master_does_not_shift_to_silhouette_centre(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "project"
            directory.mkdir()
            source = root / "direction.png"
            sprite = Image.new("RGBA", (128, 128))
            drawing = ImageDraw.Draw(sprite)
            drawing.rectangle((54, 18, 74, 119), fill="navy")
            drawing.rectangle((22, 86, 57, 93), fill="blue")
            sprite.save(source)
            project = Project(directory, create=True)
            try:
                design = project.import_png(source)
                project.select_design(design["id"])
                prepared = project.accept_master(design["id"], "S", preserve_canvas=True)
                output = directory / prepared["path"]
                self.assertEqual(digest(output), digest(source))
                with Image.open(output) as image:
                    self.assertEqual(image.getbbox(), (22, 18, 75, 120))
            finally:
                project.db.close()

    def test_preframed_master_rejects_an_edge_touch(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "project"
            directory.mkdir()
            sprite = Image.new("RGBA", (128, 128))
            ImageDraw.Draw(sprite).rectangle((0, 14, 74, 119), fill="navy")
            source = root / "edge.png"
            sprite.save(source)
            project = Project(directory, create=True)
            try:
                design = project.import_png(source)
                project.select_design(design["id"])
                with self.assertRaisesRegex(ValueError, "canvas edges"):
                    project.accept_master(design["id"], "S", preserve_canvas=True)
            finally:
                project.db.close()

    def test_tail_retarget_freezes_the_body_and_keeps_one_lateral_cycle(self):
        master = Image.new("RGBA", (128, 128))
        ImageDraw.Draw(master).rectangle((55, 18, 84, 119), fill=(90, 20, 35, 255))
        ImageDraw.Draw(master).polygon(((20, 87), (40, 79), (55, 86), (56, 95), (36, 93)),
                                       fill=(24, 65, 190, 255))
        spec = {"side": "left", "amplitude": 3, "root_x": 54, "probe": [7, 63, 48, 106],
                "polygon": [[17, 77], [54, 77], [54, 99], [17, 99]]}
        observed = []
        for offset in [0, 3, 6, 8, 6, 3, 0, -3, -6, -8, -6, -3]:
            frame = master.copy()
            drawing = ImageDraw.Draw(frame)
            drawing.rectangle((8, 70, 54, 102), fill=(0, 0, 0, 0))
            drawing.ellipse((17 + offset, 82, 32 + offset, 91), fill=(30, 72, 180, 255))
            # Simulate a distracting head artifact during H3 generation.
            drawing.rectangle((60, 13, 66 + abs(offset), 39), fill=(130, 170, 220, 255))
            observed.append(frame)

        result, report = retarget(master, observed, spec)
        self.assertEqual(len(result), len(observed))
        self.assertEqual(result[0].tobytes(), master.tobytes())
        self.assertEqual(report["vertical_displacement_px"], 0)
        self.assertTrue(report["all_tail_attachments_connected"])
        self.assertLess(min(report["displacement_px"]), -2)
        self.assertGreater(max(report["displacement_px"]), 2)
        for frame in result:
            pixels = np.asarray(frame)
            np.testing.assert_array_equal(pixels[:, 56:], np.asarray(master)[:, 56:])
            self.assertEqual(frame.getbbox()[1:], master.getbbox()[1:])

        with self.assertRaisesRegex(ValueError, "no lateral motion"):
            retarget(master, [master] * 12, spec)
