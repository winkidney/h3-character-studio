import http.client
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import urllib.error
from unittest.mock import patch

from h3_character_studio.studio import updates


def record(version="0.7.1", notes="0.7.1 fixes", **extra):
    return {"schema": "h3studio.release", "schema_version": 1, "version": version, "notes": notes, **extra}


class Site:
    def __init__(self, body):
        self.body, self.requests = body, []

    def __call__(self, request, timeout):
        self.requests.append((request, timeout))
        if isinstance(self.body, Exception):
            raise self.body
        data = self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()
        return io.BytesIO(data)


class UpdateCheckTest(unittest.TestCase):
    def check(self, body, current="0.7.0", url=updates.UPDATE_URL, **kwargs):
        site = Site(body)
        return updates.UpdateCheck(url=url, current=current, opener=site).check(**kwargs), site

    def test_newer_release_carries_its_notes(self):
        result, site = self.check(record())
        self.assertEqual({k: result[k] for k in ("current", "latest", "notes", "newer", "error")},
                         {"current": "0.7.0", "latest": "0.7.1", "notes": "0.7.1 fixes", "newer": True, "error": None})
        [(request, timeout)] = site.requests
        self.assertEqual((request.full_url, request.get_method(), timeout), (updates.UPDATE_URL, "GET", updates.DEADLINE))
        self.assertEqual(request.get_header("User-agent"), "H3CharacterStudio")

    def test_same_or_older_release_is_not_offered(self):
        for version in ("0.7.0", "0.6.9", "0.10.0"):
            with self.subTest(version=version):
                result, _ = self.check(record(version), current="0.10.0")
                self.assertFalse(result["newer"])
                self.assertEqual(result["notes"], "")
        # Versions compare as numbers, not text.
        self.assertTrue(self.check(record("0.10.0"), current="0.9.3")[0]["newer"])

    def test_unusable_records_are_reported_as_invalid(self):
        for body in (record(schema="other"), record(schema_version=2), record("0.7"), record("v0.7.1"),
                     record(notes=7), record(notes="x" * 601), b"not json", b"x" * (16 * 1024 + 1), []):
            with self.subTest(body=str(body)[:40]):
                result, _ = self.check(body)
                self.assertEqual((result["newer"], result["latest"], result["error"]), (False, None, "update.invalid"))

    def test_offline_and_plain_http_never_raise(self):
        for error, key in ((OSError("no route"), "update.offline"),
                           (http.client.IncompleteRead(b"{"), "update.offline"),
                           (urllib.error.HTTPError(updates.UPDATE_URL, 404, "Not Found", {}, None), "update.unavailable"),
                           (RecursionError("deep"), "update.invalid")):
            with self.subTest(error=type(error).__name__):
                result, _ = self.check(error)
                self.assertEqual((result["newer"], result["error"]), (False, key))
        result, site = self.check(record(), url="http://slassgear.com/latest.json")
        self.assertEqual((result["error"], site.requests), ("update.invalid", []))

    def test_a_stalled_network_ends_at_the_deadline(self):
        def stall(request, timeout):
            time.sleep(2)
            return io.BytesIO(json.dumps(record()).encode())
        started = time.monotonic()
        result = updates.UpdateCheck(current="0.7.0", opener=stall, deadline=0.2).check()
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(result["error"], "update.offline")

    def test_good_answers_survive_a_restart_and_failures_do_not(self):
        with TemporaryDirectory() as home:
            site = Site(record())
            updates.UpdateCheck(home, current="0.7.0", opener=site).check(max_age=3600)
            # After an upgrade to the advertised release the saved answer no longer counts as newer.
            again = updates.UpdateCheck(home, current="0.7.1", opener=site).check(max_age=3600)
            self.assertEqual((len(site.requests), again["latest"], again["newer"], again["notes"]), (1, "0.7.1", False, ""))
            self.assertTrue(updates.UpdateCheck(home, current="0.7.0", opener=site).check(max_age=3600)["newer"])
            self.assertEqual(len(site.requests), 1)
            site.body = OSError("offline")
            self.assertEqual(updates.UpdateCheck(home, current="0.7.0", opener=site).check()["error"], "update.offline")
            # The failure was not saved over the last good answer, and is not reused either.
            self.assertEqual(json.loads((Path(home) / "update-check.json").read_text())["latest"], "0.7.1")
            offline = updates.UpdateCheck(home, current="0.7.0", opener=site)
            offline.check()
            offline.check(max_age=3600)
            self.assertEqual(len(site.requests), 4)
            for broken in ("not json", json.dumps({"latest": "0.7", "notes": "", "checked_at": 1}),
                           json.dumps({"latest": "0.7.1", "notes": "", "checked_at": time.time() + 9999})):
                (Path(home) / "update-check.json").write_text(broken)
                self.assertIsNone(updates.UpdateCheck(home, opener=site).checked)

    def test_max_age_reuses_a_recent_answer(self):
        site = Site(record())
        check = updates.UpdateCheck(current="0.7.0", opener=site)
        with patch.object(updates.time, "time", return_value=1000.0):
            check.check(max_age=3600)
            check.check(max_age=3600)
        self.assertEqual(len(site.requests), 1)
        with patch.object(updates.time, "time", return_value=1000.0 + 3600):
            check.check(max_age=3600)
        check.check()
        self.assertEqual(len(site.requests), 3)

    def test_default_current_version_is_the_running_release(self):
        from h3_character_studio.studio import install
        self.assertEqual(updates.UpdateCheck(opener=Site(record())).current, install.RELEASE.lstrip("v"))


if __name__ == "__main__":
    unittest.main()
