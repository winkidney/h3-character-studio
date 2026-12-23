import ast
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

from rift_frame import cli, core
from rift_frame.studio import pixels, postprocess, project, shares
from rift_frame.studio.postprocess import cli as post_cli, engine as pp, project as post
from rift_frame.studio.worker import Studio

SKIN, SHADOW, HAIR, OUTLINE = (240, 200, 170), (200, 150, 120), (90, 110, 220), (20, 18, 30)
LIP, GREY = (220, 60, 70), (172, 168, 176)


def character(size=256, lip=True, offset=0):
    """A test figure: outline, shaded skin, hair and cloth ramps, and a small red mouth."""
    a = np.zeros((size, size, 4), np.uint8)
    s = size / 256

    def box(x0, y0, x1, y1, c, ramp=0):
        rows = slice(int(y0 * s), int(y1 * s))
        cols = slice(int(x0 * s) + offset, int(x1 * s) + offset)
        h = rows.stop - rows.start
        # Painted sprites shade every area; a flat figure would give each colour its own palette slot.
        shade = np.linspace(0, ramp, h)[:, None, None] if h > 0 else 0
        a[rows, cols, :3] = np.clip(np.array(c) - shade, 0, 255)
        a[rows, cols, 3] = 255

    box(60, 20, 196, 240, OUTLINE)
    box(64, 24, 192, 150, SKIN, 70)
    box(64, 150, 192, 236, (90, 160, 90), 80)
    box(64, 24, 192, 70, HAIR, 90)
    if lip:
        box(120, 110, 132, 116, LIP)
    return a


def lab(c):
    return pp.oklab(np.array([c]))[0]


def close(colors, target, limit=6):
    return any(pp.delta(lab(pp.parse_hex(c)), lab(target)) < limit for c in colors)


