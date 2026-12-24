"""What ships must carry its terms: the installer, the wheel and every offline bundle."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
H3_NOTICE = ("MiniMax H3 is licensed under the MiniMax H3 Community License Agreement, "
             "Copyright © 2026 MiniMax. All Rights Reserved.")


def packaging():
    spec = importlib.util.spec_from_file_location("rift_frame_desktop_package", REPO / "desktop/package.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LicenseFilesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.package = packaging()

    def bundle(self, **given):
        args = dict(output=self.root / "out", runtime_manifest=None, models_root=None, tela_archive=None,
                    ffmpeg_archive=None, tela_rtx20_archive=None, allow_partial=False, matting_tool=None, cadence_tool=None)
        with mock.patch("builtins.print"):
            self.package.make_bundle(SimpleNamespace(**{**args, **given}))
        return self.root / "out"

    def test_an_offline_bundle_with_h3_weights_carries_the_license_and_the_notice(self):
        data = b"weights"
        row = dict(id="dit", subdir="diffusion_models", file="dit.bin", size=len(data), sha256=hashlib.sha256(data).hexdigest())
        (self.root / "models/diffusion_models").mkdir(parents=True)
        (self.root / "models/diffusion_models/dit.bin").write_bytes(data)
        with mock.patch("rift_frame.setup.models", return_value=[row]):
            out = self.bundle(models_root=self.root / "models")
        self.assertEqual((out / "NOTICE").read_text(encoding="utf-8").strip(), H3_NOTICE)
        h3 = (out / "MiniMax-H3-LICENSE.txt").read_text(encoding="utf-8")
        self.assertIn("MiniMax H3 COMMUNITY LICENSE AGREEMENT", h3)
        self.assertIn("Exhibit A — Acceptable Use Policy", h3)
        for name in ("LICENSE", "THIRD_PARTY.md"):
            self.assertEqual((out / name).read_bytes(), (REPO / name).read_bytes())
        sums = dict(reversed(line.split("  ", 1)) for line in (out / "SHA256SUMS.txt").read_text().splitlines())
        self.assertEqual(sums["NOTICE"], hashlib.sha256((out / "NOTICE").read_bytes()).hexdigest())
        self.assertLessEqual({"LICENSE", "THIRD_PARTY.md", "MiniMax-H3-LICENSE.txt"}, set(sums))

    def test_a_bundle_without_weights_carries_them_too(self):
        manifest = self.root / "h3-runtime.json"
        manifest.write_text(json.dumps(dict(release=self.package.VERSION, platform="linux-x64-cu130", parts=[])))
        out = self.bundle(runtime_manifest=manifest)
        self.assertLessEqual({"LICENSE", "THIRD_PARTY.md", "NOTICE", "MiniMax-H3-LICENSE.txt"}, {p.name for p in out.iterdir()})

    def test_the_installer_carries_the_terms_and_the_plugin_beside_the_source(self):
        with mock.patch.object(self.package, "python_tree"):
            self.package.make_desktop(SimpleNamespace(uv="uv", runtime_manifest=None, matting_tool=None, cadence_tool=None),
                                      self.root, self.root, None)
        for name in ("LICENSE", "THIRD_PARTY.md"):
            self.assertEqual((self.root / "licenses" / name).read_bytes(), (REPO / name).read_bytes())
        self.assertTrue((self.root / "comfyui-rift-frame/LICENSE").read_text(encoding="utf-8").startswith("MIT License"))
        self.assertTrue((self.root / "comfyui-rift-frame/__init__.py").is_file())
        self.assertFalse((self.root / "source/rift_frame/comfyui-rift-frame").exists())

    def test_every_manifest_names_the_same_license(self):
        text = (REPO / "LICENSE").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Functional Source License, Version 1.1, MIT Future License\n"))
        self.assertIn("Copyright 2026 winkidney / SlassGear (https://slassgear.com)", text)
        # GitHub and SPDX tools match the exact official text, so only the copyright line may be ours.
        self.assertIn("to deal in\nthe Software without restriction", text)
        self.assertIn('license = "FSL-1.1-MIT"', (REPO / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((REPO / "desktop/package.json").read_text(encoding="utf-8"))["license"], "FSL-1.1-MIT")

    def test_the_wheel_lists_files_only(self):
        # A pattern that also matches __pycache__ breaks the build in every checkout that has run the tests.
        (REPO / "comfyui-rift-frame/__pycache__").mkdir(exist_ok=True)
        listed = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["data-files"]
        for pattern in (pattern for patterns in listed.values() for pattern in patterns):
            found = list(REPO.glob(pattern))
            self.assertTrue(found, pattern)
            self.assertTrue(all(path.is_file() for path in found), pattern)
        plugin = {path for pattern in listed["share/rift-frame/comfyui-rift-frame"] for path in REPO.glob(pattern)}
        self.assertEqual(plugin, {path for path in (REPO / "comfyui-rift-frame").iterdir() if path.is_file()})


if __name__ == "__main__":
    unittest.main()
