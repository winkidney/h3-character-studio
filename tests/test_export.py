import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from PIL import Image

from h3_character_studio import core
from h3_character_studio.studio import pixels, project
from h3_character_studio.studio.messages import Notice
from h3_character_studio.studio.worker import Studio


class ExportTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="Studio 匯出 ")
        self.addCleanup(t.cleanup)
        self.temp = Path(t.name)
        self.studio = Studio(self.temp / "home", self.temp / "missing-sample")
        self.addCleanup(self.studio.close)
        root = self.temp / "project"
        root.mkdir()
        self.p = self.studio.open(root, create=True, name="青绿 Courier")
        files = []
        for i in range(3):
            image = Image.new("RGBA", (256, 256))
            image.paste((110, 30 + i * 9, 10, 255), (60 + i, 20, 160, 198))
            path = self.temp / f"{i}.png"
            image.save(path)
            files.append(path)
        self.renders = []
        for _ in range(2):  # two takes with the same label and direction
            id = project.uid()
            source = self.p.put("source", pixels.ingest(root, self.p.owned("assets", id), files, label="Walk",
                                direction="S", mode="rgba", durations=["1/12", "1/24", "1/8"],
                                provenance={"provider": "imported-png"}), id)
            self.renders.append(self.p.put("render", pixels.process(root, self.p.owned("runs", project.uid()), source, {})))
        self.out = self.temp / "out"
        self.out.mkdir()

    def export(self, **kw):
        return self.studio.dispatch("sprites.export", {"project": self.p.get("id"), "folder": str(self.out),
                                                       "ids": [r["id"] for r in self.renders], **kw})

    def test_all_formats_with_metadata_checksums_and_readable_folders(self):
        result = self.export(sizes=[128, 256])
        target = Path(result["folder"])
        character = json.loads((target / "character.json").read_text(encoding="utf-8"))
        folders = [clip["folder"] for clip in character["clips"]]
        self.assertEqual(folders[0], "Walk-S")
        self.assertTrue(folders[1].startswith("Walk-S-") and folders[1] != folders[0])
        variant = character["clips"][0]["variants"][1]
        self.assertEqual(variant["size"], 256)
        self.assertEqual(variant["durations_ms"], [83, 42, 125])
        for key in ("atlas", "preview", "manifest"):
            self.assertTrue((target / variant[key]).is_file(), key)
        self.assertEqual(len(variant["frames"]), 3)
        meta = json.loads((target / character["clips"][0]["metadata"]).read_text(encoding="utf-8"))
        self.assertEqual(meta["schema"], "h3-studio-clip-metadata")
        self.assertEqual(meta["matting"]["method"], "already-transparent")
        self.assertEqual(meta["source"]["provider"], "imported-png")
        self.assertEqual(meta["clip"]["frame_count"], 3)
        sums = dict(reversed(line.split("  ", 1)) for line in (target / "SHA256SUMS.txt").read_text().splitlines())
        for path, digest in sums.items():
            self.assertEqual(core.digest(target / path), digest, path)
        self.assertIn("Walk-S/metadata.json", sums)
        self.assertIsNone(result["zip"])
        self.assertEqual(list(self.out.glob(".*staging")), [])

    def test_webp_only_zip_without_metadata(self):
        result = self.export(sizes=[128], formats=["webp"], zip=True, metadata=False)
        target = Path(result["folder"])
        self.assertEqual(sorted(p.name for p in (target / "Walk-S/128").iterdir()), ["animation.json", "preview.webp"])
        self.assertFalse((target / "Walk-S/metadata.json").exists())
        with zipfile.ZipFile(result["zip"]) as bundle:
            names = bundle.namelist()
        self.assertIn(f"{target.name}/character.json", names)
        self.assertIn(f"{target.name}/Walk-S/128/preview.webp", names)
        self.assertFalse(any(name.endswith(".png") for name in names))

    def test_unknown_format_is_refused_before_writing(self):
        with self.assertRaisesRegex(ValueError, "PNG frames"):
            self.export(formats=["gif"])
        self.assertEqual(list(self.out.iterdir()), [])

    def test_64_variant_exports_with_its_own_grid_and_timing(self):
        source = self.p.artifact(self.renders[0]["source"], "source")
        render = pixels.process(self.p.root, self.p.owned("runs", project.uid()), source, {"sizes": [64]})
        self.renders = [self.p.put("render", render)]
        result = self.export(sizes=[64], zip=True)
        target = Path(result["folder"])
        [clip] = json.loads((target / "character.json").read_text(encoding="utf-8"))["clips"]
        [variant] = clip["variants"]
        self.assertEqual((variant["size"], variant["pivot"], variant["durations_ms"]), (64, [32, 60], [83, 42, 125]))
        with Image.open(target / variant["preview"]) as preview:
            self.assertEqual(preview.size, (64, 64))
        with zipfile.ZipFile(result["zip"]) as bundle:
            self.assertIsNone(bundle.testzip())

    def test_requesting_64_from_an_old_render_is_not_silently_ignored(self):
        with self.assertRaises(Notice) as raised:
            self.export(sizes=[64, 128])
        self.assertEqual((raised.exception.key, raised.exception.values), ("error.exportNeedsSize", {"size": 64, "label": "Walk · S"}))
        self.assertEqual(list(self.out.iterdir()), [])

    def test_a_size_only_some_versions_have_stops_the_export(self):
        source = self.p.artifact(self.renders[0]["source"], "source")
        small = self.p.put("render", pixels.process(self.p.root, self.p.owned("runs", project.uid()), source, {"sizes": [64]}))
        self.renders.append(small)
        with self.assertRaises(Notice) as raised:
            self.export(sizes=[128])
        self.assertEqual(raised.exception.values, {"size": 128, "label": "Walk · S"})
        self.assertEqual(list(self.out.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
