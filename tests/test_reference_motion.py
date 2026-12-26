import copy
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
import urllib.error

import numpy as np

from rift_frame import core, prompts, workflow
from rift_frame.studio import install, motion, project, reference_motion, runtime
from rift_frame.studio.messages import Notice
from rift_frame.motion_ref import fit, graphs, poses, timeline
from rift_frame.motion_ref.poses import BODY, COUNTS, L_ANKLE, L_HIP, NECK, R_ELBOW, R_SHOULDER, R_WRIST

import character_fixture

SETTINGS = dict(width=768, height=768, frames=56, steps=40, fps=24, mid_guide_frame=-1)


def person(points, canvas=(768, 768)):
    flat = {field: [-1.0, -1.0, 0.0] * n for field, n in COUNTS.items()}
    for index, (x, y) in points.items():
        flat[BODY][index * 3:index * 3 + 3] = [float(x), float(y), 1.0]
    return {"canvas_width": canvas[0], "canvas_height": canvas[1], "people": [flat]}


STANCE = {NECK: (100, 100), R_SHOULDER: (80, 100), R_ELBOW: (80, 140), R_WRIST: (80, 180), 5: (120, 100),
          6: (120, 140), 7: (120, 180), 8: (90, 200), 9: (90, 260), 10: (90, 320), L_HIP: (110, 200),
          12: (110, 260), L_ANKLE: (110, 320)}


class TimelineTest(unittest.TestCase):
    def test_slow_motion_source_is_restored_to_real_speed(self):
        # 25.2 s of 0.3x footage is 7.56 s of real motion: 181 frames at 24 fps.
        self.assertEqual(timeline.frame_count(32.0, 57.2, 0.3), 181)
        # One real-time frame advances the slowed source by 1 / (24 * 0.3) s.
        self.assertAlmostEqual(float(timeline.target_seconds(32.0, 0.3, 1) - 32), 1 / 7.2)

    def test_sampling_picks_the_frame_shown_at_each_target_time(self):
        pts = list(range(0, 30 * 4))  # 4 s at 30 fps, time_base 1/30
        rows = timeline.sampling_map(pts, "1/30", 1.0, 2.0, 0.5)
        self.assertEqual(len(rows), 12)
        self.assertEqual([r["source_frame"] for r in rows[:3]], [30, 32, 35])

    def test_sampling_refuses_an_interval_the_video_does_not_cover(self):
        with self.assertRaises(ValueError):
            timeline.sampling_map(list(range(30)), "1/30", 0.0, 2.0)
        with self.assertRaises(ValueError):
            timeline.frame_count(0, 1, 5)

    def test_letterbox_pads_wide_clips_to_three_by_four(self):
        padded, box = timeline.letterbox(np.zeros((2, 480, 854, 3), np.uint8))
        self.assertEqual(padded.shape[1:3], (1139, 854))
        self.assertEqual((box["left"], box["top"]), (0, 329))
        self.assertTrue((padded[:, 0, 0] == 128).all())


class PoseTest(unittest.TestCase):
    def test_corrections_copy_and_keep_the_raw_coordinates(self):
        raw = [person(STANCE)]
        fixed = poses.correct(raw, [dict(frame=0, field=BODY, point=R_WRIST, x=10, y=20, reason="occluded")])
        self.assertEqual(raw[0]["people"][0][BODY][R_WRIST * 3:R_WRIST * 3 + 2], [80.0, 180.0])
        self.assertEqual(fixed[0]["people"][0][BODY][R_WRIST * 3:R_WRIST * 3 + 2], [10, 20])
        with self.assertRaises(ValueError):
            poses.correct(raw, [dict(frame=0, field=BODY, point=R_WRIST, x=1)])


