"""Palette post-processing, kept apart from the rest of Studio.

- `engine`: the algorithm (palette extraction, rules, mapping, accent protection). Only numpy, Pillow and the
  standard library; it never imports Studio, so it also runs from the command line (`cli`).
- `project`: settings stored in a project, original-frame lookup, the `post-cache/` canvas frames, dialog previews,
  export variants and the profile library.

Studio uses only this module's names:
- `Tool(home)`: `call()` for every `post.*` operation, `frame()` for a canvas frame, `exporter()` for export.
- `GLOBAL_OPS`, `PROJECT_OPS`, `SAVES` and `BACKGROUND` say which operations need a project, which change it and
  which may run beside commands.
- `shared()` cleans the settings a shared project carries.

`Project.export(post=...)` takes the object `exporter()` returns: `variant(render, variant, directory)` writes a
post-processed variant folder and returns its manifest path, `files()` gives the palette files for the export root
and `summary()` the `character.json` entry.
"""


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

    @staticmethod
    def frame(project, path):
        """File to show for a finished sprite frame: its post-processed copy when the project turns it on."""
        return _adapter().cached_frame(project, path)

    @staticmethod
    def exporter(project):
        """The export hook for `Project.export(post=...)`, or None when post-processing is off."""
        return _adapter().exporter(project)
