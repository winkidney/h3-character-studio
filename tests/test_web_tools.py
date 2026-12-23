from concurrent.futures import ThreadPoolExecutor, TimeoutError
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
import zipfile

from rift_frame.studio import web_tools
from rift_frame.studio.messages import Notice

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
        return web_tools.WebTool(self.temp / "home", bundled, url=URL, opener=web)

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

    def test_optional_workshop_keeps_the_installed_copy_if_the_zip_cannot_be_read(self):
        web = FakeWeb({})
        tool = self.tool(web, self.bundled("0.2.0"))
        current = tool.current()
        self.assertIsNone(tool.install_from(self.temp / "absent", optional=True))
        folder = self.temp / "broken"
        folder.mkdir()
        data = b"not an archive"
        manifest, _ = package("0.3.0", size=len(data), sha256=hashlib.sha256(data).hexdigest())
        (folder / "studio-manifest.json").write_text(json.dumps(manifest))
        (folder / manifest["zip"]).write_bytes(data)
        with self.assertRaises(Notice) as caught:
            tool.install_from(folder, optional=True)
        self.assertEqual(caught.exception.key, "matting.badManifest")
        self.assertEqual(tool.current(), current)
        self.assertEqual(web.requests, [])

    def test_optional_manifest_must_be_a_regular_file(self):
        folder = self.temp / "not-a-file"
        (folder / "studio-manifest.json").mkdir(parents=True)
        tool = self.tool(FakeWeb({}))
        with self.assertRaisesRegex(Notice, "not a regular file"):
            tool.install_from(folder, optional=True)

    @unittest.skipIf(zipfile.lzma is None, "Python has no LZMA support")
    def test_corrupt_lzma_workshop_is_reported_as_an_invalid_package(self):
        buffer = io.BytesIO()
        name = "index.html"
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_LZMA) as archive:
            archive.writestr(name, "<!doctype html>")
        data = bytearray(buffer.getvalue())
        data[30 + len(name) + 4] = 0xff  # Illegal LZMA filter property in the compressed entry.
        manifest, _ = package("0.3.0", size=len(data), sha256=hashlib.sha256(data).hexdigest())
        tool = self.tool(self.site(manifest, data), self.bundled("0.2.0"))
        with self.assertRaises(Notice) as caught:
            tool.update()
        self.assertEqual(caught.exception.key, "matting.badManifest")
        self.assertEqual(tool.current()["version"], "0.2.0")

    def test_same_version_is_not_downloaded_again_and_recent_checks_are_skipped(self):
        manifest, data = package("0.2.0")
        web = self.site(manifest, data)
        tool = self.tool(web, self.bundled("0.2.0"))
        tool.update()
        self.assertEqual(web.requests, [URL])
        tool.update(max_age=3600)
        self.assertEqual(web.requests, [URL])

    def test_manual_and_automatic_checks_share_one_in_flight_result(self):
        web = self.site(*package("0.3.0"))
        requested, release, joining = threading.Event(), threading.Event(), threading.Event()

        def wait_for_release(request, timeout):
            response = web(request, timeout)
            if request.full_url == URL:
                requested.set()
                self.assertTrue(release.wait(5))
            return response

        tool = self.tool(wait_for_release, self.bundled("0.2.0"))

        def automatic_check():
            joining.set()
            return tool.update(max_age=3600)

        with ThreadPoolExecutor(max_workers=2) as pool:
            manual = pool.submit(tool.update)
            try:
                self.assertTrue(requested.wait(5))
                self.assertTrue(tool.status()["checking"])
                automatic = pool.submit(automatic_check)
                self.assertTrue(joining.wait(5))
                with self.assertRaises(TimeoutError):
                    automatic.result(timeout=0.1)
                self.assertEqual(web.requests, [URL])
            finally:
                release.set()
            self.assertEqual(manual.result(timeout=5)["version"], "0.3.0")
            self.assertEqual(automatic.result(timeout=5)["version"], "0.3.0")
        self.assertFalse(tool.status()["checking"])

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
        tool = web_tools.WebTool(self.temp / "home", url="http://tools.example/m.json", opener=FakeWeb({}))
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

    def test_concurrent_installs_of_one_version_leave_no_staging_folder(self):
        tool = self.tool(FakeWeb({}))
        manifest, data = package("0.2.0")
        real_rmtree, real_unpack, both_started = web_tools.shutil.rmtree, web_tools.unpack, threading.Barrier(2)

        def held_open(path, *args, **kwargs):
            # Windows still holds freshly unpacked files: a delete that ignores errors silently leaves the folder.
            if kwargs.get("ignore_errors") and Path(path).name.startswith(".staging-"):
                return None
            return real_rmtree(path, *args, **kwargs)

        def slow_unpack(data, target):
            time.sleep(0.2)
            real_unpack(data, target)

        def install():
            both_started.wait(timeout=5)
            return tool.install(manifest, data, origin="bundled")

        with mock.patch.object(web_tools.shutil, "rmtree", held_open), \
                mock.patch.object(web_tools, "unpack", slow_unpack), ThreadPoolExecutor(2) as pool:
            targets = [f.result(timeout=10) for f in [pool.submit(install), pool.submit(install)]]
        self.assertEqual(targets[0], targets[1])
        self.assertEqual(sorted(p.name for p in tool.root.iterdir()), ["0.2.0"])

    def test_removing_a_folder_retries_while_its_files_are_held_open(self):
        folder = self.temp / ".staging-held"
        (folder / "assets").mkdir(parents=True)
        (folder / "assets/app.js").write_text("x")
        real_rmtree, calls = web_tools.shutil.rmtree, []

        def held_twice(path, *args, **kwargs):
            calls.append(path)
            if len(calls) <= 2:
                raise PermissionError("file in use")
            return real_rmtree(path, *args, **kwargs)

        with mock.patch.object(web_tools.shutil, "rmtree", held_twice), mock.patch.object(web_tools.time, "sleep"):
            self.assertTrue(web_tools.remove_tree(folder))
        self.assertEqual(len(calls), 3)
        self.assertFalse(folder.exists())

    def test_old_staging_leftovers_are_cleared_and_recent_ones_kept(self):
        tool = self.tool(FakeWeb({}))
        old, recent = tool.root / ".staging-old", tool.root / ".staging-recent"
        for folder in (old, recent):
            (folder / "assets").mkdir(parents=True)
            (folder / "assets/app.js").write_text("x")
        stale = time.time() - web_tools.STALE_STAGING - 60
        os.utime(old, (stale, stale))
        tool.install(*package("0.2.0"), origin="bundled")
        self.assertEqual(sorted(p.name for p in tool.root.iterdir()), [".staging-recent", "0.2.0"])

    def test_each_tool_has_its_own_folder_manifest_and_protocol(self):
        manifest, data = package("0.1.0", schema="h3studio.cadence-tool", protocol="h3studio.cadence/1", zip="cadence-web-0.1.0.zip")
        editor = web_tools.WebTool(self.temp / "home", kind=web_tools.CADENCE, url=URL, opener=self.site(manifest, data))
        editor.update()
        self.assertEqual(Path(editor.current()["path"]), self.temp / "home/tools/cadence/0.1.0")
        self.assertIsNone(self.tool(FakeWeb({})).current())
        with self.assertRaises(Notice) as caught:
            self.tool(self.site(manifest, data)).update()
        self.assertEqual(caught.exception.key, "matting.badManifest")
        self.assertEqual(web_tools.WebTool(self.temp, kind=web_tools.CADENCE).url, "https://slassgear.com/apps/cadence/studio-manifest.json")

    def test_version_order_is_numeric(self):
        self.assertGreater(web_tools.version_key("0.10.0"), web_tools.version_key("0.9.9"))
        with self.assertRaises(ValueError):
            web_tools.version_key("1.0")


if __name__ == "__main__":
    unittest.main()
