"""generate, source, pixels, clip, export and queue commands: from a planned motion to delivered sprites."""
from pathlib import Path
import re

from .. import contact_sheet, pixels, status, workspace_ops as ops
from ..aw import chroma, dark_edges
from ..messages import Notice
from ..project import EXPORT_FORMATS
from . import view
from .base import DIRECTIONS, command, deletion, directions, group, listed, own_text, pair, path, switch
from .projects import waiting

RECIPE = ("loop", "finish", "stabilize", "edge", "repair", "pivot", "regions", "sizes")
ONE_CLIP = ("start", "stop", "crop", "durations")


def sizes(value):
    return [int(size) for size in listed(tuple(map(str, pixels.SIZES)))(value)]


# ---------------------------------------------------------------- generation

def generate(args, session):
    if bool(args.motions) == args.all:
        raise ValueError("Name the motions to generate, or pass --all")
    nodes = [session.action(text) for text in args.motions] if args.motions else session.project["action_nodes"]
    if not nodes:
        raise ValueError("The project has no motions yet; add one with `rift-frame action add`")
    actions = [{"id": node["id"], **({"directions": args.directions} if args.directions else {}),
                **({} if args.process is None else {"process": args.process})} for node in nodes]
    if args.wait:
        session.require_running_queue()
        session.wait_h3()
    return session.enqueue("h3.enqueueNodes", wait=args.wait, workspace=ops.workspace(session.project), actions=actions)


# ---------------------------------------------------------------- raw clips

def list_sources(args, session):
    p = session.project
    inputs = p["canvas_draft"].get("inputs", {})
    rows = []
    for branch, clips in ops.branch_sources(p, p["action_nodes"]).items():
        current, pinned = ops.raw_choice(branch, clips, inputs)
        rows += [{**view.source(session, row), "current": row is current, "pinned": pinned and row is current,
                  "finished": [r["id"] for r in p["renders"] if r["source"] == row["id"]]} for row in clips]
    return {"clips": rows}


def frames_from(items):
    if len(items) == 1 and Path(items[0]).is_dir():
        found = [str(file) for file in Path(items[0]).iterdir() if file.suffix.lower() == ".png"]
        if not found:
            raise ValueError(f"No PNG files in {items[0]}")
        return sorted(found, key=lambda file: ops.natural_key(Path(file).name))
    return items


def import_source(args, session):
    result = session.call("source.import", paths=frames_from(args.frames), direction=args.direction, mode=args.mode,
                          label=args.name, fps=args.fps, **({"durations": args.durations.split(",")} if args.durations else {}),
                          **({"workflow": args.workflow} if args.workflow else {}))
    return view.source(session, session.source(result["source"]))


def pin(args, session, on=True):
    row = session.source(args.clip)
    branch = ops.branch_for(row, session.project["action_nodes"])

    def change(draft):
        inputs = {key: value for key, value in draft["canvas_draft"]["inputs"].items() if key != branch}
        return {**draft, "canvas_draft": {**draft["canvas_draft"], "inputs": {**inputs, **({branch: row["id"]} if on else {})}}}
    session.edit(change)
    return {"clip": row["id"], "pinned": on}


def unpin(args, session):
    return pin(args, session, on=False)


def matte_export(args, session):
    Path(args.folder).mkdir(parents=True, exist_ok=True)
    return session.call("source.matte_export", source=session.source(args.clip)["id"], folder=args.folder)


def matte_import(args, session):
    result = session.call("source.matte_import", source=session.source(args.clip)["id"], path=args.zip,
                          **({"tool": {"name": args.tool}} if args.tool else {}))
    return view.source(session, session.source(result["source"]))


# ---------------------------------------------------------------- finishing

