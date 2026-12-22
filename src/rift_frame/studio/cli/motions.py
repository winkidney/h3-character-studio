"""action and motion (reference video) commands."""
from ... import prompts
from .. import motion as rules
from .. import reference_motion, runtime, workspace_ops as ops
from . import view
from .base import DIRECTIONS, command, directions, group, pair, path, switch
from .projects import layer

SETTINGS = {  # option -> (type, choices, help)
    "frames": (int, runtime.FRAME_COUNTS, "Clip length in frames at 24 per second"),
    "steps": (int, None, "Sampling steps, 1 to 100"),
    "width": (int, runtime.CANVAS_SIZES, "Canvas width"),
    "height": (int, runtime.CANVAS_SIZES, "Canvas height"),
    "fps": (float, None, "Frame rate of the finished clip, 1 to 60"),
    "sampler": (str, runtime.SAMPLERS, "Sampler name"),
    "scheduler": (str, runtime.SCHEDULERS, "Scheduler name"),
    "denoise": (float, None, "More than 0, at most 1"),
    "background": (str, None, "auto or #RRGGBB: the color generated behind the character"),
    "tile_size": (int, None, "VAE tile in pixels, a multiple of 32"),
    "overlap": (int, None, "VAE tile overlap in pixels, at most a quarter of the tile"),
    "temporal_size": (int, None, "VAE tile length in frames, a multiple of 4"),
    "temporal_overlap": (int, None, "VAE tile overlap in frames, at most half of the length"),
}
SWITCHES = {"auto_pixels": "Matte and process the clip right after it is generated",
            "anchor_end": "End in the start pose, for seamless loops", "allow_upscale": "Enlarge small references"}


def add_settings(q):
    q.add_argument("--name", help="Name of the motion, at most 80 characters")
    q.add_argument("--directions", type=directions, metavar="S,SE,...",
                   help="Directions to generate; motions other than walk and run have exactly one")
    q.add_argument("--direction", choices=DIRECTIONS,
                   help="Walk and run: --seed, --view and --prompt then only apply to this direction")
    q.add_argument("--seed", help="Unsigned integer, or an empty value for the recommended seed")
    for name, (kind, choices, help) in SETTINGS.items():
        q.add_argument("--" + name.replace("_", "-"), type=kind, choices=choices, metavar=None if choices and len(choices) < 20
                       else name.upper(), help=help)
    for name, help in SWITCHES.items():
        switch(q, name.replace("_", "-"), help)
    switch(q, "loop", "The finished clip repeats")
    switch(q, "use-identity", "Send the character design along")
    q.add_argument("--identity", metavar="IMAGE", help="Another design image for this motion; `project` for the project's")
    q.add_argument("--view", metavar="IMAGE", help="Another start image; `default` for the direction's own")
    q.add_argument("--prompt", metavar="PART=TEXT", type=pair, action="append",
                   help=f"Set one prompt part ({', '.join(prompts.FIELDS)}; {prompts.DIRECTION_DETAIL} with --direction). "
                   "TEXT may be @file or - for stdin. Repeatable")
    q.add_argument("--clear-prompt", metavar="PART", action="append", help="Remove one prompt part. Repeatable")
    q.add_argument("--drop-archived-prompt", action="store_true",
                   help="Discard the prompt archived from an older project and use the structured parts")
    q.add_argument("--motion-source", choices=reference_motion.SOURCES,
                   help="text: the prompt; skeleton: poses read from a reference motion; video: the reference clip itself")
    q.add_argument("--ref", metavar="MOTION", help="Reference motion for --motion-source skeleton or video")
    q.add_argument("--strength", type=float, help="How closely a skeleton is followed, 0.1 to 2")
    switch(q, "clean", "Skeleton: render at half speed for cleaner frames")


