"""project, image and canvas commands."""
from pathlib import Path

from ... import prompts
from .. import status, workspace_ops as ops
from ..messages import Notice
from . import view
from .base import DIRECTIONS, command, deletion, group, own_text, pair, path, switch

ROLES = ("direction", "design", "reference", "motion-reference")
FITS = ("canvas", "original")
FIT_HELP = "canvas: enlarge a small character to the canvas's usual height for H3; original: keep it at its own size"
WORKER_ROLES = {"direction": "master", "design": "identity"}


def waiting(project):
    count = sum(row["state"] in ("queued", "running", "reconcile") for row in project["jobs"])
    return {"waiting_tasks": count, **({"next": "rift-frame queue run"} if count else {})}


def brief(session):
    p = session.project
    return {"root": p["root"], "id": p["id"], "name": p["name"], "directions": sorted(p["masters"]),
            "motions": [{"id": row["id"], "name": row["name"]} for row in p["action_nodes"]],
            "clips": len(p["sources"]), "finished": len(p["renders"]), **waiting(p)}


def list_projects(args, session):
    rows = []
    for index, root in enumerate(session.state["recent"]):
        found = status.peek(root)
        rows.append({"root": root, "name": found and found["name"], "current": index == 0, "missing": found is None})
    return {"projects": rows}


def new(args, session):
    preset = next((row for row in session.state["presets"] if row["id"] == args.preset), None)
    if args.preset and not preset:
        raise Notice("cli.notFound", f"No character preset is called {args.preset}",
                     {"choices": [{"id": row["id"], "name": row["name"]["en"]} for row in session.state["presets"]]})
    # "recommended" is the preset's own motions when its author wrote some, as in the desktop app's gallery.
    basic = args.motions == "basic" or (args.motions == "recommended" and not (preset or {}).get("authored_default"))
    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    session.call("project.new", path=args.folder, **({"preset": args.preset} if args.preset else {}),
                 **({"template": "basic"} if basic else {}), **({"name": args.name} if args.name else {}))
    if args.name and session.project["name"] != args.name:
        session.edit(lambda draft: {**draft, "name": args.name})
    return brief(session)


def open_project(args, session):
    session.call("project.open", path=args.folder)
    return brief(session)


def sample(args, session):
    if args.reset and not args.yes:
        raise Notice("cli.confirm", "--reset starts the sample again; the old copy is kept under another name. "
                     "Add --yes to go ahead")
    session.call("project.sample", reset=args.reset, **({"id": args.sample} if args.sample else {}))
    return brief(session)


def show(args, session):
    if args.full:
        return session.state
    return view.project(session)


def rename(args, session):
    session.edit(lambda draft: {**draft, "name": args.name})
    return brief(session)


def layer(current, pairs, clear, allowed):
    unknown = [name for name in [*(name for name, _ in pairs or ()), *(clear or ())] if name not in allowed]
    if unknown:
        raise Notice("prompt.layerInvalid", f"Unknown prompt part: {', '.join(unknown)}", {"choices": list(allowed)})
    kept = {name: text for name, text in current.items() if name not in (clear or ())}
    return {**kept, **{name: own_text(text) for name, text in pairs or ()}}


def character(args, session):
    if args.prompt or args.clear_prompt:
        session.edit(lambda draft: {**draft, "global_prompt": layer(draft["global_prompt"], args.prompt, args.clear_prompt,
                                                                    prompts.FIELDS)})
    return {"character_prompt": session.project["global_prompt"], "parts": list(prompts.FIELDS)}


def removable(session, texts, hidden):
    """Group ids by kind; what they are is known from the project."""
    kinds = {}
    for text in texts:
        if hidden:
            rows = [{**row, "kind": kind} for kind, key in (("source", "sources"), ("render", "renders"), ("image", "images"))
                    for row in session.project[key]]
        else:
            rows = session.project["removed"]
        found = session.find(rows, text, "clip, finished version or image" if hidden else "removed item")
        kinds.setdefault(found["kind"], []).append(found["id"])
    return kinds


def hide(args, session, hidden=True):
    kinds = removable(session, args.ids, hidden)
    for kind, ids in kinds.items():
        session.call("project.hide", kind=kind, ids=ids, hidden=hidden)
    return {"removed" if hidden else "restored": [id for ids in kinds.values() for id in ids]}


def restore(args, session):
    return hide(args, session, hidden=False)


def delete(args, session):
    rows = [{**row, "kind": kind} for kind, key in (("source", "sources"), ("render", "renders")) for row in session.project[key]]
    rows += [row for row in session.project["removed"] if row["kind"] != "image"]
    found = [session.find(rows, text, "clip or finished version") for text in args.ids]
    return deletion(args, session, **{kind + "s": [row["id"] for row in found if row["kind"] == kind]
                                      for kind in dict.fromkeys(row["kind"] for row in found)})


# ---------------------------------------------------------------- images

