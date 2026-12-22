"""One Studio worker per data folder.

Opening a project marks work that was running as interrupted, and two workers would compete for the GPU, so the
desktop app and the command line take turns. The operating system drops the lock when its process ends, however it
ends. Who holds it is kept in a second file: Windows refuses reads of a locked region.
"""
import errno
import json
import os
from pathlib import Path
import time

from .. import core
from .messages import Notice

if os.name == "nt":
    import msvcrt
else:
    import fcntl

LOCK, OWNER = "studio.lock", "studio-owner.json"
HELD = {errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)}


def unusable(home, error):
    reason = getattr(error, "strerror", None) or str(error)
    return Notice("startup.homeUnusable", f"Rift Frame cannot use its data folder {home}: {reason}",
                  {"path": str(home), "reason": reason})


def busy(owner):
    """Say who holds the data folder, so the user knows what to close or wait for."""
    values = {key: owner[key] for key in ("command", "pid", "started") if owner.get(key) is not None}
    if owner.get("kind") == "gui":
        return Notice("startup.busyGui", f"The Rift Frame desktop app is open (PID {owner.get('pid')}). Close it first.",
                      values)
    if owner.get("kind") == "cli":
        return Notice("startup.busyCli", f"Another command is using Rift Frame: {owner.get('command')} "
                      f"(PID {owner.get('pid')}). Wait for it to finish or stop it first.", values)
    return Notice("startup.busyOther", "Another Rift Frame process is using this data folder. Close it first.", values)


def try_lock(descriptor):
    try:
        if os.name == "nt":
            os.lseek(descriptor, 0, os.SEEK_SET)
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in HELD:
            return False
        raise
    return True


def unlock(descriptor):
    if os.name == "nt":
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def read_owner(home):
    try:
        owner = json.loads((Path(home) / OWNER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return owner if isinstance(owner, dict) else {}


def holder(home):
    """The process using this data folder now, {} when it did not say who it is, or None when it is free."""
    path = Path(home) / LOCK
    if not path.is_file():
        return None
    try:
        descriptor = os.open(path, os.O_RDWR)
    except OSError as error:
        raise unusable(home, error) from error
    try:
        if not try_lock(descriptor):
            return read_owner(home)
        unlock(descriptor)
        return None
    finally:
        os.close(descriptor)


class HomeLock:
    def __init__(self, home, *, kind, command=None):
        self.home = Path(home)
        self.owner = {"kind": kind, "command": command, "pid": os.getpid(), "started": time.time()}
        self.descriptor = None

    def acquire(self, wait=3.0):
        """`wait` covers a quick command or an app that is just closing, and the instant `holder` looks."""
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(self.home / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError as error:
            raise unusable(self.home, error) from error
        try:
            end = time.monotonic() + wait
            while not try_lock(descriptor):
                if time.monotonic() >= end:
                    raise busy(read_owner(self.home))
                time.sleep(.1)
            self.descriptor = descriptor
            core.write_json(self.home / OWNER, self.owner)
        except OSError as error:
            self.descriptor = None
            os.close(descriptor)
            raise unusable(self.home, error) from error
        except Notice:
            os.close(descriptor)
            raise
        return self

    def release(self):
        if self.descriptor is None:
            return
        (self.home / OWNER).unlink(missing_ok=True)
        unlock(self.descriptor)
        os.close(self.descriptor)
        self.descriptor = None
