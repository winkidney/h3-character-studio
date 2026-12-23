"""The desktop app's capabilities as commands.

Each command starts the same worker as the app (`studio.client`), sends the requests the app would send and prints one
JSON document. `studio.cli_parity` records which command covers which request.
"""
from . import clips, motions, palette, projects, skill, system, timing
from .base import execute  # noqa: F401


def add_commands(sub):
    for module in (projects, motions, clips, palette, timing, system, skill):
        module.add_commands(sub)
