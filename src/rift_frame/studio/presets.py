"""Motion templates that ship with the code; the characters they were written for are in the online case library."""
from functools import cache
from pathlib import Path

from . import canvas, motion, project, runtime
from .install import read_json

TEMPLATES = Path(__file__).with_name("motion_templates.json")


def basic_motion_workspace(store, locale, *, global_prompt=None, recipe=None):
    """Walk and run use the built-in generic text; only the idle has its own words."""
    nodes = []
    for kind, en, zh, directions in (
        ("walk", "Walk", "行走", list(runtime.DIRECTIONS)),
        ("run", "Run", "跑步", list(runtime.DIRECTIONS)),
        ("idle-breathe", "Breathing idle", "呼吸待机", ["S"]),
    ):
        layer = {}
        if kind == "idle-breathe":
            layer = {
                "summary": "保持参考站姿，膝髋和肩轻轻起落一次",
                "detailed_description": "双脚稳稳站在原处，双手放松垂在身侧。膝髋微屈 3–4 px，再一次性完全伸直回到原高度；双肩随之轻落，再回到起始高度。胸口和领口保持一体，胸部体积始终不变。头部朝向和面部表情全程保持首帧的样子。",
            }
        nodes.append(motion.node(store, dict(id=project.uid(), name=zh if locale == "zh-CN" else en,
                                             common=dict(action=kind, seed="" if kind in ("walk", "run") else "41", steps=40, frames=56, fps=24),
                                             directions=directions, overrides={}, prompt_layer=layer, loop=True), editing=True))
    return dict(action_nodes=nodes, global_prompt=motion.prompt_layer(global_prompt or {}),
                canvas_draft=canvas.with_action_recipe(store, nodes, recipe or {"edge": "0.08"}))


@cache
def catalog():
    data = read_json(TEMPLATES)
    if data.get("version") != 1:
        raise ValueError("Unsupported Studio motion templates")
    return data


def action_fields(authored):
    return {key: value for key, value in authored.items()
            if key not in ("name", "directions", "overrides", "loop", "prompt_layer", "template")}


def traits(key):
    """How a former built-in character was described; projects made from one before 0.11 did not record it."""
    return catalog()["traits"].get(key) if isinstance(key, str) else None


def action_templates():
    return [dict(id=row["template"], name=row["name"], direction=row["directions"][0], settings=action_fields(row),
                 prompt_layer=row["prompt_layer"], loop=row.get("loop", True))
            for row in catalog()["actions"]]
