"""Reference motion nodes: take the sampled frames, keep the framed person, save coordinates, draw control.

Detection (RT-DETR) and pose reading (SDPose) are ComfyUI core nodes. The application samples the clip and fits
the skeleton; these nodes follow the subject and move files in and out of this server's input and output folders.
"""
import json
from pathlib import Path

import numpy as np

from . import poses as pose_ops
from .files import digest, identifier, input_file, write_json

CATEGORY = "Rift Frame/Reference motion"
FPS = 24


def _output(run_id):
    import folder_paths
    return Path(folder_paths.get_output_directory()) / "rift-frame-motion" / identifier(run_id)


def _renderer():
    import folder_paths
    return pose_ops.drawer(Path(folder_paths.__file__).parent)


class RiftFrameMotionTimeline:
    """The clip's frames at 24 fps of real motion, sampled by the application before it queues the graph."""
    CATEGORY = CATEGORY
    RETURN_TYPES = ("IMAGE", "RIFT_FRAME_MOTION_TIMELINE")
    FUNCTION = "load"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"timeline": ("STRING",), "timeline_sha256": ("STRING",)}}

    def load(self, timeline, timeline_sha256):
        import torch
        value = json.loads(input_file(timeline, timeline_sha256).read_text(encoding="utf-8"))
        frames = np.load(input_file(value["frames"], value["frames_sha256"]), allow_pickle=False)
        if frames.dtype != np.uint8 or frames.ndim != 4 or frames.shape[3] != 3 or len(frames) != value["timeline"]["frame_count"]:
            raise ValueError("The sampled frames do not match their timeline")
        return torch.from_numpy(frames).float() / 255, value["timeline"]


class RiftFrameMotionFixedArea:
    """The same area on every frame, for close-ups with no whole person to detect."""
    CATEGORY = CATEGORY
    RETURN_TYPES = ("BOUNDING_BOX", "RIFT_FRAME_MOTION_TRACK")
    FUNCTION = "area"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"images": ("IMAGE",), "subject_box": ("STRING", {"default": "[0,0,1,1]"})}}

    def area(self, images, subject_box):
        boxes = pose_ops.fixed_bboxes(json.loads(subject_box), len(images))
        return boxes, {"mode": "fixed", "selected": boxes, "detections": []}


class RiftFrameMotionTrackSubject:
    CATEGORY = CATEGORY
    RETURN_TYPES = ("BOUNDING_BOX", "RIFT_FRAME_MOTION_TRACK")
    FUNCTION = "track"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"bboxes": ("BOUNDING_BOX",), "subject_box": ("STRING", {"default": "[0,0,1,1]"})}}

    def track(self, bboxes, subject_box):
        selected = pose_ops.track_bboxes(bboxes, json.loads(subject_box))
        return selected, {"mode": "track", "selected": selected, "detections": bboxes}


PREVIEW_EDGE = 360


def _previews(target, images, keypoints):
    """Small animated WebPs for review in Studio: the read skeleton alone and over the clip."""
    from PIL import Image
    renderer = _renderer()
    overlay, skeleton = [], []
    for image, pose in zip(images, keypoints):
        base = np.rint(image.detach().cpu().numpy() * 255).clip(0, 255).astype(np.uint8)
        drawn = pose_ops.draw_pose(pose, renderer)
        mask = drawn.any(axis=2)
        mixed = base.copy()
        mixed[mask] = drawn[mask]
        for frames, array in ((overlay, mixed), (skeleton, drawn)):
            frame = Image.fromarray(array)
            frame.thumbnail((PREVIEW_EDGE, PREVIEW_EDGE))
            frames.append(frame)
    for name, frames in (("overlay.webp", overlay), ("skeleton.webp", skeleton)):
        frames[0].save(target / name, save_all=True, append_images=frames[1:], duration=round(1000 / FPS),
                       loop=0, quality=70, method=4)


class RiftFrameMotionSaveCoordinates:
    CATEGORY = CATEGORY
    RETURN_TYPES = ("STRING",)
    FUNCTION = "save"
    OUTPUT_NODE = True

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"keypoints": ("POSE_KEYPOINT",), "images": ("IMAGE",), "run_id": ("STRING",)},
                "optional": {"timeline": ("RIFT_FRAME_MOTION_TIMELINE",), "track": ("RIFT_FRAME_MOTION_TRACK",)}}

    def save(self, keypoints, images, run_id, timeline=None, track=None):
        from PIL import Image
        target = _output(run_id)
        # Never overwrite a finished extraction; a retry is a new run.
        target.mkdir(parents=True, exist_ok=False)
        if track is not None:
            write_json(target / "track.json", track)
        pose_ops.validate_poses(keypoints, len(images))
        frames = target / "frames"
        frames.mkdir()
        rows = []
        for index, image in enumerate(images):
            path = frames / f"{index:05d}.png"
            Image.fromarray(np.rint(image.detach().cpu().numpy() * 255).clip(0, 255).astype(np.uint8)).save(path)
            rows.append({"path": f"frames/{index:05d}.png", "sha256": digest(path)})
        write_json(target / "raw.json", keypoints)
        _previews(target, images, keypoints)
        if timeline is not None:
            write_json(target / "timeline.json", timeline)
        write_json(target / "done.json", {"schema_version": 1, "frames": rows, "count": len(rows),
                                                "raw_sha256": digest(target / "raw.json")})
        import comfy.model_management
        comfy.model_management.unload_all_models()
        comfy.model_management.soft_empty_cache()
        return {"ui": {"text": [str(target)]}, "result": (str(target),)}


class RiftFrameMotionControl:
    """Draw the confirmed, fitted skeleton as the control video for H3."""
    CATEGORY = CATEGORY
    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "load"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"control": ("STRING",), "control_sha256": ("STRING",),
                             "width": ("INT", {"default": 768}), "height": ("INT", {"default": 768}),
                             "frames": ("INT", {"default": 124})}}

    def load(self, control, control_sha256, width, height, frames):
        import torch
        value = json.loads(input_file(control, control_sha256).read_text(encoding="utf-8"))
        poses = value["poses"]
        pose_ops.validate_poses(poses, frames)
        if any((p["canvas_width"], p["canvas_height"]) != (width, height) for p in poses):
            raise ValueError("Control frames must match the H3 canvas exactly")
        renderer = _renderer()
        images = np.stack([pose_ops.draw_pose(p, renderer, face=value.get("face", True)) for p in poses])
        return (torch.from_numpy(images).float() / 255,)


NODE_CLASS_MAPPINGS = {c.__name__: c for c in (RiftFrameMotionTimeline, RiftFrameMotionFixedArea, RiftFrameMotionTrackSubject,
                                               RiftFrameMotionSaveCoordinates, RiftFrameMotionControl)}
