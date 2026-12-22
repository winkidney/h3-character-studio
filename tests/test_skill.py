"""The Agent Skill covers every command, and installing it never overwrites what somebody else wrote."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest

import yaml

from rift_frame.studio import resources
from test_cli_parity import ALL, STANDALONE

REPO = Path(__file__).resolve().parents[1]
SKILL = REPO / "skills/rift-frame"


def front(file):
    _, head, body = file.read_text(encoding="utf-8").split("---\n", 2)
    return yaml.safe_load(head), body


class SkillText(unittest.TestCase):
    def test_every_command_is_in_the_table(self):
        named = set(re.findall(r"`([^`]+)`", (SKILL / "references/cli.md").read_text(encoding="utf-8")))
        leaves = {path for path, (_, _, leaf) in ALL.items() if leaf and path.split()[0] not in STANDALONE}
        self.assertEqual(sorted(leaves - named), [])

    def test_every_command_the_skill_shows_exists(self):
        groups = {path.split()[0] for path in ALL}
        for file in SKILL.rglob("*.md"):
            text = file.read_text(encoding="utf-8")
            shown = re.findall(r"^(?:  )?rift-frame ([^\n#]+)", text, re.M) + re.findall(r"`(?:rift-frame )?([a-z][^`\n]*)`", text)
            for words in map(str.split, shown):
                if words[0] not in groups or len(words) < 2 and words[0] in ALL and not ALL[words[0]][2]:
                    continue
                path = next(" ".join(words[:n]) for n in (3, 2, 1) if " ".join(words[:n]) in ALL)
                with self.subTest(file=file.name, command=" ".join(words)):
                    parser, _, leaf = ALL[path]
                    self.assertTrue(leaf, "a group, not a command")
                    options = {option for action in parser._actions for option in action.option_strings}
                    self.assertEqual([word for word in words if word.startswith("--") and word.split("=")[0] not in options], [])

    def test_the_entry_in_the_repository_matches_and_both_stay_short(self):
        head, body = front(SKILL / "SKILL.md")
        self.assertEqual(front(REPO / ".agents/skills/rift-frame/SKILL.md")[0], head)
        self.assertEqual(head["name"], SKILL.name)
        self.assertLess(len(head["description"]), 1024)
        self.assertLess(len(body.splitlines()), 120)
        for link in re.findall(r"\]\((?!https)([^)#]+)\)", body):
            self.assertTrue((SKILL / link).is_file(), link)


class Installing(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def run_cli(self, *args, code=0, before=""):
        env = {**os.environ, "PYTHONPATH": str(REPO / "src"), "HOME": str(self.home), "USERPROFILE": str(self.home)}
        env.pop("CLAUDE_CONFIG_DIR", None)
        done = subprocess.run([sys.executable, "-c", f"import sys; {before}\nfrom rift_frame.cli import main; main()", *map(str, args)],
                              env=env, cwd=self.home, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, code, done.stderr)
        return json.loads(done.stdout if code == 0 else done.stderr.splitlines()[-1])

    def test_install_update_and_somebody_elses_files(self):
        claude, others = self.home / ".claude/skills/rift-frame", self.home / ".agents/skills/rift-frame"
        done = self.run_cli("skill", "install")
        self.assertEqual([(row["path"], row["updated"]) for row in done["installed"]], [(str(claude), False), (str(others), False)])
        self.assertEqual((claude / "references/cli.md").read_bytes(), (SKILL / "references/cli.md").read_bytes())
        self.assertTrue(self.run_cli("skill", "install", "--agent", "claude")["installed"][0]["updated"])

        # A file an earlier release shipped goes; one the user added stays.
        record = json.loads((claude / ".rift-frame-skill.json").read_text())
        old = b"old\n"
        (claude / "references/old.md").write_bytes(old)
        import hashlib
        record["files"]["references/old.md"] = hashlib.sha256(old).hexdigest()
        (claude / ".rift-frame-skill.json").write_text(json.dumps(record))
        (claude / "mine.md").write_text("mine")
        self.run_cli("skill", "install", "--agent", "claude")
        self.assertFalse((claude / "references/old.md").exists())
        self.assertTrue((claude / "mine.md").exists())

        # A changed file stops the whole installation, the untouched folder included.
        (claude / "SKILL.md").write_text("changed")
        (others / "SKILL.md").unlink()
        refused = self.run_cli("skill", "install", code=2)
        self.assertEqual((refused["key"], refused["values"]["files"]), ("cli.skillChanged", [str(claude / "SKILL.md")]))
        self.assertFalse((others / "SKILL.md").exists())
        self.run_cli("skill", "install", "--force")
        self.assertEqual((claude / "SKILL.md").read_bytes(), (SKILL / "SKILL.md").read_bytes())

    def test_install_into_a_project(self):
        (self.home / "game").mkdir()
        self.run_cli("skill", "install", "--project", "game", "--agent", "codex")
        self.assertTrue((self.home / "game/.agents/skills/rift-frame/SKILL.md").is_file())
        self.assertFalse((self.home / ".agents").exists())
        self.assertEqual(self.run_cli("skill", "install", "--project", "missing", code=2)["key"], "cli.noFolder")

    def test_without_opencv_only_the_commands_that_need_it_fail(self):
        # The Python inside the desktop app has only what desktop/locks/cpu.txt lists.
        without = "sys.modules['cv2'] = None"
        self.assertEqual(Path(self.run_cli("skill", "path", before=without)["path"]), SKILL)
        self.assertFalse(self.run_cli("status", "--home", self.home / "data", before=without)["in_use"])
        failed = self.run_cli("verify", self.home, code=2, before=without)
        self.assertEqual((failed["key"], failed["values"]), ("cli.package", {"package": "cv2"}))


class Wheel(unittest.TestCase):
    def test_it_carries_the_samples_presets_and_skill(self):
        # setuptools does not look into subfolders here, so a new folder has to be listed.
        listed = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]["data-files"]
        packed = {file for patterns in listed.values() for pattern in patterns for file in REPO.glob(pattern) if file.is_file()}
        found = resources.locate(REPO / "src")
        for folder in (found.sample, found.presets, found.skills):
            wanted = {file for file in folder.rglob("*") if file.is_file()}
            self.assertEqual(sorted(map(str, wanted - packed)), [])
        for target, patterns in listed.items():
            for pattern in patterns:
                if pattern.startswith(("examples/desktop", "examples/presets", "skills/")):
                    self.assertEqual(target, "share/rift-frame/" + pattern.rpartition("/")[0])


if __name__ == "__main__":
    unittest.main()