class FitTest(unittest.TestCase):
    def test_a_back_view_without_neck_or_feet_only_drives_an_arm(self):
        # Like the 0.3x back-view flourish: the shoulders, and so the neck, drop out in most frames; feet never show.
        arms_only = {k: v for k, v in STANCE.items() if k not in (NECK, R_SHOULDER, 5, 9, 10, 12, L_ANKLE)}
        frames = [person(STANCE)] * 2 + [person(arms_only)] * 18
        self.assertEqual(fit.usable_scopes(frames), ["arm-right", "arm-left"])
        self.assertEqual(fit.usable_scopes([person(STANCE)] * 20), list(fit.SCOPES))

    def test_arm_transfer_moves_only_the_chosen_arm(self):
        reference = person(STANCE)
        # Source arm points straight out to the right; its lengths differ from the character's.
        source = person({R_SHOULDER: (0, 0), R_ELBOW: (100, 0), R_WRIST: (200, 0)}, canvas=(852, 1136))
        [out], report = fit.fit_arm([source], reference, source_arm="right", target_arm="right")
        body = out["people"][0][BODY]
        self.assertEqual(body[R_ELBOW * 3:R_ELBOW * 3 + 2], [120.0, 100.0])
        self.assertEqual(body[R_WRIST * 3:R_WRIST * 3 + 2], [160.0, 100.0])
        self.assertEqual(body[L_ANKLE * 3:L_ANKLE * 3 + 2], [110.0, 320.0])
        self.assertEqual((out["canvas_width"], report["frames_without_forearm"]), (768, []))

    def test_upper_body_fit_keeps_the_characters_stance(self):
        reference = person(STANCE)
        moved = {k: (x * 2 + 300, y * 2) for k, (x, y) in STANCE.items() if k not in (9, 10, 12, L_ANKLE)}
        moved[R_WRIST] = (moved[R_ELBOW][0] + 80, moved[R_ELBOW][1])  # arm raised sideways
        out = fit.fit_body([person(moved, (1920, 1080))] * 2, reference, legs="reference")
        body = out[1]["people"][0][BODY]
        self.assertEqual(body[NECK * 3:NECK * 3 + 2], [100.0, 100.0])
        self.assertEqual(body[L_ANKLE * 3:L_ANKLE * 3 + 2], [110.0, 320.0])
        self.assertEqual(body[R_WRIST * 3:R_WRIST * 3 + 2], [120.0, 140.0])
        with self.assertRaises(ValueError):
            fit.fit_body([person({NECK: (1, 1)})], reference, legs="reference")


class GraphTest(unittest.TestCase):
    def identity_graph(self):
        return workflow.graph("view.png", "r-1", SETTINGS, "p", 41, identity_reference="sheet.png")

    def test_control_patches_the_model_the_sampler_guides_with(self):
        g = graphs.attach_control(workflow.graph("view.png", "r-1", SETTINGS, "p", 41), "c.json", "ab", SETTINGS)
        self.assertEqual(g["7"]["inputs"]["model"], [graphs.CONTROL_APPLY, 0])
        self.assertEqual(g[graphs.CONTROL_APPLY]["inputs"]["model"], ["3", 0])
        self.assertEqual(g[graphs.CONTROL_LOADER]["inputs"]["frames"], 56)
        with self.assertRaises(ValueError):
            graphs.attach_control(self.identity_graph(), "c.json", "ab", SETTINGS, strength=3)

    def test_reference_video_feeds_the_clip_and_keeps_the_first_frame_guide(self):
        g = graphs.attach_reference_video(self.identity_graph(), dict(timeline="clip.json", timeline_sha256="ab"),
                                          unet="ref2va.safetensors", lora="turbo.safetensors")
        self.assertEqual(g["3"]["inputs"]["unet_name"], "ref2va.safetensors")
        self.assertEqual(g["7"]["inputs"]["model"], [graphs.VIDEO_LORA, 0])
        self.assertEqual(g["8"]["inputs"]["model"], [graphs.VIDEO_LORA, 0])
        self.assertEqual(g["6"]["inputs"]["ref_videos.ref_video_0"], [graphs.VIDEO_LOADER, 0])
        self.assertEqual(g["6"]["inputs"]["vae"], ["5", 0])
        self.assertEqual(g[graphs.VIDEO_LOADER]["inputs"], dict(timeline="clip.json", timeline_sha256="ab"))
        self.assertTrue(any(n["class_type"] == "MiniMaxH3AddGuide" and n["inputs"]["frame_idx"] == 0 for n in g.values()))
        with self.assertRaises(ValueError):
            graphs.attach_reference_video(workflow.graph("view.png", "r-1", SETTINGS, "p", 41), {}, unet="x")

    def test_plain_graphs_are_unchanged(self):
        plain = workflow.graph("view.png", "r-1", SETTINGS, "p", 41)
        self.assertEqual(plain["7"]["inputs"]["model"], ["3", 0])
        self.assertFalse({graphs.CONTROL_APPLY, graphs.VIDEO_LOADER} & set(plain))


