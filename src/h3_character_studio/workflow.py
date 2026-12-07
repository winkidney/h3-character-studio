"""H3 graph based on the accepted AssetWorkbench 56-frame workflow."""
import copy
import json
from pathlib import Path

DATA = Path(__file__).with_name("data")
COMFY_REVISION = "a8686f2b33fc540f137df50c0f0719953830a5e7"
NODE_REVISION = "5443a2aa16cfbd98bb2f7dcc8bdcb70439e08529"
IDENTITY_LOADER = "16"
DECODE_DEFAULTS = dict(tile_size=256, overlap=64, temporal_size=64, temporal_overlap=8)


def pose_loader(frame):
    """Disjoint node ids for authored guide images, also used when reopening a take."""
    return str(1000 + 2 * frame)


def graph(image, run_id, settings, prompt, seed, *, poses=None, background="#ff00ff", identity_reference=None):
    g = copy.deepcopy(json.loads((DATA / "h3.api.json").read_text(encoding="utf-8")))
    g["1"]["inputs"]["image"] = image
    g["2"]["class_type"] = "H3CharacterReference"
    g["2"]["inputs"].update(background=background, width=settings["width"], height=settings["height"])
    if "allow_upscale" in settings:
        g["2"]["inputs"]["allow_upscale"] = settings["allow_upscale"]
    g["6"]["inputs"].update(prompt=prompt, width=settings["width"], height=settings["height"], length=settings["frames"])
    anchor_end = settings.get("anchor_end", True)
    if not anchor_end:
        g["6"]["inputs"].pop("last_frame", None)
    g["8"]["inputs"].update(steps=settings["steps"], scheduler=settings.get("scheduler", "simple"),
                            denoise=settings.get("denoise", 1.0))
    g["9"]["inputs"]["sampler_name"] = settings.get("sampler", "res_multistep")
    g["10"]["inputs"]["noise_seed"] = seed
    g["12"]["inputs"].update({key: settings.get(key, value) for key, value in DECODE_DEFAULTS.items()})
    poses = poses or {}
    guides = sorted(set(settings.get("extra_guide_frames", []) +
                        ([settings["mid_guide_frame"]] if settings["mid_guide_frame"] != -1 else [])) | poses.keys())
    if identity_reference:
        # The FL2VA weights do not use DiT reference blocks. Give Qwen the view and
        # the design sheet, and anchor only the view (never the sheet) in time.
        g[IDENTITY_LOADER] = {"class_type": "LoadImage", "inputs": {"image": identity_reference}}
        g["6"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
            "clip": ["4", 0], "prompt": prompt, "width": settings["width"], "height": settings["height"],
            "length": settings["frames"], "ref_image_size": "match",
            "ref_images.ref_image_0": ["2", 0], "ref_images.ref_image_1": [IDENTITY_LOADER, 0]}}
        guides = [0, *guides, *([settings["frames"] - 1] if anchor_end else [])]
    conditioning = ["6", 0]
    for index, frame in enumerate(guides, 17):
        key = str(index)
        prepared = "2"
        if frame in poses:
            loader = pose_loader(frame)
            prepared = str(int(loader) + 1)
            g[loader] = {"class_type": "LoadImage", "inputs": {"image": poses[frame]}}
            g[prepared] = {"class_type": "H3CharacterReference", "inputs": {
                **g["2"]["inputs"], "images": [loader, 0], "mask": [loader, 1]}}
        g[key] = {"class_type": "MiniMaxH3AddGuide", "inputs": {
            "positive": conditioning, "latent": ["6", 1], "vae": ["5", 0],
            "image": [prepared, 0], "frame_idx": frame}}
        conditioning = [key, 0]
    g["7"]["inputs"]["conditioning"] = conditioning
    del g["14"]
    g["15"] = {"class_type": "H3CharacterRawFrames", "inputs": {
        "images": ["12", 0], "run_id": run_id, "fps": settings["fps"], "expected_frames": settings["frames"]}}
    return g


def api_to_ui(prompt, info):
    """Serialize with live object_info; input widgets follow the pinned server order."""
    nodes, links, lookup = [], [], {}
    for order, (key, value) in enumerate(prompt.items()):
        schema = info[value["class_type"]]
        widgets = []
        for name, field in {**schema["input"].get("required", {}), **schema["input"].get("optional", {})}.items():
            val = value["inputs"].get(name)
            if val is None or isinstance(val, list):
                continue
            widgets.append(val)
            if len(field) > 1 and field[1].get("control_after_generate"):
                widgets.append("fixed")
        node = dict(id=int(key), type=value["class_type"], pos=[order % 4 * 350, order // 4 * 340],
                    size=[320, 260], flags={}, order=order, mode=0, inputs=[],
                    outputs=[dict(name=t, type=t, links=[]) for t in schema["output"]],
                    properties={"Node name for S&R": value["class_type"]}, widgets_values=widgets)
        nodes.append(node)
        lookup[key] = node
    for key, value in prompt.items():
        for name, val in value["inputs"].items():
            if not isinstance(val, list):
                continue
            source, slot = val
            typ = lookup[source]["outputs"][slot]["type"]
            number = len(links) + 1
            target_slot = len(lookup[key]["inputs"])
            lookup[key]["inputs"].append(dict(name=name, type=typ, link=number))
            lookup[source]["outputs"][slot]["links"].append(number)
            links.append([number, int(source), slot, int(key), target_slot, typ])
    return dict(version=0.4, last_node_id=max(n["id"] for n in nodes), last_link_id=len(links),
                nodes=nodes, links=links, groups=[], config={}, extra={"comfy_revision": COMFY_REVISION})
