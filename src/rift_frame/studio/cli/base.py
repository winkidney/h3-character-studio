"""Declares commands and runs them with, or without, a Studio worker."""
import argparse
from pathlib import Path
import sys

from .. import client, resources
from ..messages import Notice
from .session import Session

DIRECTIONS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
FORMATTER = argparse.RawDescriptionHelpFormatter


def path(value):
    """Requests cross into a process with another working directory, so paths leave here absolute."""
    return str(Path(value).expanduser().absolute())


def listed(choices):
    """A comma-separated list of known values."""
    def parse(value):
        rows = [row.strip() for row in value.split(",") if row.strip()]
        unknown = [row for row in rows if row not in choices]
        if unknown or not rows:
            raise argparse.ArgumentTypeError(f"choose from {', '.join(choices)}")
        return list(dict.fromkeys(rows))
    return parse


directions = listed(DIRECTIONS)


def pair(value):
    name, sep, text = value.partition("=")
    if not sep or not name.strip():
        raise argparse.ArgumentTypeError("write NAME=VALUE")
    return name.strip(), text


def group(sub, name, help, example):
    q = sub.add_parser(name, help=help, description=help, formatter_class=FORMATTER, epilog=f"Example:\n  rift-frame {example}")
    q.set_defaults(group=name)
    return q.add_subparsers(dest="subcommand", required=True, metavar="COMMAND")


def command(sub, name, run, help, example, *, description=None, worker=True, project=True, home=True, queue="none", h3=False, confirm=None):
    """Add one command. `queue` says which waiting tasks its worker runs (see `worker --queue`) and `h3` whether
    it starts the H3 service; either may be a function of the arguments. `confirm` is what `--yes` agrees to."""
    q = sub.add_parser(name, help=help, description=description or help, formatter_class=FORMATTER,
                       epilog=f"Example:\n  rift-frame {example}")
    q.set_defaults(studio=run, worker=worker, queue=queue, h3=h3, confirm=confirm, needs_project=project, project=None, home=None,
                   yes=False, label=q.prog)
    if home:
        q.add_argument("--home", type=path, help="Data folder (default: the desktop app's). The desktop app and other commands "
                       "are only kept out of the same data folder, so do not open one project from two of them")
    if project:
        q.add_argument("--project", type=path, help="Project folder (default: the most recently opened project)")
    if confirm:
        q.add_argument("--yes", action="store_true", help=f"Confirm: {confirm}")
    return q


def deletion(args, session, **wanted):
    """Without --yes only what would go; deleting cannot be undone."""
    if not args.yes:
        return {"deleted": False, "would_delete": session.call("take.delete", preview=True, **wanted),
                "next": "Add --yes to delete these records and files for good"}
    return {"deleted": session.call("take.delete", **wanted)["deleted"]}


def switch(q, name, help, *, dest=None, off=None):
    """--name / --no-name; None when neither is given, so an edit leaves the setting alone."""
    dest = dest or name.replace("-", "_")
    both = q.add_mutually_exclusive_group()
    both.add_argument("--" + name, dest=dest, action="store_true", default=None, help=help)
    both.add_argument("--" + (off or "no-" + name), dest=dest, action="store_false", default=None, help="The opposite")


def execute(args):
    if args.confirm and not args.yes:
        raise Notice("cli.confirm", f"{args.confirm}. Add --yes to go ahead", {"confirm": args.confirm})
    home = Path(args.home) if args.home else None
    if not args.worker:
        return args.studio(args)
    home = home or resources.default_home()
    current = lambda value: value(args, home) if callable(value) else value  # noqa: E731
    running = []
    client.interruptible(lambda: running[0] if running else None)
    options = dict(project=args.project, queue=current(args.queue), h3=current(args.h3))
    if options["project"] and not (Path(options["project"]) / "studio.sqlite").is_file():
        raise Notice("error.notProject", f"{options['project']} does not contain a Rift Frame project")
    worker = client.Worker(home, args.label, **options)
    running.append(worker)
    session = Session(worker, options)
    try:
        if args.needs_project:
            session.project  # say so before anything else when no project is open
        return args.studio(args, session)
    except KeyboardInterrupt:
        worker.closing = True
        session.cancel_own()
        raise
    finally:
        worker.close()


def own_text(value):
    """Prompt parts and similar text: `@file` reads a file and `-` reads stdin."""
    if value == "-":
        return sys.stdin.read()
    if value.startswith("@"):
        return Path(value[1:]).expanduser().read_text(encoding="utf-8")
    return value
