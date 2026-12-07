import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from h3_character_studio.studio import matting_tool
from h3_character_studio.studio.messages import Notice

URL = "https://tools.example/apps/matting/studio-manifest.json"


def package(version, files=None, **override):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        for name, data in (files or {"index.html": b"<!doctype html>", "assets/app.js": b"1"}).items():
            bundle.writestr(name, data)
    data = buffer.getvalue()
    manifest = dict(schema="h3studio.matting-tool", schema_version=1, name="chroma-key-workbench-web", version=version,
                    protocol="h3studio.matting/1", entry="index.html", zip=f"matting-web-{version}.zip",
                    size=len(data), sha256=hashlib.sha256(data).hexdigest())
    manifest.update(override)
    return manifest, data


class FakeWeb:
    def __init__(self, files):
        self.files, self.requests = files, []

    def __call__(self, request, timeout):
        self.requests.append(request.full_url)
        if request.full_url not in self.files:
            raise OSError("unreachable")
        return io.BytesIO(self.files[request.full_url])


class MattingToolTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(prefix="Studio 工坊 ")
        self.addCleanup(t.cleanup)
        self.temp = Path(t.name)

    def site(self, manifest, data):
        return FakeWeb({URL: json.dumps(manifest).encode(), URL.rsplit("/", 1)[0] + "/" + manifest["zip"]: data})

    def tool(self, web, bundled=None):
        return matting_tool.MattingTool(self.temp / "home", bundled, url=URL, opener=web)

    def bundled(self, version):
        folder = self.temp / f"bundled-{version}"
        folder.mkdir()
        manifest, data = package(version)
        (folder / "studio-manifest.json").write_text(json.dumps(manifest))
        (folder / manifest["zip"]).write_bytes(data)
        return folder

    def test_bundled_copy_is_installed_on_first_use_without_network(self):
        web = FakeWeb({})
        tool = self.tool(web, self.bundled("0.2.0"))
        current = tool.current()
        self.assertEqual((current["version"], current["origin"]), ("0.2.0", "bundled"))
        self.assertTrue((Path(current["path"]) / "assets/app.js").is_file())
        self.assertEqual(web.requests, [])
        self.assertEqual(tool.status()["version"], "0.2.0")

    def test_update_installs_newer_and_keeps_the_offline_copy(self):
        tool = self.tool(self.site(*package("0.3.0")), self.bundled("0.2.0"))
        self.assertEqual(tool.update()["version"], "0.3.0")
        self.assertEqual([row["version"] for row in tool.installed()], ["0.3.0", "0.2.0"])
        self.assertEqual(tool.current()["origin"], "online")
        # Offline later: the check fails, the newest verified copy still opens.
        tool.opener = FakeWeb({})
        with self.assertRaises(Notice) as caught:
            tool.update()
        self.assertEqual(caught.exception.key, "matting.offline")
        self.assertEqual(tool.status()["error"], "matting.offline")
        self.assertEqual(tool.current()["version"], "0.3.0")

    def test_same_version_is_not_downloaded_again_and_recent_checks_are_skipped(self):
        manifest, data = package("0.2.0")
        web = self.site(manifest, data)
        tool = self.tool(web, self.bundled("0.2.0"))
        tool.update()
        self.assertEqual(web.requests, [URL])
        tool.update(max_age=3600)
        self.assertEqual(web.requests, [URL])

    def test_rejects_bad_checksum_protocol_and_plain_http(self):
        manifest, data = package("0.3.0")
        tool = self.tool(self.site(dict(manifest, sha256="0" * 64), data))
        with self.assertRaises(Notice) as caught:
            tool.update()
        self.assertEqual(caught.exception.key, "matting.checksum")
        tool = self.tool(self.site(*package("0.3.0", protocol="h3studio.matting/2")))
        with self.assertRaises(Notice) as caught:
            tool.update()
        self.assertEqual(caught.exception.key, "matting.protocol")
        tool = matting_tool.MattingTool(self.temp / "home", url="http://tools.example/m.json", opener=FakeWeb({}))
        with self.assertRaises(Notice):
            tool.update()
        self.assertEqual(tool.installed(), [])

    def test_unsafe_zip_paths_and_incomplete_folders_are_never_used(self):
        tool = self.tool(self.site(*package("0.3.0", {"index.html": b"x", "../escape.js": b"x"})))
        with self.assertRaises(Notice):
            tool.update()
        self.assertFalse((self.temp / "home/tools/escape.js").exists())
        stray = self.temp / "home/tools/matting/9.9.9"
        stray.mkdir(parents=True)
        (stray / "index.html").write_text("x")
        self.assertIsNone(tool.current())
        self.assertFalse(any(p.name.startswith(".staging-") for p in (self.temp / "home/tools/matting").iterdir()))

    def test_version_order_is_numeric(self):
        self.assertGreater(matting_tool.version_key("0.10.0"), matting_tool.version_key("0.9.9"))
        with self.assertRaises(ValueError):
            matting_tool.version_key("1.0")


if __name__ == "__main__":
    unittest.main()
