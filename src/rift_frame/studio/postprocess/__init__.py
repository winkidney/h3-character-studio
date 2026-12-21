"""Palette post-processing, kept apart from the rest of Studio.

- `engine`: the algorithm (palette extraction, rules, mapping, accent protection). Only numpy, Pillow and the
  standard library; it never imports Studio, so it also runs from the command line (`cli`).
- `project`: settings stored in a project, original-frame lookup, the `post-cache/` canvas frames, dialog previews,
  export variants and the profile library.

Studio uses only this module's names:
- `Tool(home)`: `call()` for every `post.*` operation, `frame()` for a canvas frame (`issue()` says why a finished
  version's frame fell back to the finished frame, `reset()` forgets that), `exporter()` for export.
- `GLOBAL_OPS`, `PROJECT_OPS`, `SAVES` and `BACKGROUND` say which operations need a project, which change it and
  which may run beside commands.
- `shared()` cleans the settings a shared project carries.

`Project.export(post=...)` takes the object `exporter()` returns: `variant(render, variant, directory)` writes a
post-processed variant folder and returns its manifest path, `files()` gives the palette files for the export root
and `summary()` the `character.json` entry.
"""
import threading
from pathlib import Path


def _adapter():
    # Imported on first use, so the engine and the command line never load the Studio modules the adapter needs.
    from . import project
    return project


GLOBAL_OPS = frozenset({"post.file", "post.profiles", "post.profile.save", "post.profile.delete",
                        "post.profile.import", "post.profile.export"})
PROJECT_OPS = frozenset({"post.state", "post.preview", "post.colors", "post.pick", "post.save"})
# Project operations that change the project: Studio answers them with its refreshed state, like `project.save`.
SAVES = frozenset({"post.save"})
# Reads that may run beside a running command (`post.asset` is the canvas frame behind `frame()`).
BACKGROUND = frozenset({"post.asset", "post.file", "post.state", "post.preview", "post.colors", "post.pick",
                        "post.profiles"})


def shared(value):
    """Settings a shared project carries, cleaned; samples and the palette are rebuilt on the receiving side."""
    return _adapter().shared(value)


class Tool:
    """Palette post-processing for one Studio home folder."""

    def __init__(self, home):
        self.home = home
        self.profiles = _adapter().Profiles(home)
        # project root -> finished version id -> why its last canvas frame was shown unprocessed. Frames are served
        # from several threads, so each version keeps its own entry and one good frame does not hide another's failure.
        self.issues = {}
        self.lock = threading.Lock()

    def call(self, method, args, project=None):
        """Run one `post.*` operation; `PROJECT_OPS` need the open project."""
        _project = _adapter()
        if method in PROJECT_OPS:
            if project is None:
                raise ValueError("Open a project first")
            if method == "post.state":
                return _project.state(project, args.get("settings"))
            if method == "post.preview":
                return _project.preview(project, self.home, args)
            if method == "post.colors":
                return _project.colours(project, args)
            if method == "post.pick":
                return _project.pick(project, args)
            _project.save(project, args.get("settings"))
            self.reset(project.root)
            return None
        if method == "post.file":
            return _project.preview_file(self.home, args.get("batch"), args.get("name"))
        if method == "post.profiles":
            return self.profiles.list()
        if method == "post.profile.save":
            return {"id": self.profiles.save(args.get("profile"), args.get("id")), "profiles": self.profiles.list()}
        if method == "post.profile.delete":
            self.profiles.delete(args.get("id"))
            return {"profiles": self.profiles.list()}
        if method == "post.profile.import":
            return {"id": self.profiles.import_file(args["path"]), "profiles": self.profiles.list()}
        if method == "post.profile.export":
            return _project.Profiles.export_file(args.get("profile"), args["path"])
        raise ValueError("Unknown post-processing operation")

    def frame(self, project, path):
        """File to show for a finished sprite frame: its post-processed copy when the project turns it on. When that
        copy cannot be made the finished frame is shown as it is, and `issue()` says why."""
        adapter = _adapter()
        parts = Path(path).parts
        version = parts[1] if len(parts) > 1 else path
        try:
            out = adapter.cached_frame(project, path)
        except adapter.NotAFrame:
            raise
        except (ValueError, OSError) as error:
            with self.lock:
                self.issues.setdefault(str(project.root), {})[version] = str(error)
            return project.asset_path(path)
        with self.lock:
            self.issues.get(str(project.root), {}).pop(version, None)
        return out

    def issue(self, root, versions):
        """Why a canvas frame of one of `versions` (finished version ids still in the project at `root`) was last
        shown without post-processing, or None."""
        with self.lock:
            found = self.issues.get(str(root), {})
            return next((found[v] for v in versions if v in found), None)

    def reset(self, root):
        """Forget recorded frame failures, after new settings or on opening the project."""
        with self.lock:
            self.issues.pop(str(root), None)

    @staticmethod
    def exporter(project):
        """The export hook for `Project.export(post=...)`, or None when post-processing is off."""
        return _adapter().exporter(project)
