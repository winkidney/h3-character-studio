"""The desktop app and the command line offer the same capabilities, and every command explains itself."""
import argparse
import ast
from pathlib import Path
import re
import tomllib
import unittest

import rift_frame
from rift_frame import cli
from rift_frame.studio import cli_parity, install, postprocess
from rift_frame.studio.cli_parity import DESKTOP, WORKER, CliCommand, GuiOnly

REPO = Path(__file__).resolve().parents[1]


def commands(parser, path=(), help=None):
    children = [action for action in parser._actions if isinstance(action, argparse._SubParsersAction)]
    if path:
        yield " ".join(path), parser, help, not children
    for action in children:
        texts = {row.dest: row.help for row in action._choices_actions}
        for name, child in action.choices.items():
            yield from commands(child, (*path, name), texts.get(name))


ALL = {path: (parser, help, leaf) for path, parser, help, leaf in commands(cli.parser())}
# These existed before the Studio commands; their names and options stay as they are.
STANDALONE = {"validate", "normalize-master", "download-models", "prepare-runtime", "serve", "doctor", "prepare", "run", "resume",
              "palette", "extract", "select", "review", "normals", "verify-normals", "assemble", "verify", "postprocess"}


def handled_methods():
    """Every method name the worker compares a request with."""
    tree = ast.parse((REPO / "src/rift_frame/studio/worker.py").read_text(encoding="utf-8"))
    found = set()
    for function in ast.walk(tree):
        if isinstance(function, ast.FunctionDef) and function.name in ("handle", "main"):
            for node in ast.walk(function):
                if isinstance(node, ast.Compare) and isinstance(node.left, ast.Name) and node.left.id == "method":
                    for value in ast.walk(node.comparators[0]):
                        if isinstance(value, ast.Constant) and isinstance(value.value, str):
                            found.add(value.value)
    return found | postprocess.GLOBAL_OPS | postprocess.PROJECT_OPS


class ParityTests(unittest.TestCase):
    def test_every_worker_request_has_a_command_or_a_reason(self):
        self.assertEqual(sorted(handled_methods() ^ set(WORKER)), [])

    def test_everything_the_desktop_app_may_call_is_listed(self):
        main = (REPO / "desktop/main.cjs").read_text(encoding="utf-8")
        host = (REPO / "desktop/postprocess-host.cjs").read_text(encoding="utf-8")
        ops = re.search(r"const ops = new Set\(\[(.*?)\]\)", main, re.S)[1] + re.search(r"const ops = \[(.*?)\]", host, re.S)[1]
        self.assertEqual(sorted(set(re.findall(r"'([^']+)'", ops)) - set(WORKER)), [])
        channels = set(re.findall(r"ipcMain\.(?:handle|on)\('([^']+)'", main))
        self.assertEqual(sorted(channels ^ set(DESKTOP)), [])

    def test_the_listed_commands_and_arguments_exist(self):
        for method, entry in {**WORKER, **DESKTOP}.items():
            with self.subTest(method):
                if isinstance(entry, GuiOnly):
                    self.assertTrue(entry.reason.strip())
                    continue
                self.assertIsInstance(entry, CliCommand)
                known = set()
                for path in entry.paths:
                    self.assertIn(path, ALL)
                    self.assertTrue(ALL[path][2], f"{path} is a group, not a command")
                    known |= {action.dest for action in ALL[path][0]._actions}
                for name, argument in entry.params.items():
                    if not argument.startswith("="):
                        self.assertIn(argument, known, f"{method}.{name}")

    def test_development_refuses_what_the_command_line_does_not_know(self):
        cli_parity.check_request("project.open", {"path": "/x", "project": "r", "locale": "en"})
        with self.assertRaisesRegex(ValueError, "sent surprise"):
            cli_parity.check_request("project.open", {"path": "/x", "surprise": 1})
        with self.assertRaisesRegex(ValueError, "not listed"):
            cli_parity.check_request("project.invented", {})
        main = (REPO / "desktop/main.cjs").read_text(encoding="utf-8")
        self.assertRegex(main, r"else \{\s+args\.push\('--dev-root', repo\);[^}]*'--strict-params'")


class HelpTests(unittest.TestCase):
    def test_every_command_has_a_summary_and_an_example_that_parses(self):
        for path, (parser, help, leaf) in ALL.items():
            with self.subTest(path):
                self.assertTrue((help or "").strip(), "no summary")
                example = re.search(r"Example:\n  rift-frame (.+)", parser.epilog or "")
                self.assertTrue(example, "no example")
                self.assertTrue(example[1].startswith(path), example[1])
                if leaf:
                    import shlex
                    words = shlex.split(example[1].split(" < ")[0])
                    cli.parser().parse_args(words)

    def test_every_argument_is_explained(self):
        for path, (parser, _, _) in ALL.items():
            if path.split()[0] in STANDALONE:
                continue
            for action in parser._actions:
                if not isinstance(action, argparse._SubParsersAction):
                    with self.subTest(command=path, argument=action.dest):
                        self.assertTrue((action.help or "").strip())

    def test_the_standalone_commands_are_still_there(self):
        self.assertLessEqual(STANDALONE, set(ALL))

    def test_the_version_is_the_release(self):
        project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual({project["version"], rift_frame.__version__}, {install.RELEASE.lstrip("v")})

    def test_windows_verification_uses_the_runtime_the_app_expects(self):
        text = (REPO / ".github/workflows/verify-desktop.yml").read_text(encoding="utf-8")
        self.assertRegex(text, rf"(?m)^  RUNTIME_TAG: {re.escape(install.RELEASE)}$")
        self.assertRegex(text, rf"(?m)^  RUNTIME_PREFIX: h3-runtime-{re.escape(install.RELEASE)}-windows-x64-")


if __name__ == "__main__":
    unittest.main()