def motion_source(args, session, node):
    old = node.get("motion_source") or {}
    kind = args.motion_source or old.get("kind", "text")
    if kind == "text":
        if any(value is not None for value in (args.ref, args.strength, args.clean)):
            raise ValueError("--ref, --strength and --clean need --motion-source skeleton or video")
        return ops.with_motion_source(node, None)
    ref = session.motion(args.ref)["id"] if args.ref else old.get("ref")
    if not ref:
        raise ValueError("Choose the reference motion with --ref")
    source = {"kind": kind, "ref": ref}
    if kind == "skeleton":
        source.update(strength=old.get("strength", 1) if args.strength is None else args.strength,
                      clean=old.get("clean", False) if args.clean is None else args.clean)
    row, limit = session.motion(ref), None
    if row["end"]:
        try:
            limit = reference_motion.generation_frames(reference_motion.output_frames(row), 2 if source.get("clean") else 1)
        except ValueError:
            pass  # Too short: generating says so, and the interval can still be changed.
    return ops.with_motion_source(node, source, limit)


def configure(args, session, node):
    """Apply the given options to a motion card; what is not given stays."""
    common, node = dict(node["common"]), dict(node)
    directional = common["action"] in ops.DIRECTIONAL
    if args.direction and not directional:
        raise ValueError("Only walk and run have settings per direction; leave --direction out")
    if args.name is not None:
        node["name"] = args.name
    if args.directions:
        if not directional and len(args.directions) > 1:
            raise ValueError("This motion has exactly one direction")
        node["directions"] = args.directions
    common.update({name: getattr(args, name) for name in (*SETTINGS, *SWITCHES) if getattr(args, name) is not None})
    if args.identity is not None:
        common["identity_id"] = "" if args.identity == "project" else session.image(args.identity)["id"]
        node["use_identity"] = True
    for name in ("loop", "use_identity"):
        if getattr(args, name) is not None:
            node[name] = getattr(args, name)
    view_id = None if args.view is None else "" if args.view == "default" else session.image(args.view)["id"]
    if args.direction:
        own = dict(node["overrides"].get(args.direction, {}))
        if args.seed is not None:
            own["seed"] = args.seed
        if view_id is not None:
            own["view_id"] = view_id
        own["prompt_layer"] = layer(own.get("prompt_layer", {}), args.prompt, args.clear_prompt,
                                    (*prompts.FIELDS, prompts.DIRECTION_DETAIL))
        if args.drop_archived_prompt:
            own.pop("legacy_prompt", None)
        node["overrides"] = {**node["overrides"], args.direction: own}
    else:
        if args.seed is not None:
            common["seed"] = args.seed
        if view_id is not None:
            if directional:
                raise ValueError("Walk and run take a start image per direction; add --direction")
            node["view_id"] = view_id
        node["prompt_layer"] = layer(node["prompt_layer"], args.prompt, args.clear_prompt, prompts.FIELDS)
    if args.drop_archived_prompt:
        node.pop("legacy_prompt", None)
    # The app may save half-typed values; a command has to be right at once.
    for direction in node["directions"] or ["S"]:
        rules.draft({**common, **node["overrides"].get(direction, {}), "direction": direction})
    node["common"] = common
    if any(value is not None for value in (args.motion_source, args.ref, args.strength, args.clean)):
        node = motion_source(args, session, node)
        if args.frames is not None:
            node["common"]["frames"] = min(args.frames, node["common"]["frames"])
    return node


def list_actions(args, session):
    branches = ops.branch_sources(session.project, session.project["action_nodes"])
    return {"motions": [view.action(session, row, branches.get(row["id"], [])) for row in session.project["action_nodes"]]}


def templates(args, session):
    return {"kinds": session.state["actions"], "templates": session.state["action_templates"],
            "defaults": session.state["h3_options"]["defaults"]}


def added(session, node, *, copied_from=None):
    ops.require_room(session.project, ops.workspace(session.project))
    session.edit(lambda draft: ops.add_action(draft, node, copied_from=copied_from))
    return view.action(session, session.action(node["id"]))


def add(args, session):
    ops.require_room(session.project, ops.workspace(session.project))
    template = None
    if args.template:
        template = session.find(session.state["action_templates"], args.template, "motion template", names=())
    source = None
    if args.motion_source in ("skeleton", "video") and args.ref:
        source = {"kind": args.motion_source, "ref": session.motion(args.ref)["id"]}
        if source["kind"] == "skeleton":
            source.update(strength=1, clean=False)
    node = ops.new_action(session.project, session.state["h3_options"]["defaults"], args.kind, locale=session.locale,
                          template=template, source=source, preferred=(args.directions or ["S"])[0])
    return added(session, configure(args, session, node))


