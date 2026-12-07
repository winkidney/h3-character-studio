import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image

from h3_character_studio import core
from h3_character_studio.studio import pixels, project, worker
from h3_character_studio.studio.aw import chroma
from h3_character_studio.studio.runtime_location import Layout


class PixelQualityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="h3-pixel-quality-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.studio = worker.Studio(self.base / "profile", self.base / "sample")
        self.addCleanup(self.studio.close)
        root = self.base / "project"
        root.mkdir()
        self.p = self.studio.open(root, create=True)
        self.p.set("paused", True)
        self.source = self.p.put("source", {
            "label": "Green N", "size": [256, 256], "mode": "toonout",
            "frames": [{"duration": "1/24", "sha256": "frame"}] * 2,
            "provenance": {"background": "#00ff00", "master": {"sha256": "master"}},
        })

    def dispatch(self, method, **args):
        return self.studio.dispatch(method, {"project": self.p.get("id"), **args})

    def test_limits_are_validated_and_frozen_per_queued_job(self):
        state = self.dispatch("pixels.enqueue", source=self.source["id"], options={})
        first = state["project"]["jobs"][0]
        self.assertEqual(state["pixel_options"]["max_edge_fit_error"]["default"], .04)
        state = self.dispatch("pixels.enqueue", source=self.source["id"], options={"max_edge_fit_error": .05})
        second = state["project"]["jobs"][0]
        self.assertEqual(first["max_edge_fit_error"], .04)
        self.assertEqual(second["max_edge_fit_error"], .05)
        self.assertEqual(self.p.job(second["id"])["spec"]["options"]["max_edge_fit_error"], .05)
        for invalid in (True, "0.05", None, -1, float("nan"), float("inf"), 3.01):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "edge fit error"):
                self.dispatch("pixels.enqueue", source=self.source["id"], options={"max_edge_fit_error": invalid})
        with self.assertRaisesRegex(ValueError, "ToonOut"):
            pixels.validate_options({**self.source, "mode": "rgba"}, {"max_edge_fit_error": .05})
        self.dispatch("queue.retry", id=self.failed_job())
        retry = self.p.snapshot()["jobs"][0]
        self.assertEqual(retry["max_edge_fit_error"], .04)

    def failed_job(self, *, options=None):
        (job,) = self.p.enqueue([("pixels", {"source": self.source, "options": options or {}}, None)])
        self.p.update(job, "failed", "Ambiguous edge requires review; no fallback or erosion applied")
        return job

    def test_legacy_failure_summary_shows_the_measured_error_and_old_limit(self):
        job = self.failed_job()
        folder = self.p.owned("runs", job) / "foreground"
        report = chroma.ChromaError("edge_recovery_ambiguous", "Ambiguous edge requires review", frame=0,
            details={"uncertain_count": 1, "pixels": [{"x": 478, "y": 484, "fit_error": .0454858579,
                                                       "interior_distance": 1.0}]})
        chroma.save_failure(folder, report)
        result = self.dispatch("pixels.edge_failure", id=job)
        self.assertEqual(result, dict(frame=0, x=478, y=484, fit_error=.0454858579, limit=.04))

    def test_foreground_cache_distinguishes_limits_and_model_files(self):
        # Stub the model subprocess only. Requests and recovery-cache lookups
        # run through the same worker as a desktop pixel job.
        requests = []
        def recover(argv, **_):
            config = json.loads(Path(argv[-1]).read_text())
            requests.append((config["max_edge_fit_error"], config["model"]["identity"]))
            target = Path(config["target"])
            target.mkdir()
            frame = target / "frame.png"
            Image.new("RGBA", (2, 2)).save(frame)
            row = dict(path=frame.relative_to(self.p.root).as_posix(), sha256=core.digest(frame))
            core.write_json(target / "recovered.json", dict(frames=[row, row], source_sha256=["frame", "frame"],
                            neural_masks=[dict(index=index, **row) for index in range(2)]))
            return mock.Mock(returncode=0, **{"poll.return_value": 0})

        model = {"path": "m", "identity": [1]}
        with mock.patch.object(self.studio.models, "paths", return_value={"toonout": model}), \
                mock.patch.object(self.studio.runtime, "layout", return_value=Layout.packed(self.base / "runtime")), \
                mock.patch.object(worker.subprocess, "Popen", side_effect=recover):
            for limit, identity in ((.04, [1]), (.04, [1]), (.05, [1]), (.05, [1]), (.05, [2])):
                model["identity"] = identity
                attempt = self.p.owned("runs", project.uid())
                attempt.mkdir(parents=True)
                self.studio.matte(self.p, attempt, self.source, lambda: False, lambda _: None, max_edge_fit_error=limit)
        self.assertEqual(requests, [(.04, [1]), (.05, [1]), (.05, [2])])


@unittest.skipUnless(importlib.util.find_spec("scipy"), "requires the offline GPU pack's SciPy")
class EdgeRecoveryTests(unittest.TestCase):
    def recover(self, limit, distance=1):
        image = np.full((256, 256, 3), [0, 255, 0], dtype=np.uint8)
        x = 127 + distance
        image[127, 127] = [255, 0, 0]
        image[127, x] = [128, 127, 54]  # squared composite residual (54/255)^2
        alpha = np.zeros((256, 256))
        alpha[127, 127], alpha[127, x] = 1, .8
        foreground = image / 255
        foreground[127, x] = [0, .5, 0]
        guard = chroma.Guard("#00ff00", [[255, 0, 0]], max_edge_fit_error=limit)
        raw = Image.fromarray(image)
        foreground, alpha, quality = guard.recover(raw, alpha, foreground, guard.inspect(raw), 0)
        guard.validate(raw, alpha, np.rint(foreground * 255).astype(np.uint8))
        return quality

    def test_adjusts_only_the_near_edge_fit_limit(self):
        with self.assertRaises(chroma.ChromaError) as failure:
            self.recover(.04)
        self.assertEqual(failure.exception.code, "edge_recovery_ambiguous")
        self.assertEqual(failure.exception.details["max_edge_fit_error"], .04)
        self.assertAlmostEqual(failure.exception.details["pixels"][0]["fit_error"], (54 / 255) ** 2)
        self.assertEqual(self.recover(.05)["max_edge_fit_error"], .05)
        for distance in (4, 9):
            with self.subTest(distance=distance), self.assertRaises(chroma.ChromaError):
                self.recover(.05, distance=distance)
