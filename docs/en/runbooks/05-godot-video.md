# Godot Staging & Lighting Capture

> 🌐 **English** | [简体中文](../../runbooks/05-godot-video.md)

After all four directions' walk loops, static idles, normal maps, and metallic masks pass visual review, fill in `delivery.template.yaml` (shared palette and `[128, 240]` anchor across all four directions) and assemble/verify the portable delivery pack:

```sh
rift-frame assemble delivery.yaml --output output/jade-traveler-v1
rift-frame verify output/jade-traveler-v1
```

## Staging in a Temporary Godot Demo Copy

1. Record the game repository's HEAD, local changes, and default protagonist digest, then create an isolated gitignored demo copy (excluding `.git`, `.godot`, old builds, and recordings).
2. Copy `character/` into `assets/characters/<name>/v1/` and `normals/` into `assets/character-normals/<name>/v1/` inside the demo copy.
3. Point only the demo copy's character animation root, initial atlas, and normal root to the staged pack—never overwrite production character assets.
4. Or use the provided staging helper (requires `demo-source.json` and no `.git`):
   ```sh
   python examples/stage_godot_demo.py output/jade-traveler-v1 --project .local/hd2d-demo
   ```
5. Scale animation playback by horizontal movement speed (`delta * actual_horizontal_speed / stride_reference_speed`, default `1.35 m/s`, tunable via `--stride-reference-speed`) so slow walks never slide, and snap cleanly to the static idle frame when stopped.
6. After initial Godot import, verify `.import` files set `compress/mode=0`, `detect_3d/compress_to=0`, and `mipmaps/generate=false`. Keep normal/mask samplers linear (no `source_color`). Place `.gdignore` in capture `build/` folders and exclude review `preview.webp` files from runtime texture imports.

## Visual Inspection in Godot

Launch the real desktop Godot scene and check all four walking directions, balanced idle stops, lighting sweeps, silver ornament specular highlights, tree/architecture occlusion, and ground contact on bridges and banks. Toggle clay albedo, normals, and metallic specular individually, and record screenshots alongside GPU/window mode and pack digest (always distinguishing real GPU captures from headless or CPU contact sheets).

## Capture Shots & Lighting Experiments

- **Night Roam + Cold/Warm Orbit**: Keep roam (10 s moving walk with speed-scaled clock) and orbit (36 s stationary in-place walk under isolated cold, warm, and dual-light phases) as separate captures with independent animation clocks so zero displacement does not freeze the walk cycle.
- **Polished Silver Specular**: Apply `roughness = 0.12`, `metallic = 0.95`, `SPECULAR = 1.0` strictly inside the metallic mask (see [Silver Specular Feedback](../../topics/silver-specular-feedback.md) *(zh-CN)*). Bind `response_atlas` per direction alongside the color/normal/metallic atlases:
  ```glsl
  float waist = waist_response(coord, silver);
  ROUGHNESS = waist_silver_roughness(ROUGHNESS, waist);
  ALBEDO = waist_silver_reflectance(ALBEDO, waist);
  ```
- **Lossless Capture**: Use Godot's `--write-movie <out>/raw.png --fixed-fps 30` to capture lossless RGB PNG sequences before any zoom crops or H.264/MP4 encoding—never zoom from a 4:2:0 MP4.
- **SpriteLamp-Style 4-Way Cardinal Lighting**: Render a dark dual-viewport comparison (color + gray clay) with a single white point light stepping through Top, Bottom, Left, and Right (6 s each, 0.8 s smooth transition, 24 s / 720 frames total, zero ambient). Interactive parameter tuning is supported via the [GPU Lighting Control Tool](../../../examples/video/lighting-control/README.md) followed by `record_saved.py --playback-scale 1`. Always verify actual emitted PNG dimensions rather than assuming CLI flags took effect.