def add_recipe(q):
    switch(q, "loop", "The clip repeats")
    switch(q, "finish", "Smooth edges while scaling down; off keeps nearest-neighbor pixels")
    switch(q, "stabilize", "Remove flickering pixels where the picture holds still; fast motion stays as it is")
    q.add_argument("--edge", help=f"Built-in matting: largest accepted edge error, up to {chroma.MAX_EDGE_FIT_ERROR:g}. "
                   "Raise it only as far as `pixels failure` suggests")
    q.add_argument("--repair", metavar="NAME=VALUE", type=pair, action="append",
                   help=f"Built-in matting: dark edge repair ({', '.join(dark_edges.CONTROLS)}). Repeatable")
    q.add_argument("--pivot", metavar="X,Y", help="Ground point on the 256 px canvas, even numbers (multiples of 4 with 64 px)")
    q.add_argument("--regions", metavar="JSON", help="Motion region JSON, or @file")
    q.add_argument("--sizes", type=sizes, metavar="64,128,256", help="Sprite sizes to make")
    q.add_argument("--start", help="First raw frame used, counted from 0; one clip only")
    q.add_argument("--stop", help="Raw frame after the last one used (default: to the end); one clip only")
    q.add_argument("--crop", metavar="X0,Y0,X1,Y1", help="Square crop in frame pixels; one clip only")
    q.add_argument("--durations", metavar="MS,MS,...", help="Milliseconds per used frame; one clip only")


def recipe_options(args, current):
    given = {name: getattr(args, name) for name in (*RECIPE, *ONE_CLIP) if getattr(args, name) is not None}
    if "repair" in given:
        given["repair"] = {**current.get("repair", {}), **dict(given["repair"])}
    if "regions" in given:
        given["regions"] = own_text(given["regions"])
    return given


def branch_or_clip(session, text):
    """A motion, whose recipe all its clips share, or one raw clip."""
    p = session.project
    rows = [{**row, "what": "motion"} for row in p["action_nodes"]] + [{**row, "what": "clip"} for row in p["sources"]]
    return session.find(rows, text, "motion or raw clip")


def set_pixels(args, session):
    target = branch_or_clip(session, args.target)
    p = session.project
    draft = ops.workspace(p)
    motion = target["what"] == "motion"
    saved = draft["canvas_draft"]["recipes"] if motion else draft["pixel_draft"]
    current = {} if args.reset else saved.get(target["id"], {})
    given = recipe_options(args, current)
    if motion and any(name in given for name in ONE_CLIP):
        raise ValueError("--start, --stop, --crop and --durations belong to one raw clip; give its id instead of the motion")
    value = {**current, **given}
    clips = [target] if not motion else ops.branch_sources(p, p["action_nodes"])[target["id"]]
    for mode in {clip["mode"] for clip in clips} or {"toonout"}:
        shared = {} if motion else {**draft["canvas_draft"]["recipes"].get(ops.branch_for(target, p["action_nodes"]), {})}
        pixels.options_from_draft(mode, {**shared, **value})
    if given or args.reset:
        updated = {key: row for key, row in saved.items() if key != target["id"]}
        if value:
            updated[target["id"]] = value
        session.edit(lambda draft: {**draft, "canvas_draft": {**draft["canvas_draft"], "recipes": updated}} if motion
                     else {**draft, "pixel_draft": updated})
    return {"target": target["id"], "own_settings": value,
            **({} if motion else {"used": ops.pixel_settings(session.project, ops.workspace(session.project),
                                                             session.source(target["id"]))})}


def current_clips(project, clips):
    """The clip each take group works on: the pinned one, or its newest."""
    pinned, groups = set(project["canvas_draft"].get("inputs", {}).values()), {}
    for clip in clips:  # newest first
        group = ops.take_group(clip, project["action_nodes"])
        if group not in groups or (clip["id"] in pinned and groups[group]["id"] not in pinned):
            groups[group] = clip
    return list(groups.values())


