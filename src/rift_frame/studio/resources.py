"""Where the files that ship beside the code are, for every way Rift Frame is installed.

- desktop: `<bundle>/source` next to `sample`, `presets`, `skills`, `matting`, `cadence` and `runtime-pin.txt`;
- checkout: `src` next to `examples` and `skills`;
- wheel: `<prefix>/share/rift-frame/` with `examples` and `skills`, put there by pip or uv.
"""
from dataclasses import dataclass
import os
from pathlib import Path
import sys

from .messages import Notice

APP, LEGACY_APP = "Rift Frame", "H3 Character Studio"


@dataclass(frozen=True)
class Resources:
    kind: str
    source: Path  # goes on PYTHONPATH
    sample: Path
    presets: Path
    skills: Path
    pin: Path | None = None
    tools: Path | None = None  # holds `matting` and `cadence`
    checkout: Path | None = None


def locate(source=None, prefix=None):
    source = Path(source or Path(__file__).resolve().parents[2])
    root = source.parent
    if (root / "runtime-pin.txt").is_file():
        return Resources("desktop", source, root / "sample", root / "presets", root / "skills",
                         root / "runtime-pin.txt", root)
    if source.name == "src" and (root / "examples/desktop").is_dir():
        return Resources("checkout", source, root / "examples/desktop", root / "examples/presets", root / "skills", checkout=root)
    share = Path(prefix or sys.prefix) / "share/rift-frame"
    examples = share / "examples"
    if (examples / "desktop").is_dir():
        return Resources("wheel", source, examples / "desktop", examples / "presets", share / "skills")
    raise Notice("startup.incomplete", f"This Rift Frame installation lacks its samples and presets ({examples}). Reinstall it.",
                 {"path": str(examples)})


def user_data():
    """The folder Electron keeps per-user application data in."""
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def default_home():
    """The desktop app's data folder, so projects, weights and settings are the same ones."""
    base = user_data()
    if not (base / APP).exists() and (base / LEGACY_APP).is_dir():
        # The desktop app moves that folder on its first start, unless the new one already exists.
        raise Notice("startup.legacyData", f"Your data is still in {base / LEGACY_APP}. Open the Rift Frame desktop app "
                     "once so that it moves the data, close it, then run this command again.", {"path": str(base / LEGACY_APP)})
    return base / APP / "workshop"
