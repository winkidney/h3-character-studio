# Video Editing & Narration Workflow

> 🌐 **English** | [简体中文](../../runbooks/06-editing.md)

Finalize target platform, aspect ratio, runtime, voiceover, and subtitle style only after raw captures are complete—never treat draft copy as final before visual review.

Start with a concise 16:9 showcase covering results first (roaming, 4-way lighting, cold/warm orbit) followed by the production pipeline (master design, 4-direction generation, 256 extraction, normals & material masks, and live Godot lighting). Label each stage's actual workflow and distinguish interactive editing speed from GPU generation time. Retain all editable sources, raw captures, subtitle files, transcripts, and final renders.

## Results-First Assembly & Pixel Typography

The 3-minute technical demo structure ([3-Minute Script](../../video-script-3min.md) *(zh-CN)*) leads with 70 s of results (10 s night roam, 24 s 4-way lighting, 36 s cold/warm orbit) followed by 110 s of production breakdown.

- `examples/video/timeline.json` is the single source of truth for all 13 segments' frame counts, `cards.json` stores card titles/copy/provenance notes, and `build_review.py` builds both the lossless RGB master and the review MP4:
  ```sh
  .venv/bin/python examples/video/build_review.py --root .
  ```
- Typography renders crisp integer nearest-neighbor scales of the bundled 12 px bitmap font (`60 px` titles, `36 px` body, `24 px` commands/captions; SIL OFL retained alongside the font).
- The 92 px bottom segmented progress bar derives directly from frame indices and `timeline.json`—never hand-stitch separate progress overlays.
- Unchanged lossless RGB captures can be reused explicitly via `--cardinal-capture`, `--orbit-review`, and `--reuse-review` without re-scaling from MP4.
- Every production card explicitly states the image/model provenance and asset role (never attributing procedural normals or reviewed masks directly to an image generator).

## Mixing Background Music

Use `examples/video/add_audio.py` to mux user-provided music while stream-copying the verified video track (zero re-encoding) and encoding audio to AAC 48 kHz stereo 256 kbps:

```sh
.venv/bin/python examples/video/add_audio.py \
  --video output/video-technical-v14-content-review/technical-demo-3min-review.mp4 \
  --audio /path/to/user-provided-bgm.m4a \
  --output output/video-technical-v15-bgm/technical-demo-3min-with-bgm.mp4
```

Default two-pass loudness normalization targets `-18 LUFS` with `-1.5 dBTP` true-peak ceiling, `0.6 s` fade-in, and `4 s` fade-out, trimming or padding silence rather than auto-looping. Never commit copyrighted source audio into the repository. Before delivery, verify video bitstream hash parity, resolution, frame count, duration, full decode, and measured loudness/peak levels.
