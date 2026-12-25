"""When the running and queued tasks should finish.

A task goes through phases: H3 prepares, samples its steps and decodes; finishing removes the background, repairs dark
edges, resizes and reduces flicker. The running phase is timed from its own progress once it has reported a little of
it. Phases that report no count, the phases still to come and the queued tasks use what this machine took before, per
unit of work. A kind of task this machine has not finished yet gets no estimate, only its elapsed time. Timings belong
to the machine, so they live in the Studio home rather than in a project.
"""
import json
import math
import threading
import time

from .. import core

LEARN = .15           # how much older tasks fade each time one finishes
SETTLE_UNITS, SETTLE_SECONDS = 2, 15  # a phase's own pace counts after this many units, or seconds and one unit
SMOOTH = 10.          # seconds over which a shown finish time follows a changed estimate
STUCK = 30.           # seconds without a new count, beyond three units' worth, after which a counted phase is overdue
# Phases a task may skip: ToonOut reuses a cached matte, and edge repair only runs on a plain green or magenta
# background. Until this machine has timed one, a waiting task that may need it is still timed without it, as a
# floor ("at least"), so the tasks behind it keep their times.
OPTIONAL = {"toonout", "edgeRepair"}
SIZES = (128, 256)    # pixels.DEFAULT_SIZES; repeated so this module stays free of image code

# Which phase each progress report belongs to. Reports not listed here (checking a submission, fitting a motion,
# downloading tools) leave the task in the phase it is in.
STAGES = {
    "progress.h3": "setup", "progress.telaEncode": "setup", "progress.apiSend": "setup",
    "progress.telaStep": "steps", "progress.h3Step": "steps",
    "progress.apiWait": "wait",
    "progress.telaDecode": "tail", "progress.apiDecode": "tail",
    "progress.toonout": "toonout", "progress.edgeRepair": "edgeRepair", "progress.resize": "resize",
    "progress.stabilize": "stabilize",
}


def plan(kind, spec, engine):
    """The timing family of a task and its phases as (name, units, weight of one unit), in the order they run."""
    if kind == "h3":
        settings = spec["settings"]
        frames, width = settings["frames"], settings["width"]
        work = frames * width * settings.get("height", width) / 1e6  # sampling time grows with frames × pixels
        middle = ("wait", 1, frames) if engine == "api" else ("steps", settings["steps"], work)
        return f"h3.{engine}", [("setup", 1, 1), middle, ("tail", 1, frames)]
    if kind == "pixels":
        source, options = spec["source"], spec["options"]
        count = len(source["frames"])
        chosen = max(1, options.get("stop", count) - options.get("start", 0))
        sizes = len(options.get("sizes", SIZES))
        toonout = source.get("mode") == "toonout"
        phases = [("setup", 1, 1)]
        phases += [("toonout", count, 1)] if toonout else []
        phases += [("edgeRepair", count, 1)] if toonout and options.get("edge_finish") else []
        phases += [("resize", chosen, sizes)]
        phases += [("stabilize", chosen * (1 + 2 * sizes), 1)] if options.get("stabilize") else []
        return "pixels", phases + [("tail", 1, chosen * sizes)]
    return None, None


class Timings:
    """Seconds per unit of work for each phase, learned from the tasks this machine finished. Each phase keeps the
    fading sums of its seconds and units, so a long task counts for more than a short one: long clips cost more per
    frame, and a run of short ones must not make the long one queued behind them look quick."""

    def __init__(self, path):
        self.path, self.lock = path, threading.Lock()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self.data = {}

    def sums(self, family, phase):
        value = self.data.get(f"{family}.{phase}")
        ok = (isinstance(value, list) and len(value) == 2 and all(isinstance(v, (int, float)) for v in value)
              and value[0] >= 0 and value[1] > 0)
        return value if ok else None

    def get(self, family, phase):
        value = self.sums(family, phase)
        return value[0] / value[1] if value else None

    def learn(self, family, rows):
        """`rows` maps each phase to the (seconds, units) a finished task spent on it."""
        with self.lock:
            for phase, (seconds, units) in rows.items():
                if units <= 0 or seconds < 0:
                    continue
                old = self.sums(family, phase) or (0., 0.)
                self.data[f"{family}.{phase}"] = [old[0] * (1 - LEARN) + seconds, old[1] * (1 - LEARN) + units]
            try:
                core.write_json(self.path, self.data)
            except OSError:
                pass  # an estimate is a convenience; a read-only home only means it does not improve


