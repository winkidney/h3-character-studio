from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image, ImageDraw

from h3_character_studio import generation, workflow
from h3_character_studio.core import digest
from h3_character_studio.studio import locomotion, runtime
from h3_character_studio.studio.project import Project
from h3_character_studio.studio.tail_sway import retarget


class SampleMotionTest(unittest.TestCase):
    def test_h3_submits_frozen_high_resolution_reference_not_the_native_master(self):
        class Submitted(Exception):
            pass

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            master = root / "approved.png"
            reference = root / "reference.png"
            Image.new("RGBA", (128, 128), "blue").save(master)
            Image.new("RGBA", (640, 640), "navy").save(reference)
            attempt = root / "run"
            attempt.mkdir()
            service = dict(url="http://127.0.0.1:7100", base=tmp, instance="fixture", key="fixture")
            provider = Mock()
            provider.ensure.return_value = service
            settings = runtime.action_settings({"frames": 22, "width": 512})
            spec = dict(action="walk", direction="S", label="Walk", prompt="Closed lips", seed="17",
                        settings=settings, background="#808080",
                        master=dict(path=master.name, sha256=digest(master)),
                        generation_reference=dict(path=reference.name, sha256=digest(reference)))

            def request(_, route, *args, **kwargs):
                if route == "/queue":
                    return {}
                if route == "/object_info":
                    return {node["class_type"]: {} for node in workflow.graph("guide.png", "run", settings, "", 17).values()}
                self.assertEqual(route, "/prompt")
                state = runtime.read_json(attempt / "job.json")
                self.assertEqual(state["master_sha256"], digest(reference))
                self.assertEqual(state["approved_master_sha256"], digest(master))
                self.assertEqual(state["submission_attempts"], 1)
                raise Submitted

            with patch.object(generation, "request", side_effect=request), \
                    patch.object(generation, "upload", return_value="reference.png") as uploaded, \
                    patch.object(workflow, "api_to_ui", return_value={}):
                with self.assertRaises(Submitted):
                    runtime.h3(provider, root, attempt, spec, cancelled=lambda: False, progress=lambda _: None)
                self.assertEqual(uploaded.call_args.args[1], attempt / "master.png")
                self.assertEqual((attempt / "master.png").read_bytes(), reference.read_bytes())

    def test_h3_verbatim_take_uploads_only_view_and_global_identity(self):
        class Submitted(Exception):
            pass

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            attempt = root / "take"
            attempt.mkdir()

            def picture(name, size, color):
                path = root / name
                Image.new("RGBA", size, color).save(path)
                return dict(path=name, sha256=digest(path))

            master = picture("approved.png", (128, 128), "navy")
            view = picture("large-view.png", (1254, 1254), "navy")
            identity = picture("design.png", (1448, 1086), "blue")
            settings = runtime.action_settings(dict(frames=56, steps=40, width=768))
            prompt = "Original walk and original timing.\n"
            spec = dict(action="walk", direction="N", label="Walk", seed="17", settings=settings,
                        background="#00ff00", master=master, generation_reference=view,
                        identity_reference=identity, prompt=prompt, prompt_mode="verbatim", poses=[])
            provider = Mock()
            provider.ensure.return_value = dict(url="http://127.0.0.1:7100", base=tmp, instance="test", key="test")

            def request(_, route, *args, **kwargs):
                if route == "/queue":
                    return {}
                if route == "/object_info":
                    graph = workflow.graph("view.png", "take", settings, prompt, 17, identity_reference="design.png")
                    return {node["class_type"]: {} for node in graph.values()}
                self.assertEqual(route, "/prompt")
                self.assertEqual(runtime.read_json(attempt / "job.json")["identity_reference_sha256"], identity["sha256"])
                raise Submitted

            with patch.object(generation, "request", side_effect=request), \
                    patch.object(generation, "upload", side_effect=lambda _url, _path, name: name) as uploaded, \
                    patch.object(workflow, "api_to_ui", return_value={}):
                with self.assertRaises(Submitted):
                    runtime.h3(provider, root, attempt, spec, cancelled=lambda: False, progress=lambda _: None)
            self.assertEqual([call.args[2] for call in uploaded.call_args_list], ["take.png", "take-identity.png"])
            self.assertEqual((attempt / "prompt.txt").read_bytes(), prompt.encode())
            self.assertEqual(digest(attempt / "master.png"), view["sha256"])
            self.assertEqual(digest(attempt / "identity.png"), identity["sha256"])

    def test_floor_registration_preserves_attached_shoe_and_x(self):
        spec = {"feet": [31, 103, 100, 127], "ground": 120, "max_adjustment": 4}
        first, second = [Image.new("RGBA", (128, 128)) for _ in range(2)]
        for im, x, y in [(first, 55, 116), (second, 67, 121)]:
            art = ImageDraw.Draw(im)
            art.rectangle((x, 20, x + 7, y), fill="navy")
            art.point((x + 8, y - 1), fill="blue")
            art.line((41, 124, 42, 124), fill="blue")
        fixed, report = locomotion.register([first, second], spec)
        self.assertEqual(report["vertical_adjustments"], [3, -2])
        self.assertEqual(report["detached_floor_pixels_removed"], [2, 2])
        self.assertEqual([locomotion.visible_sole(im, spec["feet"]) for im in fixed],
                         [(120, list(range(55, 63))), (120, list(range(67, 75)))])
        self.assertEqual([(im.getbbox()[0], im.getbbox()[2]) for im in fixed], [(55, 64), (67, 76)])
        with self.assertRaisesRegex(ValueError, "Foot lift is too large"):
            locomotion.register([first], {**spec, "max_adjustment": 2})

    def test_floor_registration_only_fails_when_it_pushes_pixels_off_the_grid(self):
        spec = {"feet": [31, 103, 100, 127], "ground": 120, "max_adjustment": 4}
        grounded, lifted = [Image.new("RGBA", (128, 128)) for _ in range(2)]
        ImageDraw.Draw(grounded).rectangle((55, 0, 62, 119), fill="navy")  # touches the top, no shift
        ImageDraw.Draw(lifted).rectangle((55, 0, 62, 121), fill="navy")  # would move up past the top
        [fixed], report = locomotion.register([grounded], spec)
        self.assertEqual((report["vertical_adjustments"], fixed.getbbox()[1]), ([0], 0))
        with self.assertRaisesRegex(ValueError, "would crop the character"):
            locomotion.register([lifted], spec)

    def test_distinct_pose_guides_share_the_frozen_background_and_reach_the_sampler(self):
        settings = runtime.action_settings({"frames": 39})
        g = workflow.graph("back.png", "back-walk", settings, "two distinct feet", 124,
                           poses={8:"left.png", 17:"right.png"}, background="#808080")
        second = g[g["7"]["inputs"]["conditioning"][0]]["inputs"]
        first = g[second["positive"][0]]["inputs"]
        self.assertEqual([first["frame_idx"], second["frame_idx"]], [8, 17])
        self.assertEqual(first["positive"], ["6", 0])
        self.assertEqual(g["6"]["inputs"]["first_frame"], g["6"]["inputs"]["last_frame"])
        for node, name in [(first, "left.png"), (second, "right.png")]:
            prepared = g[node["image"][0]]["inputs"]
            self.assertEqual(prepared["background"], "#808080")
            self.assertEqual(prepared["images"], [workflow.pose_loader(node["frame_idx"]), 0])
            self.assertEqual(g[prepared["images"][0]]["inputs"]["image"], name)
        with self.assertRaisesRegex(ValueError, "distinct internal"):
            runtime.pose_rows([{"frame": 8}, {"frame": 8}], settings["frames"])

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
