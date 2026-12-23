"""Frame thinning: settings, sampling, sharing and export."""
import base64
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import numpy as np
from PIL import Image

from rift_frame import core
from rift_frame.studio import cadence, pixels, project, shares
from rift_frame.studio.messages import Notice
from rift_frame.studio.worker import Studio


def play(count=73, fps=12, speed=1, source="1/24", custom=None):
    return cadence.timing((source,) * count, fps, speed, custom)


def seconds(rows):
    return sum(Fraction(row[1]) for row in rows)


class TimingTests(unittest.TestCase):
    def test_a_24_fps_clip_at_12_fps(self):
        rows = play()
        self.assertEqual([row[0] for row in rows], list(range(0, 73, 2)))
        self.assertEqual([row[1] for row in rows], ["1/12"] * 36 + ["1/24"])
        self.assertEqual((seconds(rows), sum(row[3] for row in rows)), (Fraction(73, 24), 3042))

    def test_half_speed_holds_the_same_frames_twice_as_long(self):
        rows = play(speed=.5)
        self.assertEqual([row[0] for row in rows], [row[0] for row in play()])
        self.assertEqual([row[1] for row in rows], ["1/6"] * 36 + ["1/12"])
        self.assertEqual((seconds(rows), sum(row[3] for row in rows)), (Fraction(73, 12), 6083))
        self.assertEqual({row[3] for row in rows[:-1]}, {166, 167})
        self.assertEqual([row[2] for row in rows[:3]], ["0", "1/6", "1/3"])

    def test_a_rate_that_does_not_divide_reads_by_time(self):
        rows = play(24, fps=10)
        self.assertEqual([row[0] for row in rows], [0, 2, 4, 7, 9, 12, 14, 16, 19, 21])
        self.assertEqual({row[1] for row in rows}, {"1/10"})

    def test_a_clip_as_slow_as_the_rate_keeps_its_frames_and_times(self):
        for fps in (24, 30, 60):
            self.assertEqual([(row[0], row[1]) for row in play(fps=fps)], [(i, "1/24") for i in range(73)])
        rows = cadence.timing(("1/12", "1/4", "1/12"), 12, 1)
        self.assertEqual([row[:2] for row in rows], [(0, "1/12"), (1, "1/4"), (2, "1/12")])

    def test_uneven_times_keep_the_length_and_never_repeat_a_frame(self):
        times = ("1/24", "1/2", "1/24", "1/24", "1/8")
        rows = cadence.timing(times, 12, 1)
        self.assertEqual(seconds(rows), sum(map(Fraction, times)))
        self.assertEqual([row[0] for row in rows], sorted({row[0] for row in rows}))

    def test_shortest_and_longest_clips(self):
        self.assertEqual([row[:2] for row in play(2)], [(0, "1/12")])
        self.assertEqual(len(play(260)), 130)

    def test_custom_frames_replace_the_rate_but_not_the_speed(self):
        rows = play(custom=((5, "1/4"), (0, "1/12"), (5, "1/12")), speed=2)
        self.assertEqual([row[:2] for row in rows], [(5, "1/8"), (0, "1/24"), (5, "1/24")])


class ScoreTests(unittest.TestCase):
    @staticmethod
    def dot(x, colour=(200, 80, 40, 255)):
        frame = np.zeros((24, 24, 4), np.uint8)
        frame[8:12, x:x + 4] = colour
        return frame

    def test_scores_ignore_hidden_colour_and_say_what_a_removal_leaves(self):
        still, hidden = self.dot(4), self.dot(4)
        hidden[0, 0] = (255, 0, 0, 0)
        rows = cadence.scores([still, hidden, self.dot(8), self.dot(4)])
        self.assertEqual([row["change"] for row in rows], [0, 0, rows[3]["change"], rows[3]["change"]])
        self.assertGreater(rows[3]["change"], 0)
        self.assertEqual([row["without"] for row in rows], [0, rows[2]["change"], 0, rows[2]["change"]])

    def test_a_clip_that_plays_once_has_no_seam(self):
        rows = cadence.scores([self.dot(4), self.dot(6), self.dot(8)], loop=False)
        self.assertIsNone(rows[0]["change"])
        self.assertEqual([row["without"] is None for row in rows], [True, False, True])


