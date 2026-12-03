"""Read the shipped character references without depending on an authoring checkout."""
from pathlib import Path

from .. import core
from . import canvas, motion, project, runtime
from .install import read_json
from .pixels import read_png


def basic_motion_workspace(store, locale):
    nodes = []
    for kind, en, zh, directions in (
        ("walk", "Walk", "行走", list(runtime.DIRECTIONS)),
        ("idle-breathe", "Breathing idle", "呼吸待机", ["S"]),
    ):
        layer = {}
        overrides = {}
        if kind == "walk":
            layer = {
                "summary": "角色在原地放松地走平缓的小步。",
                "detailed_description": (
                    "头顶和腰线沿参考站姿的高度平稳移动，双肩水平放松。每一步仅把重心从一只脚平顺交给另一只脚。"
                    "前脚脚跟轻触地面，脚掌顺势放平，后脚脚跟轻轻提起，脚尖刚离地便从支撑脚旁经过。"
                    "两脚以短小均匀的步幅交替。右脚前迈时左手向前，下一步左右交换，手腕沿髋旁轻摆。"
                ),
            }
            overrides["N"] = {"prompt_layer": {"direction_detail": (
                "正背面，左脚向远处迈出时，右手随肩向远处摆，左肘向后，左手在左髋旁靠近镜头，"
                "手部轮廓从身体侧缘露出。右脚下一步向远处迈出时，两手交换前后位置。"
                "双肩放松，两手在腰线下沿前后方向摆动。"
            )}}
        else:
            layer = {
                "summary": "保持参考站姿，胸肩缓缓起落一次",
                "detailed_description": "双脚稳稳站在原处，双手放松垂在身侧。上衣胸前的布料缓缓向外舒展一点，双肩随即轻轻落回起始高度。头部朝向和面部表情全程保持首帧的样子。",
            }
        nodes.append(motion.node(store, dict(id=project.uid(), name=zh if locale == "zh-CN" else en,
                                             common=dict(action=kind, seed="41", steps=40, frames=56, fps=24),
                                             directions=directions, overrides=overrides, prompt_layer=layer, loop=True), editing=True))
    recipes = {node["id"]: {"edge": "0.08"} for node in nodes}
    return dict(action_nodes=nodes, global_prompt={},
                canvas_draft=canvas.workspace(store, {"recipes": recipes}, nodes))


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
        return [{"id": key, "name": entry["name"], "animated_preview": bool(entry.get("preview"))}
                for key, entry in self.entries.items()]

    @staticmethod
    def action_fields(authored):
        return {key: value for key, value in authored.items()
                if key not in ("name", "directions", "overrides", "loop", "prompt_layer", "template")}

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

    def populate(self, store, key, locale, *, basic=False):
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
        if basic:
            store.save_workspace({**basic_motion_workspace(store, locale), "preset": key,
                                  "identity": refs["design"]["id"]})
            return
        nodes = []
        for authored in entry["actions"]:
            title = authored["name"].get(locale, authored["name"]["en"])
            common = self.action_fields(authored)
            nodes.append(motion.node(store, dict(id=project.uid(), name=title, directions=authored["directions"],
                                                common=common, overrides=authored.get("overrides", {}),
                                                prompt_layer=authored.get("prompt_layer", {}),
                                                loop=authored.get("loop", True),
                                                prompt_profile=entry.get("prompt_profile"))))
        workspace = {"action_nodes": nodes, "identity": refs["design"]["id"], "preset": key,
                     "global_prompt": motion.prompt_layer(entry.get("global_prompt", {}))}
        if recipe := entry.get("pixel_recipe"):
            recipes = {node["id"]: recipe for node in nodes}
            workspace["canvas_draft"] = canvas.workspace(store, {"recipes": recipes}, nodes)
        store.save_workspace(workspace)
