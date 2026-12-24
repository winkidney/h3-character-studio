import base64
from fractions import Fraction
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import time
import unittest
from unittest import mock

from PIL import Image, ImageDraw
import numpy as np

from rift_frame import core, workflow
from rift_frame.studio import install, pixels, project, runtime
from rift_frame.studio.messages import Notice


def fixture(target, x):
    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)
    draw.rectangle((82, 50, 178, 225), fill=(103, 127, 76, 255))
    draw.rectangle((x, 81, x + 10, 95), fill=(230, 123, 80, 255))
    image.save(target)


class PixelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="Studio 驗收 ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        inputs = []
        for i in range(4):
            path = self.root / f"fixture {i}.png"
            fixture(path, 95 + i * 6)
            inputs.append(path)
        self.source = pixels.ingest(self.root, self.root / "source", inputs, label="Walk", direction="NE",
                                    mode="rgba", durations=["1/24", "1/30", "1/15", "1/24"])

    def test_nearest_is_color_exact_and_timing_is_rational(self):
        out = pixels.process(self.root, self.root / "render", self.source, {"start": 1, "stop": 4})
        for variant in out["variants"]:
            self.assertEqual(variant["frames"][0]["source_index"], 1)
            self.assertEqual(variant["frames"][0]["source_pts"], "1/24")
            self.assertEqual(Fraction(variant["frames"][1]["pts"]), Fraction(1, 30))
            self.assertEqual(variant["frames"][1]["duration"], "1/15")
            with Image.open(self.root / self.source["frames"][1]["path"]) as before:
                expected = before.resize((variant["size"],) * 2, Image.Resampling.NEAREST)
            with Image.open(self.root / variant["frames"][0]["path"]) as after:
                np.testing.assert_array_equal(np.asarray(after), np.asarray(expected))

    def test_keeps_original_on_duration_edits(self):
        duration = [r["duration"] for r in self.source["frames"]]
        out = pixels.process(self.root, self.root / "render", self.source, {"durations_ms": [45, 45, 45, 45], "loop": False})
        self.assertEqual([r["duration"] for r in self.source["frames"]], duration)
        self.assertEqual(out["variants"][0]["frames"][0]["duration"], "9/200")

    def test_64_samples_the_original_and_preserves_precise_timing(self):
        options = pixels.options_from_draft("rgba", {"sizes": [64], "start": "1", "finish": True})
        out = pixels.process(self.root, self.root / "render-64", self.source, options)
        [variant] = out["variants"]
        self.assertEqual((variant["size"], variant["pivot"]), (64, [32, 60]))
        self.assertEqual([row["duration"] for row in variant["frames"]], ["1/30", "1/15", "1/24"])
        self.assertEqual([row["source_index"] for row in variant["frames"]], [1, 2, 3])
        with Image.open(self.root / self.source["frames"][1]["path"]) as original:
            expected = pixels.sample.sample(original, 64, (0, 0, 256, 256))[0]
        with Image.open(self.root / variant["frames"][0]["path"]) as frame:
            self.assertEqual(frame.mode, "RGBA")
            np.testing.assert_array_equal(np.asarray(frame), np.asarray(expected))
        with Image.open(self.root / variant["preview"]) as preview:
            self.assertEqual((preview.size, preview.n_frames, preview.info["loop"]), ((64, 64), 3, 0))

    def test_native_pixel_grid_is_validated_only_for_opted_in_sizes(self):
        for options in ({"sizes": []}, {"sizes": [True]}, {"sizes": [96]},
                        {"sizes": [64], "pivot": [126, 240]},
                        {"sizes": [64], "foot_contact": {"feet": [20, 100, 40, 125], "ground": 120, "max_adjustment": 2}}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                pixels.validate_options(self.source, options)
        out = pixels.process(self.root, self.root / "legacy", self.source, {"pivot": [126, 240]})
        self.assertEqual([variant["size"] for variant in out["variants"]], [128, 256])

    def test_region_freeze_is_explicit(self):
        regions = json.dumps({"canvas": [256, 256], "rectangles": [[90, 76, 116, 100]]})
        out = pixels.process(self.root, self.root / "render", self.source, {"motion_regions": regions})
        report = install.read_json(self.root / "render/256/report.json")
        motion = report["processing"]["motion_regions"]
        self.assertTrue(motion["outside_rgba_exact"])
        self.assertTrue(motion["inside_generated_rgba_exact"])
        self.assertEqual(out["frame_count"], 4)

    def test_corrupt_source_never_gets_silently_rebuilt(self):
        (self.root / self.source["frames"][0]["path"]).write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "integrity"):
            pixels.process(self.root, self.root / "render", self.source, {})
        self.assertFalse((self.root / "render").exists())

    def test_invalid_crops_and_pivots_rejected(self):
        for options in ({"crop": [1, 0, 256, 256]}, {"pivot": [127, 238]}, {"start": 3, "stop": 4}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                pixels.validate_options(self.source, options)

    def test_vendor_manifest_matches_shipped_modules(self):
        manifest = install.read_json(workflow.DATA / "desktop-pixel-source.json")
        for row in manifest["records"]:
            f = workflow.DATA.parent / "studio" / "aw" / Path(row["target"]).name
            self.assertEqual(core.digest(f), row["target_sha256"])


class ProjectTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="Studio 測試 ")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.p = project.Project(self.root, create=True, name="Courier")
        self.addCleanup(self.p.db.close)

    def test_queue_freezes_and_recovers_without_new_submission(self):
        doc = {"label": "Old request", "seed": "18446744073709551615"}
        [a, b, c] = self.p.enqueue([("h3", doc, None), ("image", doc, None), ("pixels", doc, None)])
        doc["seed"] = "41"
        self.assertEqual(self.p.next_job()["id"], a)
        self.p.update(b, "running")
        self.p.cancel(c)
        self.p.recover()
        self.assertEqual(self.p.job(a)["state"], "reconcile")
        self.assertEqual(self.p.job(a)["spec"]["seed"], "18446744073709551615")
        self.assertEqual(self.p.job(b)["state"], "cancelled")  # retired image job
        self.assertEqual(self.p.job(c)["state"], "cancelled")
        self.assertEqual(self.p.next_job()["id"], a)
        self.assertIsNone(self.p.next_job())

    def test_pause_keeps_pending_work(self):
        ids = self.p.enqueue([("pixels", {"label": "W"}, None)])
        self.p.set("paused", True)
        self.assertIsNone(self.p.next_job())
        self.p.set("paused", False)
        self.assertEqual(self.p.next_job()["id"], ids[0])

    def test_bounded_preview_scope(self):
        (self.root / "unrelated.png").write_bytes(b"not a preview")
        for name in ("unrelated.png", "../else.png", r"assets\x.png", "studio.sqlite"):
            with self.subTest(name=name), self.assertRaises((OSError, ValueError)):
                self.p.asset_path(name)

    def test_unsafe_masters_cannot_be_approved(self):
        path = self.root / "opaque.png"
        Image.new("RGB", (256, 256), "#bc996a").save(path)
        asset = self.p.import_png(path)
        with self.assertRaisesRegex(ValueError, "real transparency"):
            self.p.accept_master(asset["id"], "E")

    def test_wide_masters_fit_the_canvas_and_tall_masters_keep_600px(self):
        for name, size, expected in (("wide", (540, 400), 497), ("tall", (180, 400), 600)):
            with self.subTest(name=name):
                path = self.root / f"{name}.png"
                image = Image.new("RGBA", (size[0] + 40, size[1] + 40))
                ImageDraw.Draw(image).rectangle((20, 20, 19 + size[0], 19 + size[1]), fill=(103, 127, 76, 255))
                image.save(path)
                record = self.p.accept_master(self.p.import_png(path)["id"], "E" if name == "wide" else "S")
                master = Image.open(self.p.root / record["path"]).getchannel("A").point([0] * 128 + [255] * 128)
                x0, y0, x1, y1 = master.getbbox()
                self.assertEqual(master.size, (768, 768))
                self.assertAlmostEqual(y1 - y0, expected, delta=4)
                self.assertTrue(x0 > 0 and x1 < 768, (x0, x1))

    def test_opaque_master_names_the_problem(self):
        path = self.root / "opaque.png"
        Image.new("RGBA", (300, 200), (180, 230, 235, 255)).save(path)
        with self.assertRaises(project.Notice) as raised:
            self.p.accept_master(self.p.import_png(path)["id"], "E")
        self.assertEqual((raised.exception.key, raised.exception.values), ("master.opaque", {"width": 300, "height": 200}))

    def test_design_versions_keep_their_own_direction_masters(self):
        files = [self.root / "one.png", self.root / "two.png"]
        fixture(files[0], 96)
        fixture(files[1], 124)
        a, b = [self.p.import_png(f)["id"] for f in files]
        self.p.select_design(a)
        master = self.p.accept_master(a, "S")["id"]
        with self.assertRaisesRegex(ValueError, "different source"):
            self.p.accept_master(a, "N")
        self.p.select_design(b)
        self.assertEqual(self.p.get("masters"), {})
        self.p.select_design(a)
        self.assertEqual(self.p.get("masters"), {"S": master})

    def test_followup_is_idempotent_after_h3_completion(self):
        [job] = self.p.enqueue([("h3", {"label": "Walk"}, None)])
        for _ in range(2):
            self.p.complete_h3(job, {"label": "Walk"}, True)
        self.assertEqual(len(self.p.items("source")), 1)
        self.assertEqual(len(self.p.snapshot()["jobs"]), 2)

    def test_owned_write_target_checks_ids_and_symlinks(self):
        with self.assertRaisesRegex(ValueError, "identifier"):
            self.p.owned("runs", "../outside")
        if __import__("os").name != "nt":
            (self.root / "assets").symlink_to(self.root.parent, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "symlinked"):
                self.p.owned("assets", project.uid())


class InstallTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="Studio packs ")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def test_model_paths_remain_usable_when_existing_content_changes(self):
        locked = b"fixture model bytes"
        row = dict(id="tiny", size=len(locked), sha256=hashlib.sha256(locked).hexdigest(), subdir="vae", file="tiny.bin")
        source = self.root / "external weights"
        (source / "vae").mkdir(parents=True)
        target = source / "vae/tiny.bin"
        target.write_bytes(locked)
        with mock.patch.object(install.setup, "models", return_value=[row]):
            registry = install.Models(self.root / "app")
            self.assertTrue(registry.select(source)["ready"])
            self.assertEqual(registry.paths()["tiny"]["path"], str(target.resolve()))
            self.assertFalse((self.root / "app/vae").exists())
            target.write_bytes(b"bad")
            with mock.patch.object(core, "digest", side_effect=AssertionError("do not hash existing weights")):
                self.assertTrue(registry.obtain(lambda _: None)["ready"])
            self.assertEqual(target.read_bytes(), b"bad")

    def test_download_checks_only_new_model_content(self):
        new = b"new model bytes"
        existing = b"local model variant"
        meta = dict(size=len(new), sha256=hashlib.sha256(new).hexdigest(), subdir="vae", repo="a/b", revision="rev")
        rows = [{**meta, "id": name, "file": name + ".bin"} for name in ("local", "new")]
        folder = self.root / "weights"
        (folder / "vae").mkdir(parents=True)
        (folder / "vae/local.bin").write_bytes(existing)
        response = io.BytesIO(new)
        response.status, response.headers = 200, {}
        with mock.patch.object(install.setup, "models", return_value=rows), \
                mock.patch.object(install.urllib.request, "urlopen", return_value=response), \
                mock.patch.object(core, "digest", wraps=core.digest) as digest:
            registry = install.Models(self.root / "app")
            self.assertFalse(registry.select(folder)["ready"])
            self.assertTrue(registry.obtain(lambda _: None)["ready"])
            digest.assert_called_once()
            self.assertEqual(digest.call_args.args[0].name, "new.bin.part")
        self.assertEqual((folder / "vae/local.bin").read_bytes(), existing)
        self.assertEqual((folder / "vae/new.bin").read_bytes(), new)

    def runtime_fixture(self, *, escape=False):
        name = install.runtime_name()
        part = self.root / f"{name}.tar.gz.part01"
        with tarfile.open(part, "w:gz") as tar:
            stub = self.root / "stage"
            paths = [install.interpreter(stub), stub / "sources/comfy/main.py",
                     stub / "sources/birefnet/birefnet/models/birefnet.py"]
            for p in paths:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"fixture")
                tar.add(p, p.relative_to(stub).as_posix())
            if escape:
                tar.add(paths[-1], "../../outside")
        meta = dict(schema_version=1, release=install.RELEASE, platform=install.platform_id(), comfy=workflow.COMFY_REVISION,
                    birefnet=workflow.NODE_REVISION, parts=[dict(name=part.name, size=part.stat().st_size, sha256=core.digest(part))])
        path = self.root / f"{name}.json"
        core.write_json(path, meta)
        return path, part

    def test_offline_runtime_receipt_and_no_network(self):
        path, _ = self.runtime_fixture()
        with mock.patch.object(install.urllib.request, "urlopen", side_effect=AssertionError("unexpected download")):
            pack = install.RuntimePack(self.root / "app", core.digest(path))
            self.assertTrue(pack.install(path)["ready"])
            self.assertTrue(install.interpreter(pack.root).exists())
            source = install.RuntimePack(pack.home)
            self.assertTrue(source.ready(development=True))
            self.assertFalse(source.ready())

    def test_corrupt_part_keeps_runtime_uninstalled(self):
        path, part = self.runtime_fixture()
        part.write_bytes(b"bad")
        pack = install.RuntimePack(self.root / "app", core.digest(path))
        with self.assertRaisesRegex(ValueError, "Invalid or incomplete"):
            pack.install(path)
        self.assertFalse(pack.root.exists())

    def refuse(self, name, times):
        """Make the system refuse to create `name` that many times, as security software does."""
        real, left = open, [times]

        def opened(path, mode="r", *args, **kwargs):
            if "w" in mode and os.path.basename(str(path)) == name and left[0] > 0:
                left[0] -= 1
                raise PermissionError(13, "Permission denied", str(path))
            return real(path, mode, *args, **kwargs)
        self.enterContext(mock.patch.object(tarfile, "bltn_open", opened))
        self.enterContext(mock.patch.object(install, "DENIED_WAITS", (0, 0)))
        return left

    def test_runtime_file_refused_for_a_moment_is_written_again(self):
        path, _ = self.runtime_fixture()
        left = self.refuse("main.py", 2)
        pack = install.RuntimePack(self.root / "app", core.digest(path))
        self.assertTrue(pack.install(path)["ready"])
        self.assertEqual(left, [0])
        self.assertEqual((pack.root / "sources/comfy/main.py").read_bytes(), b"fixture")

    def test_refused_runtime_file_names_the_folder_to_trust(self):
        path, part = self.runtime_fixture()
        self.refuse("main.py", 99)
        pack, streams, real = install.RuntimePack(self.root / "app", core.digest(path)), [], Path.open

        def opened(source, *args, **kwargs):
            stream = real(source, *args, **kwargs)
            if source.name == part.name:
                streams.append(stream)
            return stream
        with mock.patch.object(Path, "open", opened), self.assertRaises(Notice) as caught:
            pack.install(path)
        self.assertEqual(caught.exception.key, "setup.denied")
        self.assertTrue(streams)
        self.assertEqual(caught.exception.values, {"file": "main.py", "folder": str(pack.home)})
        self.assertTrue(all(stream.closed for stream in streams))
        self.assertEqual(list(pack.root.parent.iterdir()), [])

    def test_refused_move_of_the_unpacked_runtime_is_tried_again(self):
        path, _ = self.runtime_fixture()
        pack = install.RuntimePack(self.root / "app", core.digest(path))
        real, calls = Path.replace, []

        def replace(source, target):
            if Path(target) == pack.root:
                calls.append(source)
                if len(calls) == 1:
                    raise PermissionError(13, "Access is denied", str(source), None, str(target))
            return real(source, target)
        with mock.patch.object(install, "DENIED_WAITS", (0,)), mock.patch.object(Path, "replace", replace):
            self.assertTrue(pack.install(path)["ready"])
        self.assertEqual(len(calls), 2)

    def test_locked_leftovers_do_not_hide_why_unpacking_failed(self):
        path, _ = self.runtime_fixture()
        self.refuse("main.py", 99)
        pack = install.RuntimePack(self.root / "app", core.digest(path))
        with mock.patch.object(install, "remove_tree", return_value=False), self.assertRaises(Notice) as caught:
            pack.install(path)
        self.assertEqual(caught.exception.key, "setup.denied")
        left = list(pack.root.parent.iterdir())
        self.assertEqual(len(left), 1)
        old = time.time() - 2 * install.STALE_STAGING
        os.utime(left[0], (old, old))
        with self.assertRaises(Notice):
            pack.install(path)
        self.assertEqual(list(pack.root.parent.iterdir()), [])

    def test_waiting_for_a_refused_file_can_be_stopped(self):
        path, _ = self.runtime_fixture()
        left = self.refuse("main.py", 99)
        pack = install.RuntimePack(self.root / "app", core.digest(path))
        with mock.patch.object(install, "DENIED_WAITS", (60,)), self.assertRaises(InterruptedError):
            pack.install(path, cancelled=lambda: left[0] < 99)

    def test_archive_cannot_escape_install_directory(self):
        path, _ = self.runtime_fixture(escape=True)
        pack = install.RuntimePack(self.root / "app", core.digest(path))
        with self.assertRaises(tarfile.FilterError):
            pack.install(path)
        self.assertFalse(pack.root.exists())
        self.assertFalse((self.root / "app/outside").exists())

    def test_offline_runtime_must_match_app_release_manifest_pin(self):
        path, _ = self.runtime_fixture()
        pack = install.RuntimePack(self.root / "app", "0" * 64)
        with self.assertRaisesRegex(ValueError, "pinned Release SHA-256"):
            pack.install(path)
        self.assertFalse(pack.root.exists())


