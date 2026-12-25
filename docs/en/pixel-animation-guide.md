# Pixel Character Animation Guide (Rules for Agents & Authors)

> 🌐 **English** | [简体中文](../pixel-animation-guide.md)

Follow these rules when writing H3 prompts, authoring 2D pixel idle animations, matting, or exporting in Studio. See [Editing H3 Prompts](desktop.md#editing-h3-prompts) for prompt assembly and [Animation Quality & Acceptance Criteria](animation-quality.md) for review standards.

## Prompt Writing

- **Use visual geometry and rendering terminology when describing and reviewing—never mood or subjective aesthetic adjectives.** Specify head-to-body ratio, silhouette curvature, negative space, material roughness tiers, shadow hue shift, and rim lighting; avoid vague words like "cute", "lively", or "premium". Example: the diagonal supplement in `prompts.py` specifies *"keep both shoulders at the reference's three-quarter width without narrowing into a pure profile"*, which can be verified frame by frame.
- **When preserving reference proportions, measure three points—top of the hair (excluding ears and hair ornaments), chin, and boot soles—and measure the exact same three points on the output.** Example: both Dungeon Gatekeeper templates (one ~3-head chibi, one realistic adult proportion) are measured using those three points; twin-tails and accessories are excluded from head height.
- **Never use age-implying words for chibi, pixel, or stylized characters.** Describe only stylized proportions and silhouette geometry—for example, *"roughly 3-head proportions, head width close to shoulder width, short sturdy limbs"*—and let the reference image convey the art style. Example: the 64×64 Gatekeeper character traits in `examples/presets/catalog.json` describe *"roughly 3-head chibi proportions with short torso and short booted legs"*.

## Idle Animations

- **Describe the cycle as *"bend knees and hips 3–4 px, then straighten cleanly back to full height in one smooth motion (straight → slight dip → straight)"*—never hold a crouch.** Holding a crouch causes jitter inside a U-shaped squat.
- **Never write chest/ribcage expansion, swelling, inhaling/exhaling, or whole-body vertical bouncing.** Video models deform or detach the chest area. Explicitly state that chest volume stays constant and the chest and collar move as one solid piece; subtle vertical inertia comes naturally from small knee/hip and shoulder rhythm.
- Example: the built-in breathing idle (`idle-breathe` in `src/rift_frame/prompts.py` and the recommended preset idle layer in `src/rift_frame/studio/presets.py`) reads *"knees and hips dip 3–4 px, then straighten back cleanly to standing height; shoulders settle slightly in sync… chest and collar remain one solid unit with constant chest volume"*. Counter-example: Moon Charm Girl's original-project idle in `examples/presets/catalog.json` still mentions chest/ribcage rise and fall; override the action description on the card before authoring new idles from it. Clips generated before `PROMPT_VERSION` 3 keep their frozen original text.

## Matting

- **When ToonOut cannot preserve semi-transparent effects (mist, snow, glowing weapon trails), switch to Null Matte's Semi-Transparent mode (unmix engine) with edge despill `75` and background tolerance `3.5`.** It preserves partial alpha cleanly. Example: when the Processing card reports glowing blade trails or fading tails too far from the character silhouette for edge-fit relaxation to pass, take this path (see [Desktop Manual — Inputs, Generation, and Export](desktop.md#inputs-generation-and-export)).

## Export

- **Alongside full-rate outputs, extract the cleanest seamless sub-loop and create a 12 fps "on twos" version for in-game review.** Example: from a default 24 fps, 56-frame raw clip, pick the most natural single full cycle (locatable via the loop-seam ratio in `examples/tools/motion_qa.py`), then sample every second frame at `2/24 s` per step.
