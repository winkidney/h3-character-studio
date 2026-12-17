"""Reference motion: poses read from a video, fitted to a character and drawn as H3 control.

Ported from AssetWorkbench's motion replay (see THIRD_PARTY.md). No model invents
poses here: detection and SDPose run in ComfyUI, these modules only sample time,
select the subject, repair explicitly and place the skeleton on the character.
"""