class PromptTest(unittest.TestCase):
    def test_reference_video_line_only_when_a_clip_is_used(self):
        args = ("custom", "E", "#00ff00")
        kwargs = dict(frames=56, anchor_end=False, with_identity=True, notes="挽刀花")
        plain = prompts.motion_prompt(*args, **kwargs)
        self.assertEqual(plain, prompts.motion_prompt(*args, **kwargs, motion_video=False))
        self.assertNotIn("<Video 1>", plain)
        video = prompts.motion_prompt(*args, **kwargs, motion_video=True)
        self.assertIn("<Video 1> 只是动作参考", video)
        self.assertEqual(video.replace(prompts.VIDEO_REFERENCE, ""), plain)


if __name__ == "__main__":
    unittest.main()


class TimedControlTest(unittest.TestCase):
    def test_slow_control_inserts_midpoints_and_trims_to_the_clip(self):
        a, b = person({R_WRIST: (80, 180)}), person({R_WRIST: (120, 100)})
        out = fit.timed([a, b, a], 5, slow=2)
        self.assertEqual(len(out), 5)
        self.assertEqual(out[1]["people"][0][BODY][R_WRIST * 3:R_WRIST * 3 + 2], [100.0, 140.0])
        self.assertEqual(len(fit.timed([a, b, a], 2)), 2)
        with self.assertRaises(ValueError):
            fit.timed([a, b], 4, slow=2)

    def test_back_view_fit_drops_the_face_points(self):
        reference = person({**STANCE, 0: (100, 80), 14: (95, 75)})
        fitted = fit.fit([person(STANCE)], reference, "body", face=False)
        self.assertEqual(fitted[0]["people"][0][BODY][2], 0.0)


class ModelSourceTest(unittest.TestCase):
    ITEM = {"repo": "Comfy-Org/SDPose", "revision": "abc", "file": "checkpoints/x.safetensors"}

    def test_modelscope_uses_its_own_branch_and_hugging_face_mirrors_the_pin(self):
        self.assertEqual(install.model_url("https://modelscope.cn/models/", self.ITEM),
                         "https://modelscope.cn/models/Comfy-Org/SDPose/resolve/master/checkpoints/x.safetensors")
        self.assertEqual(install.model_url("https://hf-mirror.com", self.ITEM),
                         "https://hf-mirror.com/Comfy-Org/SDPose/resolve/abc/checkpoints/x.safetensors")

    def test_optional_group_download_refuses_a_wrong_existing_file(self):
        with TemporaryDirectory() as folder:
            models = install.Models(folder)
            models.select(folder)
            row = models.groups()["reference-motion"]["files"][0]
            Path(row["path"]).parent.mkdir(parents=True)
            Path(row["path"]).write_bytes(b"not the model")
            with self.assertRaises(Notice) as raised:
                models.obtain_group("reference-motion", lambda _: None)
            self.assertEqual(raised.exception.key, "models.wrongFile")

    def test_modelscope_can_carry_a_file_under_another_repository(self):
        item = {**self.ITEM, "modelscope_repo": "someone/copy"}
        self.assertEqual(install.model_url(install.MODELSCOPE, item),
                         "https://modelscope.cn/models/someone/copy/resolve/master/checkpoints/x.safetensors")
        self.assertIn("/Comfy-Org/SDPose/", install.model_url("https://hf-mirror.com", item))

    def test_toonout_comes_from_the_copy_on_modelscope_and_from_its_authors_elsewhere(self):
        item = next(m for m in install.setup.models() if m["id"] == "toonout")
        self.assertIn("/models/winkidney/toonout/resolve/master/", install.model_url(install.MODELSCOPE, item))
        self.assertIn("huggingface.co/joelseytre/toonout/resolve/" + item["revision"], install.model_url(install.MODEL_SOURCES[-1], item))


class Answer:
    """One scripted reply of a download source: `sent` bytes, then an optional dropped connection."""

    def __init__(self, body, offset=0, *, total=None, sent=None, drop=None):
        self.data, self.drop = body[offset:][:sent], drop
        self.status = 206 if offset else 200
        total = len(body) if total is None else total
        self.headers = {"Content-Range": f"bytes {offset}-{total - 1}/{total}"} if offset else {"Content-Length": str(total)}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _):
        data, self.data = self.data, b""
        if not data and self.drop:
            raise self.drop
        return data