class SharedCases(unittest.TestCase):
    """The web editor (SG-06) runs the same file, so scores and sampling mean the same in both tools."""

    def test_shared_cases(self):
        cases = json.loads((Path(__file__).parent / "fixtures/cadence-cases.json").read_text(encoding="utf-8"))
        for case in cases["scores"]:
            frames = [np.frombuffer(base64.b64decode(row), np.uint8).reshape(case["height"], case["width"], 4) for row in case["frames"]]
            with self.subTest(case["name"], loop=case["loop"]):
                self.assertEqual(cadence.scores(frames, case["loop"]), case["expect"])
        for case in cases["timing"]:
            with self.subTest(case["name"]):
                self.assertEqual([[row[0], row[3]] for row in cadence.timing(tuple(case["durations"]), case["fps"], case["speed"])], case["expect"])


class ProjectCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        self.studio = Studio(self.temp / "home", self.temp / "missing-sample")
        self.addCleanup(self.studio.close)
        self.p = self.new_project("project")
        self.files = []
        for i in range(9):
            image = Image.new("RGBA", (256, 256))
            image.paste((110, 30 + i * 20, 10, 255), (60 + i * 3, 20, 160, 198))
            image.save(self.temp / f"{i}.png")
            self.files.append(self.temp / f"{i}.png")

    def new_project(self, name):
        (self.temp / name).mkdir()
        return self.studio.open(self.temp / name, create=True, name="Courier")

    def clip(self, direction="S", **origin):
        id = project.uid()
        return self.p.put("source", pixels.ingest(self.p.root, self.p.owned("assets", id), self.files, label="Walk", direction=direction,
                          mode="rgba", provenance={"provider": "imported-png", **origin}), id)

    def finish(self, source, sizes=(64, 128)):
        id = project.uid()
        return self.p.put("render", pixels.process(self.p.root, self.p.owned("runs", id), source, {"sizes": list(sizes)}), id)

    def call(self, method, **args):
        return self.studio.dispatch(method, {"project": self.p.get("id"), **args})

    def row(self, render):
        return next(row for row in self.studio.current()["project"]["renders"] if row["id"] == render["id"])["cadence"]

    def export(self, renders, **args):
        folder = self.temp / project.uid()
        folder.mkdir()
        return Path(self.call("sprites.export", folder=str(folder), ids=[row["id"] for row in renders], sizes=[64, 128], **args)["folder"])