class ProviderTests(unittest.TestCase):

    def test_h3_unknown_recovers_without_second_post(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            core.write_json(out / "job.json", dict(service={"base": str(out), "url": "http://127.0.0.1:9", "instance": "lost"},
                run_id=out.name, status="submission_unknown", submission_attempts=1))
            owner = mock.Mock(owns=lambda _: True)
            with mock.patch.object(runtime, "identify", return_value=False), mock.patch.object(runtime.generation, "submit") as post:
                with self.assertRaises(runtime.PendingSubmission):
                    runtime.h3(owner, out, out, {}, cancelled=lambda: False, progress=lambda _: None)
                post.assert_not_called()

    def test_cancel_uses_exact_provider_job_and_waits_for_terminal(self):
        with tempfile.TemporaryDirectory() as temp:
            queue = iter(({"queue_running": [[1, "ours"]]}, {"queue_running": [[2, "foreign"]]}))
            mutations = []
            def request(url, endpoint, data=None, **kwargs):
                if data is None:
                    return next(queue)
                mutations.append(endpoint)
                return {"cancelled": True}
            with mock.patch.object(runtime, "identify", return_value=True), mock.patch.object(runtime.generation, "request", side_effect=request):
                self.assertTrue(runtime.cancel_prompt({"url": "http://127.0.0.1:9"}, {"prompt_id": "ours"}, Path(temp) / "raw.json"))
            self.assertEqual(mutations, ["/api/jobs/ours/cancel"])

    def test_cancel_absent_id_remains_unknown_without_ack(self):
        with tempfile.TemporaryDirectory() as temp:
            with mock.patch.object(runtime, "identify", return_value=True), \
                 mock.patch.object(runtime.generation, "request", side_effect=[{"cancelled": False}, {}]):
                with self.assertRaises(runtime.PendingSubmission):
                    runtime.cancel_prompt({"url": "http://127.0.0.1:9"}, {"prompt_id": "missing"}, Path(temp) / "raw.json")

    def test_backdrop_protects_green_and_magenta(self):
        image = Image.new("RGBA", (256, 256), (255, 0, 255, 255))
        ImageDraw.Draw(image).rectangle((100, 100, 160, 160), fill=(0, 255, 0, 255))
        self.assertEqual(runtime.safe_background(image), "#808080")


if __name__ == "__main__":
    unittest.main()
