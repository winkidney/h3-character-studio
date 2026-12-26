import contextlib
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest import mock

import numpy as np
from PIL import Image

from rift_frame import core
from rift_frame.reference import prepare_reference
from rift_frame.studio import bundle, install, runtime, tela, tela_worker
from rift_frame.studio.messages import Notice


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


MODELS = {key: {"path": f"/models/{sub}/{key}.safetensors"} for key, sub in (
    ("minimax_h3_fl2va_pruned_int8_convrot", "diffusion_models"),
    ("qwen3vl_32b_minimax_h3_int8_convrot", "text_encoders"),
    ("minimax_h3_video_vae_int8_convrot", "vae"),
    ("toonout", "toonout"))}


class FakeEngine:
    """Stands in for libtela: records the request and returns solid frames of the requested size."""
    calls = []

    def __init__(self, root, rows, progress=None):
        self.rows, self.progress = rows, progress

    def render(self, prompt, seed, width, height, frames, sheets=()):
        FakeEngine.calls.append(dict(rows=self.rows, prompt=prompt, seed=seed, size=(width, height), frames=frames,
                                     sheets=[sheet.size for sheet in sheets]))
        for step in range(2):
            self.progress(dict(stage="step", step=step, steps=2, stage_ms=1.0, resident_blocks=0, total_blocks=0))
        return np.full((frames, height, width, 3), 7, np.uint8), dict(sample_ms=1.0, step_ms=[1.0])

    def close(self):
        pass


class FakeProcess:
    """Runs the worker in this process so the parent sees the same JSON lines a child would print."""
    env = None
    tools = []

    def __init__(self, arguments, env=None, **_):
        FakeProcess.env = env
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(tela, "Engine", FakeEngine), \
                mock.patch.object(tela, "free_vram_mib", lambda root: 3660), \
                mock.patch.object(tela, "use_tools", FakeProcess.tools.append):
            try:
                tela_worker.main(arguments[3:])
                self.returncode = 0
            except SystemExit as error:
                self.returncode = error.code
        self.stdout = io.BytesIO(out.getvalue().encode())

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        pass

    terminate = kill


class TelaEngineTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="tela 引擎 ")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        FakeEngine.calls = []

    def picture(self, name, size, color, mode="RGBA"):
        path = self.root / name
        Image.new(mode, size, color).save(path)
        return dict(path=name, sha256=digest(path))

    def spec(self, identity=False, poses=None):
        settings = runtime.action_settings(dict(frames=22, steps=8, width=256))
        spec = dict(action="walk", direction="S", label="Walk", prompt="Small steps", seed="17", settings=settings,
                    background="#00ff00", master=self.picture("master.png", (64, 96), "navy"), poses=poses or [])
        if identity:
            spec["identity_reference"] = self.picture("design.png", (300, 200), "blue")
        return spec

    def pack(self):
        pack = mock.Mock()
        pack.location.return_value = self.root / "engine"
        pack.tools_dir.return_value = self.root / "ffmpeg" / "bin"
        pack.version, pack.beta = "v0.5.26", False
        return pack

    def test_knots_follow_comfy_simple_schedule(self):
        knots = [float(k) for k in tela.simple_knots(40).split(",")]
        self.assertEqual(len(knots), 41)
        self.assertEqual((knots[0], knots[-1]), (1.0, 0.0))
        # simple = every 25th of ComfyUI's 1000 shifted flow sigmas, counted from the noisy end.
        t = (1000 - 25) / 1000
        self.assertAlmostEqual(knots[1], 12 * t / (1 + 11 * t), places=6)
        self.assertTrue(all(a > b for a, b in zip(knots, knots[1:])))

    def test_unsupported_settings_are_named(self):
        settings = runtime.action_settings({})
        self.assertIsNone(tela.unsupported(settings))
        self.assertEqual(tela.unsupported(dict(settings, sampler="heun")), "sampler")
        self.assertEqual(tela.unsupported(dict(settings, scheduler="karras")), "scheduler")
        self.assertEqual(tela.unsupported(dict(settings, denoise=.6)), "denoise")

    def test_reference_motion_inputs_stay_on_comfyui(self):
        spec = self.spec()
        attempt = self.root / "take"
        attempt.mkdir()
        frozen = runtime.freeze_inputs(self.root, attempt, spec)
        for key in ("motion_control", "reference_video"):
            with self.assertRaises(Notice) as caught:
                runtime.tela_request(attempt, {**spec, key: {"path": "x", "sha256": "0"}}, frozen, self.pack(),
                                     dict(engine="tela"), MODELS)
            self.assertEqual(caught.exception.values, {"setting": key})

    def test_first_last_mode_matches_image_to_video_graph(self):
        spec = self.spec()
        attempt = self.root / "take"
        attempt.mkdir()
        frozen = runtime.freeze_inputs(self.root, attempt, spec)
        with mock.patch.object(tela, "total_ram_mib", return_value=64 * 1024):  # large machine: tela sizes it
            request = runtime.tela_request(attempt, spec, frozen, self.pack(), dict(engine="tela", vram_budget="8gb"), MODELS)
        rows = request["options"]
        keyframe = attempt / "tela-reference.png"
        self.assertIn(f"first-frame={keyframe}", rows)
        self.assertIn(f"last-frame={keyframe}", rows)
        self.assertIn("vram-budget=8gb", rows)
        self.assertIn("spark=off", rows)
        self.assertIsNone(request["host_ram_mb"])
        self.assertIn("lora=none", rows)
        self.assertFalse(any(r.startswith(("prompt-refs", "pins")) for r in rows))
        self.assertEqual(request["sheets"], [])
        # The keyframe is the exact picture ComfyUI's RiftFrameReference node prepares.
        expected = prepare_reference(Image.open(self.root / "master.png"), "#00ff00", 256, 256)
        self.assertEqual(Image.open(keyframe).tobytes(), expected.tobytes())

    def test_identity_mode_sends_view_and_design_to_prompt_only(self):
        spec = self.spec(identity=True)
        spec["settings"]["anchor_end"] = False
        attempt = self.root / "take"
        attempt.mkdir()
        frozen = runtime.freeze_inputs(self.root, attempt, spec)
        request = runtime.tela_request(attempt, spec, frozen, self.pack(), dict(engine="tela", vram_budget="auto"), MODELS)
        self.assertEqual(request["sheets"], [str(attempt / "tela-reference.png"), str(attempt / "identity.png")])
        self.assertIn("prompt-refs=s0,s1", request["options"])
        spark = runtime.tela_request(attempt, spec, frozen, self.pack(),
                                     dict(engine="tela", vram_budget="auto", spark=True), MODELS)
        self.assertIn("spark=on", spark["options"])
        self.assertFalse(any(r.startswith(("last-frame", "vram-budget")) for r in request["options"]))

    def test_pose_guides_become_pins_after_prompt_refs(self):
        pose = self.picture("pose.png", (64, 96), "red")
        spec = self.spec(identity=True, poses=[dict(frame=10, **pose)])
        attempt = self.root / "take"
        attempt.mkdir()
        frozen = runtime.freeze_inputs(self.root, attempt, spec)
        request = runtime.tela_request(attempt, spec, frozen, self.pack(), dict(engine="tela", vram_budget="auto"), MODELS)
        self.assertEqual(len(request["sheets"]), 3)
        self.assertIn("pins=none,none,10", request["options"])

    def test_unsupported_sampler_blocks_before_rendering(self):
        spec = self.spec()
        spec["settings"]["sampler"] = "heun"
        attempt = self.root / "take"
        attempt.mkdir()
        frozen = runtime.freeze_inputs(self.root, attempt, spec)
        with self.assertRaises(Notice) as caught:
            runtime.tela_request(attempt, spec, frozen, self.pack(), dict(engine="tela", vram_budget="auto"), MODELS)
        self.assertEqual(caught.exception.key, "h3.telaUnsupported")

    def test_render_seals_lossless_frames_and_resumes_without_rerender(self):
        spec = self.spec(identity=True)
        attempt = self.root / "take"
        attempt.mkdir()
        updates = []
        FakeProcess.tools = []
        with mock.patch.object(runtime.subprocess, "Popen", FakeProcess):
            source = runtime.h3_tela(self.pack(), dict(engine="tela", vram_budget="auto", ram_budget="8gb"), MODELS,
                                     self.root, attempt, spec, cancelled=lambda: False, progress=updates.append)
        self.assertEqual(FakeProcess.env["H3_HOST_RAM_MB"], "8192")
        # tela reads the pictures with ffprobe and ffmpeg; the worker puts the pinned ones first on PATH.
        self.assertEqual(FakeProcess.tools, [str(self.root / "ffmpeg" / "bin")])
        self.assertEqual(len(source["frames"]), 22)
        self.assertEqual(source["provenance"]["engine"], "tela")
        self.assertEqual(FakeEngine.calls[0]["sheets"], [(256, 256), (300, 200)])
        self.assertEqual(FakeEngine.calls[0]["seed"], 17)
        # Automatic VRAM on a small card becomes an explicit budget that still starts.
        self.assertIn("vram-budget=3020mb", FakeEngine.calls[0]["rows"])
        self.assertEqual([u.values["step"] for u in updates if u.key == "progress.telaStep"], [1, 2])
        raw = runtime.read_json(attempt / "tela/raw.json")
        self.assertTrue(raw["generation_complete"])
        # Open in ComfyUI gets the equivalent graph.
        graph = runtime.read_json(attempt / "workflow.api.json")
        self.assertIn("RiftFrameReference", {node["class_type"] for node in graph.values()})
        # A restarted task ingests the sealed frames and never renders again.
        with mock.patch.object(runtime.subprocess, "Popen", side_effect=AssertionError("rendered twice")):
            again = runtime.h3_tela(self.pack(), dict(engine="tela", vram_budget="auto"), MODELS, self.root, attempt,
                                    spec, cancelled=lambda: False, progress=lambda _: None)
        self.assertEqual(again["frames"], source["frames"])

    def test_automatic_memory_uses_the_8_gb_plan_on_a_16_gb_computer(self):
        self.assertEqual(tela.auto_host_ram(15.69 * 1024), 8192)
        self.assertIsNone(tela.auto_host_ram(32 * 1024))
        self.assertIsNone(tela.auto_host_ram(None))
        if sys.platform == "win32":
            self.assertGreater(tela.total_ram_mib(), 1024)  # the real GlobalMemoryStatusEx call
        # `os.sysconf` does not exist on Windows, hence create=True.
        with mock.patch.object(tela.sys, "platform", "linux"), \
                mock.patch.object(tela.os, "sysconf", create=True,
                                  side_effect=lambda name: {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": 4112896}[name]):
            self.assertEqual(tela.total_ram_mib(), 16066)
        with mock.patch.object(tela.sys, "platform", "linux"), \
                mock.patch.object(tela.os, "sysconf", create=True, side_effect=ValueError):
            self.assertIsNone(tela.total_ram_mib())
        spec = self.spec()
        attempt = self.root / "take"
        attempt.mkdir()
        frozen = runtime.freeze_inputs(self.root, attempt, spec)
        with mock.patch.object(tela, "total_ram_mib", return_value=16066):
            auto = runtime.tela_request(attempt, spec, frozen, self.pack(), dict(engine="tela", vram_budget="auto", ram_budget="auto"), MODELS)
            chosen = runtime.tela_request(attempt, spec, frozen, self.pack(), dict(engine="tela", vram_budget="auto", ram_budget="16gb"), MODELS)
        self.assertEqual(auto["host_ram_mb"], 8192)
        self.assertEqual(chosen["host_ram_mb"], 16384)  # a limit the user picked stays

    def test_running_out_of_memory_says_so_and_names_the_setting(self):
        short = ("read_clip(tela-reference.png): needs 0.00 GiB host RAM, but only 0.00 GiB headroom is available "
                 "(available=1.18 GiB, reserve=1.96 GiB, total=15.69 GiB); shorten the clip")
        cases = (("16gb", 64 * 1024, "h3.telaMemory"), ("auto", 64 * 1024, "h3.telaMemory"),
                 ("auto", 16066, "h3.telaMemoryLimited"), ("8gb", 64 * 1024, "h3.telaMemoryLimited"))
        for budget, total, key in cases:
            attempt = self.root / f"take-{budget}-{total}"
            attempt.mkdir()
            with mock.patch.object(runtime.subprocess, "Popen", FakeProcess), \
                    mock.patch.object(tela, "total_ram_mib", return_value=total), \
                    mock.patch.object(FakeEngine, "render", side_effect=RuntimeError(short)), \
                    self.assertRaises(Notice) as caught:
                runtime.h3_tela(self.pack(), dict(engine="tela", vram_budget="auto", ram_budget=budget), MODELS,
                                self.root, attempt, self.spec(), cancelled=lambda: False, progress=lambda _: None)
            self.assertEqual(caught.exception.key, key)
            # The computer's own total, not what tela counted under a limit.
            self.assertEqual(caught.exception.values, {"available": "1.18", "total": f"{total / 1024:.2f}"})
            self.assertIn("headroom", str(caught.exception))  # the engine's own words stay in the details
            # Only a computer not yet on the 8 GB plan is told to switch to it.
            self.assertEqual("--ram 8gb" in str(caught.exception), key == "h3.telaMemory")

    def test_failed_beta_render_suggests_comfyui(self):
        for beta, expected in ((True, Notice), (False, ValueError)):
            attempt, pack = self.root / f"take-{beta}", self.pack()
            attempt.mkdir()
            pack.beta = beta
            with mock.patch.object(runtime.subprocess, "Popen", FakeProcess), \
                    mock.patch.object(FakeEngine, "render", side_effect=RuntimeError("no kernel image")), \
                    self.assertRaises(expected) as caught:
                runtime.h3_tela(pack, dict(engine="tela", vram_budget="auto"), MODELS, self.root, attempt, self.spec(),
                                cancelled=lambda: False, progress=lambda _: None)
            self.assertIn("no kernel image", str(caught.exception))
            self.assertEqual(getattr(caught.exception, "key", None), "h3.telaBeta" if beta else None)
            self.assertIn('"stage": "gpu"', (attempt / "tela.log").read_text(encoding="utf-8"))

    def test_lost_render_is_not_resubmitted(self):
        spec = self.spec()
        attempt = self.root / "take"
        attempt.mkdir()
        core.write_json(attempt / "job.json", dict(engine="tela", submission_attempts=1))
        with self.assertRaises(ValueError):
            runtime.h3_tela(self.pack(), dict(engine="tela", vram_budget="auto"), MODELS, self.root, attempt, spec,
                            cancelled=lambda: False, progress=lambda _: None)

    def test_auto_vram_budget_fits_small_cards(self):
        self.assertIsNone(tela.auto_vram_budget(9800))
        self.assertIsNone(tela.auto_vram_budget(5134))
        self.assertIsNone(tela.auto_vram_budget(None))
        self.assertEqual(tela.auto_vram_budget(3660), "3020mb")
        self.assertEqual(tela.auto_vram_budget(2200), "2048mb")

    def test_engine_choice_validates(self):
        choice = install.EngineChoice(self.root)
        api = dict(api_provider="minimax", api_publish=False)
        self.assertEqual(choice.get(), dict(engine="comfyui", vram_budget="auto", ram_budget="auto", spark=False, **api))
        self.assertEqual(choice.set("tela", "8gb"), dict(engine="tela", vram_budget="8gb", ram_budget="auto", spark=False, **api))
        self.assertEqual(choice.set(ram_budget="16gb")["ram_budget"], "16gb")
        with self.assertRaises(ValueError):
            choice.set(ram_budget="12gb")
        self.assertTrue(choice.set(spark=True)["spark"])
        with self.assertRaises(ValueError):
            choice.set(spark="on")
        with self.assertRaises(ValueError):
            choice.set("other")
        with self.assertRaises(ValueError):
            choice.set(vram_budget="7gb")

    def archive(self, name="tela.tar.gz"):
        stage = self.root / "stage" / "tela-release"
        (stage / "lib").mkdir(parents=True)
        (stage / "lib" / tela.library_name()).write_bytes(b"not really a library")
        (stage / "bin").mkdir()
        (stage / "bin" / tela.library_name()).write_bytes(b"not really a library")
        path = self.root / name
        with tarfile.open(path, "w:gz") as tar:
            tar.add(stage, arcname="tela-release")
        return path

    def tools_archive(self, name="ffmpeg.tar.xz"):
        stage = self.root / "stage" / "ffmpeg-build"
        (stage / "bin").mkdir(parents=True)
        for tool in install.ffmpeg_tools():
            (stage / "bin" / tool).write_bytes(b"not really ffmpeg")
        path = self.root / name
        with tarfile.open(path, "w:xz") as tar:
            tar.add(stage, arcname="ffmpeg-build")
        return path

    def pinned(self, path, tools):
        """Pin the given test archives in place of the real tela and FFmpeg releases."""
        asset = dict(name=path.name, size=path.stat().st_size, sha256=digest(path))
        pin = dict(name=tools.name, size=tools.stat().st_size, sha256=digest(tools))
        return asset, pin, contextlib.ExitStack()

    def patch_locks(self, stack, asset, pin, gpu=""):
        stack.enter_context(mock.patch.object(install, "tela_asset", return_value=(dict(version="v9", repo="a/b"), asset)))
        stack.enter_context(mock.patch.object(install, "ffmpeg_asset", return_value=(dict(version="n1", base="https://x/"), pin)))
        stack.enter_context(mock.patch.dict("os.environ", {"RIFT_FRAME_TELA_ENGINE": "", "RIFT_FRAME_TELA_GPU": gpu}))

    def library_archive(self, content=b"our turing library"):
        folder = "bin" if os.name == "nt" else "lib"
        path = self.root / "tela-rtx20.zip"
        with zipfile.ZipFile(path, "w") as out:
            out.writestr(f"{folder}/{tela.library_name()}", content)
            out.writestr("BUILD.txt", "built from source")
        return path

    def patch_library(self, stack, library):
        row = dict(name=library.name, size=library.stat().st_size, sha256=digest(library))
        stack.enter_context(mock.patch.object(install, "rtx20_asset", return_value=(dict(base="https://ours/"), row)))
        return row

    def test_each_gpu_gets_the_library_that_can_run_on_it(self):
        def build(name, cc):
            return tela.gpu_build(dict(name="NVIDIA " + name, cc=cc))
        for name in ("GeForce RTX 2060", "GeForce RTX 2080 Ti", "TITAN RTX", "Quadro RTX 5000", "Tesla T4", "T10", "CMP 40HX"):
            self.assertEqual(build(name, 75), "rtx20", name)
        for name in ("GeForce GTX 1660 Ti", "GeForce GTX 1650", "GeForce MX450", "T1000", "T500", "CMP 30HX"):
            self.assertIsNone(build(name, 75), name)
        for name, cc in (("GeForce GTX 1080", 61), ("Tesla V100", 70), ("A100-SXM4-40GB", 80)):
            self.assertIsNone(build(name, cc), name)
        for name, cc in (("GeForce RTX 3060", 86), ("GeForce RTX 4070 SUPER", 89), ("GeForce RTX 5090", 120)):
            self.assertEqual(build(name, cc), "official", name)
        self.assertEqual(tela.gpu_build(None), "official")

    def test_a_driver_that_fails_or_hangs_counts_as_an_unknown_gpu(self):
        answers = (OSError("no python"), subprocess.TimeoutExpired("gpu", 20), mock.Mock(stdout=""),
                   mock.Mock(stdout="driver noise\n"), mock.Mock(stdout='{"stage": "error"}\n'))
        for answer in answers:
            effect = dict(side_effect=answer) if isinstance(answer, Exception) else dict(return_value=answer)
            with mock.patch.object(install.subprocess, "run", **effect):
                self.assertIsNone(install.driver_gpu.__wrapped__())
        row = dict(name="NVIDIA GeForce RTX 2070", cc=75)
        with mock.patch.object(install.subprocess, "run",
                               return_value=mock.Mock(stdout=json.dumps(dict(stage="gpu", gpu=row)) + "\n")):
            self.assertEqual(install.driver_gpu.__wrapped__(), row)

    def test_rtx20_gets_our_library_inside_the_official_package(self):
        path, tools, library = self.archive(), self.tools_archive(), self.library_archive()
        asset, pin, stack = self.pinned(path, tools)
        with stack:
            self.patch_locks(stack, asset, pin, gpu="7.5 NVIDIA GeForce RTX 2060")
            row = self.patch_library(stack, library)
            pack = install.TelaPack(self.root / "home")
            self.assertEqual(pack.missing_size(), asset["size"] + row["size"] + pin["size"])
            damaged = self.root / "damaged.zip"
            damaged.write_bytes(library.read_bytes()[:-1] + b"x")
            with self.assertRaises(ValueError):
                pack.install(path, tools_archive=tools, library_archive=damaged)
            self.assertFalse(pack.root.exists())
            status = pack.install(path, tools_archive=tools, library_archive=library)
            self.assertTrue(status["ready"] and status["beta"])
            self.assertEqual(status["gpu"], "NVIDIA GeForce RTX 2060")
            self.assertEqual(pack.root.name, "tela-v9-rtx20")
            self.assertEqual(tela.library_path(pack.root).read_bytes(), b"our turing library")
            self.assertTrue((pack.root / "BUILD-rtx20.txt").is_file())
            # Another card in the same computer does not use this folder, and going back finds it again.
            with mock.patch.dict("os.environ", {"RIFT_FRAME_TELA_GPU": "8.9 NVIDIA GeForce RTX 4070"}):
                newer = install.TelaPack(self.root / "home")
                self.assertFalse(newer.ready())
                newer.install(path)
                self.assertEqual(tela.library_path(newer.root).read_bytes(), b"not really a library")
            self.assertTrue(install.TelaPack(self.root / "home").ready())
            # A newer pinned library replaces the installed one.
            stack.enter_context(mock.patch.object(install, "rtx20_asset", return_value=(dict(base=""), dict(row, sha256="0" * 64))))
            self.assertFalse(install.TelaPack(self.root / "home").ready())

    def test_unsupported_gpu_is_named_and_nothing_large_downloads(self):
        path, tools = self.archive(), self.tools_archive()
        asset, pin, stack = self.pinned(path, tools)
        with stack:
            self.patch_locks(stack, asset, pin, gpu="7.5 NVIDIA GeForce GTX 1660")
            download = stack.enter_context(mock.patch.object(install, "download"))
            pack = install.TelaPack(self.root / "home")
            self.assertFalse(pack.status()["ready"])
            self.assertEqual(pack.status()["issue"], {"key": "engine.telaGpu", "values": {"gpu": "NVIDIA GeForce GTX 1660"}})
            with self.assertRaises(Notice) as caught:
                pack.install()
            self.assertEqual(caught.exception.key, "engine.telaGpu")
            download.assert_not_called()
            # An offline bundle still brings the FFmpeg tools, which other features use.
            pack.install(path, tools_archive=tools)
            self.assertTrue(pack.tools_ready() and pack.complete())
            self.assertFalse(pack.root.exists() or pack.ready())

    def test_bundle_carries_the_rtx20_library_or_says_what_still_downloads(self):
        path, tools, library = self.archive("tela-linux-x86_64.tar.gz"), self.tools_archive(), self.library_archive()
        asset, pin, stack = self.pinned(path, tools)
        manifest = self.root / "rift-frame-offline.json"
        info = dict(schema=bundle.SCHEMA, schema_version=1, release=install.RELEASE, models=[],
                    tela=dict(archive=path.name, size=asset["size"], sha256=asset["sha256"], ffmpeg=dict(pin)))
        with stack:
            self.patch_locks(stack, asset, pin, gpu="7.5 NVIDIA GeForce RTX 2080")
            row = self.patch_library(stack, library)
            pack = install.TelaPack(self.root / "home")
            core.write_json(manifest, info)
            self.assertEqual(bundle.Bundle(manifest).tela_status(pack)["download"], row["size"])
            info["tela"]["rtx20"] = dict(row, sha256="0" * 64)
            core.write_json(manifest, info)
            with self.assertRaises(Notice) as caught:
                bundle.Bundle(manifest)
            self.assertEqual(caught.exception.key, "bundle.telaMismatch")
            info["tela"]["rtx20"] = row
            core.write_json(manifest, info)
            offline = bundle.Bundle(manifest)
            self.assertNotIn("download", offline.tela_status(pack))
            pack.install(offline.tela, tools_archive=offline.tela_tools, library_archive=offline.tela_library)
            self.assertTrue(offline.tela_status(pack)["installed"])
            library.unlink()
            fresh = install.TelaPack(self.root / "other")
            self.assertEqual(offline.tela_status(fresh)["issue"]["values"], {"file": library.name})

    def test_pack_installs_only_the_pinned_archive(self):
        path, tools = self.archive(), self.tools_archive()
        asset, pin, stack = self.pinned(path, tools)
        with stack:
            self.patch_locks(stack, asset, pin)
            pack = install.TelaPack(self.root / "home")
            self.assertFalse(pack.ready())
            status = pack.install(path, tools_archive=tools)
            self.assertTrue(status["ready"])
            self.assertTrue((pack.root / "installed.json").is_file())
            self.assertEqual(pack.tools_dir(), pack.tools_root / "bin")
            other = self.root / "other.tar.gz"
            other.write_bytes(path.read_bytes() + b"x")
            fresh = install.TelaPack(self.root / "home2")
            with self.assertRaises(ValueError):
                fresh.install(other, tools_archive=tools)
            self.assertFalse(fresh.ready())

    def test_refused_tela_file_is_tried_again_and_then_explained(self):
        path, tools = self.archive(), self.tools_archive()
        asset, pin, stack = self.pinned(path, tools)
        with stack:
            self.patch_locks(stack, asset, pin)
            stack.enter_context(mock.patch.object(install, "DENIED_WAITS", (0,)))
            pack, real, refuse = install.TelaPack(self.root / "home"), open, [1]

            def opened(target, mode="r", *args, **kwargs):
                if "w" in mode and refuse[0]:
                    refuse[0] -= 1
                    raise PermissionError(13, "Permission denied", str(target))
                return real(target, mode, *args, **kwargs)
            stack.enter_context(mock.patch.object(tarfile, "bltn_open", opened))
            self.assertTrue(pack.install(path, tools_archive=tools)["ready"])
            refuse[0] = 99
            other = install.TelaPack(self.root / "home2")
            with self.assertRaises(Notice) as caught:
                other.install(path, tools_archive=tools)
            self.assertEqual((caught.exception.key, caught.exception.values["folder"]), ("setup.denied", str(other.home)))
            self.assertEqual(list(other.root.parent.iterdir()), [])

    def test_install_from_040_only_adds_the_ffmpeg_tools(self):
        path, tools = self.archive(), self.tools_archive()
        asset, pin, stack = self.pinned(path, tools)
        with stack:
            self.patch_locks(stack, asset, pin)
            pack = install.TelaPack(self.root / "home")
            pack.install_engine(path, lambda _: None, lambda: False, 1, 1)  # what 0.4.0 left behind
            status = pack.status()
            self.assertEqual((status["ready"], status["engine_ready"], status["tools_ready"]), (False, True, False))
            self.assertEqual(status["size"], pin["size"])
            with mock.patch.object(install, "download") as fetched:
                fetched.side_effect = lambda url, target, *a, **k: target.parent.mkdir(parents=True, exist_ok=True) \
                    or target.write_bytes(tools.read_bytes())
                self.assertTrue(pack.install()["ready"])
            self.assertEqual([c.args[0] for c in fetched.call_args_list], [install.GITHUB_MIRRORS[0] + "https://x/" + tools.name])

    def test_use_tools_puts_the_pinned_folder_first_and_checks_it_runs(self):
        if os.name == "nt":
            self.skipTest("shell stand-ins for ffmpeg")
        folder = self.root / "bin"
        folder.mkdir()
        for tool in ("ffmpeg", "ffprobe"):
            script = folder / tool
            script.write_text("#!/bin/sh\necho $0 version\n")
            script.chmod(script.stat().st_mode | stat.S_IXUSR)
        with mock.patch.dict("os.environ", {"PATH": "/nonexistent"}):
            tela.use_tools(folder)
            self.assertEqual(os.environ["PATH"].split(os.pathsep)[0], str(folder))
        with mock.patch.dict("os.environ", {"PATH": str(self.root / "empty")}):
            with self.assertRaises(RuntimeError) as caught:
                tela.use_tools(None)
            self.assertIn("ffprobe", str(caught.exception))

    def test_loading_tela_switches_the_windows_runtime_to_utf8_paths(self):
        crt = mock.Mock()
        crt.setlocale.return_value = b"Chinese (Simplified)_China.utf8"
        with mock.patch.object(tela.os, "name", "nt"), mock.patch.object(tela.ctypes, "CDLL", return_value=crt) as opened:
            self.assertTrue(tela.use_utf8_paths())
            opened.assert_called_once_with("ucrtbase")
            crt.setlocale.assert_called_once_with(2, b".UTF-8")
            crt.setlocale.return_value = None
            self.assertFalse(tela.use_utf8_paths())
        order = []
        with mock.patch.object(tela, "library_path", return_value=self.root / "tela.dll"), \
                mock.patch.object(tela.os, "add_dll_directory", create=True), \
                mock.patch.object(tela, "use_utf8_paths", side_effect=lambda: order.append("utf8")), \
                mock.patch.object(tela.ctypes, "CDLL", side_effect=lambda _: order.append("load") or mock.MagicMock()):
            with self.assertRaises(ValueError):  # the stand-in library has no matching ABI
                tela.load(self.root)
        self.assertEqual(order, ["utf8", "load"])

    @unittest.skipUnless(os.name == "nt", "the Windows C runtime")
    def test_windows_runtime_code_page_becomes_utf8(self):
        crt = ctypes.CDLL("ucrtbase")
        crt.setlocale.argtypes, crt.setlocale.restype = (ctypes.c_int, ctypes.c_char_p), ctypes.c_char_p
        self.addCleanup(crt.setlocale, 2, crt.setlocale(2, None))
        self.assertTrue(tela.use_utf8_paths())
        # std::filesystem::path::string() in tela.dll asks this function which code page to use.
        # By string: inside a class Python would rewrite the leading underscores.
        self.assertEqual(getattr(crt, "___lc_codepage_func")(), 65001)

    def test_bundle_tela_entry_must_match_lock(self):
        path, tools = self.archive("tela-linux-x86_64.tar.gz"), self.tools_archive()
        asset, pin, stack = self.pinned(path, tools)
        info = dict(schema=bundle.SCHEMA, schema_version=1, release=install.RELEASE, models=[],
                    tela=dict(archive=path.name, size=asset["size"], sha256=asset["sha256"], ffmpeg=dict(pin)))
        manifest = self.root / "rift-frame-offline.json"
        core.write_json(manifest, info)
        with stack:
            self.patch_locks(stack, asset, pin)
            offline = bundle.Bundle(manifest)
            pack = install.TelaPack(self.root / "home")
            self.assertEqual(offline.tela_status(pack), dict(included=True, installed=False,
                                                             size=asset["size"] + pin["size"], issue=None, skipped=False))
            pack.install(offline.tela, tools_archive=offline.tela_tools)
            self.assertTrue(offline.tela_status(pack)["installed"])
            info["tela"]["ffmpeg"]["sha256"] = "0" * 64
            core.write_json(manifest, info)
            with self.assertRaises(Notice) as caught:
                bundle.Bundle(manifest)
            self.assertEqual(caught.exception.key, "bundle.telaMismatch")
            info["tela"]["ffmpeg"] = dict(pin)
            info["tela"]["sha256"] = "0" * 64
            core.write_json(manifest, info)
            with self.assertRaises(Notice) as caught:
                bundle.Bundle(manifest)
            self.assertEqual(caught.exception.key, "bundle.telaMismatch")

    def test_bundle_without_ffmpeg_reports_the_tela_archive_only(self):
        path, tools = self.archive("tela-linux-x86_64.tar.gz"), self.tools_archive()
        asset, pin, stack = self.pinned(path, tools)
        manifest = self.root / "rift-frame-offline.json"
        core.write_json(manifest, dict(schema=bundle.SCHEMA, schema_version=1, release=install.RELEASE, models=[],
                                       tela=dict(archive=path.name, size=asset["size"], sha256=asset["sha256"])))
        with stack:
            self.patch_locks(stack, asset, pin)
            offline = bundle.Bundle(manifest)  # a 0.4.0 bundle: Studio downloads the tools afterwards
            self.assertIsNone(offline.tela_tools)
            self.assertIsNone(offline.tela_status(install.TelaPack(self.root / "home"))["issue"])


if __name__ == "__main__":
    unittest.main()