def check_image(args, session):
    report = session.call("image.check", path=args.png, role=WORKER_ROLES.get(args.role, args.role))
    asks = any(row["severity"] == "choice" for row in report["issues"])
    kinds = ["original", *(["fixed"] if report["fixes"] else []), *(["canvas", "natural"] if asks else [])]
    return {**report, "previews": {kind: session.call("intake.asset", id=report["id"], kind=kind) for kind in kinds}}


def require_fit(report, chosen):
    """How big a small character gets is the user's decision, so nothing is assumed."""
    small = next((row["values"] for row in report["issues"] if row["severity"] == "choice"), None)
    if small and not chosen:
        raise Notice("cli.fitChoice", "The character is {height} px tall; a {canvas} px canvas usually shows it at {standard} px. "
                     "Ask the user, then add --fit canvas or --fit original".format(**small), small)


def import_image(args, session):
    role = WORKER_ROLES.get(args.role, args.role)
    if role == "master" and not args.direction:
        raise ValueError("Say which direction this image shows: --direction N|NE|E|SE|S|SW|W|NW")
    report = session.call("image.check", path=args.png, role=role)
    fixes = report["fixes"] if args.fix else []
    open_issues = [row for row in report["issues"] if row["severity"] not in ("info", "choice")
                   and not (args.fix and row["severity"] == "fixable")]
    blocked = any(row["severity"] == "blocking" for row in open_issues)
    if open_issues and (blocked or not args.accept):
        raise Notice("cli.imageIssues", "This image cannot be used as it is" if blocked else
                     "Look at these issues first; --fix applies the offered fixes, --accept imports despite the rest",
                     {"issues": open_issues, "fixes": report["fixes"]})
    require_fit(report, args.fit)
    before = {row["id"] for row in session.project["images"]}
    session.call("image.import", path=args.png, role=role, **({"direction": args.direction} if args.direction else {}),
                 **({"fixes": fixes} if fixes else {}), **({"fit": args.fit} if args.fit else {}))
    added = [row for row in session.project["images"] if row["id"] not in before]
    return {"images": [view.image(session, row) for row in added], "fixes": fixes, "issues": report["issues"],
            "directions": sorted(session.project["masters"]), "design": session.project["identity"],
            "old_references": view.old_references(session)}


def set_identity(args, session):
    if bool(args.image) == args.none:
        raise ValueError("Give an image, or --none to work without a character design")
    session.call("image.identity", id=None if args.none else session.image(args.image)["id"])
    return {"design": session.project["identity"], "old_references": view.old_references(session)}


def set_master(args, session):
    row = session.image(args.image)
    if not row.get("fit"):
        require_fit(session.call("image.check", path=session.path(row["path"]), role="master"), args.fit)
    session.call("image.master", id=row["id"], direction=args.direction)
    if args.fit:
        session.call("image.fit", ids=[row["id"]], fit=args.fit)
    return {"directions": {d: id for d, id in session.project["masters"].items()}, "old_references": view.old_references(session)}


def fit(args, session):
    ids = [session.project["masters"].get(text) or session.image(text)["id"] for text in args.images]
    session.call("image.fit", ids=ids, fit=args.to)
    return {"images": [view.image(session, row) for row in session.project["images"] if row.get("fit")],
            "motions": [{"id": row["id"], "name": row["name"], **view.first_frame(session, row)}
                        for row in session.project["action_nodes"]],
            "old_references": view.old_references(session)}


def clear_master(args, session):
    session.call("image.clearMaster", direction=args.direction)
    return {"directions": sorted(session.project["masters"]), "old_references": view.old_references(session)}


def own_character(args, session):
    left = session.project["template_left"]
    if left:
        session.call("image.ownCharacter", workspace=ops.workspace(session.project))
    return {"cleared": left, "directions": sorted(session.project["masters"]), "design": session.project["identity"],
            "old_references": view.old_references(session)}


# ---------------------------------------------------------------- canvas

def move(args, session):
    session.call("project.position", id=args.card, x=args.x, y=args.y, canvas=True)
    return {"card": args.card, "x": args.x, "y": args.y}