class AlgorithmTests(unittest.TestCase):
    def test_extraction_is_deterministic_and_keeps_a_small_saturated_accent(self):
        frames = [character(), character(offset=4)]
        first, second = pp.extract(frames, pp.auto_profile()), pp.extract(frames, pp.auto_profile())
        self.assertEqual(first, second)
        palette = [c["rgb"] for c in first["colors"]]
        self.assertTrue(close(palette, LIP), palette)
        self.assertTrue(any(a["kept"] and close([a["rgb"]], LIP) for a in first["accents"]))

    def test_low_chroma_and_matte_fringe_colours_are_not_accents(self):
        frame = character()
        frame[120:126, 150:160, :3] = GREY  # a dull patch inside the figure
        frame[20:236, 60:62, :3] = (250, 120, 240)  # a magenta fringe along the silhouette only
        found = pp.extract([frame], pp.auto_profile())["accents"]
        self.assertFalse(any(close([a["rgb"]], GREY, 4) for a in found), found)
        self.assertFalse(any(close([a["rgb"]], (250, 120, 240), 8) for a in found), found)

    def test_locked_colours_survive_any_count_and_excluded_accents_are_dropped(self):
        for count in (4, 8, 24):
            profile = pp.normalize({"palette": {"count": count, "colors": [{"rgb": "#00ff00", "locked": True}],
                                                "exclude": []}})
            colors = [c["rgb"] for c in pp.extract([character()], profile)["colors"]]
            self.assertIn("#00ff00", colors)
        many = [{"rgb": "#%02x%02x40" % (i * 20, 255 - i * 20), "locked": True} for i in range(10)]
        colors = [c["rgb"] for c in pp.extract([character()], pp.normalize({"palette": {"count": 4, "colors": many}}))["colors"]]
        self.assertTrue({c["rgb"] for c in many} <= set(colors))  # locking more colours than the count keeps them all
        lip = next(a["rgb"] for a in pp.extract([character()], pp.auto_profile())["accents"] if close([a["rgb"]], LIP))
        profile = pp.normalize({"palette": {"exclude": [lip]}})
        state = pp.extract([character()], profile)
        self.assertFalse(any(a["rgb"] == lip for a in state["accents"]))

    def test_output_uses_only_palette_colours_and_keeps_alpha(self):
        frame = character()
        frame[100:140, 100:140, :3] = np.random.default_rng(3).integers(0, 255, (40, 40, 3))
        frame[0:10, 0:10] = (10, 200, 10, 90)  # semi-transparent pixels keep their alpha
        state = pp.extract([character()], pp.auto_profile())
        m = pp.Mapper(pp.auto_profile(), state)
        out, _ = m.apply(frame)
        solid = out[..., 3] > 0
        used = {pp.hexc(c) for c in out[solid][:, :3]}
        self.assertTrue(used <= set(m.output))
        np.testing.assert_array_equal(out[..., 3], frame[..., 3])

    def test_rules_merge_keep_and_priority(self):
        state = pp.extract([character()], pp.auto_profile())
        base = pp.Mapper(pp.auto_profile(), state)
        skin_out = base.output[base.index(np.array([SKIN]))[0]]
        profile = pp.normalize({"rules": [
            {"id": "a", "from": pp.hexc(LIP), "range": 4, "action": "keep"},
            {"id": "b", "from": pp.hexc(LIP), "range": 30, "action": "merge", "to": "#123456"},
        ]})
        m = pp.Mapper(profile, state)
        out = [m.output[i] for i in m.index(np.array([LIP, (240, 110, 120), SKIN]))]
        self.assertEqual(out[0], pp.hexc(LIP))  # first rule wins
        self.assertEqual(out[1], "#123456")  # outside the first rule, inside the second
        self.assertEqual(out[2], skin_out)  # outside every rule: nearest palette colour
        profile["rules"][0]["enabled"] = False
        self.assertEqual(pp.Mapper(profile, state).output[pp.Mapper(profile, state).index(np.array([LIP]))[0]], "#123456")

    def test_fixed_palette_merge_hands_pixels_to_target(self):
        profile = pp.normalize({"palette": {"source": "fixed", "colors": [
            {"rgb": pp.hexc(SKIN)}, {"rgb": pp.hexc(OUTLINE)}, {"rgb": pp.hexc(HAIR)},
            {"rgb": pp.hexc(LIP), "merge": pp.hexc(SKIN)}]}})
        m = pp.Mapper(profile, pp.extract([character()], profile))
        out, _ = m.apply(character())
        self.assertNotIn(pp.hexc(LIP), {pp.hexc(c) for c in out[out[..., 3] > 0][:, :3]})
        self.assertNotIn(pp.hexc(LIP), m.used)
        with self.assertRaises(ValueError):
            pp.normalize({"palette": {"source": "fixed", "colors": [{"rgb": "#000000", "merge": "#ffffff"}]}})

    def test_accent_protection_restores_cells_with_an_uneven_crop_and_never_paints_outline(self):
        source = character(300)
        crop = (10, 10, 290, 290)  # 280 px onto 128: not an integer factor
        region = source[10:290, 10:290]
        sprite = np.asarray(Image.fromarray(region).resize((128, 128), Image.Resampling.NEAREST)).copy()
        lip = np.all(sprite[..., :3] == LIP, -1)
        sprite[lip, :3] = SKIN  # the sampler missed the mouth
        state = pp.extract([source], pp.auto_profile())
        m = pp.Mapper(pp.auto_profile(), state)
        plain, _ = m.apply(sprite)
        out, changed = m.apply(sprite, source, crop)
        self.assertTrue(changed.any())
        restored = {pp.hexc(c) for c in out[changed][:, :3]}
        self.assertTrue(all(close([c], LIP, 8) for c in restored), restored)
        dark = m.lab[m.frame_index(plain)[plain[..., 3] > 0], 0] < m.mapping["outline_lightness"]
        self.assertFalse((changed[plain[..., 3] > 0] & dark).any())

    def test_accents_only_take_colours_within_their_reach(self):
        state = {"colors": [{"rgb": "#553829", "share": 0.5}, {"rgb": "#732c2b", "share": 0.01, "accent": True},
                            {"rgb": "#f0e0d0", "share": 0.49}]}
        nose = np.array([[0x68, 0x50, 0x48]])  # grey-brown nose: nearest to the red accent, but 9 ΔE away
        wide = pp.normalize({"mapping": {"accent_radius": 30}})
        self.assertEqual(pp.Mapper(wide, state).output[pp.Mapper(wide, state).index(nose)[0]], "#732c2b")
        m = pp.Mapper(pp.auto_profile(), state)
        self.assertEqual(m.output[m.index(nose)[0]], "#553829")
        self.assertEqual(m.output[m.index(np.array([[0x70, 0x2e, 0x2c]]))[0]], "#732c2b")  # its own colours stay

    def test_rules_follow_a_merged_colour_and_come_back_when_it_is_unmerged(self):
        colors = [{"rgb": "#202020"}, {"rgb": "#c08060"}, {"rgb": "#40c040"}]
        rules = [{"id": "reach", "from": "#c08060", "range": 12, "action": "merge", "to": "#c08060"},
                 {"id": "into", "from": "#d0d0d0", "range": 4, "action": "merge", "to": "#c08060"}]
        sample = np.array([[0xc0, 0x80, 0x60], [0xd0, 0xd0, 0xd0]])
        merged = pp.normalize({"palette": {"source": "fixed", "colors": [*colors[:1], {**colors[1], "merge": "#40c040"}, colors[2]]},
                               "rules": rules})
        m = pp.Mapper(merged, pp.extract([character()], merged))
        self.assertNotIn("#c08060", m.used)
        self.assertEqual([m.output[i] for i in m.index(sample)], ["#40c040", "#40c040"])
        plain = pp.normalize({"palette": {"source": "fixed", "colors": colors}, "rules": rules})
        m = pp.Mapper(plain, pp.extract([character()], plain))
        self.assertEqual([m.output[i] for i in m.index(sample)], ["#c08060", "#c08060"])

    def test_fixed_palettes_are_never_auto_merged(self):
        colors = [{"rgb": pp.hexc(c)} for c in (SKIN, OUTLINE, HAIR, (SKIN[0] - 4, SKIN[1] - 4, SKIN[2] - 4))]
        profile = pp.normalize({"palette": {"source": "fixed", "colors": colors}, "mapping": {"merge_threshold": 30}})
        self.assertEqual(len(pp.extract([character()], profile)["colors"]), 4)

    def test_cell_cover_matches_an_area_resize_of_every_mask(self):
        labels = np.random.default_rng(5).integers(-1, 6, (280, 280))
        for size in ((128, 128), (64, 64), (280, 280)):
            fast = pp.cell_cover(labels, [1, 4], size)
            slow = np.stack([pp.area_resize(labels == v, size) for v in (1, 4)])
            np.testing.assert_allclose(fast, slow, atol=1e-9)

    def test_profile_validation(self):
        for bad in ({"schema": 2}, {"palette": {"count": 2}}, {"mapping": {"lightness_weight": 9}},
                    {"rules": [{"from": "#zzzzzz", "action": "keep"}]}, {"rules": [{"from": "#000000", "action": "swap"}]},
                    {"name": ""}, {"name": "a\nb"}, {"palette": {"source": "fixed", "colors": []}}):
            with self.assertRaises(ValueError, msg=bad):
                pp.normalize(bad)
        self.assertEqual(pp.normalize({})["mapping"], pp.auto_profile()["mapping"])
        twins = pp.normalize({"rules": [{"id": "a", "from": "#000000", "action": "keep"},
                                        {"id": "a", "from": "#ffffff", "action": "keep"}, {"from": "#ff0000", "action": "keep"},
                                        {"id": "r3", "from": "#00ff00", "action": "keep"}]})["rules"]
        self.assertEqual(len({r["id"] for r in twins}), 4)
        long = pp.normalize({"rules": [{"id": "a" * 31, "from": "#000000", "action": "keep"}] * 3})
        self.assertEqual(pp.normalize(long), long)  # renamed ids are stable across saves
        self.assertEqual(len({r["id"] for r in long["rules"]}), 3)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="Studio 色板 ")
        self.addCleanup(t.cleanup)
        # Resolved: Windows runners hand out an 8.3 short temp path (RUNNER~1) that Studio expands.
        self.temp = Path(t.name).resolve()
        self.studio = Studio(self.temp / "home", self.temp / "missing-sample")
        self.addCleanup(self.studio.close)
        root = self.root = self.temp / "project"
        root.mkdir()
        self.p = self.studio.open(root, create=True, name="Palette")
        self.id = self.p.get("id")
        files = []
        for i in range(3):
            path = self.temp / f"{i}.png"
            Image.fromarray(character(offset=i * 2)).save(path)
            files.append(path)
        master = self.p.import_png(files[0], name="S master")
        self.p.set("masters", {"S": master["id"]})
        sid, rid = project.uid(), project.uid()
        self.source = self.p.put("source", pixels.ingest(root, self.p.owned("assets", sid), files, label="Walk", direction="S",
                                                         mode="rgba", provenance={"provider": "imported-png"}), sid)
        # As in the worker, a render is stored under its pixel job's run folder id.
        self.render = self.p.put("render", pixels.process(root, self.p.owned("runs", rid) / "sprites", self.source, {}), rid)
        self.out = self.temp / "out"
        self.out.mkdir()

    def call(self, method, **args):
        return self.studio.dispatch(method, {"project": self.id, **args})

    def enable(self, **profile):
        value = {"enabled": True, "profile": pp.normalize(profile), "profile_id": "auto", "samples": []}
        self.call("post.save", settings=value)
        return self.p.get("postprocess")

    def export(self):
        return Path(self.call("sprites.export", folder=str(self.out), ids=[self.render["id"]], sizes=[128])["folder"])

    def test_defaults_are_off_and_export_keeps_every_pixel(self):
        self.assertIsNone(self.p.get("postprocess"))
        self.assertFalse(post.settings(self.p)["enabled"])
        target = self.export()
        variant = self.render["variants"][0]
        for row in variant["frames"]:
            name = Path(row["path"]).name
            with Image.open(target / "Walk-S/128/frames" / name) as exported, Image.open(self.root / row["path"]) as own:
                self.assertEqual((exported.mode, exported.tobytes()), (own.mode, own.tobytes()))
        self.assertNotIn("palette_rgb", json.loads((target / "Walk-S/128/animation.json").read_text(encoding="utf-8")))
        self.assertFalse((target / "palette.gpl").exists())
        self.assertNotIn("postprocess", json.loads((target / "character.json").read_text(encoding="utf-8")))

    def test_enabled_export_writes_palette_files_and_consistent_atlas(self):
        saved = self.enable(rules=[{"id": "x", "from": pp.hexc(SKIN), "range": 3, "action": "merge", "to": "#ff8800"}])
        self.assertTrue(saved["palette"]["colors"] and saved["digest"])
        target = self.export()
        for name in ("palette.gpl", "palette.hex", "postprocess-profile.json"):
            self.assertTrue((target / name).is_file(), name)
        hexes = (target / "palette.hex").read_text().split()
        self.assertIn("ff8800", hexes)
        manifest = json.loads((target / "Walk-S/128/animation.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["postprocess"]["digest"], saved["digest"])
        self.assertTrue(manifest["postprocess"]["accent_protection"])
        atlas = np.asarray(Image.open(target / "Walk-S/128/atlas.png").convert("RGBA"))
        for frame in manifest["frames"]:
            image = np.asarray(Image.open(target / "Walk-S/128" / frame["path"]).convert("RGBA"))
            x, y, w, h = frame["region"]
            np.testing.assert_array_equal(atlas[y:y + h, x:x + w], image)
            solid = image[image[..., 3] > 0][:, :3]
            self.assertTrue({c.lstrip("#") for c in {pp.hexc(c) for c in solid}} <= set(hexes))
            self.assertIn("source_index", frame)
        sums = dict(reversed(line.split("  ", 1)) for line in (target / "SHA256SUMS.txt").read_text().splitlines())
        for path, digest in sums.items():
            self.assertEqual(core.digest(target / path), digest, path)
        self.assertIn("palette.gpl", sums)
        self.assertFalse((target / ".post").exists())
        character = json.loads((target / "character.json").read_text(encoding="utf-8"))
        self.assertEqual(character["postprocess"]["palette"], "palette.hex")
        # The finished render itself is untouched.
        variant = self.render["variants"][0]
        self.assertEqual(core.digest(self.root / variant["manifest"]), variant["sha256"])
        original = json.loads((self.root / variant["manifest"]).read_text(encoding="utf-8"))
        for frame in original["frames"]:
            self.assertEqual(core.digest(self.root / Path(variant["manifest"]).parent / frame["path"]), frame["sha256"])

    def test_canvas_frames_come_from_a_cache_that_follows_the_settings(self):
        path = self.render["variants"][0]["frames"][0]["path"]
        self.assertEqual(self.studio.dispatch("post.asset", {"project": self.id, "path": path}), str(self.root / path))
        first = self.enable()
        cached = Path(self.studio.dispatch("post.asset", {"project": self.id, "path": path}))
        self.assertTrue(cached.is_relative_to(self.root / "post-cache" / first["digest"]))
        second = self.enable(mapping={"lightness_weight": 2.5})
        self.assertNotEqual(first["digest"], second["digest"])
        again = Path(self.studio.dispatch("post.asset", {"project": self.id, "path": path}))
        self.assertTrue(again.is_relative_to(self.root / "post-cache" / second["digest"]))
        self.assertFalse((self.root / "post-cache" / first["digest"]).exists())
        with self.assertRaises(ValueError):
            self.studio.dispatch("post.asset", {"project": self.id, "path": self.source["frames"][0]["path"]})

    def test_a_canvas_frame_that_cannot_be_processed_shows_the_finished_frame_and_says_why(self):
        path = self.render["variants"][0]["frames"][0]["path"]
        self.enable()
        self.assertIsNone(self.studio.current()["project"]["postprocess_issue"])
        shutil.rmtree(self.root / "post-cache", ignore_errors=True)
        good = (self.root / path).read_bytes()
        (self.root / path).write_bytes(b"not a png")  # a damaged finished frame
        self.assertEqual(self.studio.dispatch("post.asset", {"project": self.id, "path": path}), str(self.root / path))
        self.assertTrue(self.studio.current()["project"]["postprocess_issue"])
        self.assertIsNone(self.studio.post.issue(self.root, []))  # only versions still in the project count
        gone = "/".join(["runs", "r-gone", *Path(path).parts[2:]])
        with self.assertRaises(ValueError):  # a deleted version is not a post-processing failure
            self.studio.dispatch("post.asset", {"project": self.id, "path": gone})
        self.assertEqual(set(self.studio.post.issues[str(self.root)]), {self.render["id"]})
        (self.root / path).write_bytes(good)
        self.enable(mapping={"lightness_weight": 2.5})  # saving new settings starts over
        self.assertIsNone(self.studio.current()["project"]["postprocess_issue"])

    def test_source_frames_are_resolved_for_new_old_and_repaired_renders(self):
        inputs = pixels.original_inputs(self.p, self.render)
        self.assertEqual([str(p) for p in inputs["paths"]], [str(self.root / r["path"]) for r in self.source["frames"]])
        old = {k: v for k, v in self.render.items() if k != "inputs"}
        self.assertEqual(pixels.original_inputs(self.p, old)["paths"], inputs["paths"])
        run = self.root / "runs" / old["id"] / "edge-repair"
        run.mkdir(parents=True)
        core.write_json(run / "repaired.json", {"frames": [{"path": self.source["frames"][0]["path"]}] * 3})
        self.assertEqual(pixels.original_inputs(self.p, old)["paths"], [inputs["paths"][0]] * 3)
        moved = {**old, "options": {**old["options"], "foot_contact": {}}}
        self.assertIsNone(pixels.original_inputs(self.p, moved))

    def test_dialog_preview_colours_and_pick(self):
        value = {"enabled": False, "profile": pp.auto_profile(), "samples": []}
        result = self.call("post.preview", settings=value, render=self.render["id"], size=128)
        self.assertTrue(result["protected"])
        self.assertEqual(len(result["frames"]), 3)
        file = self.studio.dispatch("post.file", {"batch": result["batch"], "name": result["frames"][0]["post"]})
        self.assertTrue(Path(file).is_file())
        for batch, name in ((result["batch"], "../x.png"), ("r-1", "0-post.png"), (result["batch"], "9-post.png")):
            with self.assertRaises(ValueError):
                self.studio.dispatch("post.file", {"batch": batch, "name": name})
        picked = self.call("post.pick", render=self.render["id"], size=128, frame=0, x=64, y=50)
        self.assertTrue(picked.startswith("#"))
        self.assertIsNone(self.call("post.pick", render=self.render["id"], size=128, frame=0, x=0, y=0))
        marked = self.call("post.preview", settings=value, render=self.render["id"], size=128,
                           highlight={"from": picked, "range": 4})
        self.assertGreater(marked["highlighted"][0], 0)
        groups = result["members"]
        self.assertEqual(set(groups) - set(result["output"]), set())  # every group is a final colour
        self.assertAlmostEqual(sum(g["share"] for g in groups.values()), 1, places=3)
        for group in groups.values():  # shades: [colour, share, colours, range that reaches all of them]
            self.assertTrue(all(len(row) == 4 and 1 <= row[3] <= pp.RULE_RANGE[1] for row in group["top"]))
            self.assertEqual(sum(row[2] for row in group["top"]) <= group["colors"], True)
        biggest = max(groups, key=lambda c: groups[c]["share"])
        lit = self.call("post.preview", settings=value, render=self.render["id"], size=128, highlight={"output": biggest})
        self.assertGreater(lit["highlighted"][0], 0)
        table = self.call("post.colors", render=self.render["id"], size=128)
        self.assertIn(picked, table["rgb"])
        self.assertEqual(len(table["lab"]), 3 * len(table["rgb"]))
        self.assertAlmostEqual(sum(table["share"]) + table["rest"], 1, places=4)
        self.assertFalse(self.p.get("postprocess"))  # previews never save

    def test_profiles_save_import_export_and_delete(self):
        profile = pp.normalize({"name": "Warm", "mapping": {"lightness_weight": 2.0}})
        saved = self.studio.dispatch("post.profile.save", {"profile": profile})
        self.assertIn("Warm", [row["name"] for row in saved["profiles"]])
        exported = Path(self.studio.dispatch("post.profile.export", {"profile": profile, "path": str(self.temp / "warm")}))
        self.assertEqual(exported, self.temp / "warm")  # exactly the file the save dialog chose
        imported = self.studio.dispatch("post.profile.import", {"path": str(exported)})
        self.assertNotEqual(imported["id"], saved["id"])
        self.assertEqual(sum(row["name"] == "Warm" for row in imported["profiles"]), 2)
        self.assertEqual(next(r for r in imported["profiles"] if r["id"] == imported["id"])["profile"], profile)
        bad = self.temp / "bad.json"
        for data in ({"format": "h3-studio-postprocess", "profile": {"mapping": {"accent_cover": 5}}},
                     {"profile": profile}, [1, 2]):
            bad.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                self.studio.dispatch("post.profile.import", {"path": str(bad)})
        with self.assertRaises(ValueError):
            self.studio.dispatch("post.profile.delete", {"id": "auto"})
        left = self.studio.dispatch("post.profile.delete", {"id": saved["id"]})["profiles"]
        self.assertNotIn(saved["id"], [row["id"] for row in left])

    def test_turning_off_works_without_samples_and_preview_can_be_superseded(self):
        self.enable()
        master = self.root / self.p.artifact(self.p.get("masters")["S"], "image")["path"]
        master.unlink()  # the palette can no longer be rebuilt
        off = {"enabled": False, "profile": pp.auto_profile(), "profile_id": "auto", "samples": []}
        self.call("post.save", settings=off)
        self.assertFalse(self.p.get("postprocess")["enabled"])
        self.assertIn("issue", self.call("post.state"))
        path = self.render["variants"][0]["frames"][0]["path"]
        self.assertEqual(self.studio.dispatch("post.asset", {"project": self.id, "path": path}), str(self.root / path))
        with self.assertRaises(OSError):
            self.call("post.save", settings={**off, "enabled": True})
        palette = pp.extract([character()], pp.auto_profile())
        rows = self.render["variants"][0]["frames"]
        with self.assertRaises(post.Superseded):
            post.apply_rows(self.p, self.render, rows, pp.Mapper(pp.auto_profile(), palette), stop=lambda: True)

    def test_a_slow_older_preview_never_cancels_a_newer_one(self):
        value = {"enabled": False, "profile": pp.auto_profile(), "samples": []}
        args = {"settings": value, "render": self.render["id"], "size": 128}
        real, newer = post.resolve, []

        def slow(p, settings):  # while the first preview extracts its palette, a second one runs to the end
            post.resolve = real
            newer.append(post.preview(self.p, self.temp / "home", args))
            return real(p, settings)

        post.resolve = slow
        try:
            with self.assertRaises(post.Superseded):
                post.preview(self.p, self.temp / "home", args)
        finally:
            post.resolve = real
        self.assertEqual(len(newer[0]["frames"]), 3)

    def test_background_palette_resolution_never_overwrites_a_newer_save(self):
        shared = {**post.defaults(), "enabled": True}
        self.p.set("postprocess", shared)
        newer = {**post.defaults(), "enabled": False}
        real = post.resolve

        def slow(p, value):  # the user saves while the shared project's palette is being resolved
            self.p.set("postprocess", newer)
            return real(p, value)

        post.resolve = slow
        try:
            result = post.ready(self.p)
        finally:
            post.resolve = real
        self.assertFalse(result["enabled"])
        self.assertFalse(self.p.get("postprocess")["enabled"])
        saved = self.enable()
        self.assertEqual(saved["output"], post.mapper(saved, saved["palette"]).used)

    def test_mapper_cache_follows_accent_flags_and_export_checks_frames(self):
        value = {"profile": pp.auto_profile()}
        palette = pp.extract([character()], pp.auto_profile())
        flipped = {**palette, "colors": [{**c, "accent": not c.get("accent")} for c in palette["colors"]]}
        self.assertIsNot(post.mapper(value, palette), post.mapper(value, flipped))
        self.assertNotEqual(pp.Mapper(pp.auto_profile(), palette).digest, pp.Mapper(pp.auto_profile(), flipped).digest)
        self.enable()
        frame = self.root / self.render["variants"][0]["frames"][0]["path"]
        Image.fromarray(character(128)).save(frame)
        with self.assertRaisesRegex(ValueError, "modified"):
            self.export()

    def test_shared_projects_carry_settings_without_local_state(self):
        saved = self.enable(mapping={"lightness_weight": 2.0})
        shared = shares.definition(self.p.snapshot())["workspace"]["postprocess"]
        self.assertTrue(shared["enabled"])
        self.assertEqual(shared["profile"]["mapping"]["lightness_weight"], 2.0)
        self.assertIsNone(shared["palette"])
        self.assertEqual(shared["samples"], [])
        self.assertTrue(saved["palette"])


class ModuleTests(unittest.TestCase):
    def test_engine_and_cli_stay_out_of_studio(self):
        root = Path(pp.__file__).parent
        allowed = set(sys.stdlib_module_names) | {"numpy", "PIL"}
        for name, local in (("engine.py", set()), ("cli.py", {"engine"})):
            for node in ast.walk(ast.parse((root / name).read_text())):
                if isinstance(node, ast.Import):
                    self.assertLessEqual({a.name.split(".")[0] for a in node.names}, allowed, name)
                elif isinstance(node, ast.ImportFrom) and node.level:
                    self.assertEqual(node.level, 1, name)
                    self.assertLessEqual({node.module} if node.module else {a.name for a in node.names}, local, name)
                elif isinstance(node, ast.ImportFrom):
                    self.assertIn(node.module.split(".")[0], allowed, name)
        # The package defers its Studio adapter, so the command line loads no Studio module.
        code = ("import sys, rift_frame.studio.postprocess.cli; "
                "print(sorted(m for m in sys.modules if m.startswith('rift_frame.studio.')))")
        loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                                env={**os.environ, "PYTHONPATH": str(Path(core.__file__).parents[1])}).stdout
        self.assertEqual(json.loads(loaded.replace("'", '"')), ["rift_frame.studio.postprocess",
                                                                "rift_frame.studio.postprocess.cli",
                                                                "rift_frame.studio.postprocess.engine"])

    def test_command_line_maps_frames_to_one_palette(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            frames, originals = [], []
            for i in range(2):
                original = character(offset=i * 4)
                originals.append(tmp / f"original-{i}.png")
                Image.fromarray(original, "RGBA").save(originals[-1])
                frames.append(tmp / f"frame-{i}.png")
                Image.fromarray(original, "RGBA").resize((64, 64), Image.Resampling.BOX).save(frames[-1])
            args = ["postprocess", *map(str, frames), "--output", str(tmp / "out"),
                    "--originals", *map(str, originals), "--crop", "0,0,256,256"]
            result = cli.execute(cli.parser().parse_args(args))
            out = tmp / "out"
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["frame-0.png", "frame-1.png", "palette.gpl",
                                                                    "palette.hex", "postprocess-profile.json"])
            palette = {"#" + line for line in (out / "palette.hex").read_text().split()}
            self.assertEqual(palette, set(result["colors"]))
            for frame in frames:
                a = np.asarray(Image.open(out / frame.name).convert("RGBA"))
                self.assertLessEqual({pp.hexc(c) for c in a[a[..., 3] > 0][:, :3]}, palette)
            self.assertTrue(close(palette, LIP))
            self.assertTrue(result["accent_protection"])
            self.assertEqual(pp.normalize(json.loads((out / "postprocess-profile.json").read_text())),
                             pp.normalize(pp.auto_profile()))
            with self.assertRaisesRegex(ValueError, "empty"):
                cli.execute(cli.parser().parse_args(args))
            with self.assertRaisesRegex(ValueError, "together"):
                cli.execute(cli.parser().parse_args(["postprocess", str(frames[0]), "--output", str(tmp / "o2"),
                                                     "--crop", "0,0,8,8"]))
            # A profile exported from Studio (wrapped) works as --profile, and nothing is written when input is bad.
            profile = pp.normalize({"name": "exported", "rules": [{"id": "r", "from": pp.hexc(LIP), "range": 4,
                                                                   "action": "merge", "to": "#123456"}]})
            post.Profiles.export_file(profile, tmp / "exported.json")
            result = post_cli.run(frames, tmp / "o3", profile=tmp / "exported.json")
            self.assertIn("#123456", result["colors"])
            self.assertEqual(json.loads((tmp / "o3" / "postprocess-profile.json").read_text(encoding="utf-8"))["name"],
                             "exported")
            upper = tmp / "upper"
            upper.mkdir()
            Image.open(frames[0]).save(upper / "FRAME-0.png")
            for kwargs, message in (({"originals": originals, "crop": "0,0,256,64"}, "square"),
                                    ({"originals": originals, "crop": "0,0,300,300"}, "inside"),
                                    ({"originals": [originals[0], tmp / "missing.png"], "crop": "0,0,256,256"}, "missing"),
                                    ({"frames": [frames[0], upper / "FRAME-0.png"]}, "unique")):
                with self.assertRaisesRegex((ValueError, OSError), message):
                    post_cli.run(kwargs.pop("frames", frames), tmp / "o4", **kwargs)
                self.assertFalse((tmp / "o4").exists())

    def test_desktop_allowlist_matches_the_worker_operations(self):
        host = (Path(__file__).parents[1] / "desktop" / "postprocess-host.cjs").read_text()
        listed = set(re.findall(r"'(post\.[a-z.]+)'", host[host.index("const ops"):host.index("];")]))
        # post.file and post.asset only come through the studio-asset:// protocol, never from the renderer.
        self.assertEqual(listed, (postprocess.GLOBAL_OPS | postprocess.PROJECT_OPS) - {"post.file"})


if __name__ == "__main__":
    unittest.main()
