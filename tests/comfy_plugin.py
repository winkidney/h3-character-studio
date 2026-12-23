"""Import modules of the separate ComfyUI package the way ComfyUI does: as a package of its own, outside rift_frame."""
import importlib
from pathlib import Path
import sys
from types import ModuleType

FOLDER = Path(__file__).resolve().parents[1] / "comfyui-rift-frame"


def plugin(module):
    name = "comfyui_rift_frame_under_test"
    if name not in sys.modules:
        # Not its __init__: that one needs a running ComfyUI server.
        package = ModuleType(name)
        package.__path__ = [str(FOLDER)]
        sys.modules[name] = package
    return importlib.import_module(f"{name}.{module}")
