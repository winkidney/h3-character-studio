"""Small file and picture helpers, so that the package needs nothing from outside itself and ComfyUI."""
import hashlib
import json
from pathlib import Path
import re
import tempfile

from PIL import Image, ImageColor


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", value):
        raise ValueError("IDs must contain 1..80 letters, numbers, underscores or hyphens")
    return value


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    path = Path(path)
    # Atomic: the application reads a file as soon as it exists.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    Path(stream.name).replace(path)


def input_file(name, sha256):
    """A file the application put in ComfyUI's input folder, only if it is still the one the graph was made for."""
    import folder_paths
    root = Path(folder_paths.get_input_directory()).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Reference inputs must stay inside the runtime input folder")
    if digest(path) != sha256:
        raise ValueError(f"The confirmed input changed: {name}")
    return path


def prepare_reference(image, background, width, height, *, allow_upscale=True):
    """Fit an RGBA reference onto the key-colour canvas.

    The application prepares the same picture for its other engines; tests/test_comfy_plugin.py keeps both alike.
    """
    image = image.convert("RGBA")
    scale = min(width / image.width, height / image.height)
    if not allow_upscale:
        scale = min(scale, 1.0)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.NEAREST)
    result = Image.new("RGBA", (width, height), (*ImageColor.getrgb(background)[:3], 255))
    result.alpha_composite(image, ((width - image.width) // 2, (height - image.height) // 2))
    return result.convert("RGB")