class SettingsTests(ProjectCase):
    def test_off_until_turned_on(self):
        render = self.finish(self.clip())
        self.assertEqual(self.studio.current()["project"]["cadence"],
                         {"enabled": False, "speed": 1, "fps": 12, "overrides": {}, "edits": {}})
        self.assertIsNone(self.row(render)["frames"])
        self.call("cadence.set", settings={"enabled": True})
        self.assertEqual([step[0] for step in self.row(render)["frames"]], [0, 2, 4, 6, 8])

    def test_a_clip_changes_single_fields_and_follows_the_rest(self):
        a, b = (self.finish(self.clip()) for _ in range(2))
        group = self.row(a)["group"]
        self.call("cadence.override", groups=[group], settings={"speed": .5})
        self.call("cadence.set", settings={"enabled": True, "fps": 8, "speed": 2})
        self.assertEqual({key: self.row(a)[key] for key in cadence.FIELDS}, {"enabled": True, "speed": .5, "fps": 8})
        self.assertEqual((self.row(a)["own"], self.row(b)["own"], self.row(b)["speed"]), ({"speed": .5}, {}, 2))
        # The global value is not a difference, and None follows again.
        self.call("cadence.override", groups=[group], settings={"speed": 2.0, "enabled": False})
        self.assertEqual(self.row(a)["own"], {"enabled": False})
        self.assertIsNone(self.row(a)["frames"])
        self.call("cadence.override", groups=[group], settings={"enabled": None, "fps": 6})
        self.assertEqual(self.row(a)["own"], {"fps": 6})
        self.call("cadence.override", groups=[group], settings=None)
        self.assertEqual(self.studio.current()["project"]["cadence"]["overrides"], {})

    def test_one_clip_on_while_the_project_is_off_and_a_new_version_keeps_it(self):
        source = self.clip()
        first, other = self.finish(source), self.finish(self.clip())
        self.call("cadence.override", groups=[self.row(first)["group"]], settings={"enabled": True, "fps": 6})
        second = self.finish(source)
        self.assertEqual(len(self.row(second)["frames"]), 3)
        self.assertIsNone(self.row(other)["frames"])

    def test_refused_values(self):
        group = self.row(self.finish(self.clip()))["group"]
        for method, args in (("cadence.set", {"settings": {"speed": 0}}), ("cadence.set", {"settings": {"fps": 61}}),
                             ("cadence.set", {"settings": {"enabled": 1}}), ("cadence.set", {"settings": {"other": 1}}),
                             ("cadence.set", {"settings": {"speed": float("nan")}}), ("cadence.set", {"settings": {"fps": True}}),
                             ("cadence.override", {"groups": ["other"], "settings": {"fps": 6}}),
                             ("cadence.override", {"groups": [], "settings": {"fps": 6}}),
                             ("cadence.override", {"groups": [group], "settings": {"fps": 0}})):
            with self.subTest(args), self.assertRaises(ValueError):
                self.call(method, **args)
        self.assertIsNone(self.p.get("cadence"))

    def test_custom_frames_belong_to_a_version(self):
        source = self.clip()
        first = self.finish(source)
        steps = [{"index": 4, "duration": "1/4"}, {"index": 0, "duration": "1/12"}, {"index": 4, "duration": "1/12"}]
        self.call("cadence.frames", render=first["id"], frames=steps)
        row = self.row(first)
        self.assertEqual((row["custom"], row["own"], [step[0] for step in row["frames"]]), (3, {"enabled": True}, [4, 0, 4]))
        second = self.finish(source)
        self.assertEqual((self.row(second)["custom"], self.row(second)["reuse"]), (0, first["id"]))
        self.call("cadence.frames", render=second["id"], copy=first["id"])
        self.assertEqual((self.row(second)["custom"], self.row(second)["reuse"]), (3, None))
        self.call("cadence.frames", render=first["id"], frames=None)
        self.assertEqual((self.row(first)["custom"], len(self.row(first)["frames"])), (0, 5))
        self.call("take.delete", renders=[second["id"]])
        self.assertEqual(self.p.get("cadence")["edits"], {})
        for bad in ([], [{"index": 9, "duration": "1"}], [{"index": -1, "duration": "1"}], [{"index": 0, "duration": "0"}]):
            with self.subTest(bad), self.assertRaises(ValueError):
                self.call("cadence.frames", render=first["id"], frames=bad)

    def test_the_pass_goes_back_when_the_last_custom_frames_go(self):
        source = self.clip()
        first, second = self.finish(source), self.finish(source)
        group, steps = self.row(first)["group"], [{"index": 0, "duration": "1/4"}]
        own = lambda: self.row(first)["own"]
        self.call("cadence.override", groups=[group], settings={"speed": 2})
        for render in (first, second):
            self.call("cadence.frames", render=render["id"], frames=steps)
        self.call("cadence.frames", render=first["id"], frames=None)
        self.assertEqual(own(), {"speed": 2, "enabled": True})
        self.call("take.delete", renders=[second["id"]])
        self.assertEqual(own(), {"speed": 2})
        # Off by the user's own choice before, off again after.
        self.call("cadence.set", settings={"enabled": True})
        self.call("cadence.override", groups=[group], settings={"enabled": False})
        self.call("cadence.frames", render=first["id"], frames=steps)
        self.assertIsNotNone(self.row(first)["frames"])
        self.call("cadence.frames", render=first["id"], frames=None)
        self.assertEqual(own(), {"speed": 2, "enabled": False})
        # Switched on by the user afterwards, it stays on.
        self.call("cadence.set", settings={"enabled": False})
        self.call("cadence.override", groups=[group], settings=None)
        self.call("cadence.frames", render=first["id"], frames=steps)
        self.call("cadence.override", groups=[group], settings={"enabled": True})
        self.call("cadence.frames", render=first["id"], frames=None)
        self.assertEqual(own(), {"enabled": True})

    def test_changes_at_the_same_time_are_all_kept(self):
        renders = [self.finish(self.clip()) for _ in range(6)]
        groups = [self.row(render)["group"] for render in renders]
        with ThreadPoolExecutor(12) as pool:
            work = [pool.submit(cadence.override, self.p, [group], {"fps": fps}) for fps, group in enumerate(groups, 2)]
            work += [pool.submit(cadence.edit, self.p, render["id"], [{"index": 0, "duration": "1"}]) for render in renders]
            for row in work:
                row.result()
        value = self.p.get("cadence")
        self.assertEqual([value["overrides"][group] for group in groups], [{"fps": fps, "enabled": True} for fps in range(2, 8)])
        self.assertEqual(set(value["edits"]), {render["id"] for render in renders})

    def test_the_fixed_cards_keep_where_they_were_put(self):
        cards = ("design", "motion-refs", "actions", "postprocess", "cadence", "export")
        for x, card in enumerate(cards):
            self.call("project.position", id=card, x=x, y=1, canvas=True)
        self.assertEqual(self.p.get("canvas_positions"), {card: {"x": x, "y": 1} for x, card in enumerate(cards)})

    def test_clips_of_a_removed_motion_keep_its_settings(self):
        node = next(row for row in self.studio.current()["project"]["action_nodes"] if row["common"]["action"] == "walk")
        renders = [self.finish(self.clip(direction, action="walk", action_id=node["id"])) for direction in "SE"]
        self.assertEqual([self.row(row)["group"] for row in renders], [node["id"] + "/S", node["id"] + "/E"])
        self.call("cadence.override", groups=[node["id"] + "/S"], settings={"speed": .5})
        draft = {key: self.p.get(key) for key in ("name", "global_prompt", "pixel_draft", "canvas_draft")}
        self.call("project.save", **draft, action_nodes=[row for row in self.p.get("action_nodes") if row["id"] != node["id"]])
        self.assertEqual([self.row(row)["own"] for row in renders], [{"speed": .5}, {}])
        self.assertEqual(list(self.p.get("cadence")["overrides"]), [renders[0]["source"]])


