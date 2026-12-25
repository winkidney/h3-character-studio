import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from rift_frame.studio import pixels, stabilize
from rift_frame.studio.aw import direct, sample


def clip(count=30, side=256):
    """A standing character, a limb that sweeps past it and a loose spark; cells are 2 px on the 128 grid."""
    frames = []
    for t in range(count):
        a = np.zeros((side, side, 4), np.uint8)
        a[50:200, 100:150] = (90, 60, 160, 255)
        left = 160 + (t * 8) % 60
        a[60:80, left:left + 20] = (200, 180, 160, 255)
        frames.append(a)
    return frames


def cells(images):
    return np.stack([np.asarray(image) for image in images])


class StabilizeTests(unittest.TestCase):
    def run_clip(self, frames, *, loop=True, use_box=False, sizes=(128,), **options):
        images = [Image.fromarray(a) for a in frames]
        side = images[0].width
        # the stabilizer is handed whatever the chosen sampling made, like processing does
        resize = ((lambda image, size: sample.sample(image, size, (0, 0, side, side))[0]) if use_box
                  else (lambda image, size: direct.resize_frame(image, (0, 0, side, side), size)))
        base = {size: [resize(image, size) for image in images] for size in sizes}
        return base, stabilize.stabilize(lambda i: images[i], base, loop=loop, use_box=use_box, **options)

    def test_dots_go_where_the_picture_holds_still(self):
        for use_box in (False, True):
            for lasting in (1, 3):
                with self.subTest(use_box=use_box, lasting=lasting):
                    frames = clip()
                    clean = cells(self.run_clip(frames, use_box=use_box)[0][128])
                    for t in range(10, 10 + lasting):
                        frames[t][150:152, 98:100] = (255, 255, 255, 255)   # an extra white dot on the outline
                        frames[t][170:172, 100:102] = 0                      # a notch in it
                        frames[t][125:127, 120:122] = (0, 0, 0, 255)         # a black dot inside
                    base, out = self.run_clip(frames, use_box=use_box)
                    self.assertFalse((cells(base[128]) == clean).all())
                    np.testing.assert_array_equal(cells(out[128])[:, 60:, :75], clean[:, 60:, :75])

    def test_a_change_that_lasts_stays(self):
        frames = clip()
        for t in range(10, 16):
            frames[t][150:152, 98:100] = (255, 255, 255, 255)
        out = cells(self.run_clip(frames)[1][128])
        self.assertEqual([t for t in range(30) if out[t, 75, 49, 3]], list(range(10, 16)))

    def test_fast_motion_and_loose_dots_stay_as_sampled(self):
        frames = clip()
        frames[12][150:152, 30:32] = (255, 255, 255, 255)
        base, out = self.run_clip(frames)
        base, out = cells(base[128]), cells(out[128])
        np.testing.assert_array_equal(out[:, 25:45, 80:], base[:, 25:45, 80:])
        np.testing.assert_array_equal(out[:, :, :40], base[:, :, :40])
        self.assertEqual(out[12, 75, 15, 3], 255)

    def test_an_outline_that_blinks_back_and_forth_settles(self):
        for use_box in (False, True):
            for period in (2, 3, 4):
                with self.subTest(use_box=use_box, period=period):
                    frames = []
                    for t in range(24):
                        a = np.zeros((1024, 1024, 4), np.uint8)
                        a[200:800, 400:600] = (90, 60, 160, 255)
                        # A column of outline cells covered fully, then by 3/8, in a repeating pattern.
                        a[300:700, 392:400 if t % period < max(1, period // 2) else 395] = (20, 10, 30, 255)
                        frames.append(a)
                    base, out = self.run_clip(frames, use_box=use_box)
                    before, after = (cells(x[128])[:, 38:87, 49, 3] > 0 for x in (base, out))
                    self.assertTrue((before != np.roll(before, 1, 0)).any())
                    self.assertFalse((after != np.roll(after, 1, 0)).any())

    def test_thin_strands_that_move_stay(self):
        def strand(rows, height=4):
            frames = []
            for y in rows:
                a = np.zeros((512, 512, 4), np.uint8)
                a[100:400, 200:300] = (90, 60, 160, 255)
                a[y:y + height, 300:420] = (20, 10, 30, 255)
                frames.append(a)
            return frames
        cases = [(f"slides a cell every {k} frames, box {box}", strand([(40 + t // k) * 4 for t in range(24)]), box, False, 128)
                 for box in (False, True) for k in (1, 2)]
        cases += [
            # turns back at each end, resting on a cell or two there
            ("sways, box False", strand([200 + round(12 * math.sin(2 * math.pi * t / 16)) for t in range(32)]), False, True, 128),
            ("sways, box True", strand([200 + 4 * abs(t % 12 - 6) for t in range(24)]), True, True, 128),
            # three cells a frame, at 128 and at 256
            ("sweeps fast", strand([200 + 12 * t for t in range(12)]), False, False, 128),
            ("swings wide", strand([200 + round(28 * math.sin(2 * math.pi * t / 12)) for t in range(24)]), False, True, 128),
            ("sweeps fast at 256", strand([150 + 6 * t for t in range(24)], 2), False, False, 256),
        ]
        for name, frames, use_box, loop, size in cases:
            with self.subTest(name):
                base, out = self.run_clip(frames, use_box=use_box, loop=loop, sizes=(size,))
                band = slice(size * 80 // 128, size * 100 // 128)
                np.testing.assert_array_equal(cells(out[size])[:, :, band, 3] > 0, cells(base[size])[:, :, band, 3] > 0)

    def test_a_strand_that_jumps_away_for_a_frame_stays_in_place(self):
        frames = []
        for t in range(24):
            a = np.zeros((512, 512, 4), np.uint8)
            a[100:400, 200:300] = (90, 60, 160, 255)
            y = 200 + (8 if t == 10 else 0)   # two cells away for one frame
            a[y:y + 4, 300:420] = (20, 10, 30, 255)
            frames.append(a)
        base, out = self.run_clip(frames, loop=False)
        np.testing.assert_array_equal(cells(out[128])[10, 50, 80:100, 3] > 0, True)

    def test_blinks_crawling_along_an_outline_go(self):
        # Each outline row, or run of four rows, blinks a frame after the one above: it looks like motion along the edge.
        patterns = {"rows": lambda t, r: (t + r) % 3 == 0, "runs of four": lambda t, r: (t + r // 4) % 2}
        for name, on in patterns.items():
            frames = []
            for t in range(24):
                a = np.zeros((512, 512, 4), np.uint8)
                a[100:400, 200:300] = (90, 60, 160, 255)
                for r in range(75):
                    width = 4 if on(t, r) else 1
                    a[100 + 4 * r:104 + 4 * r, 200 - width:200] = a[100 + 4 * r:104 + 4 * r, 300:300 + width] = (20, 10, 30, 255)
                frames.append(a)
            for use_box in (False, True):
                with self.subTest(name, use_box=use_box):
                    base, out = self.run_clip(frames, use_box=use_box)
                    toggles = lambda x: int((cells(x)[..., 3] != np.roll(cells(x)[..., 3], 1, 0)).sum())
                    self.assertGreater(toggles(base[128]), 1000)
                    self.assertEqual(toggles(out[128]), 0)

    def test_a_still_thin_limb_that_jitters_settles(self):
        # The limb shifts by half a cell and back; it hands its cells to a neighbour row like a passing strand would.
        for size, height, shift, use_box in ((128, 4, 2, False), (128, 8, 2, True), (256, 8, 1, False), (64, 8, 4, True)):
            for pattern in ("every frame", "once"):
                with self.subTest(size=size, height=height, pattern=pattern):
                    frames = []
                    for t in range(24):
                        a = np.zeros((512, 512, 4), np.uint8)
                        a[100:400, 200:300] = (90, 60, 160, 255)
                        moved = t % 2 if pattern == "every frame" else t == 10
                        y = 201 + (shift if moved else 0)
                        a[y:y + height, 300:420] = (20, 10, 30, 255)
                        frames.append(a)
                    base, out = self.run_clip(frames, use_box=use_box, sizes=(size,))
                    toggles = lambda x: int((cells(x)[..., 3] != np.roll(cells(x)[..., 3], 1, 0)).sum())
                    self.assertGreater(toggles(base[size]), 0)
                    self.assertEqual(toggles(out[size]), 0)

    def test_box_keeps_the_timing_of_real_changes(self):
        def column(count, covered):
            frames = []
            for t in range(count):
                a = np.zeros((512, 512, 4), np.uint8)
                a[100:400, 200:300] = (90, 60, 160, 255)
                full, rest = divmod(covered(t), 4)   # sixteenths of the 4 px outline cells left of the body
                a[160:360, 200 - full:200] = (20, 10, 30, 255)
                if rest:
                    a[160:360, 199 - full] = (20, 10, 30, rest * 64 - 1)
                frames.append(a)
            return frames
        for name, frames, loop in (("lasting", column(30, lambda t: 9 if 10 <= t < 17 else 2), True),
                                   ("step", column(30, lambda t: 9 if t >= 15 else 2), False),
                                   ("short", column(30, lambda t: 16 if 10 <= t < 12 else 7), True)):
            with self.subTest(name):
                base, out = self.run_clip(frames, use_box=True, loop=loop)
                np.testing.assert_array_equal(cells(out[128])[:, 60, 49, 3] > 0, cells(base[128])[:, 60, 49, 3] > 0)

    def test_thin_lines_of_a_still_picture_stay(self):
        a = clip(count=1, side=512)[0]
        # 1 px strands on the character through cell centers: a quarter of each 4 px cell, kept by nearest neighbor.
        a[20:50, 122:123] = (20, 10, 30, 255)
        a[102:103, 150:200] = (20, 10, 30, 255)
        base, out = self.run_clip([a] * 24)
        np.testing.assert_array_equal(cells(out[128]), cells(base[128]))

    def test_the_ends_of_a_one_shot_and_a_real_last_frame(self):
        frames = clip()
        for t in (0, 29):
            frames[t][150:152, 98:100] = (255, 255, 255, 255)
        out = cells(self.run_clip(frames, loop=False)[1][128])
        self.assertFalse(out[:, 75, 49, 3].any())
        frames = clip()
        frames[-1][10:14, 10:14] = (255, 255, 255, 255)   # a loose spark on the last frame only, nothing else differs
        out = cells(self.run_clip(frames)[1][128])
        self.assertEqual(out[-1, 6, 6, 3], 255)
        self.assertEqual(out[0, 6, 6, 3], 0)

    def test_every_size_and_uneven_crops(self):
        frames = [a[:510, :510] for a in clip(count=5, side=512)]
        base, out = self.run_clip(frames, sizes=(64, 128, 256))
        for size in (64, 128, 256):
            self.assertEqual(cells(out[size]).shape, (5, size, size, 4))
            changed = (cells(base[size])[..., 3] != cells(out[size])[..., 3]).mean()
            self.assertLess(changed, .002)
            self.assertTrue(set(np.unique(cells(out[size])[..., 3])) <= {0, 255})

    def test_shortest_clips(self):
        for count in (2, 3, 4):
            for loop in (True, False):
                with self.subTest(count=count, loop=loop):
                    self.assertEqual(len(self.run_clip(clip(count), loop=loop)[1][128]), count)

    def test_a_loop_that_ends_on_its_first_frame_still_does(self):
        frames = clip(count=24)
        frames.append(frames[0].copy())
        for t in (0, 24):
            frames[t][150:152, 98:100] = (255, 255, 255, 255)
        out = cells(self.run_clip(frames)[1][128])
        self.assertEqual(len(out), 25)
        np.testing.assert_array_equal(out[0], out[-1])
        self.assertEqual(out[0, 75, 49, 3], 0)   # one frame of the cycle, not two

    def test_cancel(self):
        with self.assertRaises(InterruptedError):
            self.run_clip(clip(4), cancelled=lambda: True)

    def test_label_joins_diagonals_and_late_bridges(self):
        rows = ["#.#.#..#",
                "#.#..#..",
                "###....#",
                "......#."]
        labels, sizes = stabilize.label(np.array([[c == "#" for c in row] for row in rows]))
        self.assertEqual(sorted(sizes[1:].tolist()), [1, 2, 2, 7])
        self.assertEqual(labels[0, 0], labels[0, 2])
        self.assertEqual(stabilize.label(np.zeros((3, 3), bool))[1].tolist(), [9])


class OptionTests(unittest.TestCase):
    def test_off_unless_asked_and_recorded_only_when_on(self):
        source = {"mode": "rgba"}
        for given in ({}, {"stabilize": False}):
            self.assertNotIn("stabilize", pixels.freeze_options(source, given, new_job=True))
            self.assertNotIn("stabilize", pixels.options_from_draft("rgba", given))
        self.assertTrue(pixels.options_from_draft("toonout", {"stabilize": True})["stabilize"])
        with self.assertRaises(ValueError):
            pixels.freeze_options(source, {"stabilize": "yes"})

    def test_processing_uses_the_crop_and_range(self):
        frames = clip()
        for t in (4, 14):
            frames[t][150:152, 98:100] = (255, 255, 255, 255)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = []
            for i, a in enumerate(frames):
                wide = np.zeros((256, 300, 4), np.uint8)
                wide[:, 20:276] = a
                Image.fromarray(wide).save(root / f"{i}.png")
                paths.append(root / f"{i}.png")
            source = pixels.ingest(root, root / "source", paths, label="Still", direction="S", mode="rgba")
            options = {"sizes": [128], "crop": [20, 0, 276, 256], "start": 2, "stop": 28}
            seen = []
            for name, extra, dots in (("off", {}, [2, 12]), ("on", {"stabilize": True}, [])):
                result = pixels.process(root, root / name, source, {**options, **extra}, progress=seen.append)
                sprites = [Image.open(root / f["path"]).convert("RGBA") for f in result["variants"][0]["frames"]]
                self.assertEqual([t for t, s in enumerate(sprites) if s.getpixel((49, 75))[3]], dots)
                self.assertEqual(result["finishing"].get("stabilized", False), name == "on")
            self.assertEqual(seen[-1].message()["key"], "progress.stabilize")


if __name__ == "__main__":
    unittest.main()
