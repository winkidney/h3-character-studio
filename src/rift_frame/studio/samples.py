"""Bundled character samples: one verified ZIP each, unpacked on first open.

A sample ZIP holds finished frames as lossless WebP (PNG is already deflated,
so zipping PNGs saves almost nothing). The first time a sample is opened its
frames are decoded to PNG under <home>/sample-cache/<id>/<digest>/ and every
frame is checked against the RGBA digest recorded when the sample was built.
Reference images come from the shipped preset catalog, not from the ZIP.
"""
import hashlib
import io
import json
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image

from .. import core
from .messages import Notice
from .install import read_json

INDEX = "samples/index.json"
MAX_MEMBERS = 20000
MAX_UNPACKED = 2 * 1024 ** 3


def rgba_digest(image):
    """Digest of the decoded pixels, independent of how the file was encoded."""
    rgba = image.convert("RGBA")
    return hashlib.sha256(f"{rgba.width}x{rgba.height}:".encode() + rgba.tobytes()).hexdigest()


def safe_member(name):
    pure = PurePosixPath(name)
    if pure.is_absolute() or not pure.parts or any(p in ("", ".", "..") for p in pure.parts) or "\\" in name:
        raise ValueError(f"Unsafe path in the sample package: {name}")
    return pure


class Samples:
    def __init__(self, folder, home):
        self.root = Path(folder).resolve()
        self.cache = Path(home) / "sample-cache"
        index = self.root / INDEX
        self.entries = {}
        if index.is_file():
            data = read_json(index)
            if data.get("version") != 1:
                raise ValueError("Unsupported Studio sample index")
            self.entries = {row["id"]: row for row in data["samples"]}

    def choices(self):
        return [{"id": key, "name": row["name"], "preset": row["preset"], "summary": row["summary"]}
                for key, row in self.entries.items()]

    def entry(self, key=None):
        if key is None and self.entries:
            return next(iter(self.entries.values()))
        if not isinstance(key, str) or key not in self.entries:
            raise ValueError("Unknown Studio sample")
        return self.entries[key]

    def preview(self, key):
        row = self.entry(key)
        path = core.contained(self.root, "samples/" + row["preview"]["path"])
        if path.suffix != ".webp" or core.digest(path) != row["preview"]["sha256"]:
            raise ValueError("Sample preview does not match the index")
        return path

    def unpacked(self, key):
        """Return the folder with sample.json and PNG frames, unpacking once."""
        row = self.entry(key)
        folder = self.cache / row["id"] / row["sha256"][:16]
        if (folder / "sample.json").is_file():
            return folder
        archive = core.contained(self.root, "samples/" + row["zip"])
        if core.digest(archive) != row["sha256"]:
            raise Notice("sample.corrupt", "The bundled sample does not match its checksum; reinstall Studio")
        folder.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".unpack-", dir=folder.parent) as temp:
            stage = Path(temp) / "sample"
            stage.mkdir()
            with zipfile.ZipFile(archive) as bundle:
                members = [m for m in bundle.infolist() if not m.is_dir()]
                if len(members) > MAX_MEMBERS or sum(m.file_size for m in members) > MAX_UNPACKED:
                    raise Notice("sample.corrupt", "The bundled sample is too large")
                meta = None
                for member in members:
                    pure = safe_member(member.filename)
                    data = bundle.read(member)
                    if str(pure) == "sample.json":
                        meta = json.loads(data.decode("utf-8"))
                        continue
                    out = stage.joinpath(*pure.parts)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(data)
            if not meta or meta.get("version") != 2 or meta.get("id") != row["id"]:
                raise Notice("sample.corrupt", "The bundled sample has no matching sample.json")
            for clip in meta["clips"]:
                pngs, digests = [], []
                for name, expected in zip(clip["frames"], clip["frame_rgba"], strict=True):
                    source = core.contained(stage, name)
                    with Image.open(source) as image:
                        image.load()
                        if rgba_digest(image) != expected:
                            raise Notice("sample.corrupt", f"A frame of {clip['key']} does not match the sample")
                        target = source.with_suffix(".png")
                        image.convert("RGBA").save(target, optimize=False, compress_level=1)
                    source.unlink()
                    # Named from the member path: contained() resolves the stage, which on Windows can turn
                    # a short temp path (RUNNER~1) into its long form and break relative_to().
                    pngs.append(str(PurePosixPath(name).with_suffix(".png")))
                    digests.append(core.digest(target))
                # Ingest re-checks the decoded files against this list.
                clip["frames"], clip["frame_sha256"] = pngs, digests
            core.write_json(stage / "sample.json", meta)
            if folder.exists():
                shutil.rmtree(folder)
            stage.replace(folder)
        return folder

    def meta(self, key):
        return read_json(self.unpacked(key) / "sample.json")


def build_zip(dest, meta, files):
    """Write a sample ZIP. `files` maps archive names to bytes; frames must be WebP."""
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        bundle.writestr("sample.json", json.dumps(meta, ensure_ascii=False, indent=1))
        for name, data in sorted(files.items()):
            safe_member(name)
            # WebP is already compressed; storing avoids a second pass.
            bundle.writestr(name, data, zipfile.ZIP_STORED if name.endswith(".webp") else zipfile.ZIP_DEFLATED)


def webp_bytes(image):
    buffer = io.BytesIO()
    image.convert("RGBA").save(buffer, "WEBP", lossless=True, quality=100, method=6, exact=True)
    return buffer.getvalue()
