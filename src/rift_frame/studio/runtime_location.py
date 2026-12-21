"""Resolve a local H3 environment without installing or starting it."""
from dataclasses import dataclass
from pathlib import Path

from .. import core
from .install import interpreter, read_json
from .messages import Notice


@dataclass(frozen=True)
class Layout:
    python: Path
    comfy: Path
    birefnet: Path

    @classmethod
    def packed(cls, root):
        return cls(interpreter(root), root / "sources/comfy", root / "sources/birefnet")

    @classmethod
    def configured(cls, path):
        if not path.is_file() or path.stat().st_size > 128 * 1024:
            raise ValueError("Choose a local H3 runtime configuration JSON")
        path = path.resolve(strict=True)
        info = read_json(path)
        fields = (info.get("python"), info.get("comfy"), info.get("birefnet")) if isinstance(info, dict) else ()
        if isinstance(info, dict) and isinstance(info.get("sources"), dict):
            fields = (info.get("python"), info["sources"].get("comfyui"), info["sources"].get("birefnet"))
        if len(fields) != 3 or not all(isinstance(value, str) and value.strip() for value in fields):
            raise ValueError("The runtime configuration needs python, comfy and birefnet paths")
        # Keep the venv entry point. Resolving its final symlink can invoke
        # system Python and lose the CUDA environment entirely.
        return cls(*((path.parent / Path(value).expanduser()).absolute() for value in fields))

    @classmethod
    def from_path(cls, path):
        if path.is_dir():
            config = next((path / name for name in ("dev-runtime.json", "runtime.json") if (path / name).is_file()), None)
            layout = cls.configured(config) if config else cls.packed(path)
        else:
            layout = cls.configured(path)
        if not layout.python.is_file():
            raise ValueError(f"Runtime Python not found: {layout.python}")
        if not (layout.comfy / "main.py").is_file():
            raise ValueError(f"ComfyUI main.py not found in {layout.comfy}")
        if not (layout.birefnet / "birefnet/models/birefnet.py").is_file():
            raise ValueError(f"BiRefNet sources not found in {layout.birefnet}")
        return layout

    def record(self):
        return dict(python=str(self.python), comfy=str(self.comfy), birefnet=str(self.birefnet))


@dataclass(frozen=True)
class Location:
    path: Path
    source: str
    layout: Layout | None = None
    detail: str | None = None


class RuntimeLocations:
    def __init__(self, pack, checkout=None, override=None):
        self.pack = pack
        self.checkout = Path(checkout) if checkout else None
        self.override = ((self.checkout or Path.cwd()) / Path(override).expanduser()).absolute() if override else None
        self.preference = pack.home / "local-runtime.json"

    @property
    def allows_local(self):
        return self.checkout is not None

    @staticmethod
    def candidate(path, source):
        try:
            return Location(path, source, Layout.from_path(path))
        except (OSError, ValueError, RuntimeError) as error:
            return Location(path, source, detail=str(error)[:650])

    def locate(self):
        if not self.allows_local:
            return Location(self.pack.root, "installed", Layout.packed(self.pack.root)) if self.pack.ready() else None
        if self.preference.exists():
            try:
                path = Path(read_json(self.preference)["path"]).expanduser().absolute()
            except (OSError, ValueError, TypeError, KeyError) as error:
                return Location(self.preference, "manual", detail=str(error)[:650])
            return self.candidate(path, "manual")
        failed = None
        if self.override:
            location = self.candidate(self.override, "override")
            if location.layout:
                return location
            failed = location
        if self.pack.ready(development=True):
            return Location(self.pack.root, "installed", Layout.packed(self.pack.root))
        local = self.checkout / ".runtime"
        config = self.pack.home / "dev-runtime.json"
        candidates = [config] if config.is_file() else []
        if any(marker.is_file() for marker in (local / "runtime.json", local / "dev-runtime.json", interpreter(local))):
            candidates.append(local)
        for path in candidates:
            location = self.candidate(path, "automatic")
            if location.layout:
                return location
            failed = failed or location
        return failed

    def select(self, path=None):
        if not self.allows_local:
            raise Notice("error.runtimeRequired", "Install or import the verified release runtime in Settings")
        if path is None:
            self.preference.unlink(missing_ok=True)
            return
        path = Path(path).expanduser().absolute()
        location = self.candidate(path, "manual")
        if not location.layout:
            raise Notice("h3Setup.invalidRuntime", location.detail)
        core.write_json(self.preference, {"path": str(path)})
