"""ComfyUI graphs for reading reference poses and for driving H3 with a skeleton."""
import json

DETECTOR = "rt_detr_v4-x-hgnet_fp16.safetensors"
POSE_MODEL = "sdpose_wholebody_fp16.safetensors"
CONTROL_PATCH = "minimax_h3_fun_controlnet_union_2.0_pruned_int8_convrot.safetensors"
# Graph ids above the H3 graph's own (1-16) and its guide/pose ids (17+, 1000+).
CONTROL_LOADER, PATCH_LOADER, CONTROL_APPLY = "30", "31", "32"


def extraction(video, run_id, *, start, end, speed, subject_box, area="track", letterbox=False):
    """Sample the clip, keep the framed person (or a fixed area) and read whole-body poses."""
    if area not in ("track", "fixed"):
        raise ValueError("Choose person tracking or a fixed area")
    graph = {
        "1": {"class_type": "RiftFrameMotionTimeline", "inputs": {"video": video, "start": start, "end": end, "speed": speed,
                                                         "letterbox": letterbox}},
        "5": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": POSE_MODEL}},
        "6": {"class_type": "SDPoseKeypointExtractor", "inputs": {"model": ["5", 0], "vae": ["5", 2], "image": ["1", 0],
                                                                 "batch_size": 1, "bboxes": ["4", 0]}},
        "7": {"class_type": "RiftFrameMotionSaveCoordinates", "inputs": {"keypoints": ["6", 0], "images": ["1", 0], "run_id": run_id,
                                                                  "timeline": ["1", 1], "track": ["4", 1]}},
    }
    if area == "track":
        graph["2"] = {"class_type": "UNETLoader", "inputs": {"unet_name": DETECTOR, "weight_dtype": "default"}}
        graph["3"] = {"class_type": "RTDETR_detect", "inputs": {"model": ["2", 0], "image": ["1", 0], "threshold": .5,
                                                               "class_name": "person", "max_detections": 100}}
        graph["4"] = {"class_type": "RiftFrameMotionTrackSubject", "inputs": {"bboxes": ["3", 0], "subject_box": json.dumps(subject_box)}}
    else:
        graph["4"] = {"class_type": "RiftFrameMotionFixedArea", "inputs": {"images": ["1", 0], "subject_box": json.dumps(subject_box)}}
    return graph


def still(image, run_id, subject_box):
    """Read the character's own skeleton from its prepared view (same canvas as generation)."""
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": image}},
        "4": {"class_type": "RiftFrameMotionFixedArea", "inputs": {"images": ["1", 0], "subject_box": json.dumps(subject_box)}},
        "5": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": POSE_MODEL}},
        "6": {"class_type": "SDPoseKeypointExtractor", "inputs": {"model": ["5", 0], "vae": ["5", 2], "image": ["1", 0],
                                                                 "batch_size": 1, "bboxes": ["4", 0]}},
        "7": {"class_type": "RiftFrameMotionSaveCoordinates", "inputs": {"keypoints": ["6", 0], "images": ["1", 0], "run_id": run_id}},
    }


def attach_control(graph, control, control_sha256, settings, strength=1.0):
    """Patch the FL2VA model with the pose ControlNet; the sampler's guider uses the patched model."""
    if type(strength) not in (int, float) or not 0 < strength <= 2:
        raise ValueError("Control strength must be above 0 and at most 2")
    graph[CONTROL_LOADER] = {"class_type": "RiftFrameMotionControl", "inputs": {
        "control": control, "control_sha256": control_sha256, "width": settings["width"],
        "height": settings["height"], "frames": settings["frames"]}}
    graph[PATCH_LOADER] = {"class_type": "ModelPatchLoader", "inputs": {"name": CONTROL_PATCH}}
    graph[CONTROL_APPLY] = {"class_type": "MiniMaxH3FunControlNetApply", "inputs": {
        "model": ["3", 0], "model_patch": [PATCH_LOADER, 0], "vae": ["5", 0], "control_video": [CONTROL_LOADER, 0],
        "strength": float(strength), "start_percent": 0.0, "end_percent": 1.0}}
    graph["7"]["inputs"]["model"] = [CONTROL_APPLY, 0]
    return graph


# Ref2VA ids, above the control ids.
VIDEO_LOADER, VIDEO_LORA = "33", "34"
REF2VA_SAMPLING = {"sampler": "euler", "scheduler": "beta", "steps": 12}


def attach_reference_video(graph, video, *, start, end, speed, unet, lora=None):
    """Swap in the Ref2VA weights and give the reference clip, at real speed, to the identity conditioning."""
    if graph["6"]["class_type"] != "MiniMaxH3ReferenceToVideo":
        raise ValueError("Reference video generation needs the global design reference")
    graph["3"]["inputs"]["unet_name"] = unet
    model = ["3", 0]
    if lora:
        graph[VIDEO_LORA] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": model, "lora_name": lora, "strength_model": 1.0}}
        model = [VIDEO_LORA, 0]
    graph["7"]["inputs"]["model"] = model
    graph["8"]["inputs"]["model"] = model
    graph[VIDEO_LOADER] = {"class_type": "RiftFrameMotionTimeline", "inputs": {
        "video": video, "start": start, "end": end, "speed": speed, "letterbox": False}}
    # The video VAE puts the clip's latents into the DiT reference blocks, not only Qwen's view of it.
    graph["6"]["inputs"]["vae"] = ["5", 0]
    graph["6"]["inputs"]["ref_videos.ref_video_0"] = [VIDEO_LOADER, 0]
    return graph