def add_commands(sub):
    g = group(sub, "project", "Create, open and inspect projects", "project show")
    command(g, "list", list_projects, "List recently opened projects", "project list", project=False)
    q = command(g, "new", new, "Create a project in an empty folder and open it",
                "project new ./hero --preset moon --name Hero", project=False)
    q.add_argument("folder", type=path, help="Empty folder; created when missing")
    q.add_argument("--preset", help="Start from a built-in character; `library list` shows their ids")
    q.add_argument("--motions", choices=("recommended", "basic", "original"), default="recommended",
                   help="recommended: the character's own motions, else basic ones; basic: walk, run and a breathing idle; "
                   "original: only what the character comes with, or one walk without a character")
    q.add_argument("--name", help="Project name (default: the character's name)")
    q = command(g, "open", open_project, "Open a project and make it the default for later commands",
                "project open ./hero", project=False)
    q.add_argument("folder", type=path, help="Project folder")
    q = command(g, "sample", sample, "Open a bundled sample with finished clips; needs no GPU",
                "project sample", project=False)
    q.add_argument("sample", nargs="?", help="Sample id from `library list` (default: the first one)")
    q.add_argument("--reset", action="store_true", help="Start the sample again")
    q.add_argument("--yes", action="store_true", help="Confirm --reset")
    q = command(g, "show", show, "Describe the project: references, motions, clips, finished versions, export, tasks",
                "project show")
    q.add_argument("--full", action="store_true", help="Print the complete state the desktop app reads instead")
    q = command(g, "rename", rename, "Rename the project", "project rename 'Moon Knight'")
    q.add_argument("name", help="New name, at most 120 characters")
    q = command(g, "character", character, "Show or edit the character description every motion shares",
                "project character --prompt retention_analysis='Keep the red scarf'")
    q.add_argument("--prompt", metavar="PART=TEXT", type=pair, action="append",
                   help="Set one part; TEXT may be @file or - for stdin. Repeatable")
    q.add_argument("--clear-prompt", metavar="PART", action="append", help="Remove one part. Repeatable")
    q = command(g, "hide", hide, "Remove clips, finished versions or images from view; files are kept",
                "project hide r-0f3a --yes", confirm="this removes the items from view and from the export")
    q.add_argument("ids", nargs="+", help="Ids from `project show`")
    q = command(g, "delete", delete, "Delete raw clips or finished versions for good: records and files", "project delete r-0f3a --yes",
                description="Delete raw clips (with all their finished versions) or finished versions for good: records and files. "
                "Without --yes only prints what would go; `project hide` keeps the files")
    q.add_argument("ids", nargs="+", help="Ids or names, also of removed ones")
    q.add_argument("--yes", action="store_true", help="Delete; this cannot be undone")
    q = command(g, "restore", restore, "Bring removed items back", "project restore r-0f3a")
    q.add_argument("ids", nargs="+", help="Ids from the `removed` list of `project show`")

    g = group(sub, "image", "Check and import reference images", "image check front.png --role direction")
    for name, run, help, example in (
            ("check", check_image, "Say what is wrong with a PNG before importing it", "image check front.png --role direction"),
            ("import", import_image, "Import a PNG as a direction, the character design or another reference",
             "image import front.png --role direction --direction S --fix")):
        q = command(g, name, run, help, example)
        q.add_argument("png", type=path, help="PNG file; it is never changed")
        q.add_argument("--role", choices=ROLES, required=True, help="direction: transparent full body seen from one of the eight "
                       "directions; design: the character design; reference: kept for later; motion-reference: a start image "
                       "for one motion")
    q.add_argument("--direction", choices=DIRECTIONS, help="Direction the character faces, for --role direction")
    q.add_argument("--fix", action="store_true", help="Apply every fix `image check` offers to the imported copy")
    q.add_argument("--accept", action="store_true", help="Import although the check gave advice")
    q.add_argument("--fit", choices=FITS, help=FIT_HELP)
    q = command(g, "set-identity", set_identity, "Choose which imported image is the character design",
                "image set-identity r-0f3a")
    q.add_argument("image", nargs="?", help="Image id or label")
    q.add_argument("--none", action="store_true", help="Work without a character design")
    q = command(g, "set-master", set_master, "Use an imported image for one direction",
                "image set-master r-0f3a --direction S")
    q.add_argument("image", help="Image id or label")
    q.add_argument("--direction", choices=DIRECTIONS, required=True, help="Direction the character faces in it")
    q.add_argument("--fit", choices=FITS, help=FIT_HELP)
    q = command(g, "fit", fit, "Choose how small reference pictures go into H3's first frame", "image fit S --to canvas",
                description="H3 draws the character as tall as it is in the first frame. All directions of a motion share one "
                "height, so one small picture makes every direction small. The imported files never change")
    q.add_argument("images", nargs="+", help="Direction (N, NE, ...), image id or label")
    q.add_argument("--to", choices=FITS, required=True, help=FIT_HELP)
    q = command(g, "clear-master", clear_master, "Leave a direction without a reference; the picture stays in the project",
                "image clear-master --direction S")
    q.add_argument("--direction", choices=DIRECTIONS, required=True, help="Direction to clear")
    command(g, "use-own-character", own_character, "Take a template's character out: its pictures and description",
            "image use-own-character --yes", description="Clear the template's design, direction pictures and character "
            "description where they are still in use. Your own pictures, motions and clips stay",
            confirm="this clears the template's reference pictures and character description from the project")

    g = group(sub, "canvas", "Arrange the desktop app's canvas", "canvas move export 1500 0")
    q = command(g, "move", move, "Move one card on the canvas", "canvas move export 1500 0")
    q.add_argument("card", help="design, actions, export, a motion id, or pixel-<id> for a finishing card")
    q.add_argument("x", type=float, help="Horizontal position")
    q.add_argument("y", type=float, help="Vertical position")
