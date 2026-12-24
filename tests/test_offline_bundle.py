import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest import mock

from rift_frame import core, workflow
from rift_frame.studio import bundle, install
from rift_frame.studio.messages import Notice


def rows():
    def row(ident, subdir, data):
        return dict(id=ident, subdir=subdir, file=f"{subdir}/{ident}.bin", repo="a/b", revision="rev",
                    size=len(data), sha256=hashlib.sha256(data).hexdigest())
    return [row("dit", "diffusion_models", b"dit weights"), row("vae", "vae", b"vae weights!")]


CONTENT = {"dit": b"dit weights", "vae": b"vae weights!"}


class BundleTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="Studio 離線包 ")
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        patcher = mock.patch.object(install.setup, "models", side_effect=rows)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.app = self.root / "app"
        self.models = install.Models(self.app)
        self.target = self.root / "weights"
        self.target.mkdir()
        self.models.select(self.target)
        self.events = []

    def make(self, ids=("dit", "vae"), runtime=None, data=None):
        folder = self.root / "bundle"
        folder.mkdir(exist_ok=True)
        entries = []
        for row in rows():
            if row["id"] not in ids:
                continue
            relative = bundle.model_entry(row)
            path = folder / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((data or CONTENT)[row["id"]])
            entries.append(dict(id=row["id"], path=relative, size=row["size"], sha256=row["sha256"]))
        info = dict(schema=bundle.SCHEMA, schema_version=1, release=install.RELEASE, models=entries, runtime=runtime)
        path = folder / (bundle.bundle_name() + ".json")
        core.write_json(path, info)
        return path

    def runtime_parts(self, folder, count=2):
        stub = self.root / "stage"
        paths = [install.interpreter(stub), stub / "sources/comfy/main.py",
                 stub / "sources/birefnet/birefnet/models/birefnet.py"]
        for p in paths:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"fixture" * 4000)
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz", compresslevel=0) as tar:
            for p in paths:
                tar.add(p, p.relative_to(stub).as_posix())
        data = buffer.getvalue()
        name = install.runtime_name()
        size = -(-len(data) // count)
        parts = []
        for i in range(count):
            chunk = data[i * size:(i + 1) * size]
            part = folder / f"{name}.tar.gz.part{i + 1:02d}"
            part.write_bytes(chunk)
            parts.append(dict(name=part.name, size=len(chunk), sha256=hashlib.sha256(chunk).hexdigest()))
        meta = dict(schema_version=1, release=install.RELEASE, platform=install.platform_id(),
                    comfy=workflow.COMFY_REVISION, birefnet=workflow.NODE_REVISION, parts=parts)
        manifest = folder / f"{name}.json"
        core.write_json(manifest, meta)
        return manifest

    def test_copy_imports_missing_weights_and_keeps_existing_files(self):
        (self.target / "vae").mkdir()
        (self.target / "vae/vae.bin").write_bytes(b"local variant")
        path = self.make()
        report = bundle.Bundle(path).inspect(self.models, install.RuntimePack(self.app))
        self.assertTrue(report["ready"])
        self.assertEqual(report["copy_bytes"], len(CONTENT["dit"]))
        self.assertEqual([row["present"] for row in report["models"]], [False, True])
        result = bundle.Bundle(path).install(self.models, install.RuntimePack(self.app), self.events.append)
        self.assertTrue(result["models"]["ready"])
        self.assertEqual((self.target / "diffusion_models/dit.bin").read_bytes(), CONTENT["dit"])
        self.assertEqual((self.target / "vae/vae.bin").read_bytes(), b"local variant")
        last = self.events[-1]
        self.assertEqual((last["bytes_done"], last["bytes_total"]), (len(CONTENT["dit"]), len(CONTENT["dit"])))

    def test_copy_preflight_uses_the_install_space_limit_and_allows_zero_bytes(self):
        resource, pack = bundle.Bundle(self.make()), install.RuntimePack(self.app)
        required = len(b"dit weightsvae weights!") + 64 * 1024**2
        with mock.patch.object(install, "free_space", return_value=required - 1):
            report = resource.inspect(self.models, pack)
            self.assertEqual(report["copy_required_bytes"], required)
            self.assertLess(report["free_bytes"], report["copy_required_bytes"])
            with self.assertRaises(Notice) as caught:
                resource.install(self.models, pack, self.events.append)
            self.assertEqual(caught.exception.key, "setup.noSpace")
        self.assertEqual(list(self.target.iterdir()), [])
        with mock.patch.object(install, "free_space", return_value=required):
            self.assertTrue(resource.install(self.models, pack, self.events.append)["models"]["ready"])
        with mock.patch.object(install, "free_space", return_value=0):
            self.assertEqual(resource.inspect(self.models, pack)["copy_required_bytes"], 0)
            self.assertTrue(resource.install(self.models, pack, self.events.append)["models"]["ready"])
            self.assertTrue(resource.install(self.models, pack, self.events.append, mode="reference")["models"]["ready"])

    def test_damaged_weight_is_not_installed(self):
        path = self.make(data={"dit": b"dit weightz", "vae": CONTENT["vae"]})
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            bundle.Bundle(path).install(self.models, install.RuntimePack(self.app), self.events.append)
        self.assertFalse((self.target / "diffusion_models/dit.bin").exists())
        self.assertFalse((self.target / "diffusion_models/dit.bin.part").exists())

    def test_copy_does_not_write_to_a_folder_that_changed_since_review(self):
        resource, pack = bundle.Bundle(self.make()), install.RuntimePack(self.app)
        review = resource.inspect(self.models, pack)
        replacement = self.root / "different volume"
        replacement.mkdir()
        self.models.select(replacement)
        with self.assertRaises(Notice) as caught:
            resource.install(self.models, pack, self.events.append, expected_target=review["target_root"])
        self.assertEqual(caught.exception.key, "bundle.targetChanged")
        self.assertEqual(list(replacement.iterdir()), [])

    def test_reference_uses_bundle_folder_after_hashing_it(self):
        path = self.make()
        resource, pack = bundle.Bundle(path), install.RuntimePack(self.app)
        self.assertFalse(resource.inspect(self.models, pack)["reference_active"])
        resource.install(self.models, pack, self.events.append, mode="reference")
        summary = self.models.inspect()
        self.assertTrue(summary["ready"])
        self.assertEqual(Path(summary["root"]), (path.parent / "models").resolve())
        self.assertTrue(resource.inspect(self.models, pack)["reference_active"])
        self.assertEqual(list(self.target.iterdir()), [])

    def test_reference_needs_every_weight(self):
        path = self.make(ids=("dit",))
        self.assertFalse(bundle.Bundle(path).inspect(self.models, install.RuntimePack(self.app))["can_reference"])
        with self.assertRaises(Notice) as caught:
            bundle.Bundle(path).install(self.models, install.RuntimePack(self.app), self.events.append, mode="reference")
        self.assertEqual(caught.exception.key, "bundle.referenceIncomplete")

    def test_bundle_cannot_bring_other_weights(self):
        path = self.make()
        info = json.loads(path.read_text())
        info["models"][0]["sha256"] = "0" * 64
        path.write_text(json.dumps(info))
        with self.assertRaises(Notice) as caught:
            bundle.Bundle(path)
        self.assertEqual(caught.exception.key, "bundle.modelMismatch")
        info["models"][0]["path"] = "../outside.bin"
        path.write_text(json.dumps(info))
        with self.assertRaises(Notice):
            bundle.Bundle(path)

    def test_missing_file_is_reported_before_import(self):
        path = self.make()
        (path.parent / bundle.model_entry(rows()[1])).unlink()
        report = bundle.Bundle(path).inspect(self.models, install.RuntimePack(self.app))
        self.assertFalse(report["ready"])
        self.assertEqual(report["models"][1]["issue"]["key"], "bundle.fileMissing")

    def test_runtime_and_weights_from_one_file(self):
        folder = self.root / "bundle"
        folder.mkdir()
        manifest = self.runtime_parts(folder)
        path = self.make(runtime={"manifest": manifest.name})
        pack = install.RuntimePack(self.app, core.digest(manifest))
        with mock.patch.object(install.urllib.request, "urlopen", side_effect=AssertionError("unexpected download")):
            result = bundle.Bundle(path).install(self.models, pack, self.events.append)
        self.assertTrue(result["runtime"])
        self.assertTrue(result["models"]["ready"])
        self.assertEqual({event["steps"] for event in self.events}, {2})
        self.assertTrue(all(part.exists() for part in folder.glob("*.part*")), "offline parts stay with the user")

    def test_runtime_pin_mismatch_blocks_before_copying(self):
        folder = self.root / "bundle"
        folder.mkdir()
        manifest = self.runtime_parts(folder)
        path = self.make(runtime={"manifest": manifest.name})
        pack = install.RuntimePack(self.app, "0" * 64)
        report = bundle.Bundle(path).inspect(self.models, pack)
        self.assertEqual(report["runtime"]["issue"]["key"], "bundle.runtimeMismatch")
        with self.assertRaises(Notice):
            bundle.Bundle(path).install(self.models, pack, self.events.append)
        self.assertFalse((self.target / "diffusion_models").exists())

    def test_source_checkout_skips_runtime_part(self):
        folder = self.root / "bundle"
        folder.mkdir()
        manifest = self.runtime_parts(folder)
        path = self.make(runtime={"manifest": manifest.name})
        report = bundle.Bundle(path).inspect(self.models, install.RuntimePack(self.app))
        self.assertTrue(report["runtime"]["skipped"])
        self.assertTrue(report["ready"])

    def test_damaged_runtime_part_is_named_and_leaves_the_selected_folder_unchanged(self):
        folder = self.root / "bundle"
        folder.mkdir()
        manifest = self.runtime_parts(folder, count=3)
        path = self.make(runtime={"manifest": manifest.name})
        second = folder / f"{install.runtime_name()}.tar.gz.part02"
        data = bytearray(second.read_bytes())
        data[10] ^= 0xFF
        second.write_bytes(bytes(data))
        pack = install.RuntimePack(self.app, core.digest(manifest))
        with self.assertRaisesRegex(ValueError, "part02"):
            bundle.Bundle(path).install(self.models, pack, self.events.append, mode="reference")
        self.assertFalse(pack.root.exists())
        self.assertEqual(Path(self.models.inspect()["root"]), self.target.resolve())

    def test_cancel_stops_copy_and_removes_partial(self):
        path = self.make()
        with self.assertRaises(InterruptedError):
            bundle.Bundle(path).install(self.models, install.RuntimePack(self.app), self.events.append,
                                        cancelled=lambda: True)
        self.assertEqual(list((self.target).rglob("*.part")), [])

    def test_only_rift_frame_offline_bundles_are_accepted(self):
        path = self.make()
        self.assertTrue(path.name.startswith("rift-frame-offline-"))
        self.assertTrue(bundle.Bundle(path).inspect(self.models, install.RuntimePack(self.app))["ready"])
        old = json.loads(path.read_text(encoding="utf-8"))
        old["schema"] = "h3-offline-bundle"
        core.write_json(path, old)
        with self.assertRaises(Notice) as caught:
            bundle.Bundle(path)
        self.assertEqual(caught.exception.key, "bundle.invalid")


class CliTests(unittest.TestCase):
    def test_rift_frame_is_the_only_command(self):
        from rift_frame import cli
        self.assertEqual(cli.parser().prog, "rift-frame")
        pyproject = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
        scripts = pyproject.split("[project.scripts]")[1].split("[")[0]
        self.assertEqual(scripts.strip(), 'rift-frame = "rift_frame.cli:main"')


class SourceTests(unittest.TestCase):
    def test_mirrors_must_be_plain_https(self):
        with tempfile.TemporaryDirectory() as home:
            sources = install.Sources(home)
            self.assertEqual([url.split("/")[2] for url in sources.runtime()],
                             ["edgeone.gh-proxy.com", "hk.gh-proxy.com", "github.com"])
            self.assertEqual([url.split("/")[2] for url in sources.models()], ["modelscope.cn", "hf-mirror.com", "huggingface.co"])
            sources.set("https://hf-mirror.com/", "https://mirror.example/releases")
            self.assertEqual(sources.models(), ("https://hf-mirror.com",))
            self.assertEqual(sources.runtime(), ("https://mirror.example/releases/",))
            for bad in ("http://hf-mirror.com", "https://user:pw@hf-mirror.com", "https://x.test/?a=1", "file:///tmp"):
                with self.assertRaises(ValueError):
                    sources.set(bad, None)
            sources.set(None, None)
            self.assertFalse(Path(home, "download-sources.json").exists())

    def test_the_old_modelscope_preset_becomes_automatic_but_a_new_custom_address_stays_exclusive(self):
        with tempfile.TemporaryDirectory() as home:
            sources = install.Sources(home)
            core.write_json(sources.path, {"models": install.MODELSCOPE, "runtime": "https://mirror.example/"})
            self.assertEqual(sources.models(), install.MODEL_SOURCES)
            self.assertEqual(sources.runtime(), ("https://mirror.example/",))
            core.write_json(sources.path, {"models": "https://other.example", "runtime": None})
            self.assertEqual(sources.models(), ("https://other.example",))
            sources.set(install.MODELSCOPE)
            self.assertEqual(sources.models(), (install.MODELSCOPE,))

    def test_meter_reports_rate_steps_and_percent(self):
        events = []
        meter = install.Meter(events.append, "progress.copyBundle", 200, step=2, steps=3, values={"file": "a"})
        meter.add(100)
        meter.send(force=True)
        self.assertEqual(events[-1]["values"], {"file": "a", "percent": 50})
        self.assertEqual((events[-1]["step"], events[-1]["steps"]), (2, 3))


if __name__ == "__main__":
    unittest.main()
