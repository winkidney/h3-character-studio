# ComfyUI Generation & Animation Extraction

> 🌐 **English** | [简体中文](../../runbooks/03-generation.md)

## Frozen Inputs & Generation

The baseline parameters are `768×768`, 56 frames, 24 FPS, 40 steps, `simple` scheduler, and `res_multistep` sampler, anchoring start and end frames to the directional master (with an optional mid-clip guide at frame 27). Valid H3 frame counts follow `17k + 5` (minimum 22). Test `right` first on a new character to confirm motion and identity before running remaining directions serially.

Prompts follow the H3 start/end-frame three-section format (or I2VA for first-frame-only, and Ref2VA six-section format when a global character sheet is supplied; see the [MiniMax H3 Keyframe Guide](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/base-en.txt)). Front views emphasize eyes and chest facing the camera with depth-axis limb swing; back views explicitly exclude face and front ornaments; side views lock pelvis, knees, and boots to the travel side.

When revising failed directions (for example, back-view face leakage or alternating-foot defects), keep the full failed run and contact sheet for evidence and launch a fresh run directory with revised prompts/seeds rather than splicing frames.

```sh
rift-frame prepare examples/jade-traveler/character.yaml --direction right --output runs/right-001
rift-frame run runs/right-001 --observe-seconds 30
rift-frame resume runs/right-001 --observe-seconds 30
```

`prepare` writes frozen masters, recipe, compiled prompt, API graph, and node metadata without submitting. Pick either CLI `run` or manual ComfyUI queueing per directory—never mix both in the same run folder. `run` records `submission_unknown` before posting and transitions to `queued` once a prompt ID returns; if the HTTP response drops, `resume` looks up the unique run ID in ComfyUI queue/history instead of double-submitting.

## Matting & Shared Palette Extraction

Once GPU generation finishes, raw frames land in `.runtime/output/rift-frame/RUN_ID`. Run extraction using the same project wheel installed in `.runtime/venv`:

```sh
rift-frame palette examples/jade-traveler/masters/right.png --output runs/palette.json --colors 96
.runtime/venv/bin/rift-frame extract .runtime/output/rift-frame/RUN_ID \
  --runtime .runtime --palette runs/palette.json --output runs/right-001-extracted
rift-frame review runs/right-001-extracted/pixel-256 --output runs/right-001-review
```

All directions share a single `runs/palette.json`. ToonOut runs at 1024 input, float32, batch 1, retaining 16-bit soft masks; `pymatting` recovers foreground RGB and applies a `0.5` hard-alpha threshold without erosion or frame interpolation. Frames sample via nearest-neighbor from the full 768 canvas to 256 and map onto the shared palette with a fixed foot anchor (`[128, 240]`, verified visually). Sequences with hand-prepared high-res hard alpha can pass `--prepared-rgba`.

## Selecting a Seamless Cycle

Review all contact sheets and previews for face/costume fidelity, alternating foot contact, hair lag, strap attachment, skirt pleats, root stability, and loop seam quality. Once a clean full gait cycle is confirmed, slice contiguous source frames without dropping frames or altering speed:

```sh
# Example: [28, 55) keeps source frames 28..54. Always choose indices from visual review.
rift-frame select runs/right-001-extracted/pixel-256 --start 28 --stop 55 --output runs/right-001-selected
```

Select the static idle frame separately from a balanced, grounded stance.

## Inspect Matting Before Palette Mapping

Neural soft masks and foreground recovery never guarantee clean cutouts on their own. Retain `neural-soft-mask/` and check `foreground/*.quality.json`. Palette-vs-key conflicts halt extraction rather than sacrificing real costume colors.

Inspect 256×256 outputs zoomed in over both pure black and pure white backgrounds—checking hair gaps, neck/face edges, fingers, ribbons, and boot edges. Passing numeric gates still leaves `visual_approval: pending` until inspected visually. See [Foreground & Material Ownership](../../topics/foreground-and-material-ownership.md) *(zh-CN)*.
