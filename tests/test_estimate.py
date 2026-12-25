import tempfile
import unittest
from pathlib import Path

from rift_frame.studio import estimate, runtime


class Clock:
    def __init__(self):
        self.now = 1000.

    def __call__(self):
        return self.now


H3 = {"settings": {"frames": 56, "width": 512, "height": 512, "steps": 40}}
PIXELS = {"source": {"mode": "toonout", "frames": [{}] * 20}, "options": {"sizes": [128, 256]}}


def job(id, state, created=0., kind="h3"):
    return {"id": id, "state": state, "created": created, "kind": kind}


class EstimateTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name) / "timings.json"
        self.clock = Clock()
        self.estimator = self.fresh()

    def tearDown(self):
        self.folder.cleanup()

    def fresh(self):
        # The wall clock follows the monotonic one, so finish times are easy to read.
        return estimate.Estimator(estimate.Timings(self.path), clock=self.clock, wall=self.clock)

    def etas(self, jobs, specs=None, paused=False, engine="tela"):
        specs = specs or {}
        return self.estimator.etas(jobs, paused=paused, spec_of=lambda id: specs.get(id, H3), engine=engine)

    def steps(self, id, start, pace, count, steps=40, key="progress.telaStep"):
        for i in range(count):
            self.clock.now = start + i * pace
            self.estimator.update(id, key, {"step": i + 1, "steps": steps})

    def test_steps_and_their_pace_give_the_time_left(self):
        self.estimator.begin("a", "h3", H3, "tela")
        self.clock.now += 5
        self.assertIsNone(self.etas([job("a", "running")])["a"]["finish"])  # nothing to go on yet: elapsed only
        self.assertEqual(self.etas([job("a", "running")])["a"]["elapsed"], 5)
        self.steps("a", 1010, 2., 5)  # steps 1-5, two seconds each
        eta = self.etas([job("a", "running")])["a"]
        # 35 steps left at 2 s; decoding has never been timed here, so the estimate says it is a floor.
        self.assertEqual(eta["finish"], round(self.clock.now + 70))
        self.assertTrue(eta["partial"])
        self.assertGreater(eta["fraction"], 0)

    def test_one_step_is_not_enough_until_some_time_has_passed(self):
        self.estimator.begin("a", "h3", H3, "tela")
        self.steps("a", 1010, 1., 2)  # steps 1 and 2: one unit apart
        self.assertIsNone(self.etas([job("a", "running")])["a"]["finish"])
        self.steps("a", 1010, 1., 3)
        self.assertIsNotNone(self.etas([job("a", "running")])["a"]["finish"])

    def finish_one(self, id="a", pace=2., setup=10., tail=12.):
        self.estimator.begin(id, "h3", H3, "tela")
        start = self.clock.now
        self.clock.now = start + setup
        self.estimator.update(id, "progress.telaEncode", {})
        self.steps(id, start + setup, pace, 40)
        self.clock.now += tail
        self.estimator.finish(id, True)

    def test_a_finished_task_teaches_the_next_estimate(self):
        self.finish_one()
        timings = estimate.Timings(self.path)  # saved for the next start of Studio
        self.assertAlmostEqual(timings.get("h3.tela", "steps") * 56 * 512 * 512 / 1e6, 2., places=6)
        self.assertAlmostEqual(timings.get("h3.tela", "tail") * 56, 12., places=6)
        # A queued task of the same kind now has a full estimate: setup, 40 steps and the tail.
        eta = self.etas([job("b", "queued")])["b"]
        self.assertEqual(eta["start"], round(self.clock.now))
        self.assertAlmostEqual(eta["finish"] - eta["start"], 10 + 2 * 39 + 12, delta=3)

    def test_failed_or_resumed_tasks_teach_nothing(self):
        self.estimator.begin("a", "h3", H3, "tela")
        self.steps("a", 1010, 2., 40)
        self.estimator.finish("a", False)
        self.estimator.begin("b", "h3", H3, "tela", learn=False)
        self.steps("b", 1100, 2., 40)
        self.estimator.finish("b", True)
        self.assertFalse(self.path.exists())

    def test_the_queue_adds_up_in_order(self):
        self.finish_one()
        self.estimator.begin("run", "h3", H3, "tela")
        self.steps("run", self.clock.now + 10, 2., 20)
        jobs = [job("late", "queued", 3), job("run", "running", 1), job("early", "queued", 2)]
        etas = self.etas(jobs)
        self.assertEqual(etas["early"]["start"], etas["run"]["finish"])
        self.assertEqual(etas["late"]["start"], etas["early"]["finish"])
        self.assertGreater(etas["late"]["finish"], etas["early"]["finish"])

    def test_an_untimed_queued_task_stops_the_chain(self):
        self.finish_one()
        specs = {"pix": PIXELS}
        jobs = [job("pix", "queued", 1, "pixels"), job("next", "queued", 2)]
        etas = self.etas(jobs, specs)
        self.assertIsNone(etas["pix"]["finish"])  # finishing has never run on this machine
        self.assertIsNone(etas["next"]["start"])

    def test_a_paused_queue_has_no_start_times(self):
        self.finish_one()
        self.assertNotIn("b", self.etas([job("b", "queued")], paused=True))

    def test_without_a_count_the_usual_time_counts_down_and_never_goes_negative(self):
        self.finish_one()
        self.estimator.begin("a", "h3", H3, "tela")
        self.clock.now += 4
        eta = self.etas([job("a", "running")])["a"]
        self.assertIsNotNone(eta["finish"])  # still preparing: the usual setup, steps and tail
        self.assertFalse(eta["overdue"])
        self.clock.now += 600  # far longer than the usual setup
        eta = self.etas([job("a", "running")])["a"]
        self.assertTrue(eta["overdue"])
        self.assertGreaterEqual(eta["finish"], self.clock.now)

    def test_a_changed_estimate_is_followed_smoothly(self):
        self.estimator.begin("a", "h3", H3, "tela")
        self.steps("a", 1010, 2., 5)
        first = self.etas([job("a", "running")])["a"]["finish"]
        self.clock.now += 1
        self.estimator.update("a", "progress.telaStep", {"step": 30, "steps": 40})  # suddenly much faster
        second = self.etas([job("a", "running")])["a"]["finish"]
        pace = (self.clock.now - 1010) / (30 - 1)
        raw = self.clock.now + 10 * pace  # what the new pace alone says
        self.assertLess(second, first)  # it moves towards the new estimate
        self.assertGreater(second, raw + 30)  # but only part of the way in one second

    def test_finishing_phases_follow_their_frame_counts(self):
        self.estimator.begin("p", "pixels", PIXELS, None)
        for i in range(21):
            self.clock.now = 1000 + i
            self.estimator.update("p", "progress.toonout", {"count": i, "total": 20})
        self.clock.now = 1025
        self.estimator.update("p", "progress.resize", {"count": 1, "total": 20})
        self.clock.now = 1026
        self.estimator.update("p", "progress.resize", {"count": 2, "total": 20})
        self.clock.now = 1027
        self.estimator.update("p", "progress.resize", {"count": 3, "total": 20})
        eta = self.etas([job("p", "running", kind="pixels")], {"p": PIXELS})["p"]
        self.assertEqual(eta["finish"], round(self.clock.now + 17))
        self.clock.now = 1050
        self.estimator.finish("p", True)
        timings = estimate.Timings(self.path)
        self.assertAlmostEqual(timings.get("pixels", "toonout"), 1.)
        self.assertAlmostEqual(timings.get("pixels", "resize"), .5)  # per frame and size
        self.assertIsNotNone(timings.get("pixels", "tail"))

    def test_api_tasks_use_the_usual_wait(self):
        self.estimator.begin("a", "h3", H3, "api")
        self.clock.now += 2
        self.estimator.update("a", "progress.apiWait", {"seconds": 2})
        self.clock.now += 100
        self.estimator.update("a", "progress.apiDecode", {})
        self.clock.now += 10
        self.estimator.finish("a", True)
        self.estimator.begin("b", "h3", H3, "api")
        self.clock.now += 2
        self.estimator.update("b", "progress.apiWait", {"seconds": 0})
        self.clock.now += 28
        self.estimator.update("b", "progress.apiWait", {"seconds": 28})
        eta = self.etas([job("b", "running")], engine="api")["b"]
        self.assertAlmostEqual(eta["finish"] - self.clock.now, (2 + 100 + 10) - 30, delta=2)

    def test_learning_moves_gradually(self):
        self.finish_one(pace=2.)
        self.finish_one(id="b", pace=4.)
        per_step = estimate.Timings(self.path).get("h3.tela", "steps") * 56 * 512 * 512 / 1e6
        fade = 1 - estimate.LEARN
        self.assertAlmostEqual(per_step, (2. * fade + 4.) / (fade + 1), places=6)

    def test_a_long_task_counts_for_more_than_a_short_one(self):
        timings = estimate.Timings(self.path)
        timings.learn("pixels", {"stabilize": (30., 1000.)})   # one long clip: 0.03 s a unit
        for _ in range(8):
            timings.learn("pixels", {"stabilize": (1.6, 100.)})  # many short ones: 0.016 s a unit
        self.assertGreater(estimate.Timings(self.path).get("pixels", "stabilize"), .019)

    def test_a_broken_timings_file_starts_over(self):
        self.path.write_text("not json", encoding="utf-8")
        self.assertIsNone(estimate.Timings(self.path).get("h3.tela", "steps"))


