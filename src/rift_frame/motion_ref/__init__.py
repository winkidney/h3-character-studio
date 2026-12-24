"""Reference motion: poses read from a video, fitted to a character and drawn as H3 control.

Ported from AssetWorkbench's motion replay (see THIRD_PARTY.md). No model invents
poses here: detection, SDPose and drawing run in ComfyUI (comfyui-rift-frame/), these
modules only sample time, repair explicitly and place the skeleton on the character.
"""
