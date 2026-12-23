"""cadence commands: fewer frames held longer, for all finished clips or for single ones."""
from fractions import Fraction

from .. import pixels, workspace_ops as ops
from ..cadence import FIELDS
from .base import command, group, listed, path, switch


def described(render, *, frames=False):
    row = render["cadence"]
    played = row["frames"]
    return {"version": render["id"], "label": render["label"], "direction": render["direction"], "group": row["group"],
            **{key: row[key] for key in FIELDS}, "own_settings": row["own"], "custom_frames": bool(row["custom"]),
            "source_frames": render["frame_count"], "frames": len(played) if played else render["frame_count"],
            **({"steps": [{"frame": step[0], "milliseconds": step[3]} for step in played or []]} if frames else {}),
            **({"repaired": row["painted"]} if row["painted"] else {}),
            **({"custom_frames_of": row["reuse"]} if row["reuse"] else {})}


def overview(session):
    p = session.project
    picks = ops.export_picks(p, p["action_nodes"], ops.canvas_draft(p["canvas_draft"]))
    return {"global": {key: p["cadence"][key] for key in FIELDS}, "clips": [described(row["render"]) for row in picks]}


def show(args, session):
    return described(session.render(args.version), frames=True) if args.version else overview(session)


def groups_of(session, text):
    """The take groups of a motion (all its directions) or of one finished version."""
    p = session.project
    rows = [{**row, "what": "motion"} for row in p["action_nodes"]] + [{**row, "what": "version"} for row in p["renders"]]
    found = session.find(rows, text, "motion or finished version")
    if found["what"] == "version":
        return [found["cadence"]["group"]]
    groups = [ops.take_group(row, p["action_nodes"]) for row in p["sources"] if ops.branch_for(row, p["action_nodes"]) == found["id"]]
    if not groups:
        raise ValueError(f"{found['name']} has no clips yet")
    return groups


def set_cadence(args, session):
    given = {key: getattr(args, key) for key in FIELDS if getattr(args, key) is not None}
    if not given and not args.reset:
        raise ValueError("Give --on, --off, --speed, --fps or --reset")
    if not args.targets:
        session.call("cadence.set", settings={**({key: FIELDS[key] for key in args.reset or ()}), **given})
        return overview(session)
    groups = list(dict.fromkeys(group for text in args.targets for group in groups_of(session, text)))
    session.call("cadence.override", groups=groups, settings={**{key: None for key in args.reset or ()}, **given})
    result = overview(session)
    return {**result, "clips": [row for row in result["clips"] if row["group"] in groups]}


def export_clip(args, session):
    args.folder.mkdir(parents=True, exist_ok=True)
    return session.call("cadence.export", render=session.render(args.version)["id"], folder=str(args.folder),
                        **({"size": args.size} if args.size else {}))


def import_clip(args, session):
    render = session.render(args.version)["id"]
    session.call("cadence.import", render=render, path=str(args.file))
    return described(session.render(render), frames=True)


def tool(args, session):
    return session.call("cadence.path")


def update_tool(args, session):
    session.call("cadence.update")
    return session.state["cadence_tool"]


def step(text):
    index, _, ms = text.partition(":")
    return {"index": int(index), "duration": str(Fraction(ms) / 1000)}


def frames(args, session):
    render = session.render(args.version)["id"]
    if args.copy:
        session.call("cadence.frames", render=render, copy=session.render(args.copy)["id"])
    else:
        session.call("cadence.frames", render=render, frames=None if args.clear else [step(text) for text in args.frames.split(",")])
    return described(session.render(render), frames=True)


def scores(args, session):
    result = session.call("cadence.scores", render=session.render(args.version)["id"], **({"size": args.size} if args.size else {}))
    return {"size": result["size"], "scores": [{key: value / 100 if value is not None and key != "frame" else value
                                                for key, value in row.items()} for row in result["scores"]]}


def add_commands(sub):
    g = group(sub, "cadence", "Fewer frames held longer, for a stepped pixel-art feel and smaller sprites", "cadence show")
    q = command(g, "show", show, "Show the settings and what each clip plays", "cadence show")
    q.add_argument("version", nargs="?", help="Finished version id; lists its frames and how long each stays")
    q = command(g, "set", set_cadence, "Change the settings of the project, or of single clips", "cadence set --on --speed 0.5",
                description="Without a target this changes the project's settings, which every clip follows. With targets it "
                "changes only those clips; a field that is not given keeps following the project.")
    q.add_argument("targets", nargs="*", metavar="TARGET", help="Motion, for all its directions, or finished version")
    switch(q, "on", "Thin the frames in previews and exports", dest="enabled", off="off")
    q.add_argument("--fps", type=float, help="Frames kept per second of the clip, 1 to 60 (default 12)")
    q.add_argument("--speed", type=float, help="Playback speed after that, 0.1 to 4 (default 1); 0.5 holds every frame twice as long")
    q.add_argument("--reset", nargs="?", const=tuple(FIELDS), type=listed(tuple(FIELDS)), metavar="FIELDS",
                   help="Back to the default: for clips the project's value. All fields, or a list such as speed,fps")
    q = command(g, "frames", frames, "Choose a version's frames by hand instead of by frame rate",
                "cadence frames r-0f3a --frames 0:250,6:83,9:83,14:333")
    q.add_argument("version", help="Finished version id")
    how = q.add_mutually_exclusive_group(required=True)
    how.add_argument("--frames", metavar="N:MS,...", help="Frame numbers from 0 and milliseconds at normal speed. A frame may repeat")
    how.add_argument("--copy", metavar="VERSION", help="Use the frames chosen for this version")
    how.add_argument("--clear", action="store_true", help="Go back to the frame rate")
    q = command(g, "scores", scores, "Show how much each frame differs from the one before, for reference",
                "cadence scores r-0f3a")
    q.add_argument("version", help="Finished version id")
    q.add_argument("--size", type=int, choices=pixels.SIZES, help="Sprite size")
    q = command(g, "export", export_clip, "Write a finished version as a .beatcel file for the timing editor",
                "cadence export r-0f3a ./timing",
                description="Edit the file at https://slassgear.com/apps/cadence/, save it there as a .beatcel project, then "
                "bring it back with `cadence import`.")
    q.add_argument("version", help="Finished version id")
    q.add_argument("folder", type=path, help="Folder for the file")
    q.add_argument("--size", type=int, choices=pixels.SIZES, help="Sprite size to show and repair (default 128 when there is one)")
    q = command(g, "import", import_clip, "Use the frames, times and repaired pixels of an edited .beatcel file",
                "cadence import r-0f3a ./timing/Idle-S.beatcel")
    q.add_argument("version", help="The finished version it was exported from")
    q.add_argument("file", type=path, help="The .beatcel file")
    command(g, "tool", tool, "Show the folder and version of the timing editor's web page", "cadence tool", project=False)
    command(g, "tool-update", update_tool, "Update the timing editor", "cadence tool-update", project=False)