class Phase:
    def __init__(self, name, began):
        self.name, self.began = name, began
        self.first = self.last = None  # (time, units done) of the first and latest report with a count
        self.total = None

    def report(self, now, done, total):
        if total is not None:
            self.total = total
        if done is None:
            return
        if self.first is None:
            self.first = self.last = (now, done)
        elif done > self.last[1]:
            # Repeated reports of the same count (ComfyUI and ToonOut repeat theirs while they work) say nothing new;
            # the time since the count last moved is the unit in progress, or what follows the last one. A count
            # that goes back (another progress bar in the console) is ignored the same way.
            self.last = (now, done)

    def pace(self):
        """Seconds per unit from this phase's own reports, or None while there are too few of them."""
        if not (self.first and self.last) or self.last[1] <= self.first[1]:
            return None
        units, seconds = self.last[1] - self.first[1], self.last[0] - self.first[0]
        return seconds / units if units >= SETTLE_UNITS or seconds >= SETTLE_SECONDS else None


class Run:
    """The phases one running task has gone through."""

    def __init__(self, family, phases, began):
        self.family, self.phases, self.began = family, list(phases or ()), began
        self.seen = [Phase("setup", began)]
        self.learn = True

    def skip(self, name):
        """The task will not go through this phase after all."""
        if name != self.seen[-1].name:
            self.phases = [row for row in self.phases if row[0] != name]

    def index(self, name):
        return next((i for i, row in enumerate(self.phases) if row[0] == name), None)

    def update(self, key, values, now):
        name = STAGES.get(key)
        if name is None or self.index(name) is None:
            return
        current = self.seen[-1]
        if name != current.name:
            if self.index(name) < self.index(current.name):
                return  # phases only move forward; a late report from an earlier one changes nothing
            current = Phase(name, now)
            self.seen.append(current)
        done = values.get("count", values.get("step"))
        total = values.get("total", values.get("steps"))
        current.report(now, done if isinstance(done, int) else None, total if isinstance(total, int) else None)

    def remaining(self, timings, now):
        """(seconds left or None, whether the running phase has taken longer than this machine usually needs, whether
        phases still to come are left out because this machine has not timed them yet)."""
        if not self.family:
            return None, False, False
        current = self.seen[-1]
        at = self.index(current.name)
        later, partial = 0., False
        for name, units, weight in self.phases[at + 1:]:
            usual = timings.get(self.family, name)
            if usual is not None:
                later += usual * weight * units
            else:
                partial = True
        name, units, weight = self.phases[at]
        units = current.total or units
        pace = current.pace()
        if pace is not None:
            stalled = now - current.last[0]
            own = (units - current.last[1]) * pace
            if own <= 0:
                # Every unit is counted, yet the phase has not handed over (ComfyUI decodes after its last step
                # without a report of its own): the time since then comes out of what follows.
                left = later - stalled
                # Overdue only against a usual time: with phases not timed yet there is none to exceed.
                return max(0., left), not partial and left < -STUCK, partial
            left = own - stalled
            return max(0., left) + later, left < 0 and stalled > max(STUCK, 3 * pace), partial
        usual = timings.get(self.family, name)
        if usual is None:
            return None, False, False
        left = usual * weight * units - (now - current.began)
        return max(0., left) + later, left < 0, partial

    def learned(self, ended):
        """The (seconds, units) of each phase this task went through, once it has finished at `ended`."""
        if not self.family:
            return {}
        rows, weights = {}, {name: (units, weight) for name, units, weight in self.phases}
        for i, phase in enumerate(self.seen):
            units, weight = weights[phase.name]
            units = phase.total or units
            close = self.seen[i + 1].began if i + 1 < len(self.seen) else ended
            if phase.last and phase.last[1] > phase.first[1]:
                # Counted from the first report; a phase followed by another also keeps its wrap-up after the last
                # count (ToonOut writes and checks its frames), which no later phase would learn.
                end = close if i + 1 < len(self.seen) else phase.last[0]
                rows[phase.name] = (end - phase.first[0], (phase.last[1] - phase.first[1]) * weight)
                if i + 1 == len(self.seen) and "tail" in weights and phase.name != "tail":
                    rows["tail"] = (ended - phase.last[0], weights["tail"][0] * weights["tail"][1])
            elif phase.first is None or phase.name in ("setup", "wait", "tail"):
                rows[phase.name] = (close - phase.began, units * weight)
        return rows