class ModelFallbackTest(unittest.TestCase):
    BODY = b"0123456789"

    def fetch(self, script, sources=install.MODEL_SOURCES, *, part=None, cancelled=lambda: False, urls=None):
        """Run fetch_model, or fetch_file for `urls`, against `script`: host -> list of functions(offset) giving an Answer or raising."""
        item = {"repo": "a/b", "revision": "abc", "file": "x.bin", "size": len(self.BODY),
                "sha256": hashlib.sha256(self.BODY).hexdigest()}
        self.asked, script = [], {host: list(steps) for host, steps in script.items()}

        def opened(request, timeout):
            host = request.host
            offset = int((request.get_header("Range") or "bytes=0-")[6:-1])
            self.asked.append((host, offset))
            return script[host].pop(0)(offset)

        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.target = Path(self.folder.name) / "x.bin"
        self.part = Path(self.folder.name) / "x.bin.part"
        if part is not None:
            self.part.write_bytes(part)
        self.meter = install.Meter(lambda _: None, "progress.prepareDownload", 100, done=20)
        with patch.object(install.urllib.request, "urlopen", opened):
            if urls:
                install.fetch_file(urls, self.target, item["size"], item["sha256"], lambda _: None, cancelled=cancelled,
                                   meter=self.meter, leave_slow=True)
            else:
                install.fetch_model(sources, item, self.target, lambda _: None, cancelled=cancelled, meter=self.meter)

    def arrived(self):
        self.assertEqual(self.target.read_bytes(), self.BODY)
        self.assertFalse(self.part.exists())
        self.assertEqual(self.meter.done, 20 + len(self.BODY))

    def whole(self, offset):
        return Answer(self.BODY, offset)

    def missing(self, _):
        raise urllib.error.HTTPError("https://x.test", 404, "Not Found", {}, None)

    def refused(self, _):
        raise ConnectionRefusedError("refused")

    def test_sources_are_tried_in_order_until_one_delivers(self):
        self.fetch({"modelscope.cn": [self.missing], "hf-mirror.com": [self.refused], "huggingface.co": [self.whole]})
        self.assertEqual([host for host, _ in self.asked], ["modelscope.cn", "hf-mirror.com", "huggingface.co"])
        self.arrived()

    def test_a_dropped_source_resumes_itself_first_and_then_the_next_continues(self):
        def drops(offset):
            return Answer(self.BODY, offset, sent=2, drop=TimeoutError("stalled"))

        self.fetch({"modelscope.cn": [drops] * 3, "hf-mirror.com": [self.whole]})
        self.assertEqual(self.asked, [("modelscope.cn", 0), ("modelscope.cn", 2), ("modelscope.cn", 4), ("hf-mirror.com", 6)])
        self.arrived()

    def test_a_connection_that_ends_early_without_an_error_is_a_drop(self):
        self.fetch({"modelscope.cn": [lambda offset: Answer(self.BODY, offset, sent=4), self.whole]})
        self.assertEqual(self.asked, [("modelscope.cn", 0), ("modelscope.cn", 4)])
        self.arrived()

    def test_another_size_or_an_ignored_range_moves_on_before_writing(self):
        self.fetch({"modelscope.cn": [lambda _: Answer(b"other version")], "hf-mirror.com": [self.whole]})
        self.arrived()
        self.fetch({"modelscope.cn": [lambda _: Answer(self.BODY)], "hf-mirror.com": [self.whole]}, part=b"0123")
        self.assertEqual(self.asked, [("modelscope.cn", 4), ("hf-mirror.com", 4)])
        self.arrived()

    def test_a_web_page_never_reaches_the_partial_file(self):
        page = Answer(b"<html>")
        page.headers = {"Content-Type": "text/html; charset=utf-8"}
        with self.assertRaisesRegex(urllib.error.URLError, "web page"):
            self.fetch({"x.test": [lambda _: page]}, ("https://x.test",))
        self.assertFalse(self.part.exists())

    def test_wrong_content_is_dropped_instead_of_resumed(self):
        self.fetch({"modelscope.cn": [lambda _: Answer(b"9876543210")], "hf-mirror.com": [self.whole]})
        self.assertEqual(self.asked, [("modelscope.cn", 0), ("hf-mirror.com", 0)])
        self.arrived()

    def test_wrong_bytes_from_an_earlier_run_give_the_same_source_a_clean_try(self):
        self.fetch({"modelscope.cn": [self.whole, self.whole]}, part=b"wrong")
        self.assertEqual(self.asked, [("modelscope.cn", 5), ("modelscope.cn", 0)])
        self.arrived()

    def test_a_custom_address_is_the_only_one_and_keeps_its_error(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.fetch({"x.test": [self.missing]}, ("https://x.test",))
        self.assertEqual(self.asked, [("x.test", 0)])

    def test_every_failure_is_named_when_no_source_delivers(self):
        with self.assertRaises(urllib.error.URLError) as raised:
            self.fetch({"modelscope.cn": [self.missing], "hf-mirror.com": [self.refused],
                        "huggingface.co": [lambda _: Answer(b"other version")]})
        for text in ("modelscope.cn: HTTP Error 404: Not Found", "hf-mirror.com: refused", "huggingface.co: Download source has"):
            self.assertIn(text, install.network_detail(raised.exception))

    def crawl(self, wait):
        """Two bytes at a time, `wait` seconds apart; the clock on Windows ticks every 16 ms."""
        def reply(offset):
            answer, body = Answer(self.BODY, offset), self.BODY[offset:]
            blocks = iter([body[i:i + 2] for i in range(0, len(body), 2)])

            def read(_):
                time.sleep(wait)
                return next(blocks, b"")
            answer.read = read
            return answer
        return reply

    def test_github_files_try_the_mirrors_first_and_leave_a_slow_one(self):
        urls = install.github_sources("https://github.com/o/r/releases/download/v1/x.bin")
        self.assertEqual(urls[-1], "https://github.com/o/r/releases/download/v1/x.bin")
        self.assertEqual(urls[0], "https://edgeone.gh-proxy.com/" + urls[-1])
        first, second, github = "edgeone.gh-proxy.com", "hk.gh-proxy.com", "github.com"
        self.fetch({first: [self.missing], second: [self.refused], github: [self.whole]}, urls=urls)
        self.assertEqual([host for host, _ in self.asked], [first, second, github])
        self.arrived()
        with patch.object(install, "SLOW_WINDOW", 0), patch.object(install, "SLOW_RATE", 10**12):
            self.fetch({first: [self.crawl(.05)], second: [self.whole]}, urls=urls)
            self.assertEqual(self.asked, [(first, 0), (second, 2)])
            self.arrived()
            # Slow everywhere means a slow connection: the fastest source finishes the file.
            self.fetch({first: [self.crawl(.3)], second: [self.crawl(.05)] * 2, github: [self.missing]}, urls=urls)
            self.assertEqual(self.asked, [(first, 0), (second, 2), (github, 4), (second, 4)])
            self.arrived()
            self.fetch({"x.test": [self.crawl(.05)]}, urls=["https://x.test/x.bin"])
            self.arrived()

    def test_the_runtime_manifest_falls_back_when_a_mirror_fails_or_sends_something_else(self):
        name, content = install.runtime_name(), b"{}"
        pack = install.RuntimePack("unused", hashlib.sha256(content).hexdigest())
        replies = {"a.test": lambda: self.refused(0), "b.test": lambda: Answer(b"<html>"), "c.test": lambda: Answer(content)}

        def opened(url, timeout):
            self.assertTrue(url.endswith(f"/{name}.json"))
            return replies[url.split("/")[2]]()

        with patch.object(install.urllib.request, "urlopen", opened), patch.object(install, "parse_pack", return_value=[]):
            self.assertEqual(pack.manifest(sources=("https://a.test/", "https://b.test/", "https://c.test/")), ({}, []))
            with self.assertRaisesRegex(urllib.error.URLError, "a.test: refused; b.test: Runtime manifest does not match"):
                pack.manifest(sources=("https://a.test/", "https://b.test/"))
            with self.assertRaisesRegex(ValueError, "does not match"):
                pack.manifest(sources=("https://b.test/",))

    def test_local_problems_and_cancelling_do_not_try_another_source(self):
        with patch.object(install.shutil, "disk_usage", return_value=type("Usage", (), {"free": 0})):
            with self.assertRaisesRegex(ValueError, "Not enough space"):
                self.fetch({})
        self.assertEqual(self.asked, [])
        with patch.object(install.Path, "open", side_effect=PermissionError("denied")), self.assertRaises(PermissionError):
            self.fetch({"modelscope.cn": [self.whole]})
        self.assertEqual(len(self.asked), 1)
        with self.assertRaises(InterruptedError):
            self.fetch({"modelscope.cn": [self.whole]}, cancelled=lambda: bool(self.asked))
        self.assertEqual(len(self.asked), 1)


class MotionGraphTest(unittest.TestCase):
    def test_pose_reading_unloads_its_models_before_h3_runs(self):
        calls = []

        def answer(url, endpoint, data=None, **_):
            calls.append(endpoint)
            return {"prompt_id": "p"} if endpoint == "/prompt" else {}

        with TemporaryDirectory() as base, patch.object(runtime.generation, "request", answer):
            (Path(base) / "output/rift-frame-motion/run").mkdir(parents=True)
            (Path(base) / "output/rift-frame-motion/run/done.json").write_text("{}")
            runtime.run_motion_graph({"base": base, "url": "http://127.0.0.1:1", "key": "k"}, "run", {},
                                     cancelled=lambda: False)
        self.assertEqual(calls, ["/prompt", "/free"])


class MotionProjectCase(unittest.TestCase):
    """Reference motions on a whole character project; nothing here needs a GPU."""

    def setUp(self):
        from rift_frame.studio.worker import Studio
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.studio = Studio(root / "profile")
        self.addCleanup(self.studio.close)
        (root / "models").mkdir()
        self.studio.models.select(root / "models")  # never the developer's shared weights
        (root / "hero").mkdir()
        self.studio.dispatch("project.new", {"path": str(root / "hero"), "name": "Hero", "locale": "zh-CN"})
        self.p = character_fixture.make_project(self.studio.active, root / "pictures")
        clip = root / "flourish.mp4"
        clip.write_bytes(b"\0" * 64)
        self.row = reference_motion.import_clip(self.p, clip)
        out = root / "preview"
        out.mkdir()
        for name in ("preview.webm", "poster.png", "poster-small.png"):
            (out / name).write_bytes(b"x")
        core.write_json(out / "probe.json", dict(width=1920, height=1080, fps=30.0, duration=116.0, codec="hevc"))
        reference_motion.finish_preview(self.p, self.row["id"], out)
        self.custom = next(n for n in self.p.get("action_nodes") if n["common"]["action"] == "custom")

    def extracted(self, start=32.0, end=57.2, speed=0.3, view="back", scope="arm-right", stance=STANCE):
        row = reference_motion.update(self.p, self.row["id"], dict(start=start, end=end, speed=speed, view=view,
                                                                   scope=scope, area="full"))
        count = reference_motion.output_frames(row)
        folder = self.p.root / "fake-extraction"
        folder.mkdir(exist_ok=True)
        core.write_json(folder / "raw.json", [person(stance, (1920, 2560))] * count)
        spec = reference_motion.extraction_job(self.p, row["id"])
        self.assertEqual(spec["subject_box"], [0, 0, 1920, 2560])
        return reference_motion.finish_extraction(self.p, row["id"], spec, folder)

    def card(self, source, frames=260):
        # Choosing a reference in the editor sets the card to the longest length; tests start from the same place.
        return motion.node(self.p, {**self.custom, "directions": ["N"], "motion_source": source,
                                    "common": {**self.custom["common"], "frames": frames}})


class ProjectMotionTest(MotionProjectCase):

    def test_import_defaults_and_interval_checks(self):
        row = reference_motion.entry(self.p, self.row["id"])
        self.assertEqual((row["start"], row["end"], row["motion"]), (0.0, 10.0, None))
        with self.assertRaises(Notice) as raised:
            reference_motion.update(self.p, row["id"], dict(start=0, end=30, speed=1))
        self.assertEqual(raised.exception.key, "motionRef.tooLong")
        with self.assertRaises(ValueError):
            reference_motion.update(self.p, row["id"], dict(subject_box=[1900, 0, 100, 100]))

    def test_a_new_interval_drops_the_old_extraction(self):
        self.extracted()
        self.assertIsNotNone(reference_motion.entry(self.p, self.row["id"])["motion"])
        reference_motion.update(self.p, self.row["id"], dict(name="刀花 · 背面"))
        self.assertIsNotNone(reference_motion.entry(self.p, self.row["id"])["motion"])
        reference_motion.update(self.p, self.row["id"], dict(end=50.0))
        self.assertIsNone(reference_motion.entry(self.p, self.row["id"])["motion"])

    def test_text_cards_are_unchanged_and_unknown_sources_fall_back_while_editing(self):
        before = motion.compile_node(self.p, self.custom)
        self.assertNotIn("motion_source", motion.node(self.p, self.custom))
        self.assertNotIn("motion_source", motion.node(self.p, {**self.custom, "motion_source": {"kind": "text"}}))
        edited = motion.node(self.p, {**self.custom, "motion_source": {"kind": "skeleton", "ref": project.uid()}},
                             editing=True)
        self.assertNotIn("motion_source", edited)
        self.assertEqual(motion.compile_node(self.p, self.custom), before)
        walk = next(n for n in self.p.get("action_nodes") if n["common"]["action"] == "walk")
        with self.assertRaises(ValueError):
            motion.node(self.p, {**walk, "motion_source": {"kind": "skeleton", "ref": self.row["id"]}})

    def test_skeleton_takes_freeze_the_poses_and_take_their_length_from_the_clip(self):
        record = self.extracted()
        [spec] = motion.compile_node(self.p, self.card({"kind": "skeleton", "ref": self.row["id"]}))
        control = spec["motion_control"]
        self.assertEqual(spec["settings"]["frames"], 175)  # 181 real frames, longest 17k+5 that fits
        self.assertEqual((control["fit"], control["slow"], control["face"]), ("arm-right", 1, False))
        self.assertEqual(control["poses"], record["poses"])
        self.assertNotIn("<Video 1>", spec["final_prompt"])
        [clean] = motion.compile_node(self.p, self.card({"kind": "skeleton", "ref": self.row["id"], "clean": True}))
        self.assertEqual((clean["settings"]["frames"], clean["motion_control"]["slow"]), (260, 2))
        # A shorter card keeps its length (less VRAM); the motion is cut after that many frames.
        [short] = motion.compile_node(self.p, self.card({"kind": "skeleton", "ref": self.row["id"], "clean": True}, 175))
        self.assertEqual(short["settings"]["frames"], 175)

    def test_a_clip_without_feet_cannot_drive_the_whole_body(self):
        waist_up = {k: v for k, v in STANCE.items() if k not in (9, 10, 12, L_ANKLE)}
        record = self.extracted(scope="body", stance=waist_up)
        self.assertEqual(record["scopes"], ["upper", "arm-right", "arm-left"])
        with self.assertRaises(Notice) as raised:
            motion.compile_node(self.p, self.card({"kind": "skeleton", "ref": self.row["id"]}))
        self.assertEqual(raised.exception.key, "motionRef.scopeUnusable")
        # The scope applies at generation, so switching it keeps the extraction.
        row = reference_motion.update(self.p, self.row["id"], {"scope": "upper"})
        self.assertEqual(row["motion"], record["id"])
        [spec] = motion.compile_node(self.p, self.card({"kind": "skeleton", "ref": self.row["id"]}))
        self.assertEqual(spec["motion_control"]["fit"], "upper")

    def test_skeleton_needs_an_extraction(self):
        with self.assertRaises(Notice) as raised:
            motion.compile_node(self.p, self.card({"kind": "skeleton", "ref": self.row["id"]}))
        self.assertEqual(raised.exception.key, "motionRef.notExtracted")

    def test_reference_video_takes_use_turbo_sampling_and_the_video_line(self):
        reference_motion.update(self.p, self.row["id"], dict(start=32.0, end=50.0, speed=0.3))
        [spec] = motion.compile_node(self.p, self.card({"kind": "video", "ref": self.row["id"]}))
        self.assertEqual(spec["reference_video"]["sha256"], self.row["clip"]["sha256"])
        self.assertEqual((spec["settings"]["steps"], spec["settings"]["sampler"]), (12, "euler"))
        self.assertEqual(spec["settings"]["frames"], 124)  # 129 real frames
        self.assertIn("<Video 1>", spec["final_prompt"])
        with self.assertRaises(Notice):
            motion.compile_node(self.p, {**self.card({"kind": "video", "ref": self.row["id"]}), "use_identity": False})

    def test_queueing_names_the_missing_models_and_the_engine(self):
        self.extracted()
        takes = motion.compile_node(self.p, self.card({"kind": "skeleton", "ref": self.row["id"]}))
        with self.assertRaises(Notice) as raised:
            self.studio.require_reference_models(takes)
        self.assertEqual((raised.exception.key, raised.exception.values), ("motionRef.modelsMissing",
                                                                         {"group": "reference-motion"}))
        with patch.object(self.studio.engine, "get", return_value={"engine": "tela"}), \
                self.assertRaises(Notice) as raised:
            self.studio.require_reference_models(takes)
        self.assertEqual(raised.exception.key, "h3.telaUnsupported")
        self.studio.require_reference_models(motion.compile_node(self.p, self.custom))

    def test_removing_a_reference_in_use_is_refused(self):
        card = self.card({"kind": "video", "ref": self.row["id"]})
        with self.assertRaises(Notice):
            reference_motion.remove(self.p, self.row["id"], [card])
        reference_motion.remove(self.p, self.row["id"], [])
        self.assertEqual(reference_motion.entries(self.p), [])

    def test_clean_takes_keep_every_second_frame(self):
        spec = dict(motion_control=dict(reference_motion="r", strength=1.0, slow=2))
        self.assertEqual(runtime.motion_summary(spec), dict(kind="skeleton", reference_motion="r", strength=1.0,
                                                            clean=True))
        self.assertIsNone(runtime.motion_summary({}))


class ShareMotionTest(MotionProjectCase):
    def share(self, include_video):
        import zipfile
        from rift_frame.studio import shares
        record = self.extracted()
        for name in ("overlay", "skeleton"):
            path = self.p.root / f"assets/{record['id']}/{name}.webp"
            path.write_bytes(b"webp")
        record = self.p.put("motion", {**record, "previews": {k: f"assets/{record['id']}/{k}.webp"
                                                              for k in ("overlay", "skeleton")}}, project.uid())
        reference_motion._put(self.p, {**reference_motion.entry(self.p, self.row["id"]), "motion": record["id"]})
        nodes = [self.card({"kind": "skeleton", "ref": self.row["id"]}) if n["id"] == self.custom["id"] else n
                 for n in self.p.get("action_nodes")]
        self.p.save_workspace({"action_nodes": nodes})
        out = self.p.root.parent / ("share-video" if include_video else "share")
        out.mkdir()
        package = shares.export_share(self.p, out, {"id": "motion-test", "revision": 1, "name": "Fox",
                                                    "author": "Studio tests", "license": "Test fixture",
                                                    "include_video": include_video}, None)
        with zipfile.ZipFile(package) as archive:
            archive.extract("definition.zip", out)
            names = zipfile.ZipFile(out / "definition.zip").namelist()
        target = out / "opened"
        target.mkdir()
        store = project.Project(target, create=True)
        self.addCleanup(store.close)
        shares.populate(store, out / "definition.zip")
        return store, names

    def test_shares_keep_the_poses_but_not_the_clip_by_default(self):
        store, names = self.share(False)
        self.assertFalse(any(name.endswith(".mp4") for name in names))
        [row] = reference_motion.entries(store)
        self.assertIsNone(row["clip"])
        card = next(n for n in store.get("action_nodes") if n["id"] == self.custom["id"])
        self.assertEqual(card["motion_source"]["ref"], row["id"])
        [spec] = motion.compile_node(store, card)
        self.assertEqual(spec["motion_control"]["poses"]["sha256"],
                         store.artifact(row["motion"], "motion")["poses"]["sha256"])
        with self.assertRaises(Notice) as raised:
            reference_motion.update(store, row["id"], dict(end=40.0))
        self.assertEqual(raised.exception.key, "motionRef.noClip")

    def test_the_clip_travels_only_when_asked(self):
        store, names = self.share(True)
        self.assertTrue(any(name.endswith("clip.mp4") for name in names))
        [row] = reference_motion.entries(store)
        self.assertEqual(row["clip"]["sha256"], self.row["clip"]["sha256"])
