# Animation Quality & Acceptance Criteria

> 🌐 **English** | [简体中文](../animation-quality.md)

Review animations per character and per action set. Retain the raw clip, selected loop range, and target-size pixel outputs alongside each direction's run ID, reference image digest, compiled prompt, seed, step count, frame count, and playback speed. Older versions may be compared side by side; new templates must be validated using the exact inputs they compile.

| Check | Inspection Method & Acceptance Criteria |
| --- | --- |
| Reference & Background | Constrain start and end frames using the original-size directional reference for each direction, and verify identity/costume against a single global character sheet. Verify no upscaling, no mid-clip guide, 40 steps, and that the prompt background color matches the actual composited canvas color. Sample the outer border of every frame to confirm background stability across the clip. |
| Character Consistency | Line up all eight directions at identical scale on the same foot baseline; record median silhouette height and foot-sole bounds across all 56 frames (or the full clip). Check head-to-body ratio and camera framing when switching directions. For outliers, compare head crown, torso, and supporting foot to separate knee bend or accessory motion from whole-character zoom. |
| Identity & Occlusion | Check mouth, hair ornaments, costume details, and limb count against the directional reference. Accessories occluded from behind must match what is visible on the back reference. Tails, hair, and skirts should follow the center of mass while staying connected and readable throughout motion. |
| Gait | Play the full clip at native speed and verify frame by frame that both feet alternate weight-bearing, passing, and push-off, with ground contact and hip vertical motion synchronized. Cross-check N/S against E/W for a single full gait cycle, observing opposing arm swing, near-hand occlusion, and far-hand pullback. Watch for foot sliding, floating feet, sideways flailing, or same-side arm/leg motion. |
| Quiet Walk | Compare same character, direction, and zoom side by side. Select one full left–right stride, track head center and belt midpoint, and record horizontal sway and vertical bounce separately before checking start and stop transitions. Preserve natural weight transfer and opposing arm swing; reject and tune if the torso visibly rocks, shrugs, or bounces over two steps. When hair or hats move heavily, verify against ear roots or collar instead. |
| Run | Track one foot in the side-view raw clip to mark contact/knee-bend, weight-bearing, push-off, brief dual-foot airborne phase, and opposite-foot landing. Play one complete left–right cycle at native speed, verifying bent-elbow arm swing against the opposite thigh. Cross-check depth occlusion in N/S using soles, hips, and cuffs. Re-inspect the same loop slice at both target sizes to confirm the run silhouette remains legible when downsampled. |
| Run Cross-Direction Scale | Play all directions on identical canvas, scale, and ground line; compare head-to-body size at matching support phases and separately log airborne foot clearance. Preserve natural jump height frame by frame; reject camera zoom or ground-line drift at touchdown. |
| Idle | Watch the complete cycle at playback speed. Soles stay planted; knees and hips dip slightly and straighten back to original height in one smooth pass without jittering inside a half-crouch. Chest volume stays constant and chest/collar never detach; vertical rise comes from knees, hips, and shoulders without whole-body translation or marching in place. Expression follows the reference. See [Pixel Character Animation Guide — Idle Animations](pixel-animation-guide.md#idle-animations). |
| Loop Seam | Track a single shoe or cuff across one full cycle, compare the seam transition against ordinary adjacent frames, and watch multiple continuous loops for hitches, pose snaps, or swapped leading feet. Keep consecutive source frames and native frame timing in the selected slice. |
| Pixel Output | Inspect transparent silhouettes, fine hair and ornament edges, color flicker, anchors, and canvas cropping at the template's target resolutions (e.g., 64, or 128 and 256). Inspect 64×64 at 1:1 native pixels for readability first, then at integer nearest-neighbor zoom for silhouette cleanup. Verify sprite sheets, frame durations, and WebP loop counts. Check edge-error tolerances against run records; successful processing never replaces visual motion inspection. |

For generic template validation, prioritize foot weight-bearing, hip rise/fall, and opposing arm swing. Character-specific traits such as a whale tail do not need custom templates; if appendages overlap hands or feet, verify that the gait remains readable in the finished output.

Record pass, re-check, or re-run reasons per direction for every review. Inspect raw clips before deciding on matting and loop slicing. When raw motion has defects, revise reference inputs or prompts and regenerate instead of masking issues with quantization, automatic timing fixes, or post-processing; keep rejected raw clips for side-by-side comparison. Silhouette height deltas, shoe gaps, and adjacent-frame differences are diagnostic signals—historical measurements such as 2 px or 6 px height deltas are not universal pass thresholds.

For historical runs, see the [Whale Girl Dual-Reference Experiment](../experiments/2026-12-01-whale-girl-n-walk-ref2va.md) *(zh-CN)* and [A-Cheng & Moon Charm Girl Reproduction](../experiments/2026-12-03-acheng-moon-reproduction.md) *(zh-CN)*.

## Generic Walk & Run Rubric

Generic walk and run prompts are scored per character, per action, and per direction on a single raw clip out of 100 points. Every clip must reach at least 90 points with zero hard fails for a prompt revision to pass. Score by inspecting frame contact sheets first, then watching the eight-direction side-by-side WebP at native speed, and finally re-checking 128×128 and 256×256 pixel outputs individually.

| Criterion | Points | What to Inspect | Hard Fail |
| --- | --- | --- | --- |
| Orientation Lock | 20 | Maintains the reference camera angle throughout. Diagonal shoulder width and back/chest exposure match frame 0. | Turns toward another direction, or diagonal collapses into pure profile/back view. |
| Gait | 25 | Feet alternate support, passing, and push-off; no sliding or floating; arms swing opposite to legs; run shows brief airborne phase; compact, even stride without feet crossing in N/S views. | Same-side arm/leg lockstep, or both feet airborne during a walk. |
| Torso Stability | 15 | Head crown and body centerline stay free of horizontal drift or bouncing during walks; runs may rise and fall on landing without lateral sway. | |
| Character Identity | 15 | Face, hairstyle, outfit, and accessories match reference; median height matches other directions of the same character. | Face swap, costume swap, or changed limb count. |
| Loopability | 10 | A complete cycle with a clean seam can be sliced; returning to the reference stance does not hitch. | |
| Framing | 10 | Full body remains inside the frame on a uniform background with no extra limbs, ghosts, or stray props. | |
| Pixel Readability | 5 | Gait and facing direction remain legible at both 128×128 and 256×256. | |

`examples/tools/motion_batch.py` generates raw clips inside an isolated Studio directory and only re-runs directions whose prompts changed. `examples/tools/motion_qa.py` produces frame contact sheets, eight-direction WebPs, and `qa-scores.json` containing metrics such as head/foot bounds, upper-body lateral sway, upper-body silhouette similarity against frame 0 (which drops sharply on angle drift), contact transitions, loop-seam ratio, and height ratio. Metrics are strictly diagnostic—final scores rely on visual inspection, and user visual approval is recorded separately rather than replaced by automated scores.
