"""Tell the user when a newer Studio release is out; installing stays manual.

slassgear.com publishes ``latest.json`` from its download catalogue. GitHub is often
unreachable for the users this serves, so the website is the only source. The notice
links to a download page fixed in the app, never to a URL from the response.
"""
import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import install
from .matting_tool import version_key

# Published address that released builds already read; the site serves no other path for SG-01 yet.
UPDATE_URL = "https://slassgear.com/downloads/h3-character-studio/latest.json"
SCHEMA = "h3studio.release"
MAX_RESPONSE = 16 * 1024
MAX_NOTES = 600
# A whole check, DNS included, ends well before Electron gives up waiting for the worker to exit (10 s).
DEADLINE = 8


def validate(data):
    """Return (version, notes) from a release record, or raise ValueError."""
    if not (isinstance(data, dict) and data.get("schema") == SCHEMA and data.get("schema_version") == 1):
        raise ValueError("Not a Studio release record")
    version = data.get("version")
    version_key(version)
    notes = data.get("notes", "")
    if not isinstance(notes, str) or len(notes) > MAX_NOTES:
        raise ValueError("Release notes must be a short string")
    return version, notes


def failure_key(error):
    if isinstance(error, urllib.error.HTTPError):
        return "update.unavailable"
    if isinstance(error, (OSError, http.client.HTTPException)):
        return "update.offline"
    return "update.invalid"


class UpdateCheck:
    """The last good answer is kept in ``<home>/update-check.json`` so restarts within ``max_age`` stay offline."""

    def __init__(self, home=None, url=UPDATE_URL, *, current=None, opener=urllib.request.urlopen, deadline=DEADLINE):
        self.url, self.opener, self.deadline = url, opener, deadline
        self.current = current or install.RELEASE.lstrip("v")
        self.file = Path(home) / "update-check.json" if home else None
        self.lock = threading.Lock()
        self.checked = self.load()

    def load(self):
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
            latest, notes = validate({"schema": SCHEMA, "schema_version": 1, "version": saved["latest"], "notes": saved["notes"]})
            at = saved["checked_at"]
            if type(at) not in (int, float) or at > time.time():
                return None
            return dict(latest=latest, notes=notes, error=None, checked_at=at)
        except (AttributeError, OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, checked):
        if not self.file:
            return
        temporary = self.file.with_name(self.file.name + ".tmp")
        try:
            temporary.write_text(json.dumps({k: checked[k] for k in ("latest", "notes", "checked_at")}), encoding="utf-8")
            temporary.replace(self.file)
        except OSError:
            pass  # Only the next startup asks the website again.

    def read(self):
        parsed = urllib.parse.urlsplit(self.url)
        if parsed.scheme != "https" or parsed.username or parsed.password:
            raise ValueError("Release information must come over HTTPS")
        # A generic client name: no user or project details leave the machine.
        request = urllib.request.Request(self.url, headers={"User-Agent": "RiftFrame"})
        with self.opener(request, timeout=self.deadline) as response:
            data = response.read(MAX_RESPONSE + 1)
        if len(data) > MAX_RESPONSE:
            raise ValueError("Release information is larger than allowed")
        return json.loads(data)

    def fetch(self):
        """Read the record on a daemon thread so a stalled network cannot hold the worker past ``deadline``."""
        box = {}

        def run():
            try:
                box["record"] = validate(self.read())
            except Exception as error:  # Anything the website or network does is reported, never raised.
                box["error"] = error
        thread = threading.Thread(target=run, name="studio-update-check", daemon=True)
        thread.start()
        thread.join(self.deadline)
        if "record" in box:
            return box["record"]
        raise box.get("error") or TimeoutError("The update check took too long")

    def check(self, *, max_age=None):
        """Return the saved answer when it is younger than ``max_age`` seconds, otherwise ask the website."""
        with self.lock:
            checked = self.checked
            if not (max_age is not None and checked and not checked["error"] and time.time() - checked["checked_at"] < max_age):
                try:
                    latest, notes = self.fetch()
                    checked = dict(latest=latest, notes=notes, error=None, checked_at=time.time())
                    self.save(checked)
                except Exception as error:
                    # Offline is normal; failures are not saved, so the next startup tries again.
                    checked = dict(latest=None, notes="", error=failure_key(error), checked_at=time.time())
                self.checked = checked
        newer = bool(checked["latest"]) and version_key(checked["latest"]) > version_key(self.current)
        return {"current": self.current, "latest": checked["latest"], "notes": checked["notes"] if newer else "",
                "newer": newer, "error": checked["error"], "checked_at": checked["checked_at"]}
