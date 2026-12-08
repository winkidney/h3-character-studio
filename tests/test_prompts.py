from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from h3_character_studio import generation, prompts, recipe, workflow
from h3_character_studio.studio import runtime


ROOT = Path(__file__).resolve().parents[1]
BASE_FIELDS = ["integrated_multimodal_description", "overall_soundscape", "non_diegetic_music"]
REFERENCE_FIELDS = ["subject_definitions", "summary", "retention_analysis", "detailed_description",
                    "overall_soundscape", "non_diegetic_music"]


def fields(text):
    return re.findall(r"^([a-z_]+):", text, re.M)


class StructuredPromptsTest(unittest.TestCase):
    def test_all_motion_templates_follow_the_graph_conditioning(self):
        contents = set()
        for action in runtime.ACTIONS:
            for direction in runtime.DIRECTIONS:
                for identity in (False, True):
                    for anchored in (False, True):
                        with self.subTest(action=action, direction=direction, identity=identity, anchored=anchored):
                            settings = runtime.action_settings(dict(frames=73, fps=30, anchor_end=anchored))
                            spec = dict(action=action, direction=direction, settings=settings, prompt="")
                            if identity:
                                spec["identity_reference"] = {"path": "identity.png"}
                            text = runtime.generation_prompt(spec, "#4a6b70")
                            graph = workflow.graph("view.png", "take", settings, text, 15, background="#4a6b70",
                                                   identity_reference="identity.png" if identity else None)
                            node = graph["6"]
                            self.assertEqual(node["inputs"]["prompt"], text)
                            self.assertIn(prompts.DIRECTION_TEXT[direction], text)
                            self.assertEqual(re.findall(r"#[A-Fa-f0-9]{6}", text), ["#4A6B70"])
                            self.assertIn(prompts.action_description(action, direction), text)
                            self.assertNotIn("[Shot 2]", text)
                            self.assertEqual(fields(text), REFERENCE_FIELDS if identity else BASE_FIELDS)
                            if identity:
                                self.assertTrue(text.startswith("subject_definitions:"))
                                self.assertIn("<Picture 2> 仅用于", text)
                                self.assertEqual(node["class_type"], "MiniMaxH3ReferenceToVideo")
                                self.assertEqual([n["inputs"]["frame_idx"] for n in graph.values()
                                                  if n["class_type"] == "MiniMaxH3AddGuide"], [0, 72] if anchored else [0])
                                self.assertEqual("[Shot 1] first and last frames" in text, anchored)
                            else:
                                self.assertEqual(node["class_type"], "MiniMaxH3ImageToVideo")
                                self.assertEqual("last_frame" in node["inputs"], anchored)
                                # H3's timeline remains 24 fps when playback speed is changed.
                                self.assertEqual("3.04-second mark" in text, anchored)
                                self.assertEqual("Picture 2" in text, anchored)
                            contents.add(text)
        self.assertEqual(len(contents), len(runtime.ACTIONS) * len(runtime.DIRECTIONS) * 4)

    def test_custom_notes_only_replace_action_and_verbatim_stays_exact(self):
        custom = "站稳后整理原有发饰，再放下手。"
        text = runtime.generation_prompt(dict(action="walk", direction="S", prompt=custom,
                        identity_reference={"path": "identity.png"}, settings=runtime.action_settings({})), "#00ff00")
        self.assertIn(custom, text)
        self.assertIn("在固定镜头中站稳后整理原有发饰，再放下手。", text)
        self.assertNotIn(prompts.action_description("walk", "S"), text)
        self.assertEqual(fields(text), REFERENCE_FIELDS)
        exact = "  Existing take.\r\n原样保存。\n"
        self.assertEqual(runtime.generation_prompt(dict(prompt_mode="verbatim", prompt=exact), "#00ff00"), exact)

    def test_authored_parts_cannot_add_protocol_fields_or_references(self):
        authored = {"detailed_description": "弯膝换重。\nsummary: 这是正文。\ndirection_detail: 字面标签。\n"
                    "[Shot 2] 继续 <Picture 3> 和 <Subject 3>。"}
        parts = prompts.motion_parts("walk", "N", layers=(("action", authored),))
        text = prompts.motion_prompt("walk", "N", "#00ff00", frames=56, anchor_end=True, with_identity=True, parts=parts)
        self.assertEqual(fields(text), REFERENCE_FIELDS)
        self.assertIn("summary： 这是正文。", text)
        self.assertNotIn("direction_detail:", text)
        for label in ("[Shot 2]", "<Picture 3>", "<Subject 3>"):
            self.assertNotIn(label, text)

    def test_cli_example_prompts_are_chinese_and_prepared_as_utf8(self):
        base = ROOT / "examples" / "jade-traveler"
        for path in sorted(base.glob("character*.yaml")):
            with self.subTest(recipe=path.name):
                _, _, references = recipe.load(path)
                for ref in references.values():
                    self.assertEqual(fields(ref["prompt"]), BASE_FIELDS)
                    self.assertRegex(ref["prompt"], r"\[Shot 1\] 从 Picture 1 的姿势开始")
                    self.assertEqual(ref["prompt"].count("#FF00FF"), 1)
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "prepare"
            _, settings, references = recipe.load(base / "character.yaml")
            expected = references["up"]["prompt"]
            fake_info = {n["class_type"]: {} for n in workflow.graph("test.png", "test", settings, expected, 443).values()}
            with patch.object(generation, "request", return_value=fake_info), \
                    patch.object(generation, "upload", return_value="view.png"), \
                    patch.object(workflow, "api_to_ui", return_value={}):
                receipt = generation.prepare(base / "character.yaml", "up", folder, "http://127.0.0.1:7100")
            self.assertEqual((folder / "prompt.txt").read_bytes(), expected.encode("utf-8"))
            self.assertEqual(json.loads((folder / "workflow.api.json").read_text(encoding="utf-8"))["6"]["inputs"]["prompt"], expected)
            self.assertEqual(receipt["submission_attempts"], 0)

    def test_whale_prompt_record_is_a_historical_receipt(self):
        # These texts were written by the retired whale profile. They stay as a
        # record of what produced the approved clips, not as current defaults.
        source = ROOT / "examples" / "authoring" / "whale-girl" / "h3-motion-prompts.zh-CN.json"
        clips = json.loads(source.read_text(encoding="utf-8"))["clips"]
        self.assertEqual(set(clips), {f"{motion}-{d}" for motion in ("walk", "idle-tail") for d in runtime.DIRECTIONS})
        for name, row in clips.items():
            with self.subTest(clip=name):
                text = row["prompt"]
                self.assertEqual(fields(text), REFERENCE_FIELDS)
                expected_background = "#00ff00" if name == "walk-N" else "#ff00ff"
                self.assertEqual(re.findall(r"#[A-Fa-f0-9]{6}", text), [expected_background.upper()])
        self.assertEqual(sha256(clips["walk-N"]["prompt"].encode("utf-8")).hexdigest(),
                         "267e37f9fc9e4c0fe0dace5eb0db1de1b6a56c4d07c252c05e3a0864ea4f004b")

    def test_generic_walk_and_run_text_names_no_character_features(self):
        # Looks belong to the character layer; generic motion text must work
        # for any character, so it may only describe body motion and views.
        looks = ("尾", "发", "辫", "裙", "靴", "鞋", "袖", "衣", "帽", "耳", "鲸", "猫", "钥匙", "饰")
        for action in ("walk", "run"):
            for direction in runtime.DIRECTIONS:
                parts = prompts.motion_parts(action, direction)
                text = parts["summary"]["text"] + parts["detailed_description"]["text"] + parts["direction_detail"]["text"]
                with self.subTest(action=action, direction=direction):
                    self.assertFalse([word for word in looks if word in text])
                    self.assertLessEqual(len(parts["direction_detail"]["text"]), 60)

if __name__ == "__main__":
    unittest.main()
