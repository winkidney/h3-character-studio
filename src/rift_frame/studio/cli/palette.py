"""post commands: the project-wide palette pass over finished sprites."""
import json
from pathlib import Path

from .. import pixels
from ..messages import Notice
from ..postprocess import engine
from . import view
from .base import command, group, pair, path, switch


def described(value):
    palette = value.get("palette") or {}
    return {"enabled": value["settings"]["enabled"], "profile_id": value["settings"]["profile_id"],
            "profile": value["settings"]["profile"], "samples": value["settings"]["samples"],
            "default_samples": value["default_samples"], "accents": palette.get("accents", []),
            "output_colors": value.get("output"), "issue": value.get("issue")}


def show(args, session):
    result = described(session.call("post.state"))
    if args.profile_out:
        Path(args.profile_out).write_text(json.dumps(result["profile"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result["profile_file"] = args.profile_out
    return result


def profile_row(session, text):
    return session.find(session.call("post.profiles"), text, "palette profile")


def edited(args, session):
    """The saved settings with the given options over them, as the app's dialog sends them."""
    current = session.call("post.state")["settings"]
    value = {key: current[key] for key in ("enabled", "profile", "profile_id", "samples")}
    if args.profile and args.profile_file:
        raise ValueError("Give either --profile or --profile-file")
    if args.profile:
        row = profile_row(session, args.profile)
        value.update(profile=row["profile"], profile_id=row["id"])
    if args.profile_file:
        value.update(profile=engine.read_profile(args.profile_file), profile_id=None)
    if args.sample:
        images = {row["id"]: row["path"] for row in session.project["images"]}
        value["samples"] = [images.get(text, text) for text in args.sample]
    if args.default_samples:
        value["samples"] = []
    return value


def set_post(args, session):
    value = edited(args, session)
    if args.enabled is not None:
        value["enabled"] = args.enabled
    session.call("post.save", settings=value)
    return described(session.call("post.state"))


def preview(args, session):
    render = session.render(args.version)
    highlight = {key: value for key, value in (("output", args.show_color), ("from", args.show_range and args.show_range[0]),
                                               ("range", args.show_range and float(args.show_range[1]))) if value is not None}
    result = session.call("post.preview", settings=edited(args, session), render=render["id"],
                          **({"size": args.size} if args.size else {}), **({"highlight": highlight} if highlight else {}))
    folder = {name: str(Path(session.call("post.file", batch=result["batch"], name=result["frames"][0][name])).parent)
              for name in ("post", "diff")}
    return {"version": render["id"], "size": result["size"], "output_colors": result["output"], "accents_protected": result["protected"],
            "highlighted_pixels": result["highlighted"], "frames": [
                {"original": session.path(row["original"]), "changed_pixels": row["changed"],
                 **{name: str(Path(folder[name]) / row[name]) for name in ("post", "diff")}} for row in result["frames"]]}


def colors(args, session):
    return {"colors": session.call("post.colors", render=session.render(args.version)["id"],
                                   **({"size": args.size} if args.size else {}))}


def pick(args, session):
    return {"color": session.call("post.pick", render=session.render(args.version)["id"], frame=args.frame, x=args.x, y=args.y,
                                  **({"size": args.size} if args.size else {}))}


def list_profiles(args, session):
    return {"profiles": session.call("post.profiles")}


def save_profile(args, session):
    profile = engine.read_profile(args.file) if args.file else session.call("post.state")["settings"]["profile"]
    old = None
    if args.replace:
        old = profile_row(session, args.replace)
        if old["builtin"]:
            raise Notice("cli.builtinProfile", "The built-in profile cannot be replaced; save under a new name")
    name = args.name or (old or profile)["name"]
    result = session.call("post.profile.save", profile={**profile, "name": name}, **({"id": old["id"]} if old else {}))
    return {"id": result["id"], "name": name}


def delete_profile(args, session):
    row = profile_row(session, args.profile)
    session.call("post.profile.delete", id=row["id"])
    return {"deleted": row["id"]}


def import_profile(args, session):
    result = session.call("post.profile.import", path=args.file)
    return next({"id": row["id"], "name": row["name"]} for row in result["profiles"] if row["id"] == result["id"])


def export_profile(args, session):
    session.call("post.profile.export", profile=profile_row(session, args.profile)["profile"], path=args.file)
    return {"file": args.file}


def add_source(q):
    q.add_argument("--profile", help="Saved palette profile, by id or name; auto is built in")
    q.add_argument("--profile-file", type=path, help="Profile JSON, for example one edited after `post show --profile-out`")
    q.add_argument("--sample", action="append", metavar="IMAGE",
                   help="Take the palette from this image id or project-relative PNG. Repeatable")
    q.add_argument("--default-samples", action="store_true", help="Take the palette from the direction images again")


def add_commands(sub):
    g = group(sub, "post", "One palette for all finished sprites of a character", "post show")
    q = command(g, "show", show, "Show palette settings and the colors they produce", "post show")
    q.add_argument("--profile-out", type=path, help="Also write the profile JSON here, for editing")
    q = command(g, "set", set_post, "Turn the palette pass on or off and choose its profile", "post set --on --profile auto")
    switch(q, "on", "Apply the palette to previews and exports", dest="enabled", off="off")
    add_source(q)
    q = command(g, "preview", preview, "Try settings on one finished version without saving them",
                "post preview r-0f3a --profile-file edited.json")
    q.add_argument("version", help="Finished version id")
    q.add_argument("--size", type=int, choices=pixels.SIZES, help="Sprite size")
    q.add_argument("--show-color", metavar="#RRGGBB", help="Mark the pixels that end up in this color")
    q.add_argument("--show-range", nargs=2, metavar=("#RRGGBB", "RANGE"), help="Mark original colors within this distance")
    add_source(q)
    for name, run, help, example in (
            ("colors", colors, "List the colors a finished version uses", "post colors r-0f3a"),
            ("pick", pick, "Read the color of one sprite pixel", "post pick r-0f3a --frame 0 --x 60 --y 40")):
        q = command(g, name, run, help, example)
        q.add_argument("version", help="Finished version id")
        q.add_argument("--size", type=int, choices=pixels.SIZES, help="Sprite size")
    q.add_argument("--frame", type=int, required=True, help="Frame number, from 0")
    q.add_argument("--x", type=int, required=True, help="Pixel column")
    q.add_argument("--y", type=int, required=True, help="Pixel row")

    g = group(g, "profile", "Palette profiles shared by all projects", "post profile list")
    command(g, "list", list_profiles, "List saved profiles", "post profile list", project=False)
    q = command(g, "save", save_profile, "Save the project's profile, or a file, in the library", "post profile save --name Moon")
    q.add_argument("--name", help="Name of the profile")
    q.add_argument("--file", type=path, help="Profile JSON to save instead of the project's")
    q.add_argument("--replace", metavar="PROFILE", help="Overwrite this saved profile")
    q = command(g, "delete", delete_profile, "Delete a saved profile", "post profile delete Moon --yes", project=False,
                confirm="this deletes the profile from the library")
    q.add_argument("profile", help="Profile id or name")
    q = command(g, "import", import_profile, "Import a profile JSON into the library", "post profile import moon.json", project=False)
    q.add_argument("file", type=path, help="Profile JSON")
    q = command(g, "export", export_profile, "Write a saved profile to a file", "post profile export Moon moon.json", project=False)
    q.add_argument("profile", help="Profile id or name")
    q.add_argument("file", type=path, help="File to write")
