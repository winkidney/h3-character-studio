"""Offline bundle: one JSON file next to runtime parts, unpacked model weights and, optionally, the tela engine.

The bundle file itself is not trusted. Every component is checked against data this
Studio build already pins: the runtime manifest SHA-256, the model lock and the tela lock.
A bundle with the tela archive serves both engines; one without it serves ComfyUI only. Bundles made since
0.4.1 also carry the pinned FFmpeg archive tela needs; with an older bundle Studio downloads it.
"""
from pathlib import Path
import re

from .. import setup
from . import install
from .messages import Notice

SCHEMA = "rift-frame-offline-bundle"
MAX_BYTES = 256 * 1024
COPY_RESERVE = 64 * 1024**2


def bundle_name():
    return f"rift-frame-offline-{install.RELEASE}-{install.platform_id()}"


def model_entry(row):
    """Bundles use the same folder layout as a model folder, so 'use in place' can select it."""
    return "models/" + setup.model_path(Path(""), row).as_posix()


class Bundle:
    def __init__(self, path):
        path = Path(path).expanduser()
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise Notice("bundle.invalid", "Choose the rift-frame-offline-….json file from an offline bundle")
        self.path = path.resolve(strict=True)
        self.folder = self.path.parent
        try:
            info = install.read_json(self.path)
        except (OSError, ValueError) as error:
            raise Notice("bundle.invalid", f"Offline bundle file is not valid JSON: {error}") from error
        if not isinstance(info, dict) or info.get("schema") != SCHEMA or info.get("schema_version") != 1:
            raise Notice("bundle.invalid", "This file is not a Rift Frame offline bundle")
        self.info = info
        self.runtime = self.parse_runtime(info.get("runtime"))
        self.models = self.parse_models(info.get("models") or [])
        self.tela = self.parse_tela(info.get("tela"))
        if not self.runtime and not self.models and not self.tela:
            raise Notice("bundle.empty", "The offline bundle contains neither a runtime nor model weights")

    def parse_runtime(self, value):
        if value is None:
            return None
        name = value.get("manifest") if isinstance(value, dict) else None
        if not isinstance(name, str) or not re.fullmatch(r"h3-runtime-[A-Za-z0-9._-]+\.json", name):
            raise Notice("bundle.invalid", "The bundle's runtime entry is invalid")
        return self.folder / name

    def parse_tela(self, value):
        self.tela_tools = self.tela_library = None
        if value is None:
            return None
        _, asset = install.tela_asset()
        name = value.get("archive") if isinstance(value, dict) else None
        if name != asset["name"] or value.get("size") != asset["size"] or value.get("sha256") != asset["sha256"]:
            raise Notice("bundle.telaMismatch", "The bundle's tela engine does not match this Studio build")
        tools = value.get("ffmpeg")
        if tools is not None:
            _, pinned = install.ffmpeg_asset()
            if not isinstance(tools, dict) or any(tools.get(key) != pinned[key] for key in ("name", "size", "sha256")):
                raise Notice("bundle.telaMismatch", "The bundle's FFmpeg tools do not match this Studio build")
            self.tela_tools = self.folder / pinned["name"]
        library = value.get("rtx20")
        if library is not None:
            _, pinned = install.rtx20_asset()
            if not isinstance(library, dict) or any(library.get(key) != pinned[key] for key in ("name", "size", "sha256")):
                raise Notice("bundle.telaMismatch", "The bundle's tela library for RTX 20 does not match this Studio build")
            self.tela_library = self.folder / pinned["name"]
        return self.folder / name

    def tela_status(self, tela):
        if not self.tela:
            return dict(included=False)
        status = dict(included=True, installed=bool(tela and tela.complete()), size=tela.missing_size() if tela else 0,
                      issue=None, skipped=tela is None or bool(tela.override))
        if not status["installed"] and not status["skipped"]:
            wanted = []
            if not tela.issue() and not tela.engine_ready():
                wanted.append((self.tela, tela.asset["size"]))
                if tela.beta and self.tela_library:
                    wanted.append((self.tela_library, tela.library_asset["size"]))
                elif tela.beta:
                    # Only cards of the RTX 20 series need this file, so a bundle may leave it out.
                    status["download"] = tela.library_asset["size"]
            if self.tela_tools and not tela.tools_ready():
                wanted.append((self.tela_tools, tela.tools_asset["size"]))
            for path, size in wanted:
                if not path.is_file() or path.stat().st_size != size:
                    status["issue"] = {"key": "bundle.fileMissing", "values": {"file": path.name}}
                    break
        return status

    def parse_models(self, rows):
        if not isinstance(rows, list):
            raise Notice("bundle.invalid", "The bundle's model list is invalid")
        locked = {row["id"]: row for row in setup.models()}
        result = {}
        for row in rows:
            ident = row.get("id") if isinstance(row, dict) else None
            lock = locked.get(ident)
            if not lock or ident in result:
                raise Notice("bundle.invalid", f"Unknown or repeated model in bundle: {ident}")
            # Size, hash and layout must equal this build's lock; a bundle cannot introduce other weights.
            if row.get("size") != lock["size"] or row.get("sha256") != lock["sha256"] or row.get("path") != model_entry(lock):
                raise Notice("bundle.modelMismatch", f"Bundle model does not match this Studio build: {ident}")
            result[ident] = dict(lock, source=self.folder / row["path"])
        return result

    def runtime_status(self, pack):
        if not self.runtime:
            return dict(included=False)
        status = dict(included=True, installed=pack.ready(), size=0, issue=None, skipped=False)
        if status["installed"]:
            return status
        if not pack.manifest_sha256:
            # Source checkouts use a local runtime and never install a pinned release pack.
            status["skipped"] = True
            return status
        try:
            _, parts = pack.manifest(self.runtime)
            status["size"] = sum(row["size"] for row in parts)
            for row in parts:
                part = self.folder / row["name"]
                if not part.is_file() or part.stat().st_size != row["size"]:
                    status["issue"] = {"key": "bundle.partMissing", "values": {"file": row["name"]}}
                    break
        except (OSError, ValueError) as error:
            status["issue"] = {"key": "bundle.runtimeMismatch", "detail": str(error)[:400]}
        return status

    def inspect(self, models, pack, tela=None):
        summary = models.inspect()
        current = {row["id"]: row for row in summary["files"]}
        rows, copy_bytes = [], 0
        for lock in setup.models():
            entry = self.models.get(lock["id"])
            row = dict(id=lock["id"], size=lock["size"], included=bool(entry), present=current[lock["id"]]["status"] == "found")
            if entry:
                try:
                    ok = entry["source"].is_file() and entry["source"].stat().st_size == lock["size"]
                except OSError:
                    ok = False
                row["issue"] = None if ok else {"key": "bundle.fileMissing", "values": {"file": entry["source"].name}}
                if not row["present"]:
                    copy_bytes += lock["size"]
            rows.append(row)
        runtime = self.runtime_status(pack)
        engine = self.tela_status(tela)
        complete = len(self.models) == len(rows)
        valid_models = not any(row.get("issue") for row in rows)
        return dict(path=str(self.path), name=self.path.name, release=self.info.get("release"),
                    runtime=runtime, tela=engine, models=rows, target_root=summary["root"], free_bytes=summary["free_bytes"],
                    copy_bytes=copy_bytes, copy_required_bytes=copy_bytes + COPY_RESERVE if copy_bytes else 0,
                    can_reference=complete,
                    reference_active=complete and valid_models and Path(summary["root"]) == (self.folder / "models").resolve(),
                    ready=not runtime.get("issue") and not engine.get("issue") and valid_models)

    def install(self, models, pack, progress, *, mode="copy", expected_target=None, cancelled=lambda: False,
                tela=None):
        if mode not in ("copy", "reference"):
            raise ValueError("Unknown bundle import mode")
        report = self.inspect(models, pack, tela)
        if mode == "copy" and self.models and expected_target is not None and Path(expected_target) != Path(report["target_root"]):
            raise Notice("bundle.targetChanged", "The model directory changed after this bundle was reviewed")
        if not report["ready"]:
            issue = (report["runtime"].get("issue") or report["tela"].get("issue")
                     or next(row["issue"] for row in report["models"] if row.get("issue")))
            raise Notice(issue["key"], issue.get("detail") or "The offline bundle is incomplete", issue.get("values"))
        if mode == "reference" and not report["can_reference"]:
            raise Notice("bundle.referenceIncomplete", "Use in place needs all model weights inside the bundle")
        runtime_step = bool(self.runtime and not report["runtime"]["installed"] and not report["runtime"]["skipped"])
        tela_step = bool(self.tela and not report["tela"]["installed"] and not report["tela"]["skipped"])
        steps = int(bool(self.models)) + int(runtime_step) + int(tela_step)
        step = 0
        if self.models:
            step += 1
            if mode == "reference":
                # Hash in place once: transfer damage is likely, and later checks only look at paths.
                total = sum(row["size"] for row in self.models.values())
                meter = install.Meter(progress, "progress.verifyBundle", total, step=step, steps=steps)
                for entry in self.models.values():
                    meter.stage("progress.verifyBundle", file=entry["source"].name)
                    install.hash_verified(entry["source"], entry["size"], entry["sha256"], meter, cancelled=cancelled)
            else:
                if report["free_bytes"] is not None and report["free_bytes"] < report["copy_required_bytes"]:
                    raise Notice("setup.noSpace", "Not enough free space in the model folder for these weights")
                root = Path(report["target_root"])
                meter = install.Meter(progress, "progress.copyBundle", report["copy_bytes"], step=step, steps=steps)
                for row in report["models"]:
                    entry = self.models.get(row["id"])
                    if not entry or row["present"]:
                        continue  # Existing weights stay untouched.
                    meter.stage("progress.copyBundle", file=entry["source"].name)
                    install.copy_verified(entry["source"], setup.model_path(root, entry), entry["size"], entry["sha256"],
                                          meter, cancelled=cancelled)
        if runtime_step:
            step += 1
            pack.install(self.runtime, progress, cancelled=cancelled, step=step, steps=steps)
        if tela_step:
            step += 1
            tela.install(self.tela, progress, cancelled=cancelled, step=step, steps=steps, tools_archive=self.tela_tools,
                         library_archive=self.tela_library)
        if mode == "reference":
            # Do not change the active model folder until all requested H3 components have passed.
            install.check_stop(cancelled)
            models.select(self.folder / "models")
        return dict(models=models.inspect(), runtime=pack.ready(), tela=bool(tela and tela.ready()))
