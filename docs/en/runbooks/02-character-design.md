# Interactive Character Design & Four-Direction Masters

> 🌐 **English** | [简体中文](../../runbooks/02-character-design.md)

Finalize the character design before producing all four directional masters. In the Jade Traveler case study, the first concept was `examples/jade-traveler/concepts/right-v1.png`, later revised to `right-v2.png` with added metallic ornaments and twin high ponytails before approval.

## Design Guidelines

Establish clear material groups (hair, ornaments, cloth layers, leather, metal clasps) early. Confirm face, head-to-body ratio, palette, garment layering, and ornament attachment points first; adjust one category of issues per iteration and archive every candidate alongside feedback.

For metallic normal/material workflows, keep mechanical attachment points clear on every metal piece; fabric embroidery and jade stones do not belong in the metallic mask. Record the final selection, revision notes, master digests, and exact prompts (ImageGen receipts record `null` for seeds where seed control is unavailable—never treat generative masters as pixel-deterministic inputs).

## Master Image Requirements

- One PNG contains exactly one full-body character on true transparent RGBA—no floor, cast shadow, text, or background. Center the character at ~82% canvas height with safe clear margins around hair, ornaments, and boots.
- High-resolution masters preserve clean pixel clusters and layered shading; final 256×256 outputs sample directly from high-res H3 frames rather than upscaling from 64/128.
- Draw each direction independently: `down` faces the viewer, `up` faces away, and `left`/`right` use a consistent mildly elevated three-quarter orthographic angle with pelvis, knees, and boots aligned to the travel direction.
- Keep bags, straps, braids, and clasps fixed to the same anatomical side. Back views must show true back construction with no front face or chest brooch. Never mirror asymmetrical characters.
- Use an active moderate walk-contact pose with separated boots and subtle opposing arm swing. Align camera, scale, and margins across all directions before submitting video generation.

## Direction Master Prompt Template

Rewrite the identity block to match your approved character reference:

```text
Use the selected traveler image as the identity and material reference.
Preserve her exact face, body proportions, two high unbraided ponytails, jade leaf hair ornaments,
cream capelet, jade-green wrap blouse, teal pleated skirt, plum sash,
engraved silver hair cuffs, cape brooch, wrist cuffs, waist pendants,
cross-body leather satchel, silver bag clasp and dark traveling boots.
Preserve garment layers, large woven motifs, strap route and attachment points.
Create ONE full-body [FRONT / BACK / THREE-QUARTER LEFT / THREE-QUARTER RIGHT] master.
Fixed mildly elevated orthographic view. The pelvis, knees and shoes face [DIRECTION].
Active moderate walk contact pose, opposing small arm swing and separated boots.
For the back view, show the actual back construction; no visible front face or chest brooch.
Crisp dimensional pixel-art clusters, stable colors, restrained upper-left highlights.
Full character about 82 percent of a square canvas, safe clear margins.
Actual transparent background, no floor or cast shadow, no text, no duplicate characters,
no extra limbs, no generic costume simplification, no blurred or airbrushed outline.
```

Once `masters/down.png`, `up.png`, `left.png`, and `right.png` are approved, copy `character.template.yaml` to `character.yaml`, fill in each direction's motion prompt, and run `rift-frame validate character.yaml` (missing masters fail loudly without placeholder substitution).

## Master Layout Normalization

Normalize directional masters once before generation—never re-center individual animation frames afterward. Measure character height from solid pixels (`alpha >= 128`), nearest-neighbor scale to 648 px tall on a 768×768 canvas, and set the foot baseline to `Y=720` (corresponding to `Y=240` at 256×256). Provide the horizontal torso anchor (`--root-x`) per direction:

```sh
rift-frame normalize-master examples/jade-traveler/masters/right.png \
  --root-x 665 --output examples/jade-traveler/prepared/right.png
```

Production `character.yaml` references `prepared/` while leaving original masters untouched, and layout receipts log source/output digests, scale, offset, and solid bounds.