def run_pixels(args, session):
    p = session.project
    branches = ops.branch_sources(p, p["action_nodes"])
    if args.targets:
        found = [branch_or_clip(session, text) for text in args.targets]
        clips = [clip for row in found for clip in
                 (current_clips(p, branches[row["id"]]) if row["what"] == "motion" else [row])]
    else:
        done = {row["source"] for row in p["renders"]} | {row.get("source") for row in p["jobs"] if row["state"] in
                                                          ("queued", "running")}
        clips = [clip for rows in branches.values() for clip in current_clips(p, rows) if clip["id"] not in done]
    if not clips:
        return {"status": "done", "tasks": [], **waiting(p),
                "note": "Every clip is finished or already waiting; name one to process it again"}
    if args.wait:
        session.require_running_queue()
    draft, ids = ops.workspace(p), []
    for id in dict.fromkeys(clip["id"] for clip in clips):
        clip = session.source(id)
        recipe = {**ops.pixel_settings(session.project, draft, clip), **({"edge": args.edge} if args.edge else {})}
        ids += session.call("pixels.enqueue", source=id, recipe=recipe)["enqueued"]
        session.own = ids
    if args.wait:
        return session.follow(ids)
    return {"status": "queued", "tasks": ids, "next": "rift-frame queue run"}


def failure(args, session):
    row = session.job(args.task)
    found = session.call("pixels.edge_failure", id=row["id"])
    return {"task": view.job(row), "edge": found, "suggested_edge": ops.suggested_edge(found, chroma.MAX_EDGE_FIT_ERROR)}


# ---------------------------------------------------------------- review