class ExchangeTests(ProjectCase):
    """Round trips through a `.beatcel` file, as the timing editor (SG-06) makes them."""

    def send(self, render, **args):
        folder = self.temp / project.uid()
        folder.mkdir()
        return Path(self.call("cadence.export", render=render["id"], folder=str(folder), **args)["zip"])

    def change(self, path, edit):
        """Rewrite the file; `edit(info, files)` changes the description and the pictures."""
        with zipfile.ZipFile(path) as bundle:
            files = {name: bundle.read(name) for name in bundle.namelist()}
        info = json.loads(files["beatcel.json"])
        edit(info, files)
        files["beatcel.json"] = json.dumps(info).encode()
        out = path.with_name(project.uid() + ".beatcel")
        with zipfile.ZipFile(out, "w") as bundle:
            for name, data in files.items():
                bundle.writestr(name, data)
        return out

    def paint(self, colour=(1, 2, 3, 255), steps=((0, 250), (9, 100), (4, 100), (9, 50))):
        def edit(info, files):
            size = info["source"]["size"]
            picture = self.temp / "paint.png"
            Image.new("RGBA", (size, size), colour).save(picture)
            files["cels/new.png"] = picture.read_bytes()
            info["cels"].append({"path": "cels/new.png", "origin": 2, "edited": True})
            info["steps"] = [{"cel": cel, "ms": ms} for cel, ms in steps]
        return edit

    def test_the_file_holds_every_frame_and_the_steps_at_normal_speed(self):
        render = self.finish(self.clip())
        self.call("cadence.set", settings={"enabled": True, "speed": .5})
        path = self.send(render, size=64)
        with zipfile.ZipFile(path) as bundle:
            info = json.loads(bundle.read("beatcel.json"))
            self.assertEqual(len(bundle.namelist()), render["frame_count"] + 1)
            with bundle.open("cels/00003.png") as mine, Image.open(self.p.root / f"runs/{render['id']}/64/frames/00003.png") as own:
                self.assertEqual(Image.open(mine).tobytes(), own.tobytes())
        self.assertEqual([step["cel"] for step in info["steps"]], [0, 2, 4, 6, 8])
        self.assertEqual(sum(step["ms"] for step in info["steps"]), sum(info["durations"]))
        self.assertEqual((info["source"]["version"], info["source"]["size"]), (render["id"], 64))
        # Back without a change, the clip still follows the frame rate.
        self.call("cadence.import", render=render["id"], path=str(path))
        self.assertEqual((self.row(render)["custom"], self.p.get("cadence")["edits"]), (0, {}))

    def test_edited_steps_and_repaired_pixels_come_back(self):
        render = self.finish(self.clip())
        self.call("cadence.import", render=render["id"], path=str(self.change(self.send(render), self.paint())))
        row = self.row(render)
        self.assertEqual([(step[0], step[3]) for step in row["frames"]], [(0, 250), (2, 100), (4, 100), (2, 50)])
        self.assertEqual(row["painted"], {"size": 128, "frames": 1, "old_colours": False})
        self.assertEqual((row["frames"][1][4], len(row["frames"][0])), (row["frames"][3][4], 4))
        self.assertTrue(Path(self.studio.dispatch("asset.path", {"project": self.p.get("id"), "path": row["frames"][1][4]["path"]})).is_file())

        target = self.export([render])
        ExportTests.check_files(self, target)
        for size, painted in ((64, False), (128, True)):
            with Image.open(target / f"Walk-S/{size}/frames/00001.png") as image:
                self.assertEqual(image.convert("RGBA").getpixel((0, 0)) == (1, 2, 3, 255), painted)
            info = json.loads((target / f"Walk-S/{size}/animation.json").read_text(encoding="utf-8"))
            self.assertEqual(info["frames"][1]["region"], info["frames"][3]["region"])
            self.assertEqual([frame["duration_ms"] for frame in info["frames"]], [250, 100, 100, 50])

        # Sent again, the repaired picture and the steps are still there; a new edit replaces the old files.
        again = self.send(render)
        with zipfile.ZipFile(again) as bundle:
            info = json.loads(bundle.read("beatcel.json"))
        self.assertEqual([step["cel"] for step in info["steps"]], [0, 9, 4, 9])
        folder = self.p.root / f"assets/{render['id']}/cadence"
        before = list(folder.iterdir())
        self.call("cadence.import", render=render["id"], path=str(self.change(again, lambda info, files: info["steps"].pop())))
        self.assertEqual((len(list(folder.iterdir())), list(folder.iterdir()) == before), (1, False))
        self.call("cadence.frames", render=render["id"], frames=None)
        self.assertEqual((list(folder.iterdir()), self.row(render)["painted"]), ([], None))

    def test_repaired_files_go_with_the_version_and_are_not_taken_over(self):
        source = self.clip()
        first, second = self.finish(source), self.finish(source)
        self.call("cadence.import", render=first["id"], path=str(self.change(self.send(first), self.paint())))
        self.call("cadence.frames", render=second["id"], copy=first["id"])
        self.assertEqual((self.row(second)["custom"], self.row(second)["painted"]), (4, None))
        self.call("take.delete", renders=[first["id"]])
        self.assertFalse((self.p.root / f"assets/{first['id']}/cadence").exists())

    def test_changed_colours_are_reported_and_a_damaged_picture_stops_the_export(self):
        render = self.finish(self.clip())
        self.call("cadence.import", render=render["id"], path=str(self.change(self.send(render), self.paint())))
        self.call("post.save", settings={"enabled": True})
        self.assertTrue(self.row(render)["painted"]["old_colours"])
        path = self.p.root / self.row(render)["frames"][1][4]["path"]
        path.write_bytes(b"x")
        with self.assertRaises(Notice) as caught:
            self.export([render])
        self.assertEqual(caught.exception.key, "cadence.paintChanged")

    def test_an_untouched_repair_keeps_the_colours_it_was_drawn_on(self):
        render = self.finish(self.clip())
        self.call("cadence.import", render=render["id"], path=str(self.change(self.send(render), self.paint())))
        self.call("post.save", settings={"enabled": True})
        again = self.send(render)
        self.call("cadence.import", render=render["id"], path=str(self.change(again, lambda info, files: info["steps"].pop())))
        self.assertTrue(self.row(render)["painted"]["old_colours"])

        def repaint(info, files):
            picture = self.temp / "again.png"
            Image.new("RGBA", (128, 128), (9, 9, 9, 255)).save(picture)
            files[info["cels"][9]["path"]] = picture.read_bytes()
        self.call("cadence.import", render=render["id"], path=str(self.change(self.send(render), repaint)))
        self.assertFalse(self.row(render)["painted"]["old_colours"])

    def test_repairs_of_another_size_are_not_dropped(self):
        render = self.finish(self.clip())
        small = self.send(render, size=64)
        self.call("cadence.import", render=render["id"], path=str(self.change(self.send(render), self.paint())))
        before = self.p.get("cadence")
        for act in (lambda: self.send(render, size=64),
                    lambda: self.call("cadence.import", render=render["id"], path=str(self.change(small, self.paint())))):
            with self.assertRaises(Notice) as caught:
                act()
            self.assertEqual((caught.exception.key, caught.exception.values), ("cadence.otherSize", {"size": 128}))
        self.assertEqual(self.p.get("cadence"), before)
        with zipfile.ZipFile(self.send(render)) as bundle:
            self.assertEqual(json.loads(bundle.read("beatcel.json"))["source"]["size"], 128)
        self.call("cadence.frames", render=render["id"], frames=None)
        self.call("cadence.import", render=render["id"], path=str(self.change(small, self.paint())))
        self.assertEqual(self.row(render)["painted"]["size"], 64)

    def test_a_shared_example_carries_repaired_frames(self):
        render = self.finish(self.clip())
        self.call("cadence.import", render=render["id"], path=str(self.change(self.send(render), self.paint())))
        data = {"cadence": self.p.get("cadence"), "sources": [], "renders": []}
        path = self.row(render)["frames"][1][4]["path"]
        self.assertEqual(shares.result_files(self.p.root, data), {path: core.digest(self.p.root / path)})
        kept = cadence.shared(self.p.get("cadence"), renders=[self.p.artifact(render["id"], "render")])
        self.assertEqual(kept["edits"], self.p.get("cadence")["edits"])
        bad = json.loads(json.dumps(self.p.get("cadence")))
        bad["edits"][render["id"]][1]["paint"]["file"] = "../../x.png"
        with self.assertRaises(ValueError):
            cadence.shared(bad, renders=[self.p.artifact(render["id"], "render")])

    def test_refused_files(self):
        render, other = self.finish(self.clip()), self.finish(self.clip())
        path = self.send(render)
        plain = path.with_name("plain.zip")
        plain.write_bytes(b"no")
        small = self.temp / "small.png"
        Image.new("RGBA", (8, 8)).save(small)

        def wrong_size(info, files):
            self.paint()(info, files)
            files["cels/new.png"] = small.read_bytes()

        def origin(index):
            def edit(info, files):
                self.paint()(info, files)
                info["cels"][-1]["origin"] = index
            return edit

        for target, file, key in (
                (other, path, "cadence.otherClip"), (render, plain, "cadence.badFile"),
                (render, self.change(path, lambda info, files: info.update(source=None)), "cadence.otherClip"),
                (render, self.change(path, lambda info, files: info["steps"].append({"cel": 99, "ms": 1})), "cadence.badFile"),
                (render, self.change(path, lambda info, files: info.pop("durations")), "cadence.badFile"),
                (render, self.change(path, wrong_size), "cadence.badFile"),
                (render, self.change(path, origin(-1)), "cadence.badFile"), (render, self.change(path, origin(99)), "cadence.badFile"),
                (render, self.change(path, lambda info, files: info.update(steps=[])), "cadence.badFile"),
                (render, self.change(path, lambda info, files: info["steps"][0].update(ms=0)), "cadence.badFile"),
                (render, self.change(path, lambda info, files: info["steps"][0].update(ms=10**9)), "cadence.badFile")):
            with self.subTest(key, file=file.name), self.assertRaises(Notice) as caught:
                self.call("cadence.import", render=target["id"], path=str(file))
            self.assertEqual(caught.exception.key, key)
        self.assertIsNone(self.p.get("cadence"))
        self.assertFalse((self.p.root / f"assets/{render['id']}/cadence").exists())


