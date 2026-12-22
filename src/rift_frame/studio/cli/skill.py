"""Installs the Agent Skill that teaches AI agents to use these commands."""
import hashlib
import json
import os
from pathlib import Path

from .. import resources
from ..install import RELEASE
from ..messages import Notice
from .base import command, group, path

NAME = "rift-frame"
# What was written, so that an update can tell our files from the user's changes.
RECORD = ".rift-frame-skill.json"


def shipped():
    folder = resources.locate().skills / NAME
    if not (folder / "SKILL.md").is_file():
        raise Notice("startup.incomplete", f"This Rift Frame installation lacks its Skill ({folder}). Reinstall it.", {"path": str(folder)})
    return folder


def folders(agent, project=None):
    """Claude Code reads its own folder; Codex and most other agents share `.agents`."""
    if project:
        claude, others = Path(project) / ".claude", Path(project) / ".agents"
    else:
        claude, others = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"), Path.home() / ".agents"
    return [base / "skills" / NAME for base in {"claude": [claude], "codex": [others], "all": [claude, others]}[agent]]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def plan(target, files):
    """What an installation into `target` would replace or remove, and which files there are not ours to touch."""
    try:
        written = json.loads((target / RECORD).read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError):
        written = {}
    current = {file.relative_to(target).as_posix(): digest(file.read_bytes())
               for file in target.rglob("*") if file.is_file()} if target.is_dir() else {}
    ours = lambda name: current[name] == written.get(name)  # noqa: E731
    changed = [name for name in files if name in current and current[name] != digest(files[name]) and not ours(name)]
    stale = [name for name in current if name in written and name not in files and ours(name)]
    return changed, stale, bool(current)


def install(args):
    if args.folder and not Path(args.folder).is_dir():
        raise Notice("cli.noFolder", f"{args.folder} is not a folder", {"path": args.folder})
    source = shipped()
    files = {file.relative_to(source).as_posix(): file.read_bytes() for file in sorted(source.rglob("*.md"))}
    targets = folders(args.agent, args.folder)
    plans = [plan(target, files) for target in targets]
    # Look at every folder first: a refusal leaves all of them as they were.
    changed = [str(target / name) for target, (names, _, _) in zip(targets, plans) for name in names]
    if changed and not args.force:
        raise Notice("cli.skillChanged", f"These files were changed or come from elsewhere: {', '.join(changed)}. "
                     "Add --force to replace them", {"files": changed})
    rows = []
    for target, (_, stale, existed) in zip(targets, plans):
        for name, data in files.items():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_bytes(data)
        for name in stale:
            (target / name).unlink()
        record = dict(release=RELEASE, files={name: digest(data) for name, data in files.items()})
        (target / RECORD).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        rows.append(dict(path=str(target), updated=existed))
    return dict(release=RELEASE, installed=rows, next="Start a new agent session so that it finds the Skill")


def show(args):
    return dict(path=str(shipped()), release=RELEASE)


def add_commands(sub):
    g = group(sub, "skill", "The Agent Skill that teaches AI agents these commands", "skill install")
    q = command(g, "install", install, "Install or update the Skill for AI agents", "skill install --agent claude",
                worker=False, project=False, home=False)
    q.add_argument("--agent", choices=("claude", "codex", "all"), default="all",
                   help="claude: ~/.claude/skills; codex: ~/.agents/skills, which other agents read too (default: both)")
    q.add_argument("--project", dest="folder", type=path, metavar="DIR", help="Install into this code project instead of for the user")
    q.add_argument("--force", action="store_true", help="Replace Skill files that were changed or come from elsewhere")
    command(g, "path", show, "Show the Skill this installation ships", "skill path", worker=False, project=False, home=False)
