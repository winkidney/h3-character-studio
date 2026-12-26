"""Which command covers each capability of the desktop app.

The app and the command line must offer the same things (CONTRIBUTING.md). Every worker method and every Electron
channel is listed here with its parameters: `CliCommand` names the command and, per parameter, the argument that sets
it or `=why it needs none`; `GuiOnly` says why there is no command. tests/test_cli_parity.py compares this file with
desktop/main.cjs, the worker and the parser, and in development the worker refuses parameters that are not listed, so
the desktop tests fail when the app starts sending something the command line does not know.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class CliCommand:
    path: str | tuple  # the command, or several that share the method
    params: dict = field(default_factory=dict)

    @property
    def paths(self):
        return (self.path,) if isinstance(self.path, str) else self.path


@dataclass(frozen=True)
class GuiOnly:
    reason: str
    params: tuple = ()


COMMON = ("project", "locale")  # sent with every request
PATHS = GuiOnly("Resolves a preview file for the window; commands print absolute paths", ("id", "path", "role", "revision", "mine"))
UNUSED = "Kept for projects and tools of earlier versions; the app no longer calls it"

WORKER = {
    "state": CliCommand("project show"),
    "project.new": CliCommand("project new", {"path": "folder", "preset": "preset", "template": "motions", "name": "name"}),
    "project.open": CliCommand("project open", {"path": "folder"}),
    "project.sample": CliCommand("project sample", {"id": "sample", "reset": "reset"}),
    "project.save": CliCommand(("project rename", "project character", "action add", "action copy", "action set", "action remove",
                                "action from-recipe", "pixels set", "source pin", "source unpin", "export pin", "export skip",
                                "export set"),
                               {"name": "=project rename", "global_prompt": "=project character",
                                "action_nodes": "=the action commands", "pixel_draft": "=pixels set on one clip",
                                "canvas_draft": "=pixels set, source pin and the export commands"}),
    "project.position": CliCommand("canvas move", {"id": "card", "x": "x", "y": "y", "canvas": "=always the current canvas"}),
    "project.hide": CliCommand(("project hide", "project restore"),
                               {"kind": "=known from the id", "ids": "ids", "hidden": "=hide or restore"}),
    "image.check": CliCommand("image check", {"path": "png", "role": "role"}),
    "intake.asset": CliCommand("image check", {"id": "=from the check", "kind": "=both are printed"}),
    "image.import": CliCommand("image import", {"path": "png", "role": "role", "direction": "direction", "fixes": "fix", "fit": "fit"}),
    "image.identity": CliCommand("image set-identity", {"id": "image"}),
    "image.master": CliCommand("image set-master", {"id": "image", "direction": "direction"}),
    "image.fit": CliCommand("image fit", {"ids": "images", "fit": "to"}),
    "image.clearMaster": CliCommand("image clear-master", {"direction": "direction"}),
    "image.ownCharacter": CliCommand("image use-own-character", {"workspace": "=the saved project"}),
    "h3.enqueueNodes": CliCommand("generate", {"workspace": "=the saved project", "actions": "motions"}),
    "h3.recipe": CliCommand("action from-recipe", {"job": "task", "source": "clip"}),
    "h3.details": CliCommand("queue show", {"job": "task"}),
    "h3.previewPrompt": CliCommand("action prompt", {"action": "motion", "direction": "direction",
                                                     "global_prompt": "=the saved character description"}),
    "h3.check": CliCommand("setup check"),
    "h3.prepare": CliCommand("setup online"),
    "source.import": CliCommand("source import", {"paths": "frames", "direction": "direction", "mode": "mode", "label": "name",
                                                  "fps": "fps", "durations": "durations", "workflow": "workflow"}),
    "source.matte_export": CliCommand("source matte-export", {"source": "clip", "folder": "folder"}),
    "source.matte_import": CliCommand("source matte-import", {"source": "clip", "path": "zip", "tool": "tool"}),
    "motionRef.import": CliCommand("motion import", {"path": "video"}),
    "motionRef.update": CliCommand("motion set", {"id": "motion", "fields": "=one option per field"}),
    "motionRef.extract": CliCommand("motion extract", {"id": "motion"}),
    "motionRef.approve": CliCommand("motion approve", {"id": "motion", "approved": "revoke"}),
    "motionRef.remove": CliCommand("motion remove", {"id": "motion"}),
    "motionRef.retryPreview": CliCommand("motion retry-preview", {"id": "motion"}),
    "pixels.enqueue": CliCommand("pixels run", {"source": "targets", "recipe": "=pixels set, and --edge",
                                                "options": "=older form of recipe"}),
    "pixels.edge_failure": CliCommand("pixels failure", {"id": "task"}),
    "sprites.export": CliCommand("export run", {"folder": "folder", "ids": "only", "sizes": "sizes", "formats": "formats",
                                                "zip": "zip", "metadata": "metadata", "original": "original"}),
    "queue.pause": CliCommand(("queue pause", "queue resume"), {"paused": "=pause or resume"}),
    "queue.cancel": CliCommand("queue cancel", {"id": "tasks"}),
    "queue.retry": CliCommand("queue retry", {"id": "task"}),
    "queue.restart": CliCommand("queue retry", {"ids": "task", "workspace": "=the saved project"}),
    "queue.history": CliCommand("queue list", {"before": "before", "failed": "failed", "ids": "=looks up --before"}),
    "queue.archive": CliCommand("queue archive", {"ids": "tasks", "finished": "finished"}),
    "take.delete": CliCommand(("queue delete", "project delete"),
                              {"tasks": "=queue delete", "failed": "=queue delete --failed", "sources": "=project delete",
                               "renders": "=project delete", "preview": "=what is printed without --yes"}),
    "native.open": CliCommand("native open", {"job": "task"}),
    "native.resume": CliCommand("native open"),
    "models.select": CliCommand("setup models", {"path": "folder"}),
    "models.download": CliCommand("setup models"),
    "models.groups": CliCommand("setup show"),
    "models.optionalDownload": CliCommand("setup optional-models", {"group": "download"}),
    "models.optionalChoose": CliCommand("setup optional-models", {"model": "model", "path": "file"}),
    "runtime.select": CliCommand("setup runtime", {"path": "path"}),
    "runtime.auto": CliCommand("setup runtime"),
    "pack.install": CliCommand("setup pack", {"path": "manifest"}),
    "bundle.inspect": CliCommand("setup bundle", {"path": "file"}),
    "bundle.install": CliCommand("setup bundle", {"path": "file", "mode": "in_place", "expected_target": "=from the inspection"}),
    "setup.sources": CliCommand("setup sources", {"models": "models", "runtime": "runtime"}),
    "setup.cancel": CliCommand(("setup online", "setup models", "setup pack", "setup bundle")),  # Ctrl+C
    "engine.select": CliCommand("engine set", {"engine": "engine", "vram_budget": "vram", "ram_budget": "ram", "spark": "spark",
                                               "api_provider": "provider", "api_publish": "publish_pictures"}),
    "tela.install": CliCommand("engine install-tela"),
    "api.key": CliCommand("engine api-key", {"provider": "provider", "key": "=stdin or the environment, never an argument"}),
    "api.tools": CliCommand("engine api-tools"),
    "matting.path": CliCommand("matting path"),
    "matting.update": CliCommand("matting update", {"quiet": "=a command always reports", "max_age": "=always asks again"}),
    "update.check": CliCommand("update", {"max_age": "=always asks again"}),
    "library.refresh": CliCommand("library refresh", {"force": "=always asks again"}),
    "library.open": CliCommand("library open", {"id": "id", "revision": "revision", "mode": "example", "path": "folder",
                                                "basic": "motions", "mine": "mine"}),
    "library.export": CliCommand("library export", {"folder": "folder", "entry": "=one option per field"}),
    "library.save": CliCommand("library save", {"project": "=the open project", "case": "=one option per field"}),
    "library.import": CliCommand("library import", {"path": "file"}),
    "library.update": CliCommand("library rename", {"id": "case", "name": "name", "summary": "summary"}),
    "library.remove": CliCommand("library remove", {"id": "case"}),
    "library.cancel": CliCommand(("library open", "library export", "library save", "library import")),  # Ctrl+C
    "post.state": CliCommand("post show", {"settings": "=post preview tries unsaved settings"}),
    "post.save": CliCommand("post set", {"settings": "=one option per setting"}),
    "post.preview": CliCommand("post preview", {"settings": "=one option per setting", "render": "version", "size": "size",
                                                "highlight": "show_color"}),
    "post.file": CliCommand("post preview", {"batch": "=from the preview", "name": "=every file is printed"}),
    "post.asset": CliCommand("clip sheet", {"path": "clip"}),
    "post.colors": CliCommand("post colors", {"render": "version", "size": "size"}),
    "post.pick": CliCommand("post pick", {"render": "version", "size": "size", "frame": "frame", "x": "x", "y": "y"}),
    "post.profiles": CliCommand("post profile list"),
    "post.profile.save": CliCommand("post profile save", {"profile": "file", "id": "replace"}),
    "post.profile.delete": CliCommand("post profile delete", {"id": "profile"}),
    "post.profile.import": CliCommand("post profile import", {"path": "file"}),
    "post.profile.export": CliCommand("post profile export", {"profile": "profile", "path": "file"}),
    "cadence.set": CliCommand("cadence set", {"settings": "=one option per setting"}),
    "cadence.override": CliCommand("cadence set", {"groups": "targets", "settings": "=one option per setting, or --reset"}),
    "cadence.frames": CliCommand("cadence frames", {"render": "version", "frames": "frames", "copy": "copy"}),
    "cadence.scores": CliCommand("cadence scores", {"render": "version", "size": "size"}),
    "cadence.export": CliCommand("cadence export", {"render": "version", "size": "size", "folder": "folder"}),
    "cadence.import": CliCommand("cadence import", {"render": "version", "path": "file"}),
    "cadence.path": CliCommand("cadence tool"),
    "cadence.update": CliCommand("cadence tool-update", {"quiet": "=a command always reports", "max_age": "=always asks again"}),
    "asset.path": PATHS,
    "preset.asset": PATHS,
    "sample.asset": PATHS,
    "library.preview": PATHS,
    "shutdown.prepare": GuiOnly("Asks before the window closes on running work; a command ends its own worker"),
    "shutdown.renew": GuiOnly("Keeps that question open"),
    "shutdown.abort": GuiOnly("The user kept the window open"),
    "shutdown.commit": GuiOnly("Ends the worker; every command does this by itself"),
    "project.template": GuiOnly(UNUSED, ("id",)),
    "project.edit": GuiOnly(UNUSED, ("draft", "name")),
    "project.saveTemplate": GuiOnly(UNUSED, ("title",)),
    "project.branch": GuiOnly(UNUSED + ". Its parameters are the fields of a motion draft", ("*",)),
    "image.select": GuiOnly(UNUSED, ("id",)),
    "sample.regenerate": GuiOnly(UNUSED + "; `action from-recipe` and `generate` do the same", ("source",)),
    "h3.enqueue": GuiOnly(UNUSED + "; `generate` replaces it", ("*",)),
}

DESKTOP = {
    "studio:read": GuiOnly("Carries the worker requests above"),
    "studio:matting": GuiOnly("Opens the matting workshop, which needs a person at the brush. `source matte-export` and "
                              "`source matte-import` exchange the same files"),
    "studio:cadence": GuiOnly("Opens the timing editor, which needs a person looking at the clip. `cadence frames`, `cadence export` "
                              "and `cadence import` do the same from files"),
    "studio:reveal": GuiOnly("Shows a file in the file manager; commands print its path"),
    "studio:offline-downloads": GuiOnly("Opens a web page in the browser"),
    "studio:open-slassgear": GuiOnly("Opens a web page in the browser"),
    "studio:licenses": GuiOnly("Shows the license files in the file manager; they ship as files with every installation"),
    "studio:confirm-edits": GuiOnly("Asks about unsaved edits; commands save at once"),
    "studio:pending-edits": GuiOnly("Remembers unsaved edits for that question"),
    "studio:invalid-raw": GuiOnly("Remembers half-typed values for that question"),
    "studio:preferences": GuiOnly("Theme, language and preview background of the window"),
    "studio:cli": GuiOnly("Installs or removes the command itself"),
    "studio:choose": GuiOnly("File dialogs; commands take paths"),
}


def allowed(method):
    entry = WORKER.get(method)
    if entry is None:
        return None
    return {*COMMON, *entry.params}


def check_request(method, params):
    """Development only: refuse what the table does not list. A release never fails over a forgotten entry."""
    known = allowed(method)
    if known is None:
        raise ValueError(f"{method} is not listed in cli_parity.py: add a command or a reason (CONTRIBUTING.md)")
    unknown = sorted(set(params) - known)
    if unknown and "*" not in known:
        raise ValueError(f"{method} was sent {', '.join(unknown)}, which cli_parity.py does not list: "
                         "give the command the same option (CONTRIBUTING.md)")


def command_paths():
    return {path for entry in WORKER.values() if isinstance(entry, CliCommand) for path in entry.paths}
