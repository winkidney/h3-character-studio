# Procedural Normal Maps & Metallic Material Masks

> 🌐 **English** | [简体中文](../../runbooks/04-normals.md)

This stage takes the selected 256×256 color sequence. Normals are 3D unit vectors, not shaded grayscale photographs—never run Sobel filters, luminance-to-height conversion, palette quantization, or dithering on normal maps, and never classify bright skin or silver fabric highlights as metal solely by brightness.

## Key Poses & Volume Reference

Select frame 0, quarter/half/three-quarter gait poses, the final frame, and the idle frame for each direction. Review the color contact sheet first; if helpful, render a neutral gray clay study as a visual reference only (never crop or encode clay RGB values as runtime normals):

```text
Use these exact ordered color poses of the same twin-ponytail traveler as reference.
Show a six-pose clay volume study with the same camera, silhouette and pose order.
Separate face/head volume, two unbraided ponytails and their roots, capelet folds,
sleeve cylinders, hip-driven skirt pleats, leather satchel, boots and metal ornaments.
Keep actual occlusion and garment attachment; back views must not show an invisible face.
Neutral gray clay, a readable directional light, no new costume or pose.
This is a form-study guide, not runtime normal-map pixel data.
```

## Geometry Authoring & Propagation

Author one geometry YAML per direction (coordinates in final 256×256 pixels, X right, image Y down; frame indices match the selected slice):

- `ellipsoid`: curved volumes such as face, hair mass, capelet, torso, satchel.
- `tube`: polylines for ponytail strands, arms, booted legs, and strap/ornament connectors.
- `plane`: polygons for planar cloth occlusion (unit normal uses X right, Y up, Z toward viewer).
- Shapes draw back-to-front; `clip_polygon` constrains visible bounds, `palette_colors` optionally filters material regions without synthesizing slope, and `metallic` tags metal parts.

First annotate visible face and named silver ornament pixels per frame—bound to each source frame's SHA-256—and save the visually reviewed directory to `runs/right-reviewed-materials` (proposals alone are rejected). Then run normal propagation and verification:

```sh
rift-frame normals runs/right-001-selected/pixel-256 \
  --geometry examples/jade-traveler/geometry/right.yaml \
  --materials runs/right-reviewed-materials \
  --output runs/right-001-normals
rift-frame verify-normals runs/right-001-selected/pixel-256 runs/right-001-normals
```

The tool computes forward/backward Farneback optical flow strictly as a motion cue, propagates keyframe geometry bidirectionally (including last-to-first wrap), and analytically renders normals masked strictly by the color frame's alpha. Outputs include per-frame normals, per-frame metallic masks (white = metal, black = non-metal), paired atlases, editable per-frame `geometry.json`, semantic labels, per-shape vector PNGs, and a clay preview animation.

For crossed-leg gait frames where optical flow drifts, per-frame boot/lower-limb corrections can be exported via `correct_boots.py` and re-baked with `--edits`:

```sh
python examples/jade-traveler/author_geometry.py runs/right-001-selected/pixel-256 \
  --direction right --output examples/jade-traveler/geometry/right.yaml
python examples/jade-traveler/correct_boots.py runs/right-001-selected/pixel-256 \
  runs/right-001-normals/editable --output runs/right-boot-edits
rift-frame normals runs/right-001-selected/pixel-256 \
  --geometry examples/jade-traveler/geometry/right.yaml --edits runs/right-boot-edits \
  --materials runs/right-reviewed-materials --output runs/right-001-normals-v2
```

## Revisions & Painted Vector Layers

Review every frame—especially ponytail roots/tips, skirt hems, wrist cuffs, waist chains, face occlusion, and crossing boots. Rebuild into a new output directory using either geometry edits (`--edits`) or hand-painted vector layers (`--painted-layers`, RGB encoded as `(normal + 1) / 2`, never palettized):

```sh
rift-frame normals runs/right-001-selected/pixel-256 --geometry examples/jade-traveler/geometry/right.yaml \
  --edits runs/right-001-edits --materials runs/right-reviewed-materials --output runs/right-002-normals

rift-frame normals runs/right-001-selected/pixel-256 --geometry examples/jade-traveler/geometry/right.yaml \
  --painted-layers runs/right-001-painted --materials runs/right-reviewed-materials --output runs/right-003-normals
```

## Precision Redraw, Local Volumes & Material Ownership

For fine drapery and separated part shading (sleeves, hands, pleats, hair locks without pillowy over-inflation), use `redraw_clothing.py` / `refine_volume.py` and reassemble with `--painted-layers` so per-part surface orientations are preserved (see [Clothing Normals Topic](../../topics/clothing-normals.md) *(zh-CN)* and [Foreground & Material Ownership](../../topics/foreground-and-material-ownership.md) *(zh-CN)*). Optional per-material shader response atlases (`R` = hair, `G` = cloth, `B` = waist silver) can be built via `build_material_response.py`.

## Acceptance & Provenance Labeling

Verify color digests, frame durations, alpha parity, atlas margins/regions, unit-vector norms, metallic coverage, adjacent transitions, and loop seams. Import normal and material textures as **linear data, nearest-neighbor, mipmaps off, sRGB off**, and perform final visual approval under real Godot GPU lighting (clay, color, normals toggle, sweeping light, specular toggle).

When presenting color, normal, and metallic maps together, always label each asset's role and exact pipeline origin separately (ImageGen + H3 + ToonOut for color; procedural geometry + optical flow + per-frame edits for normals; source-hash-bound reviewed masks for metal).