class ExportTests(ProjectCase):
    def manifests(self, target):
        return [json.loads((target / f"Walk-S/{size}/animation.json").read_text(encoding="utf-8")) for size in (64, 128)]

    def check_files(self, target):
        """Every listed digest is right, and each atlas cell is the frame it stands for."""
        for line in (target / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            self.assertEqual(core.digest(target / name), digest, name)
        for path in target.rglob("animation.json"):
            info = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(core.digest(path.parent / "atlas.png"), info["atlas_sha256"])
            self.assertEqual(core.digest(path.parent / "preview.webp"), info["preview_sha256"])
            atlas = Image.open(path.parent / "atlas.png")
            for row in info["frames"]:
                self.assertEqual(core.digest(path.parent / row["path"]), row["sha256"])
                x, y, w, h = row["region"]
                self.assertEqual(atlas.crop((x, y, x + w, y + h)).tobytes(), Image.open(path.parent / row["path"]).tobytes())

    def test_off_changes_no_pixel_and_no_time(self):
        render = self.finish(self.clip())
        target = self.export([render])
        self.check_files(target)
        self.assertNotIn("cadence", (target / "character.json").read_text(encoding="utf-8"))
        for size in (64, 128):
            mine = self.p.root / f"runs/{render['id']}/{size}"
            theirs = target / f"Walk-S/{size}"
            before, after = (json.loads((folder / "animation.json").read_text(encoding="utf-8")) for folder in (mine, theirs))
            for name in ("atlas.png", *(row["path"] for row in before["frames"])):
                self.assertEqual(Image.open(mine / name).tobytes(), Image.open(theirs / name).tobytes())
                self.assertLess((theirs / name).stat().st_size, (mine / name).stat().st_size)
            self.assertEqual((mine / "preview.webp").read_bytes(), (theirs / "preview.webp").read_bytes())
            for info in (before, after):
                info.pop("atlas_sha256")
                for row in info["frames"]:
                    row.pop("sha256")
            self.assertEqual(before, after)

    def test_every_size_and_the_original_play_the_same_frames(self):
        render = self.finish(self.clip())
        self.call("cadence.set", settings={"enabled": True, "speed": .5})
        target = self.export([render], original=True)
        self.check_files(target)
        [clip] = json.loads((target / "character.json").read_text(encoding="utf-8"))["clips"]
        self.assertEqual(clip["cadence"], {"fps": 12, "speed": .5, "custom_frames": False, "source_frames": 9, "frames": 5})
        original = json.loads((target / clip["original"]["manifest"]).read_text(encoding="utf-8"))
        for info in (*self.manifests(target), original):
            self.assertEqual([row["source_index"] for row in info["frames"]], [0, 2, 4, 6, 8])
            self.assertEqual([row["duration"] for row in info["frames"]], ["1/6"] * 4 + ["1/12"])
            self.assertEqual(sum(row["duration_ms"] for row in info["frames"]), 750)
            self.assertEqual(info["frames"][1]["source_pts"], "1/12")
        with Image.open(target / "Walk-S/128/preview.webp") as preview:
            self.assertEqual(preview.n_frames, 5)
            shown = []
            for i in range(5):
                preview.seek(i)
                preview.load()
                shown.append(preview.info["duration"])
        self.assertEqual(shown, [row["duration_ms"] for row in self.manifests(target)[1]["frames"]])

    def test_a_repeated_frame_takes_one_atlas_cell(self):
        render = self.finish(self.clip())
        self.call("cadence.frames", render=render["id"], frames=[{"index": i, "duration": "1/8"} for i in (0, 4, 8, 4)])
        target = self.export([render])
        self.check_files(target)
        for size, info in zip((64, 128), self.manifests(target)):
            self.assertEqual(info["frames"][1]["region"], info["frames"][3]["region"])
            self.assertEqual(len({row["path"] for row in info["frames"]}), 4)
            self.assertEqual(Image.open(target / f"Walk-S/{size}/atlas.png").size, (3 * (size + 2), size + 2))

    def test_a_single_held_frame(self):
        render = self.finish(self.clip())
        self.call("cadence.frames", render=render["id"], frames=[{"index": 3, "duration": "1/2"}])
        target = self.export([render])
        self.check_files(target)
        self.assertEqual([row["duration_ms"] for row in self.manifests(target)[0]["frames"]], [500])

    def test_the_palette_comes_first(self):
        render = self.finish(self.clip())
        settings = self.call("post.state")["settings"]
        self.call("post.save", settings={**settings, "enabled": True, "samples": [render["variants"][1]["frames"][0]["path"]]})
        full = self.export([render])
        self.call("cadence.set", settings={"enabled": True})
        target = self.export([render])
        self.check_files(target)
        for size, info in zip((64, 128), self.manifests(target)):
            self.assertIn("postprocess", info)
            for row in info["frames"]:
                self.assertEqual(Image.open(target / f"Walk-S/{size}" / row["path"]).tobytes(),
                                 Image.open(full / f"Walk-S/{size}/frames/{row['source_index']:05}.png").tobytes())

    def test_a_changed_frame_stops_the_export(self):
        render = self.finish(self.clip())
        self.call("cadence.set", settings={"enabled": True})
        Image.new("RGBA", (128, 128)).save(self.p.root / render["variants"][1]["frames"][2]["path"])
        with self.assertRaises(Notice) as raised:
            self.export([render])
        self.assertEqual(raised.exception.key, "error.exportFileChanged")


class ShareTests(ProjectCase):
    def test_a_share_carries_only_what_belongs_to_it(self):
        kept, other = self.finish(self.clip()), self.finish(self.clip())
        self.call("cadence.set", settings={"enabled": True})
        for render in (kept, other):
            self.call("cadence.override", groups=[render["source"]], settings={"fps": 6})
            self.call("cadence.frames", render=render["id"], frames=[{"index": 0, "duration": "1"}])
        snapshot = self.p.snapshot()
        self.assertEqual(shares.definition(snapshot)["workspace"]["cadence"],
                         {"enabled": True, "speed": 1, "fps": 12, "overrides": {}, "edits": {}})
        snapshot["canvas_draft"] = {**snapshot["canvas_draft"], "export_skip": [other["source"]]}
        shared = shares.sample_result(self.p, snapshot, lambda *_: None)["cadence"]
        self.assertEqual((list(shared["overrides"]), list(shared["edits"])), ([kept["source"]], [kept["id"]]))


if __name__ == "__main__":
    unittest.main()
