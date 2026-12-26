"""One command's conversation with its worker: the open project, draft edits, looking things up, waiting for tasks."""
import locale as system_locale
import os
from pathlib import Path
import re
import time

from .. import workspace_ops as ops
from ..client import report
from ..messages import Notice

ACTIVE = ("queued", "running", "cancelling", "reconcile")


def language():
    name = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or (
        system_locale.getlocale()[0] or "")
    return "zh-CN" if re.match(r"(zh|chinese)", name, re.I) else "en"


def minute_eta(eta):
    """A task's estimate to the minute, so a waiting command prints a new line only when it moves that much."""
    if not eta or not (eta.get("finish") or eta.get("overdue")):
        return None
    out = {key: eta[key] for key in ("partial", "overdue") if eta.get(key)}
    for key in ("start", "finish"):
        if eta.get(key):
            out[key] = round(eta[key] / 60) * 60
    return out

class Session:
    def __init__(self, worker, options):
        self.worker, self.options = worker, options
        self.locale = language()
        self.saved = None
        self.own = []

    # ------------------------------------------------------------ requests

    @property
    def state(self):
        if self.saved is None:
            self.saved = self.worker.call("state")
        return self.saved

    def refresh(self):
        self.saved = None
        return self.state

    @property
    def project(self):
        found = self.state["project"]
        if not found:
            raise Notice("error.projectRequired", "No project is open. Pass --project DIR, or create one with "
                         "`rift-frame project new DIR` or `rift-frame library open ID DIR`")
        return found

    def call(self, method, watch=None, cancel=None, **params):
        current = self.state["project"]
        base = {"locale": self.locale, **({"project": current["id"]} if current else {})}
        result = self.worker.call(method, {**base, **params}, watch=watch, cancel=cancel)
        # Most changes answer with the whole new state; anything else may have changed it too.
        self.saved = result if isinstance(result, dict) and "recent" in result and "h3_options" in result else None
        return result

    def setup(self, method, **params):
        """A download or import; its progress goes to stderr and Ctrl+C keeps the downloaded parts."""
        return self.call(method, watch=lambda state: state["setup_progress"], cancel="setup.cancel", **params)

    def library(self, method, **params):
        return self.call(method, watch=lambda state: (state["library"] or {}).get("progress"), cancel="library.cancel", **params)

    # ------------------------------------------------------------ project

    def path(self, relative):
        return str(Path(self.project["root"]) / relative) if relative else None

    def edit(self, change):
        """Save `change(draft)`; the worker validates it like an edit made in the app."""
        draft = change(ops.workspace(self.project))
        return self.call("project.save", **draft)

    def edit_action(self, id, change):
        self.edit(lambda draft: {**draft, "action_nodes": [change(row) if row["id"] == id else row
                                                           for row in draft["action_nodes"]]})
        return self.action(id)

    @staticmethod
    def find(rows, text, what, names=("name", "label")):
        """By id, by the start of an id, or by exact name."""
        exact = [row for row in rows if row["id"] == text]
        short = [row for row in rows if len(text) >= 4 and (row["id"].startswith(text) or row["id"][2:].startswith(text))]
        named = [row for row in rows if any(str(row.get(name, "")).casefold() == text.casefold() for name in names)]
        found = exact or short or named
        if len(found) == 1:
            return found[0]
        values = {"wanted": text, "choices": [{"id": row["id"], "name": next((row[n] for n in names if row.get(n)), ""),
                                               **({"direction": row["direction"]} if row.get("direction") else {})}
                                              for row in (found or rows)[:40]]}
        if found:
            raise Notice("cli.ambiguous", f"More than one {what} matches {text}; use its id", values)
        raise Notice("cli.notFound", f"No {what} matches {text}", values)

    def action(self, text):
        return self.find(self.project["action_nodes"], text, "motion")

    def source(self, text):
        return self.find(self.project["sources"], text, "raw clip")

    def render(self, text):
        return self.find(self.project["renders"], text, "finished version")

    def image(self, text):
        return self.find(self.project["images"], text, "image")

    def motion(self, text):
        return self.find(self.project["reference_motions"], text, "reference motion")

    def job(self, text):
        return self.find(self.project["jobs"], text, "task")

    # ------------------------------------------------------------ tasks

    def require_running_queue(self):
        if self.project["paused"]:
            raise Notice("cli.queuePaused", "The task queue of this project is paused; run `rift-frame queue resume` first")

    def wait_h3(self, native=False):
        """Until the H3 service can take work, or the reason why it cannot (`native`: why ComfyUI cannot open)."""
        shown = None
        while True:
            status = self.refresh()["h3"] or {"phase": "ready"}
            if status["phase"] == "ready":
                return
            if status["phase"] in ("blocked", "failed"):
                raise self.h3_issue({"issue": self.state["native_issue"]} if native else status)
            if status != shown:
                report(h3=status["phase"])
                shown = status
            time.sleep(1)

    @staticmethod
    def h3_issue(status):
        issue = status.get("issue") or {"key": "h3Setup.notReady"}
        return Notice(issue["key"], f"H3 cannot start: {issue.get('detail') or issue['key']}. "
                      "`rift-frame setup show` lists what is missing", issue.get("values"))

    def tasks(self, ids):
        """These tasks and the ones that follow from them, such as processing after generation."""
        jobs, wanted = {row["id"]: row for row in self.project["jobs"]}, list(ids)
        for id in wanted:
            wanted += [row["id"] for row in jobs.values() if row.get("retry_of") == id and row["id"] not in wanted]
        return [jobs[id] for id in wanted if id in jobs]

    def follow_all(self, ids):
        """Wait for tasks that were already waiting. Interrupting leaves the ones not started in the queue."""
        return self.follow(ids, own=False)

    def follow(self, ids, *, own=True):
        """Wait for tasks this command put in the queue and describe what came out of them."""
        self.own, shown, stuck = list(ids) if own else [], {}, 0
        while True:
            self.refresh()
            rows = self.tasks(ids)
            for row in rows:
                line = {"task": row["id"], "kind": row["kind"], "label": row["label"], "state": row["state"],
                        **({"progress": row["progress"]} if row.get("progress") else {}),
                        **({"eta": eta} if (eta := minute_eta(row.get("eta"))) else {}),
                        **({"detail": row["detail"]} if row["detail"] else {})}
                if shown.get(row["id"]) != line:
                    report(**line)
                    shown[row["id"]] = line
            waiting = [row for row in rows if row["state"] in ACTIVE]
            if not waiting:
                self.own = []
                return self.outcome(rows)
            status = self.state["h3"]
            idle = not any(row["state"] in ("running", "cancelling") for row in self.project["jobs"])
            stuck = stuck + 1 if idle and status and status["phase"] in ("blocked", "failed") else 0
            if stuck >= 3:
                # Nothing will ever start these; a task left behind would run unasked the next time.
                self.cancel_own()
                raise self.h3_issue(status)
            time.sleep(1)

    def cancel_own(self):
        """Stop this command's tasks and leave the other waiting ones."""
        if not self.own:
            return
        project = self.saved["project"]["id"] if self.saved and self.saved["project"] else self.project["id"]
        try:
            for _ in range(20):
                self.saved = self.worker.call("state")
                rows = [row for row in self.tasks(self.own) if row["state"] in ACTIVE]
                for row in rows:
                    if row["state"] != "cancelling":
                        self.worker.call("queue.cancel", {"project": project, "id": row["id"]})
                if not rows:
                    break
                time.sleep(.5)
        except ValueError:
            pass  # The worker is already gone; its next start marks the tasks as interrupted.
        self.own = []

    def outcome(self, rows):
        from . import view
        ids = {row["id"] for row in rows}
        return {"status": "done" if all(row["state"] == "done" for row in rows) else "failed",
                "tasks": [view.job(row) for row in rows],
                "clips": [view.source(self, row) for row in self.project["sources"] if row["id"] in ids],
                "finished": [view.render(self, row) for row in self.project["renders"] if row["id"] in ids]}

    def enqueue(self, method, *, wait, **params):
        """Put work in the queue, then either wait for it or say how to run it."""
        reply = self.call(method, **params)
        ids = reply["enqueued"]
        if wait:
            return self.follow(ids)
        return {"status": "queued", "tasks": ids, "next": "rift-frame queue run"}
