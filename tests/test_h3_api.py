import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from PIL import Image

from rift_frame import core
from rift_frame.studio import h3_api, install, runtime
from rift_frame.studio.messages import Notice
from rift_frame.studio.worker import Studio

KEY = "test-key-1234"
VIDEO = "https://files.example/out.mp4"


class Service:
    """Answers h3_api.call like the hosted services and records what was sent."""

    def __init__(self, **replies):
        self.sent, self.replies = [], replies

    def __call__(self, method, url, key, body=None, *, headers=None, timeout=60):
        self.sent.append((method, url, body))
        for part, reply in self.replies.items():
            if part in url.replace("/", "_") or part == method:
                reply = reply.pop(0) if isinstance(reply, list) else reply
                if isinstance(reply, Exception):
                    raise reply
                return reply
        raise AssertionError(url)

    def urls(self, method):
        return [url for sent, url, _ in self.sent if sent == method]


class H3ApiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="api 角色 ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.attempt = self.root / "take"
        self.attempt.mkdir()
        self.keys = h3_api.ApiKeys(self.root)
        for provider in h3_api.PROVIDERS:
            self.keys.set(provider, KEY)
        self.pack = mock.Mock()
        self.pack.tools_dir.return_value = self.root / "bin"

    def spec(self, frames=56, **settings):
        path = self.root / "master.png"
        Image.new("RGBA", (64, 96), "navy").save(path)
        return dict(action="walk", direction="S", label="Walk", prompt="Small steps", seed="17", poses=[],
                    settings=runtime.action_settings(dict(frames=frames, width=512, **settings)), background="#00ff00",
                    master=dict(path="master.png", sha256=hashlib.sha256(path.read_bytes()).hexdigest()))

    def run_api(self, provider, service, spec=None, **options):
        def fetch(url, path, stopped):
            stopped()
            self.assertEqual(url, VIDEO)
            path.write_bytes(b"video")

        def decode(pack, video, target):
            (target / "raw").mkdir()
            for index in range(3):
                Image.new("RGB", (32, 32), (index, 0, 0)).save(target / "raw" / f"{index:05d}.png")
            core.write_json(target / "raw.json", dict(generation_complete=True, fps="24", frames=[
                dict(path=f"raw/{i:05d}.png", index=i, sha256=core.digest(target / f"raw/{i:05d}.png")) for i in range(3)]))

        options = dict(cancelled=lambda: False, progress=lambda _: None) | options
        with mock.patch.object(h3_api, "call", service), mock.patch.object(h3_api, "fetch_video", fetch), \
                mock.patch.object(h3_api, "decode", decode), mock.patch.object(h3_api, "POLL_SECONDS", 0):
            return runtime.h3_api(self.pack, provider, self.keys, self.root, self.attempt, spec or self.spec(), **options)

    def job(self):
        return install.read_json(self.attempt / "job.json")

    def test_minimax_pins_both_ends_and_returns_the_whole_clip(self):
        service = Service(POST=dict(task_id="t1"), GET=[
            dict(task=dict(status="running")), dict(task=dict(status="succeeded", content=dict(url=VIDEO)))])
        source = self.run_api("minimax", service)
        body = service.sent[0][2]
        self.assertEqual(service.urls("POST"), ["https://api.minimax.cn/v2/video_generation"])
        self.assertEqual([row.get("role") for row in body["content"]], [None, "first_frame", "last_frame"])
        self.assertEqual((body["duration"], body["generate_audio"]), (4, False))
        self.assertIn("aligns with the 4.00-second mark", body["content"][0]["text"])
        self.assertEqual(len(source["frames"]), 3)  # the service's own length, not the 56 frames of the card
        self.assertEqual((source["provenance"]["engine"], source["provenance"]["api_provider"]), ("api", "minimax"))
        # Neither the key nor a second copy of the picture ends up in the project.
        for file in self.attempt.glob("*.json"):
            self.assertNotIn(KEY, file.read_text(encoding="utf-8"))
        self.assertIn("sha256:", (self.attempt / "api-request.json").read_text(encoding="utf-8"))
        with mock.patch.object(h3_api, "call", side_effect=AssertionError("asked again")):
            again = runtime.h3_api(self.pack, "minimax", self.keys, self.root, self.attempt, self.spec(),
                                   cancelled=lambda: False, progress=lambda _: None)
        self.assertEqual(again["frames"], source["frames"])

    def modelscope(self, **replies):
        return Service(**{"api_v1_login": dict(Data=dict(Username="me")), "api_v1_models": dict(Success=True),
                          "commit_master": dict(Success=True), "v1_videos_generations": dict(task_id="t2"), **replies})

    def test_modelscope_publishes_one_picture_and_removes_it(self):
        service = self.modelscope(v1_tasks=dict(task_status="SUCCEED", outputs=dict(url=VIDEO)))
        self.run_api("modelscope", service, self.spec(anchor_end=False))
        create = next(body for _, url, body in service.sent if url.endswith("/api/v1/models"))
        body = next(body for _, url, body in service.sent if url.endswith("/generations"))
        self.assertTrue(create["Name"].startswith("rift-frame-ref-"))
        self.assertIn(f"/models/me/{create['Name']}/resolve/", body["media"][0]["url"])
        self.assertEqual((body["size"], body["duration"], body["seed"]), ("512x512", 3, 17))
        self.assertEqual(service.urls("DELETE"), [f"https://www.modelscope.cn/api/v1/models/me/{create['Name']}"])
        self.assertIsNone(self.job()["repository"])

    def test_the_picture_is_removed_when_the_take_fails_or_is_refused(self):
        for replies, key in ((dict(v1_tasks=dict(task_status="FAILED", errors=dict(message="bad"))), "api.failed"),
                             (dict(v1_videos_generations=h3_api.Refused(429, "slow down")), "api.rejected"),
                             (dict(commit_master=OSError("offline")), "api.unreachable")):
            with self.subTest(key):
                service = self.modelscope(**replies)
                with self.assertRaises(Notice) as caught:
                    self.run_api("modelscope", service, self.spec(anchor_end=False))
                self.assertEqual(caught.exception.key, key)
                self.assertEqual(len(service.urls("DELETE")), 1)
                shutil.rmtree(self.attempt)
                self.attempt.mkdir()

    def test_only_studio_repositories_are_ever_deleted(self):
        with mock.patch.object(h3_api, "call", side_effect=AssertionError("deleted")), self.assertRaises(ValueError):
            h3_api.PROVIDERS["modelscope"].clean(KEY, dict(repository="me/my-model"))

    def test_a_lost_answer_is_never_sent_again(self):
        for lost in (OSError("reset"), h3_api.Refused(502, "bad gateway"), {}):
            with self.subTest(lost=lost):
                service = Service(POST=lost)
                for _ in range(2):
                    with self.assertRaises(runtime.PendingSubmission):
                        self.run_api("minimax", service)
                self.assertEqual(len(service.urls("POST")), 1)
                shutil.rmtree(self.attempt)
                self.attempt.mkdir()

    def test_a_restarted_task_only_asks_for_its_result(self):
        service = Service(POST=dict(task_id="t1"), GET=dict(task=dict(status="running")))
        closing = iter([False] * 3)
        with self.assertRaises(runtime.PendingSubmission):
            self.run_api("minimax", service, closing=lambda: next(closing, True))
        self.assertEqual(self.job()["task_id"], "t1")
        service = Service(GET=[OSError("offline"), dict(task=dict(status="succeeded", content=dict(url=VIDEO)))])
        # The service that took the task answers for it, whatever is chosen now.
        self.assertEqual(len(self.run_api("modelscope", service)["frames"]), 3)
        self.assertEqual(service.urls("POST"), [])

    def test_cancelling_during_the_download_stops_at_once(self):
        service = Service(POST=dict(task_id="t1"), GET=dict(task=dict(status="succeeded", content=dict(url=VIDEO))))
        answers = iter([False] * 3)
        with self.assertRaises(InterruptedError):
            self.run_api("minimax", service, cancelled=lambda: next(answers, True))
        self.assertEqual(len(service.urls("GET")), 1)

    def test_a_picture_left_by_a_crash_is_removed_before_a_new_one_is_published(self):
        core.write_json(self.attempt / "job.json", dict(provider="modelscope", submission_attempts=0,
                                                        repository="me/rift-frame-ref-old"))
        service = self.modelscope(v1_tasks=dict(task_status="SUCCEED", outputs=dict(url=VIDEO)))
        self.run_api("modelscope", service, self.spec(anchor_end=False))
        self.assertTrue(service.urls("DELETE")[0].endswith("/me/rift-frame-ref-old"))
        self.assertEqual(service.sent[0][0], "DELETE")

    def test_inputs_a_service_cannot_take_are_named(self):
        spec = self.spec()
        self.assertIsNone(h3_api.unsupported("minimax", spec))
        self.assertEqual(h3_api.unsupported("modelscope", spec), "anchor_end")
        self.assertEqual(h3_api.unsupported("minimax", dict(spec, identity_reference={"path": "x"})), "identity_reference")
        with self.assertRaises(Notice):
            self.run_api("modelscope", Service())

    def test_lengths_round_up_to_what_the_service_sells(self):
        self.assertEqual([h3_api.seconds_for("minimax", n) for n in (22, 96, 97, 260)], [4, 4, 5, 11])
        self.assertEqual([h3_api.seconds_for("modelscope", n) for n in (72, 73, 260)], [3, 5, 10])

    def test_keys_stay_in_a_private_file(self):
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.keys.path.stat().st_mode), 0o600)
        self.keys.set("minimax", "")
        self.assertIsNone(self.keys.get("minimax"))
        self.assertEqual(self.keys.get("modelscope"), KEY)
        with self.assertRaises(Notice):
            self.keys.set("minimax", "two words")

    def test_studio_is_ready_without_local_weights_once_the_service_is_set_up(self):
        studio = Studio(self.root / "home", Path(__file__).parents[1] / "examples/desktop/samples", online_library=False)
        self.addCleanup(studio.close)
        studio.h3_status = {"phase": "checking"}
        self.enterContext(mock.patch.object(h3_api, "tools", return_value=["ffprobe", "ffmpeg"]))
        self.enterContext(mock.patch.object(studio.models, "inspect", return_value=dict(ready=False, files=[])))
        self.enterContext(mock.patch.object(studio.runtime, "available", return_value=False))
        studio.engine.set("api", api_provider="modelscope")

        def issue():
            studio.check_and_start_h3()
            return studio.h3_status.get("issue", {}).get("key")

        self.assertEqual(issue(), "h3Setup.apiKeyMissing")
        studio.dispatch("api.key", dict(provider="modelscope", key=KEY))
        self.assertEqual(issue(), "h3Setup.apiPublish")
        studio.engine.set(api_publish=True)
        self.assertIsNone(issue())
        self.assertTrue(studio.h3_running())
        raw = dict(self.spec(anchor_end=False), auto_pixels=False)
        studio.require_h3([raw])
        for spec, key in ((dict(raw, auto_pixels=True), "api.mattingMissing"), (self.spec(), "h3.apiUnsupported")):
            with self.assertRaises(Notice) as caught:
                studio.require_h3([spec])
            self.assertEqual(caught.exception.key, key)
        self.assertNotIn(KEY, json.dumps(studio.api_status()))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
    def test_every_frame_of_a_video_is_sealed(self):
        video = self.root / "clip.mkv"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=24:duration=1",
                        "-c:v", "ffv1", str(video)], check=True)
        self.pack.tools_dir.return_value = None  # FFmpeg from PATH, as in development
        h3_api.decode(self.pack, video, self.root / "out")
        raw = json.loads((self.root / "out/raw.json").read_text(encoding="utf-8"))
        self.assertEqual((len(raw["frames"]), raw["fps"]), (24, "24"))


if __name__ == "__main__":
    unittest.main()
