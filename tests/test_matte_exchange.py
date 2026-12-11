import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import numpy as np
from PIL import Image

from h3_character_studio.studio import pixels, project
from h3_character_studio.studio.messages import Notice
from h3_character_studio.studio.worker import Studio


class MatteExchangeTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="Studio 摳圖 ")
        self.addCleanup(t.cleanup)
        self.temp = Path(t.name)
        self.studio = Studio(self.temp / "home", self.temp / "missing-sample")
        self.addCleanup(self.studio.close)
        root = self.temp / "project"
        root.mkdir()
        self.p = self.studio.open(root, create=True, name="Matte")
        files = []
        for i in range(3):
            image = Image.new("RGB", (256, 256), (0, 255, 0))
            image.paste((110, 30 + i * 9, 10), (60 + i, 20, 160, 198))
            path = self.temp / f"raw-{i}.png"
            image.save(path)
            files.append(path)
        id = project.uid()
        # ingest() only checks alpha for RGBA clips; relabel the record as an opaque ToonOut take afterwards.
        record = pixels.ingest(root, self.p.owned("assets", id), [self.rgba(f) for f in files], label="Walk",
                               direction="E", mode="rgba", durations=["1/12", "1/24", "1/8"],
                               provenance={"provider": "imported-png", "loop": False})
        record = dict(record, mode="toonout")
        self.source = self.p.put("source", record, id)
        self.out = self.temp / "out"
        self.out.mkdir()

    def rgba(self, path):
        target = path.with_name(path.stem + "-a.png")
        Image.open(path).convert("RGBA").save(target)
        return target

    def call(self, method, **args):
        return self.studio.dispatch(method, {"project": self.p.get("id"), **args})

    def matted(self, folder, *, count=3, size=(256, 256), alpha=True, with_info=True):
        """Simulate the matting tool: read the exported ZIP, key out green, write its own ZIP format."""
        exported = Path(self.call("source.matte_export", source=self.source["id"], folder=str(self.out))["zip"])
        result = folder / "matted.zip"
        with zipfile.ZipFile(exported) as raw, zipfile.ZipFile(result, "w") as out:
            manifest = json.loads(raw.read("animation.json"))
            frames = []
            for i in range(count):
                row = manifest["frames"][i % len(manifest["frames"])]
                image = Image.open(raw.open(row["path"])).convert("RGBA").resize(size)
                if alpha:
                    pixels_ = np.array(image)
                    pixels_[..., 3] = np.where((pixels_[..., :3] == (0, 255, 0)).all(-1), 0, 255)
                    image = Image.fromarray(pixels_)
                name = f"frames/frame_{i + 1:03d}.png"
                with out.open(name, "w") as handle:
                    image.save(handle, "PNG")
                frames.append(dict(path=name, duration_ms=row["duration_ms"]))
            out.writestr("animation.json", json.dumps(dict(version=1, size=list(size), loop=manifest["loop"], frames=frames)))
            if with_info:
                out.writestr("h3studio.json", raw.read("h3studio.json"))
        return result

    def test_export_writes_tool_format_with_exact_timing(self):
        path = Path(self.call("source.matte_export", source=self.source["id"], folder=str(self.out))["zip"])
        self.assertEqual(path.parent, self.out.resolve())
        self.assertFalse(list(self.out.glob("*.part")))
        with zipfile.ZipFile(path) as bundle:
            manifest = json.loads(bundle.read("animation.json"))
            info = json.loads(bundle.read("h3studio.json"))
            self.assertEqual([row["duration_ms"] for row in manifest["frames"]], [83, 42, 125])
            self.assertEqual(manifest["size"], [256, 256])
            self.assertIs(manifest["loop"], False)
            self.assertEqual(info["source"], self.source["id"])
            self.assertEqual(len(bundle.read("frames/00000.png")) > 0, True)

    def test_import_creates_derived_version_in_the_same_branch(self):
        result = self.call("source.matte_import", source=self.source["id"], path=str(self.matted(self.temp)),
                           tool={"name": "matting-web", "version": "1.2.0"})
        derived = self.p.artifact(result["source"], "source")
        origin = derived["provenance"]
        self.assertEqual(derived["mode"], "rgba")
        self.assertEqual(origin["provider"], "external-matte")
        self.assertEqual(origin["derived_from"], self.source["id"])
        self.assertEqual(origin["tool"], {"name": "matting-web", "version": "1.2.0"})
        self.assertEqual(origin["branch"], self.source["id"])
        self.assertIs(origin["loop"], False)
        self.assertEqual([f["duration"] for f in derived["frames"]], [f["duration"] for f in self.source["frames"]])
        self.assertEqual(derived["direction"], "E")
        # Same take group: the import is a newer version of the original clip.
        self.assertEqual(project.Project.version_scope("source", derived), project.Project.version_scope("source", self.source))
        corner = Image.open(self.p.root / derived["frames"][0]["path"]).getpixel((0, 0))
        self.assertEqual(corner[3], 0)
        render = pixels.process(self.p.root, self.p.owned("runs", project.uid()), derived, {})
        self.assertTrue(render["variants"])

    def test_import_removes_unkeyed_strips_at_frame_edges(self):
        zipped = self.matted(self.temp)
        folder = self.temp / "residue"
        with zipfile.ZipFile(zipped) as bundle:
            bundle.extractall(folder)
        frame = folder / "frames" / "frame_002.png"
        image = np.array(Image.open(frame))
        image[200:256, 0:4] = (0, 200, 0, 255)  # a leftover green strip on the left border
        Image.fromarray(image).save(frame)
        result = self.call("source.matte_import", source=self.source["id"], path=str(folder))
        derived = self.p.artifact(result["source"], "source")
        self.assertEqual(derived["provenance"]["cleaned_edge_frames"], [1])
        cleaned = np.array(Image.open(self.p.root / derived["frames"][1]["path"]))
        self.assertFalse(cleaned[200:256, 0:4, 3].any())
        self.assertTrue(cleaned[100, 100, 3])
        render = pixels.process(self.p.root, self.p.owned("runs", project.uid()), derived, {})
        self.assertTrue(render["variants"])

    def test_import_folder_without_manifest_uses_natural_order(self):
        folder = self.temp / "loose"
        with zipfile.ZipFile(self.matted(self.temp, with_info=False)) as bundle:
            bundle.extractall(folder)
        (folder / "animation.json").unlink()
        for path in (folder / "frames").iterdir():
            path.rename(path.with_name(path.name.replace("frame_00", "f")))
        result = self.call("source.matte_import", source=self.source["id"], path=str(folder))
        derived = self.p.artifact(result["source"], "source")
        self.assertEqual(derived["provenance"]["tool"], {"name": "external"})
        self.assertEqual(len(derived["frames"]), 3)

    def test_rejects_mismatched_results(self):
        cases = [("matte.countMismatch", dict(count=2)), ("matte.sizeMismatch", dict(size=(128, 128))),
                 ("matte.noTransparency", dict(alpha=False))]
        for key, options in cases:
            with self.subTest(key), tempfile.TemporaryDirectory(dir=self.temp) as work:
                with self.assertRaises(Notice) as caught:
                    self.call("source.matte_import", source=self.source["id"], path=str(self.matted(Path(work), **options)))
                self.assertEqual(caught.exception.key, key)
        self.assertEqual(len(self.p.items("source")), 1)

    def test_rejects_unsafe_or_foreign_zips(self):
        unsafe = self.temp / "unsafe.zip"
        with zipfile.ZipFile(unsafe, "w") as bundle:
            bundle.writestr("../escape.png", b"x")
        with self.assertRaises(Notice) as caught:
            self.call("source.matte_import", source=self.source["id"], path=str(unsafe))
        self.assertEqual(caught.exception.key, "matte.unsupported")
        foreign = self.matted(self.temp)
        with zipfile.ZipFile(foreign) as bundle:
            info = json.loads(bundle.read("h3studio.json"))
        rewritten = self.temp / "foreign.zip"
        with zipfile.ZipFile(foreign) as src, zipfile.ZipFile(rewritten, "w") as out:
            for item in src.infolist():
                data = src.read(item)
                if item.filename == "h3studio.json":
                    data = json.dumps(dict(info, source="someone-else")).encode()
                out.writestr(item, data)
        with self.assertRaises(Notice) as caught:
            self.call("source.matte_import", source=self.source["id"], path=str(rewritten))
        self.assertEqual(caught.exception.key, "matte.otherSource")


if __name__ == "__main__":
    unittest.main()
