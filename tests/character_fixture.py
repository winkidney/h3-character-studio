"""A made-up character with a design and all eight directions, drawn when a test needs it.

Drawn rather than downloaded, so no test depends on the cases of the online library. The south-east and south-west
views hold a green leaf and a pink flower, so neither key colour fits there; the other views take the usual green.

Run as a script, it serves the desktop tests: `build FOLDER` writes share packages and the pictures, and
`seed WORKSHOP SHARE... [--index JSON]` lists shares in a data folder's case library as if they had been published.

    PYTHONPATH=src python tests/character_fixture.py build FOLDER
"""
import argparse
import json
from pathlib import Path
import time
import zipfile

from PIL import Image, ImageDraw

DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
HAIR, COAT, SKIN, BOOTS, LINE = (40, 90, 215), (235, 240, 250), (250, 210, 180), (90, 60, 40), (20, 24, 60)
LEAF, FLOWER = (40, 200, 60), (255, 80, 200)
TRAITS = "保持蓝色短发、白色外套和棕色短靴"
# Cards in the shape the built-in characters had: two directional motions, an idle and one special motion.
AUTHORED = [
    {"name": {"en": "Walk", "zh-CN": "行走"}, "action": "walk", "directions": list(DIRECTIONS), "seed": "", "fps": 24.0,
     "steps": 40, "frames": 56},
    {"name": {"en": "Run", "zh-CN": "跑步"}, "action": "run", "directions": list(DIRECTIONS), "seed": "", "fps": 24.0,
     "steps": 40, "frames": 56},
    {"name": {"en": "Breathing idle", "zh-CN": "呼吸待机"}, "action": "idle-breathe", "directions": ["S"], "seed": "2026102900",
     "fps": 14, "steps": 40, "frames": 56, "loop": True},
    {"name": {"en": "Welcome wave", "zh-CN": "南向招手"}, "action": "custom", "directions": ["S"], "seed": "2026102905", "fps": 28,
     "steps": 40, "frames": 56, "loop": False,
     "prompt_layer": {"summary": "角色面向来客，抬起右手招呼一次。",
                      "detailed_description": "角色从参考站姿开始，抬起右手轻摆两次，再放下回到起始站姿。"}},
]


def draw(direction, size=512):
    """One view: the same height and feet in every direction, each a little different so no two files are equal."""
    index = DIRECTIONS.index(direction) if direction in DIRECTIONS else 8
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    u = size / 64
    cx = 32 * u + (index - 4) * u * 0.5
    box = lambda x0, y0, x1, y1: (cx + x0 * u, y0 * u, cx + x1 * u, y1 * u)  # noqa: E731
    pen.rectangle(box(-7, 46, -1, 60), fill=BOOTS, outline=LINE)
    pen.rectangle(box(1, 46, 7, 60), fill=BOOTS, outline=LINE)
    pen.rectangle(box(-9, 22, 9, 47), fill=COAT, outline=LINE)
    pen.ellipse(box(-8, 6, 8, 22), fill=SKIN, outline=LINE)
    pen.chord(box(-9, 4, 9, 18), 180, 360, fill=HAIR, outline=LINE)
    # An arm whose height tells the views apart.
    pen.rectangle(box(9, 24 + index, 12, 38 + index), fill=COAT, outline=LINE)
    if direction in ("SE", "SW"):
        pen.ellipse(box(-14, 30, -8, 36), fill=LEAF, outline=LINE)
        pen.ellipse(box(-14, 38, -8, 44), fill=FLOWER, outline=LINE)
    return image


def pictures(folder, size=512):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for role in ("design", *DIRECTIONS):
        paths[role] = folder / f"{role}.png"
        draw(role, size).save(paths[role])
    return paths


def add_character(store, folder, size=512):
    """Import the design and the eight directions as the user would; returns the image ids by role."""
    refs = {role: store.import_png(path)["id"] for role, path in pictures(folder, size).items()}
    store.select_design(refs["design"])
    for direction in DIRECTIONS:
        store.accept_master(refs[direction], direction)
    return refs


def make_project(store, folder, locale="zh-CN", *, basic=False, traits=TRAITS, recipe=None):
    """The character with its authored cards, or with walk, run and a breathing idle when `basic`."""
    from rift_frame.studio import canvas, motion, presets, project

    refs = add_character(store, folder)
    layer = {"retention_analysis": traits} if traits else {}
    if basic:
        work = presets.basic_motion_workspace(store, locale, global_prompt=layer, recipe=recipe)
    else:
        nodes = [motion.node(store, dict(id=project.uid(), name=row["name"][locale], directions=row["directions"],
                                         common=presets.action_fields(row), overrides={},
                                         prompt_layer=row.get("prompt_layer", {}), loop=row.get("loop", True)))
                 for row in AUTHORED]
        work = {"action_nodes": nodes, "global_prompt": motion.prompt_layer(layer)}
        if recipe:
            work["canvas_draft"] = canvas.with_action_recipe(store, nodes, recipe)
    store.save_workspace({**work, "identity": refs["design"], "template_traits": traits})
    return store