def copy(args, session):
    node = session.action(args.motion)
    return added(session, configure(args, session, ops.copy_action(node, locale=session.locale)), copied_from=node["id"])


def set_action(args, session):
    node = session.action(args.motion)
    changed = configure(args, session, node)
    return view.action(session, session.edit_action(node["id"], lambda _: changed))


def follow_project(args, session):
    if bool(args.motions) == args.all:
        raise ValueError("Name the motions, or pass --all")
    nodes = session.project["action_nodes"] if args.all else [session.action(text) for text in args.motions]
    ids = {row["id"] for row in nodes if ops.own_references(row)}
    session.edit(lambda draft: {**draft, "action_nodes": [ops.follow_project(row) if row["id"] in ids else row
                                                          for row in draft["action_nodes"]]})
    return {"changed": [row["id"] for row in nodes if row["id"] in ids], "old_references": view.old_references(session)}


def remove(args, session):
    node, project = session.action(args.motion), session.project
    session.edit(lambda draft: ops.drop_action(draft, project, node["id"]))
    return {"removed": node["id"], "kept_clips": [
        row["id"] for row in ops.branch_sources(project, project["action_nodes"])[node["id"]]]}


def from_recipe(args, session):
    if bool(args.task) == bool(args.clip):
        raise ValueError("Give either --task or --clip")
    ops.require_room(session.project, ops.workspace(session.project))
    # Generated clips keep their task's id; bundled and shared clips carry their recipe themselves.
    clip = session.source(args.clip) if args.clip else None
    if clip and any(row["id"] == clip["id"] and row["kind"] == "h3" for row in session.project["jobs"]):
        args.task, clip = clip["id"], None
    recipe = session.call("h3.recipe", **({"source": clip["id"]} if clip else {"job": session.job(args.task)["id"]}))
    shown = added(session, ops.action_from_recipe(recipe))
    return {**shown, "omitted_guides": recipe["omitted_guides"], "old_references": view.old_references(session)}


def preview_prompt(args, session):
    node = session.action(args.motion)
    direction = args.direction or (node["directions"] or ["S"])[0]
    return {"motion": node["id"], "direction": direction,
            **session.call("h3.previewPrompt", action=node, direction=direction, global_prompt=session.project["global_prompt"])}


# ---------------------------------------------------------------- reference motions

def list_motions(args, session):
    return {"reference_motions": [view.motion(session, row) for row in session.project["reference_motions"]]}


def import_motion(args, session):
    session.require_running_queue()
    reply = session.call("motionRef.import", path=args.video)
    return {**session.follow(reply["enqueued"]), "reference_motion": view.motion(session, session.motion(reply["reference_motion"]))}


def set_motion(args, session):
    names = ("name", "start", "end", "speed", "view", "scope", "area")
    fields = {name: getattr(args, name) for name in names if getattr(args, name) is not None}
    if args.box:
        fields["subject_box"] = args.box
    if not fields:
        raise ValueError("Give at least one setting to change")
    row = session.motion(args.motion)
    session.call("motionRef.update", id=row["id"], fields=fields)
    return view.motion(session, session.motion(row["id"]))


def task_on_motion(method):
    def run(args, session):
        session.require_running_queue()
        row = session.motion(args.motion)
        result = session.enqueue(method, wait=True, id=row["id"])
        return {**result, "reference_motion": view.motion(session, session.motion(row["id"]))}
    return run


def approve(args, session):
    row = session.motion(args.motion)
    session.call("motionRef.approve", id=row["id"], approved=not args.revoke)
    return view.motion(session, session.motion(row["id"]))


def remove_motion(args, session):
    row = session.motion(args.motion)
    session.call("motionRef.remove", id=row["id"])
    return {"removed": row["id"]}


