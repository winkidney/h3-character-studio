"""ComfyUI-RiftFrame: the nodes and the queue gate that run inside ComfyUI, under the MIT license beside this file.

This package stands alone. It imports ComfyUI and its own modules, never the Rift Frame application, which is
licensed separately and reaches it only through ComfyUI's HTTP API on 127.0.0.1 and the run's input and output folders.
"""
import os

from .frames import NODE_CLASS_MAPPINGS as FRAME_NODES
from .motion import NODE_CLASS_MAPPINGS as MOTION_NODES

NODE_CLASS_MAPPINGS = {**FRAME_NODES, **MOTION_NODES}
NODE_DISPLAY_NAME_MAPPINGS = {name: name for name in NODE_CLASS_MAPPINGS}

if os.environ.get("RIFT_FRAME_RUNTIME_INSTANCE") and os.environ.get("RIFT_FRAME_RUNTIME_KEY"):
    # Started by the application; a server started by hand keeps ComfyUI's own queue rules.
    from server import PromptServer
    from .bridge import install_bridge
    install_bridge(PromptServer.instance, os.environ["RIFT_FRAME_RUNTIME_INSTANCE"], os.environ["RIFT_FRAME_RUNTIME_KEY"])