class ConsoleStepTests(unittest.TestCase):
    def test_the_latest_sampling_step_after_the_task_started(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "comfy.log"
            log.write_bytes(b"old run\r 40/40 [01:00<00:00]\n")
            since = log.stat().st_size
            self.assertIsNone(runtime.sampled_step(log, since, 40))
            with log.open("ab") as stream:
                stream.write(b"poses\r 12/56 [00:01<00:02]\n\r  2/40 [00:04<01:10]\r  3/40 [00:06<01:08]")
                stream.write(b"\r 18/40 [00:40<00:50,  2.1s/it]")
            self.assertEqual(runtime.sampled_step(log, since, 40), 18)
            self.assertIsNone(runtime.sampled_step(Path(folder) / "missing.log", 0, 40))



class WaitLineTests(unittest.TestCase):
    def test_a_waiting_command_reports_the_estimate_to_the_minute(self):
        from rift_frame.studio.cli.session import minute_eta
        self.assertIsNone(minute_eta(None))
        self.assertIsNone(minute_eta({"elapsed": 5, "finish": None, "overdue": False}))
        self.assertEqual(minute_eta({"began": 100, "finish": 1229, "partial": True}), {"finish": 1200, "partial": True})
        self.assertEqual(minute_eta({"start": 1170, "finish": 1650}), {"start": 1200, "finish": 1680})
        self.assertEqual(minute_eta({"finish": None, "overdue": True}), {"overdue": True})


if __name__ == "__main__":
    unittest.main()