def clip_frames(folder, direction, count=12, size=256, *, opaque=False):
    """A short clip of the character bobbing up and down; opaque clips stand on a magenta key."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    base = draw(direction, size)
    for i in range(count):
        frame = Image.new("RGBA", (size, size), (255, 0, 255, 255) if opaque else (0, 0, 0, 0))
        frame.alpha_composite(base, (0, -(i % 3)))
        path = folder / f"{i:03d}.png"
        (frame.convert("RGB") if opaque else frame).save(path)
        paths.append(path)
    return paths


def finished_project(store, folder, *, actions=("walk", "run"), sizes=(128, 256)):
    """The authored character with one finished clip for each direction of the given motions."""
    from rift_frame.studio import pixels, project

    make_project(store, Path(folder) / "pictures", "en")
    folder = Path(folder)
    renders, inputs = [], {}
    for node in store.get("action_nodes"):
        if node["common"]["action"] not in actions:
            continue
        for direction in node["directions"]:
            ident = project.uid()
            frames = clip_frames(folder / "frames" / f"{node['common']['action']}-{direction}", direction)
            source = pixels.ingest(store.root, store.owned("assets", ident), frames, label=f"{node['name']} · {direction}",
                                   direction=direction, mode="rgba", fps="24",
                                   provenance={"provider": "test-fixture", "action": node["common"]["action"],
                                               "action_id": node["id"], "name": node["name"],
                                               "master": store.artifact(store.get("masters")[direction], "image")})
            source = store.put("source", source, ident)
            render = pixels.process(store.root, store.owned("runs", project.uid()), source, {"sizes": list(sizes), "loop": True})
            renders.append(store.put("render", render))
    draft = store.get("canvas_draft")
    store.save_workspace({"canvas_draft": {**draft, "export_sizes": list(sizes),
                                           "recipes": {**draft.get("recipes", {}),
                                                       **{node["id"]: {"sizes": list(sizes), "loop": True}
                                                          for node in store.get("action_nodes")}}}})
    return renders


# Five cases for the library's shelves; only the first carries finished clips.
CASES = (("test-hero", "Test Hero", "测试英雄", True), ("test-knight", "Test Knight", "测试骑士", False),
         ("test-ranger", "Test Ranger", "测试游侠", False), ("test-guard", "Test Guard", "测试守卫", False),
         ("test-whale", "Test Whale", "测试鲸鱼", False))


def write_shares(folder):
    """Share packages of the authored character with its finished walk and run, and the pictures, for the desktop tests."""
    from rift_frame.studio import project, shares

    folder = Path(folder).resolve()
    work = folder / "project"
    work.mkdir(parents=True)
    store = project.Project(work, create=True)
    written = {}
    try:
        store.set("name", "Test Hero")
        finished_project(store, folder / "files")
        for ident, en, zh, example in CASES:
            entry = {"id": ident, "revision": 1, "name": {"en": en, "zh-CN": zh},
                     "summary": {"en": f"{en}, drawn for the tests", "zh-CN": f"测试用的{zh}"},
                     "author": "Studio tests", "license": "Test fixture", "example": example}
            written[ident] = shares.export_share(store, folder, entry, lambda p, row: None)
    finally:
        store.close()
    return {"shares": written, "pictures": str(framed(folder / "framed"))}


def framed(folder, border=16):
    """Each view cropped close to the figure and tall enough for H3's first frame, as a user's own picture would be:
    importing one asks nothing."""
    folder.mkdir(parents=True, exist_ok=True)
    for direction in DIRECTIONS:
        image = draw(direction, 768)
        x0, y0, x1, y1 = image.getbbox()
        image.crop((x0 - border, y0 - border, x1 + border, y1 + border)).save(folder / f"{direction}.png")
    return folder


def seed_library(workshop, packages, index=None):
    """The case library as the last online check left it, with the packages already fetched: it opens them offline."""
    from rift_frame import core
    from rift_frame.studio import library

    root = Path(workshop) / "project-library"
    (root / "objects").mkdir(parents=True, exist_ok=True)
    entries = []
    for share in packages:
        with zipfile.ZipFile(share) as package:
            item = json.loads(package.read("share.json"))["entry"]
            for kind, suffix in library.PARTS.items():
                if kind in item:
                    item[kind]["path"] = library.blob_path(kind, item[kind])
                    (root / "objects" / Path(item[kind]["path"]).name).write_bytes(package.read(f"{kind}.{suffix}"))
        entries.append(item)
    core.write_json(root / "index.json", {"checked": time.time(), "index": {"schema": library.SCHEMA, "version": 1,
                                                                            "entries": entries, **(index or {})}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("folder")
    seed = commands.add_parser("seed")
    seed.add_argument("workshop")
    seed.add_argument("shares", nargs="+")
    seed.add_argument("--index", type=json.loads, help="Filters and placement beside the entries")
    args = parser.parse_args()
    if args.command == "build":
        print(json.dumps(write_shares(args.folder)))
    else:
        seed_library(args.workshop, args.shares, args.index)