class Estimator:
    def __init__(self, timings, clock=time.monotonic, wall=time.time):
        self.timings, self.clock, self.wall = timings, clock, wall
        self.runs, self.plans, self.shown = {}, {}, {}
        self.lock = threading.Lock()

    def begin(self, id, kind, spec, engine, *, learn=True):
        """Start timing a task. One that resumes after a restart has spent time this run did not see: it is estimated
        from here on but teaches nothing."""
        family, phases = plan(kind, spec, engine)
        with self.lock:
            # A kind without a plan is still timed, so its elapsed time shows.
            run = self.runs[id] = Run(family, phases, self.clock())
            run.learn = learn and bool(family)

    def skip(self, id, phase):
        with self.lock:
            run = self.runs.get(id)
            if run:
                run.skip(phase)

    def update(self, id, key, values):
        with self.lock:
            run = self.runs.get(id)
            if run:
                run.update(key, values or {}, self.clock())

    def finish(self, id, succeeded):
        with self.lock:
            run = self.runs.pop(id, None)
            self.shown.pop(id, None)
        if run and succeeded and run.learn:
            self.timings.learn(run.family, run.learned(self.clock()))

    def plan_of(self, job, spec_of, engine):
        key = (job["id"], engine)
        if key not in self.plans:
            try:
                self.plans[key] = plan(job["kind"], spec_of(job["id"]), engine)
            except Exception:  # an estimate must never break the state it is part of
                self.plans[key] = (None, None)
        return self.plans[key]

    def planned(self, job, spec_of, engine):
        """(Seconds a queued task should take, whether that leaves out a phase it may skip and this machine has not
        timed), or None when a phase it always goes through has not been timed yet."""
        family, phases = self.plan_of(job, spec_of, engine)
        if not family:
            return None
        total, partial = 0., False
        for name, units, weight in phases:
            usual = self.timings.get(family, name)
            if usual is None:
                if name not in OPTIONAL:
                    return None
                partial = True
                continue
            total += usual * weight * units
        return total, partial

    def smooth(self, id, finish, now):
        """A shown finish time follows a changed estimate over a few seconds instead of jumping at every report."""
        before = self.shown.get(id)
        if before:
            shown, then = before
            finish = shown + (finish - shown) * (1 - math.exp(-max(0., now - then) / SMOOTH))
        self.shown[id] = finish, now
        return max(finish, now)  # catching up never shows a time already past

    def etas(self, jobs, *, paused, spec_of, engine, running=True, can_start=None):
        """`eta` for each running or queued task, by id. `jobs` are the project's tasks; the queue runs one at a time
        in the order `Project.next_job` takes them. Waiting tasks get times only when this process runs the queue
        (`running`); `can_start(job, phase names)` says whether the queue would take a task now, and one it would
        pass over gets no time and does not delay the others."""
        now, wall = self.clock(), self.wall()
        out, cursor, partial = {}, None, False
        with self.lock:
            for job in jobs:
                if job["state"] not in ("running", "cancelling"):
                    continue
                run = self.runs.get(job["id"])
                eta = {"elapsed": round(now - run.began) if run else None, "fraction": None, "finish": None,
                       "overdue": False, "partial": False}
                if run:
                    eta["began"] = round(wall - (now - run.began))
                    eta["timed"] = bool(run.family)
                if job["state"] == "cancelling":
                    eta["stopping"] = True  # it ends as soon as it notices; what waits starts about now
                    cursor = wall
                elif run:
                    rest, eta["overdue"], eta["partial"] = run.remaining(self.timings, now)
                    partial = eta["partial"]
                    if rest is not None:
                        finish = self.smooth(job["id"], wall + rest, wall)
                        eta["finish"] = round(finish)
                        spent = now - run.began
                        eta["fraction"] = round(min(1., spent / max(spent + finish - wall, 1e-6)), 3)
                        cursor = finish
                out[job["id"]] = eta
            if paused or not running:
                return out
            queued = sorted((job for job in jobs if job["state"] in ("queued", "reconcile")),
                            key=lambda job: (job["state"] != "reconcile", job["created"], job.get("seq", 0)))
            if cursor is None and not any(job["state"] in ("running", "cancelling") for job in jobs):
                cursor = wall
            for job in queued:
                phases = [row[0] for row in self.plan_of(job, spec_of, engine)[1] or ()]
                if can_start is not None and not can_start(job, phases):
                    out[job["id"]] = {"start": None, "finish": None, "partial": False}
                    continue
                took = self.planned(job, spec_of, engine) if cursor is not None and job["state"] == "queued" else None
                if took is not None:
                    took, floor = took
                    partial = partial or floor  # a floor stays a floor for every task behind it
                if took is None:
                    cursor = None
                    out[job["id"]] = {"start": None, "finish": None, "partial": False}
                    continue
                out[job["id"]] = {"start": round(cursor), "finish": round(cursor + took), "partial": partial}
                cursor += took
            live = {job["id"] for job in jobs if job["state"] in ("queued", "reconcile", "running", "cancelling")}
            self.plans = {key: value for key, value in self.plans.items() if key[0] in live}
        return out