def sheet(args, session):
    p = session.project
    rows = [{**row, "what": "finished"} for row in p["renders"]] + [{**row, "what": "raw"} for row in p["sources"]]
    found = session.find(rows, args.clip, "finished version or raw clip")
    if found["what"] == "raw":
        frames, size, processed = found["frames"], found["size"], False
    else:
        variant = next((v for v in found["variants"] if v["size"] == args.size), None) if args.size else max(
            found["variants"], key=lambda v: v["size"])
        if not variant:
            raise Notice("error.exportNeedsSize", f"This version has no {args.size} px variant",
                         {"choices": [v["size"] for v in found["variants"]]})
        frames, size = variant["frames"], [variant["size"]] * 2
        processed = bool((p.get("postprocess") or {}).get("enabled")) and not args.without_postprocess
    count = len(frames)
    every = args.every or max(1, -(-count // 48))
    paths = [session.path(row["path"]) for row in frames]
    if processed:
        paths = [session.call("post.asset", path=row["path"]) if i % every == 0 else None for i, row in enumerate(frames)]
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    shown = contact_sheet.build(paths, args.out, cell=args.cell, columns=args.columns, every=every)
    return {"sheet": args.out, "clip": found["id"], "label": found["label"], "direction": found["direction"], "frames": count,
            "shown": shown, "frame_size": size, "postprocessed": processed}


# ---------------------------------------------------------------- export

def export_state(session):
    p = session.project
    draft = ops.canvas_draft(p["canvas_draft"])
    picks = ops.export_picks(p, p["action_nodes"], draft)
    chosen = [row["render"] for row in picks if not row["skipped"]]
    return p, draft, picks, chosen


def plan(args, session):
    p, draft, picks, chosen = export_state(session)
    return {"versions": [view.pick(session, p, draft, row) for row in picks], "sizes": ops.export_sizes(draft, chosen),
            "sizes_chosen": "export_sizes" in draft, "options": draft.get("export_options", ops.EXPORT_OPTIONS)}


def group_of(session, text):
    """An export group, named by itself, by a finished version in it, or by its motion."""
    p, draft, picks, _ = export_state(session)
    groups = {row["group"] for row in picks}
    if text in groups:
        return text
    sources = {row["id"]: row for row in p["sources"]}
    try:
        render = session.render(text)
    except Notice:
        motion = next((row for row in p["action_nodes"] if text in (row["id"], row["name"])), None)
        own = [group for group in groups if motion and group.split("/")[0] == motion["id"]]
        if len(own) == 1:
            return own[0]
        raise Notice("cli.notFound", f"No export group matches {text}; `rift-frame export plan` lists them",
                     {"choices": sorted(own or groups)}) from None
    return ops.render_group(render, sources, p["action_nodes"])


def pin_export(args, session):
    p = session.project
    group = group_of(session, args.version)
    id = None if args.follow else session.render(args.version)["id"]
    session.edit(lambda draft: {**draft, "canvas_draft": ops.pin_render(draft["canvas_draft"], p, p["action_nodes"], group, id)})
    return plan(args, session)


def skip(args, session):
    groups = [group_of(session, text) for text in args.groups]

    def change(draft):
        kept = [group for group in draft["canvas_draft"]["export_skip"] if group not in groups]
        return {**draft, "canvas_draft": {**draft["canvas_draft"], "export_skip": kept if args.undo else [*kept, *groups]}}
    session.edit(change)
    return plan(args, session)


def add_export_options(q):
    q.add_argument("--formats", type=listed(EXPORT_FORMATS), metavar="frames,atlas,webp", help="What to write for each clip")
    switch(q, "zip", "Also write one ZIP of the result")
    switch(q, "metadata", "Write where each clip came from: prompt, seed, settings, matting")
    switch(q, "original", "Also write the transparent frames from before pixel processing")


def options(args, draft):
    return {**ops.EXPORT_OPTIONS, **draft.get("export_options", {}),
            **{name: getattr(args, name) for name in ops.EXPORT_OPTIONS if getattr(args, name) is not None}}


def set_export(args, session):
    def change(draft):
        canvas = dict(draft["canvas_draft"])
        if args.follow_sizes:
            canvas.pop("export_sizes", None)
        elif args.sizes:
            canvas["export_sizes"] = args.sizes
        if any(getattr(args, name) is not None for name in ops.EXPORT_OPTIONS):
            canvas["export_options"] = options(args, canvas)
        return {**draft, "canvas_draft": canvas}
    session.edit(change)
    return plan(args, session)


def run_export(args, session):
    p, draft, picks, chosen = export_state(session)
    if args.only:
        wanted = [session.render(text)["id"] for text in args.only]
        chosen = [row for row in p["renders"] if row["id"] in wanted]
    if not chosen:
        raise Notice("export.allSkipped" if picks else "export.nothing", "Every version is left out; undo one with "
                     "`rift-frame export skip GROUP --undo`" if picks else "Nothing is finished yet; run `rift-frame pixels run` first")
    chosen_sizes = args.sizes or ops.export_sizes(draft, chosen)
    if not chosen_sizes:
        raise Notice("export.needSize", "The chosen versions have no size in common; pass --sizes, or process them alike",
                     {"sizes": {row["id"]: [v["size"] for v in row["variants"]] for row in chosen}})
    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    result = session.call("sprites.export", watch=lambda state: state["export_progress"], folder=args.folder,
                          ids=[row["id"] for row in chosen], sizes=chosen_sizes, **options(args, draft))
    older = [view.pick(session, p, draft, row) for row in picks if row["render"] in chosen
             and ops.export_freshness(p, p["action_nodes"], draft, row)]
    return {**result, "sizes": chosen_sizes, "versions": [row["id"] for row in chosen],
            **({"older_than_newest_work": older} if older else {})}


# ---------------------------------------------------------------- queue

def list_tasks(args, session):
    p = session.project
    if args.before:
        row = session.call("queue.history", ids=[args.before])["jobs"]
        if not row:
            raise ValueError("That task is not in this project")
        page = session.call("queue.history", before={"id": row[0]["id"], "created": row[0]["created"]}, failed=args.failed)
        return {"tasks": [view.job(row) for row in page["jobs"]], "more": page["more"]}
    rows = [row for row in p["jobs"] if not args.failed or (row["state"] == "failed" and not row["retried"])]
    return {"paused": p["paused"], "counts": p["job_counts"], "tasks": [view.job(row) for row in rows]}


def show_task(args, session):
    row = session.job(args.task)
    if row["kind"] != "h3":
        return {"task": view.job(row)}
    details = session.call("h3.details", job=row["id"])
    image = details["direction_input"]
    return {"task": view.job(row), "prompt": details["prompt"], "spec": details["spec"],
            "direction_input": session.path(image["path"]) if image else None}


def run_queue(args, session):
    session.require_running_queue()
    waiting = [row["id"] for row in session.project["jobs"] if row["state"] in ("queued", "reconcile", "running")]
    if not waiting:
        return {"status": "done", "tasks": []}
    return session.follow_all(waiting)


def waiting_h3(args, home):
    root = args.project or next(iter(status.recent(home)), None)
    found = status.peek(root) if root else None
    # Interrupted generations are looked up again at the original service, which needs H3 as well.
    return bool(found) and any(row["kind"] == "h3" and row["state"] in ("queued", "running", "reconcile") for row in found["tasks"])


def retried_h3(args, home):
    root = args.project or next(iter(status.recent(home)), None)
    return bool(root) and args.wait and status.job_kind(root, args.task) == "h3"


def pause(args, session, on=True):
    session.call("queue.pause", paused=on)
    return {"paused": session.project["paused"]}


def resume(args, session):
    return pause(args, session, on=False)


def cancel(args, session):
    for text in args.tasks:
        session.call("queue.cancel", id=session.job(text)["id"])
    return {"tasks": [view.job(session.job(text)) for text in args.tasks]}


def retry(args, session):
    if args.wait:
        session.require_running_queue()
    row = session.job(args.task)
    if args.wait and row["kind"] == "h3":
        session.wait_h3()
    if args.current_references:
        reply = session.call("queue.restart", ids=[row["id"]], workspace=ops.workspace(session.project))
        if not reply["enqueued"]:
            return {"status": "cancelled", "task": row["id"], "reason": "Its motion or reference picture is no longer in the project"}
        return session.follow(reply["enqueued"]) if args.wait else {"status": "queued", "tasks": reply["enqueued"],
                                                                    "next": "rift-frame queue run"}
    return session.enqueue("queue.retry", wait=args.wait, id=row["id"])


def archive(args, session):
    if bool(args.tasks) == args.finished:
        raise ValueError("Name the tasks to clear, or pass --finished")
    if args.finished:
        session.call("queue.archive", finished=True)
    else:
        session.call("queue.archive", ids=[session.job(text)["id"] for text in args.tasks])
    return {"counts": session.project["job_counts"]}


def delete(args, session):
    if bool(args.tasks) == args.failed:
        raise ValueError("Name the tasks to delete, or pass --failed")
    return deletion(args, session, **({"failed": True} if args.failed else {"tasks": [any_job(session, text) for text in args.tasks]}))


def any_job(session, text):
    """Records cleared from the list can still be deleted, by their full id."""
    return text if re.fullmatch(r"r-[0-9a-f]{32}", text) else session.job(text)["id"]


def no_wait(q):
    q.add_argument("--no-wait", dest="wait", action="store_false",
                   help="Only put the work in the queue; `queue run` or the desktop app does it later")


def add_commands(sub):
    waits = lambda args, home: "own" if args.wait else "none"  # noqa: E731
    q = command(sub, "generate", generate, "Generate motions with H3 and wait for the clips", "generate Walk --directions S,E",
                queue=waits, h3=lambda args, home: args.wait,
                description="Generate motions with H3 and wait for the clips. Takes minutes per clip; `rift-frame status` in "
                "another shell shows progress. With the API engine every clip may cost money.")
    q.add_argument("motions", nargs="*", help="Motion ids or names")
    q.add_argument("--all", action="store_true", help="Generate every motion of the project")
    q.add_argument("--directions", type=directions, metavar="S,SE,...", help="Only these of the motion's directions")
    switch(q, "process", "Matte and process the clips afterwards (default: the motion's own setting)")
    no_wait(q)

    g = group(sub, "source", "Raw clips: list, import, choose, exchange with other matting tools", "source list")
    command(g, "list", list_sources, "List raw clips and which one each motion works on", "source list")
    q = command(g, "import", import_source, "Import frames made elsewhere as a raw clip", "source import ./frames --direction E --fps 12")
    q.add_argument("frames", nargs="+", type=path, help="PNG frames in order, or one folder of PNGs (sorted by number)")
    q.add_argument("--direction", choices=DIRECTIONS, default="S", help="Direction the character faces (default S)")
    q.add_argument("--mode", choices=("rgba", "toonout"), default="rgba",
                   help="rgba (default): already transparent; toonout: opaque, to be matted with the built-in tool")
    q.add_argument("--name", default="Imported animation", help="Name of the clip")
    q.add_argument("--fps", default="24", help="Frames per second, a number or fraction from 1 to 60")
    q.add_argument("--durations", metavar="S,S,...", help="Seconds per frame instead of --fps")
    q.add_argument("--workflow", type=path, help="ComfyUI JSON graph the frames came from, kept with the clip")
    q = command(g, "pin", pin, "Keep a motion on this raw clip instead of its newest", "source pin r-0f3a")
    q.add_argument("clip", help="Raw clip id")
    q = command(g, "unpin", unpin, "Let the motion of this clip follow the newest raw clip again", "source unpin r-0f3a")
    q.add_argument("clip", help="Raw clip id")
    q = command(g, "matte-export", matte_export, "Write a raw clip as a ZIP for an external matting tool",
                "source matte-export r-0f3a ./matting")
    q.add_argument("clip", help="Raw clip id")
    q.add_argument("folder", type=path, help="Folder for the ZIP; created when missing")
    q = command(g, "matte-import", matte_import, "Import the matted frames of a raw clip as a new transparent clip",
                "source matte-import r-0f3a ./matting/result.zip")
    q.add_argument("clip", help="Raw clip the frames belong to")
    q.add_argument("zip", type=path, help="ZIP or folder of PNGs from the matting tool")
    q.add_argument("--tool", help="Name of the tool, recorded with the clip")

    g = group(sub, "pixels", "Turn raw clips into sprites", "pixels run")
    q = command(g, "run", run_pixels, "Matte, align and scale raw clips, then wait for the finished versions",
                "pixels run Walk", queue=waits)
    q.add_argument("targets", nargs="*", help="Motions or raw clips (default: every current clip without a finished version)")
    q.add_argument("--edge", help="Edge error limit for this run only; see `pixels failure`")
    no_wait(q)
    q = command(g, "set", set_pixels, "Change how a motion's clips, or one clip, are processed; without options, show it",
                "pixels set Walk --sizes 64,128 --no-finish")
    q.add_argument("target", help="Motion or raw clip")
    q.add_argument("--reset", action="store_true", help="Forget its earlier settings first")
    add_recipe(q)
    q = command(g, "failure", failure, "Explain a failed matting task and suggest an edge limit", "pixels failure r-0f3a")
    q.add_argument("task", help="Task id from `queue list --failed`")

    g = group(sub, "clip", "Look at clips", "clip sheet r-0f3a --out sheet.png")
    q = command(g, "sheet", sheet, "Write a clip's frames into one numbered PNG for review", "clip sheet r-0f3a --out sheet.png")
    q.add_argument("clip", help="Finished version or raw clip id")
    q.add_argument("--out", type=path, required=True, help="PNG to write")
    q.add_argument("--size", type=int, choices=pixels.SIZES, help="Sprite size (default: the largest)")
    q.add_argument("--every", type=int, help="Show every Nth frame (default: at most 48 frames)")
    q.add_argument("--columns", type=int, help="Frames per row")
    q.add_argument("--cell", type=int, default=192, help="Cell size in pixels (default 192)")
    q.add_argument("--without-postprocess", action="store_true", help="Show the frames before palette post-processing")

    g = group(sub, "export", "Choose finished versions and write them for the game", "export run ./out")
    command(g, "plan", plan, "Show what an export would write", "export plan")
    q = command(g, "pin", pin_export, "Export this version instead of the newest one", "export pin r-0f3a")
    q.add_argument("version", help="Finished version id (with --follow also a group from `export plan`)")
    q.add_argument("--follow", action="store_true", help="Follow the newest version again")
    q = command(g, "skip", skip, "Leave groups out of the export", "export skip r-0f3a")
    q.add_argument("groups", nargs="+", help="Groups from `export plan`, or finished version ids")
    q.add_argument("--undo", action="store_true", help="Include them again")
    q = command(g, "set", set_export, "Save export sizes and formats in the project", "export set --sizes 128 --formats frames,atlas")
    q.add_argument("--sizes", type=sizes, metavar="64,128,256", help="Sizes to write")
    q.add_argument("--follow-sizes", action="store_true", help="Write every size all chosen versions have")
    add_export_options(q)
    q = command(g, "run", run_export, "Write the chosen versions into a new folder", "export run ./out --zip")
    q.add_argument("folder", type=path, help="Parent folder; every export makes its own subfolder")
    q.add_argument("--only", nargs="+", metavar="VERSION", help="Exactly these finished versions")
    q.add_argument("--sizes", type=sizes, metavar="64,128,256", help="Sizes for this export only")
    add_export_options(q)

    g = group(sub, "queue", "Tasks of a project", "queue list")
    q = command(g, "list", list_tasks, "List tasks, newest first", "queue list --failed")
    q.add_argument("--failed", action="store_true", help="Only failures nobody retried")
    q.add_argument("--before", metavar="TASK", help="Continue after this task id with older ones")
    q = command(g, "show", show_task, "Show one task; for generation also the exact prompt and settings", "queue show r-0f3a")
    q.add_argument("task", help="Task id")
    command(g, "run", run_queue, "Run every waiting task of the project and wait for it", "queue run", queue="all", h3=waiting_h3)
    command(g, "pause", pause, "Stop starting waiting tasks", "queue pause")
    command(g, "resume", resume, "Allow waiting tasks again", "queue resume")
    q = command(g, "cancel", cancel, "Cancel waiting tasks", "queue cancel r-0f3a")
    q.add_argument("tasks", nargs="+", help="Task ids")
    q = command(g, "retry", retry, "Run a failed, interrupted or cancelled task again and wait", "queue retry r-0f3a",
                queue=waits, h3=retried_h3, description="Run a failed, interrupted or cancelled task again with the settings and "
                "pictures it was started with, and wait")
    q.add_argument("task", help="Task id")
    q.add_argument("--current-references", action="store_true", help="Use the motion's current settings and the project's "
                   "current references instead; also replaces a waiting task")
    no_wait(q)
    q = command(g, "archive", archive, "Clear finished tasks from the list; results stay", "queue archive --finished --yes",
                confirm="cleared tasks no longer show in the task list")
    q.add_argument("tasks", nargs="*", help="Task ids")
    q.add_argument("--finished", action="store_true", help="Every finished task")
    q = command(g, "delete", delete, "Delete tasks for good: their records, files and whatever they made",
                "queue delete --failed --yes", description="Delete tasks for good: their records, files and whatever they made. "
                "Without --yes only prints what would go")
    q.add_argument("tasks", nargs="*", help="Task ids")
    q.add_argument("--failed", action="store_true", help="Every failed task, also those cleared from the list")
    q.add_argument("--yes", action="store_true", help="Delete; this cannot be undone")