def add_commands(sub):
    g = group(sub, "action", "Plan motions: what to generate and how", "action list")
    command(g, "list", list_actions, "List the project's motions with their settings", "action list")
    command(g, "templates", templates, "List motion kinds, ready-made motions and default settings", "action templates")
    q = command(g, "add", add, "Add a motion", "action add walk --directions S,E,N,W")
    q.add_argument("kind", choices=tuple(runtime.ACTIONS), help="Kind of motion; custom needs a detailed_description prompt")
    q.add_argument("--template", help="Ready-made motion from `action templates`; its kind should match")
    add_settings(q)
    q = command(g, "copy", copy, "Add a copy of a motion, changed as given", "action copy Walk --seed 7")
    q.add_argument("motion", help="Motion id or name")
    add_settings(q)
    q = command(g, "set", set_action, "Change a motion; settings left out stay as they are",
                "action set Walk --frames 73 --prompt detailed_description='A heavy, tired walk'")
    q.add_argument("motion", help="Motion id or name")
    add_settings(q)
    q = command(g, "remove", remove, "Remove a motion; clips it made stay in the project", "action remove Walk --yes",
                confirm="this removes the motion and its settings and cannot be undone")
    q.add_argument("motion", help="Motion id or name")
    q = command(g, "follow-project", follow_project, "Drop a motion's own reference pictures and use the project's again",
                "action follow-project --all")
    q.add_argument("motions", nargs="*", help="Motion ids or names")
    q.add_argument("--all", action="store_true", help="Every motion of the project")
    q = command(g, "from-recipe", from_recipe, "Add a motion with the exact settings of an earlier clip",
                "action from-recipe --clip r-0f3a")
    q.add_argument("--task", help="Generation task id")
    q.add_argument("--clip", help="Raw clip id")
    q = command(g, "prompt", preview_prompt, "Show the exact prompt a motion sends to H3; generates nothing",
                "action prompt Walk --direction S")
    q.add_argument("motion", help="Motion id or name")
    q.add_argument("--direction", choices=DIRECTIONS, help="Direction (default: the motion's first)")

    g = group(sub, "motion", "Use a video as reference for a motion", "motion import dance.mp4")
    command(g, "list", list_motions, "List reference motions with their previews", "motion list")
    q = command(g, "import", import_motion, "Import a video and prepare its preview; needs the local runtime",
                "motion import dance.mp4", queue="own")
    q.add_argument("video", type=path, help="MP4, MOV, WebM or MKV file, at most 4 GB")
    q = command(g, "set", set_motion, "Choose the interval, the person and how the reference is used",
                "motion set dance --start 1.5 --end 5 --box 220,80,300,620")
    q.add_argument("motion", help="Reference motion id or name")
    q.add_argument("--name", help="New name")
    q.add_argument("--start", type=float, help="Start in seconds")
    q.add_argument("--end", type=float, help="End in seconds")
    q.add_argument("--speed", type=float, help="Playback speed, 0.05 to 4")
    q.add_argument("--view", choices=reference_motion.VIEWS, help="Side the person is seen from")
    q.add_argument("--scope", choices=reference_motion.SCOPES, help="Body parts the skeleton drives")
    q.add_argument("--area", choices=reference_motion.AREAS, help="track: follow the person in the box; full: the whole frame")
    q.add_argument("--box", type=box, metavar="X,Y,W,H", help="The person on the first frame, in video pixels")
    q = command(g, "extract", task_on_motion("motionRef.extract"), "Read the poses; needs the local runtime and its extra models",
                "motion extract dance", queue="own")
    q.add_argument("motion", help="Reference motion id or name")
    q = command(g, "approve", approve, "Mark extracted poses as reviewed; look at the overlay preview first", "motion approve dance")
    q.add_argument("motion", help="Reference motion id or name")
    q.add_argument("--revoke", action="store_true", help="Take the approval back")
    q = command(g, "remove", remove_motion, "Remove a reference motion no motion uses", "motion remove dance --yes",
                confirm="this removes the reference motion from the project")
    q.add_argument("motion", help="Reference motion id or name")
    q = command(g, "retry-preview", task_on_motion("motionRef.retryPreview"), "Prepare the preview again after it failed",
                "motion retry-preview dance", queue="own")
    q.add_argument("motion", help="Reference motion id or name")


def box(value):
    return [float(part) for part in value.split(",")]
