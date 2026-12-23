"""Read the shipped character references without depending on an authoring checkout."""
from pathlib import Path

from .. import core
from . import canvas, motion, project, runtime
from .install import read_json
from .pixels import read_png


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


class Catalog:
    def __init__(self, folder):
        self.root = Path(folder).resolve()
        catalog = self.root / "catalog.json"
        if not catalog.exists():
            self.entries = {}
            return
        data = read_json(catalog)
        if data["version"] != 1:
            raise ValueError("Unsupported Studio preset catalog")
        self.entries = {entry["id"]: entry for entry in data["presets"]}

    def choices(self):
        return [{"id": key, "name": entry["name"], "animated_preview": bool(entry.get("preview")),
                 "authored_default": entry.get("authored_default", False)}
                for key, entry in self.entries.items()]

    @staticmethod
    def action_fields(authored):
        return {key: value for key, value in authored.items()
                if key not in ("name", "directions", "overrides", "loop", "prompt_layer", "template")}

    def traits(self, key):
        """How a preset describes its character; projects made before 0.11 did not record it."""
        return self.entries.get(key, {}).get("global_prompt", {}).get("retention_analysis")

    def action_templates(self):
        return [dict(id=row["template"], name=row["name"], direction=row["directions"][0],
                     settings=self.action_fields(row), prompt_layer=row["prompt_layer"], loop=row.get("loop", True))
                for entry in self.entries.values() for row in entry["actions"] if "template" in row]

    def entry(self, key):
        if not isinstance(key, str) or key not in self.entries:
            raise ValueError("Unknown Studio character preset")
        return self.entries[key]

    def asset(self, key, role, *, verify=False):
        entry = self.entry(key)
        if role == "preview" and entry.get("preview"):
            record = entry["preview"]
            path = core.contained(self.root, record["path"])
            if path.suffix != ".webp" or core.digest(path) != record["sha256"]:
                raise ValueError("Character preview does not match the catalog")
            return path, record
        if role != "design" and (not isinstance(role, str) or role not in runtime.DIRECTIONS):
            raise ValueError("Unknown preset image")
        record = entry["design"] if role == "design" else entry["directions"][role]
        path = core.contained(self.root, record["path"])
        if path.suffix != ".png" or (verify and core.digest(path) != record["sha256"]):
            raise ValueError("Character preset image does not match the catalog")
        return path, record

    def verify(self, key):
        entry = self.entry(key)
        if set(entry["directions"]) != set(runtime.DIRECTIONS):
            raise ValueError("The character preset requires eight directions")
        assets = {role: self.asset(key, role, verify=True) for role in ("design", *runtime.DIRECTIONS)}
        if len({row["sha256"] for _, row in assets.values()}) != len(assets):
            raise ValueError("The character preset has duplicate reference images")
        for role, (path, _) in assets.items():
            with read_png(path) as image:
                alpha = image.convert("RGBA").getchannel("A").point(lambda value: 255 if value >= 128 else 0)
                if role != "design" and (min(image.size) < 384 or alpha.getextrema() != (0, 255)):
                    raise ValueError("A preset direction must be a large PNG with transparency")
        return assets

    def populate(self, store, key, locale, *, basic=False, images_only=False):
        entry = self.entry(key)
        assets = self.verify(key)
        name = entry["name"].get(locale, entry["name"]["en"])
        refs = {}
        for role, (path, row) in assets.items():
            refs[role] = store.import_png(path, name=name if role == "design" else role + " · " + name,
                                          provenance={"provider": "studio-preset", "preset": key,
                                                      "asset_role": role, "origin": row["source"]})
            if refs[role]["sha256"] != row["sha256"]:
                raise ValueError("A character preset image changed during import")
        store.select_design(refs["design"]["id"])
        for role in runtime.DIRECTIONS:
            store.accept_master(refs[role]["id"], role)
        if images_only:
            store.save_workspace({"preset": key, "identity": refs["design"]["id"]})
            return
        traits = entry.get("global_prompt", {}).get("retention_analysis")
        if basic:
            store.save_workspace({"template_traits": traits, **basic_motion_workspace(store, locale, global_prompt=entry.get("global_prompt"),
                                                           recipe=entry.get("pixel_recipe")), "preset": key,
                                  "identity": refs["design"]["id"]})
            return
        nodes = []
        for authored in entry["actions"]:
            title = authored["name"].get(locale, authored["name"]["en"])
            common = self.action_fields(authored)
            nodes.append(motion.node(store, dict(id=project.uid(), name=title, directions=authored["directions"],
                                                common=common, overrides=authored.get("overrides", {}),
                                                prompt_layer=authored.get("prompt_layer", {}),
                                                loop=authored.get("loop", True))))
        workspace = {"template_traits": traits, "action_nodes": nodes, "identity": refs["design"]["id"], "preset": key,
                     "global_prompt": motion.prompt_layer(entry.get("global_prompt", {}))}
        if recipe := entry.get("pixel_recipe"):
            workspace["canvas_draft"] = canvas.with_action_recipe(store, nodes, recipe)
        store.save_workspace(workspace)
