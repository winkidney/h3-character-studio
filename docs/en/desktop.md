# SG-01 Rift Frame Desktop Manual

> 🌐 **English** | [简体中文](../desktop.md)

On Windows x64, download the NSIS installer `Rift-Frame-*-win-x64.exe`. On Linux x64, download `Rift-Frame-*-linux-x64.AppImage`, make it executable, and launch it; on environments without FUSE, extract the `.tar.gz` archive to your own folder and run `rift-frame-desktop`. See the next section if you are upgrading from H3 Character Studio. Each installer bundles the desktop UI and a local CPU processing environment—opening offline samples requires no account, separate Python installation, or model download.

## Upgrading from H3 Character Studio

Rift Frame adopted its new name in `0.9.0`; version `0.8.0` and earlier were released as **H3 Character Studio**.

- **User data**: On first launch, if no `Rift Frame` folder exists in the OS data directory (`%APPDATA%` on Windows, `~/.config` on Linux), Rift Frame renames the existing `H3 Character Studio` folder in place. Preferences, model directory configuration (~50 GB of weights), and tela are preserved without re-downloading. Only a rename is performed (no copy or deletion); paths pointing inside the old folder in recent projects, manually selected runtimes, and ComfyUI records are rewritten automatically. A migration record is saved to `user-data-move.log` inside the new folder.
- **GPU runtime packs**: Runtime packs are pinned per Studio version (for example, `0.14.1` only uses `h3-runtime-v0.14.1-…`). After upgrading, open **Settings → H3 Generation** to download the matching runtime pack online or import a matching offline bundle (weights and tela are reused in place). Once the new runtime is ready, you can manually remove older `h3-runtime-v<old>-…` folders under `workshop/runtimes/` and old download caches under `workshop/downloads/` (`%APPDATA%\Rift Frame\workshop\` on Windows, `~/.config/Rift Frame/workshop/` on Linux).
- **If the old app is still running**: Close H3 Character Studio before launching Rift Frame. A ComfyUI process started by the old version can occasionally linger after exit and block migration; if detected, Rift Frame explains why and exits without touching either folder. End that Python process (or reboot) and relaunch, or move the folder manually if renaming keeps failing.
- **If both folders exist**: Rift Frame uses `Rift Frame` and leaves the old folder untouched. Before deleting the old folder, verify that `workshop/runtimes`, `workshop/engines`, and `workshop/tools` in the new folder are not symlinks/junctions pointing into the old one; if they are, move the real directories over first.
- **Windows installer**: Because the application ID changed with the rename, the Rift Frame installer installs alongside H3 Character Studio without removing it. Once you confirm Rift Frame opens cleanly, uninstall H3 Character Studio via **Settings → Apps** (uninstalling does not delete your data folder) and replace any pinned taskbar shortcut.
- **Linux**: The tarball binary is now `rift-frame-desktop` and the desktop entry is `io.github.slassgear.rift-frame.desktop`. Update any custom launchers and delete old AppImage files.
- **Offline bundles**: Only `rift-frame-offline-*.json` manifests are accepted; older `h3-offline-*.json` bundles cannot be reused across versions, though already-imported weights and tela remain reusable in place.
- **ComfyUI nodes**: Bundled custom nodes are renamed to `RiftFrameReference`, `RiftFrameRawFrames`, and `RiftFrameMotion…` under the **Rift Frame** category. Custom workflows saved with legacy `H3Character…` / `H3Motion…` nodes must swap in the new nodes. Starting in `0.12.0`, `RiftFrameMotionTimeline` reads sampled frames (`timeline` and `timeline_sha256`). **Retry with original settings** regenerates workflows using the new nodes automatically.
- **Unfinished jobs from before upgrade**: Any H3 job submitted to ComfyUI whose outcome was still pending or unknown appears as **Outcome Unknown** after upgrading. Click **Void**, then **Retry with original settings**; queued jobs that were never submitted are unaffected.
- **CLI & environment variables**: The CLI binary is `rift-frame` and the Python package is `rift-frame` (`rift_frame`). Environment variables use the `RIFT_FRAME_` prefix (`RIFT_FRAME_PYTHON`, `RIFT_FRAME_DEV_RUNTIME`, `RIFT_FRAME_TELA_ENGINE`); legacy `H3_STUDIO_…` variables are ignored. For environments prepared via `rift-frame prepare-runtime`, install the new wheel into its `venv` and re-run `rift-frame prepare-runtime --runtime <dir>` to write `data/custom_nodes/RiftFrame`.

## Interface Settings

Under **Settings → General**, switch themes (System, Light, Dark, and the optional **SlassGear** industrial dark theme), language (`English` / `简体中文`), and preview background, or check for updates to Null Matte and Beat Cel. Click the `[SG-01]` badge in the top bar to open the **About** unit nameplate card. Preview background defaults to checkerboard, with gray, black, and white options available in animation previews, the reference viewer, import inspection, and palette post-processing—changing it anywhere updates all transparent previews immediately and persists across restarts without resetting canvas state or unsaved edits. Runtime environments and model weights live under the **H3 Generation** tab.

### Update Notifications

On launch, Studio sends a single `GET` request (8-second timeout) to `https://slassgear.com/downloads/h3-character-studio/latest.json` to check the latest release version and short summary. Successful results are cached in `update-check.json` for 6 hours; failures are never cached. The request sends only a generic User-Agent and no user, device, or project data. When a newer version is available, a banner appears with **Open Download Page** (`https://slassgear.com/downloads/#h3-character-studio`), **Skip This Version**, and a session-only dismiss button. Studio never auto-downloads or auto-installs updates. Toggle automatic checks or run **Check Now** in **Settings → General → Updates**.

## Creating, Saving & Opening Projects

Both the Home screen and **New Project** display the **Case Library**. The top row, **New Project (Your Own Character)**, initializes a project in a folder you choose; the **Motion Template** next to it decides which motions new projects get, and **Walk, run + breathing idle** swaps any template's motions for those three. The search box filters by name and summary.

The library has two tabs. **Official Cases** holds the built-in cases and the SlassGear online catalog, with two rows of filters, **Theme** and **Motion**; each row takes one choice, and each button shows how many cases it would leave. Without a filter or search the cases stand on one shelf per theme, and the ones the catalog has not placed go to **Other**. The site keeps these filters, so regrouping needs no Studio update; offline, the last fetched grouping is used. **My Cases** holds templates kept on this computer: only you see them, and nothing is uploaded.

Every card offers **Use as Template** (copies character design, directional references, prompts, and settings without downloading finished clips) or **Open Example** (includes finished pixel clips ready for preview and export without H3 installed).

The library checks the online SlassGear catalog in the background and also supports manual **Refresh Online Projects**. First-time online selections download and SHA-256-verify required files, which remain available offline thereafter. Selecting newer revisions from a card's version dropdown never overwrites previously opened examples or your own projects.

Five built-in projects work 100% offline: **A-Cheng**, **DeepSeek Whale Girl**, and **Moon Charm Girl** ship with 8-direction walks, runs, idles, and signature actions; both **Dungeon Gatekeeper** editions ship with an 8-direction brisk walk. Built-in samples unpack and verify source frames once into `<data-dir>/sample-cache/`.

To reuse one of your projects, choose **Share → Save to My Cases** and give it a name and summary. Only the template is kept unless you tick **Include the finished versions**, which lets the case open with its clips but takes more disk space. Saving the same project again can update its earlier case or add a new one. Cases live in `<data-dir>/project-library/mine/`; projects made from your own case treat its pictures as your character, so no template hint appears. Use a card's **⋯** menu to rename or delete a case; projects already made from it stay.

A `.h3share.zip` someone sent you can be added with **My Cases → Import share…**. Every file's size and SHA-256 is checked against the package's list, only data is imported and no workflow runs; the same package is not imported twice. Projects made from an imported case remember where it came from, so exporting again proposes the next revision.

To share your own work, choose **Share → Export share package…**, enter a public name, ID, revision, author, and license, and choose either **Editable Template Only** or **Template + Current Adopted Outputs** (includes each action's active output, inputs, and frozen generation recipes, excluding queued jobs or unused history). Packages write to a local folder and are never uploaded automatically.

The infinite production canvas displays the entire pipeline from the start: **Reference → Action → Processing → Post-Processing (Optional) → Export**. Every card header shows its live state (Waiting for Upstream, Pending, Generating/Processing with running job count, Queued, Outcome Unknown, Failed, Completed; disabled optional steps read "Off · Optional"). Actively running cards highlight with a bold accent border, subtle glow, and progress banner; queued cards show a dashed accent border. Cards whose upstream step is incomplete stay dimmed with a **Locate** jump button while still letting you configure downstream recipes ahead of time. The next actionable card is highlighted with a **Next** badge and mirrored in the top guidance bar. On sample projects, **Reset Sample** rebuilds a fresh copy and archives the previous folder as `…-backup-<timestamp>`.

On Home or **New Project**, **Recommended Character Setup** is selected by default (generic 8-direction walk + breathing idle for A-Cheng, Whale Girl, and Moon Charm Girl; switch to **Original Project Setup** for character-specific authored actions). Both Dungeon Gatekeeper templates load their respective sheets, 8 directional masters, and `01 Patrol` brisk-walk recipe (`768×768`, 56 frames, 24 fps, 40 steps):

- **Dungeon Gatekeeper · 64×64 True Pixel Generation**: ~3-head native 64×64 directional masters upscaled 16× nearest-neighbor for H3 and sampled directly back to 64×64.
- **Dungeon Gatekeeper · Original Proportions**: full-proportion character design sampled from the same high-resolution canvas into 128×128 and 256×256.

**New Project (Your Own Character)** starts with walk, run, and breathing idle (or walk only under Original Project Setup). Click the South cell on the Character Reference card to import a PNG; importing a global character sheet automatically switches prompts into dual-reference mode. All source images, `studio.sqlite`, `assets/`, and `runs/` live inside the project folder. Use **Save Project** (`Ctrl+S`) to commit drafts and **Open** to revisit recent or external folders.

## Inputs, Generation, and Export

1. **Character Reference Card**: Click any cell in the 3×3 grid (8 directions + center character sheet) to open the unified reference viewer with fit/100%–800% zoom, `Ctrl+Wheel` zoom, pan, **Fill Window**, keyboard `←`/`→` cell switching, and an **Imported Images** list for reusing or removing unused assets. Replacing or deleting an image surfaces any action or queued job still referencing the old file so you can update them together. Projects created from a template track template-origin images and traits and offer one-click **Replace with My Character**.
   - **Pre-import inspection**: Studio validates every reference before import and opens **Inspect Reference Image** whenever fixable issues are detected (uniform solid background removal, stray specks, excessive transparent margins), displaying before/after previews and recording hashes/operations without modifying the original file. Requirements: transparent PNG, complete character with clear margins, at least 512 px tall.
   - **Height matching**: H3 draws at the character's pixel height on frame 0 (typically 600 px on a 768 canvas). Taller images scale down automatically; noticeably shorter images show side-by-side first-frame previews letting you pick **Fit to Canvas** (nearest-neighbor scale without inventing detail) or **Keep Original Size**. Every direction in a project shares one target height.
2. **Action Cards**: **Walk** generates the selected direction or all checked directions; **Add Action → Run** adds generic 8-direction running; **Add Action** also adds single-direction idles, dances, signature actions, or custom actions. Duplicate a Walk card via **Parameters** for an extra multi-direction set. **Generate** produces raw clips only; **Generate & Process** freezes the current processing recipe alongside generation.
3. **Shared Ground Line**: All configured transparent directional references jointly constrain standing height and foot baseline. Studio never rescales or re-centers individual frames after generation.
4. **Processing Cards**: Configure default processing recipes before raw clips arrive. **Raw Version** defaults to **Auto · Latest Raw**; choosing an older version pins it until you click **Switch to Latest**. **Pixel Output Sizes** default to `128` and `256`, with optional `64` sampled directly from the full-resolution pre-pixelized canvas (never downscaled from 128). Under **Advanced**, **Reduce Flicker in Still Areas** (off by default) suppresses brief pixel/color flickers in static areas (within 4 frames, or 2 frames for clips shorter than 12 frames) and single-frame jitter in slowly moving areas while preserving moving thin lines, fast motion, VFX, and detached particles; compare side-by-side when enabled, as very fast blinks, single-frame glints, or rapidly whipping thin hair strands may be altered (unaffected on **Original Size** exports). The trash icon next to **Raw Version** or **Processed Version** hides that version (reversible via **Removed · N** at the top bar, or permanently purged via **Delete Permanently…**).
   - **Matting Method** (for opaque raw clips): Choose **Built-in ToonOut** (fully automatic, NVIDIA GPU + H3 runtime, dark-edge protection/recovery) or **Null Matte / External Tool** (zero GPU, ideal for solid backgrounds and semi-transparent VFX). Click **Open Null Matte** to launch the embedded host window, pick colors or presets, and click **Send Back to Studio** to create a derived transparent version. Alternatively, expand **Use Another Tool** to export/import PNG-sequence ZIPs (`frames/*.png` + `animation.json` + `h3studio.json`). Built-in samples include an opaque H3 clip so you can try both paths offline.
5. **Project Export Card**: Click **Export N Outputs** and pick a target folder. Each walk/run direction, standalone action, and external raw branch exports the exact processed version currently displayed on its Processing card. Expand **Export Contents** to uncheck items individually. Output sizes default to following processed outputs, or you can pick `64×64`, `128×128`, `256×256`, and/or **Original Size (Cropped Region)** (`original/`, exporting pre-pixelized transparent HD 2D frames with sprite sheet and `animation.json`, without palette post-processing). Under **Parameters**, toggle PNG sequences, sprite sheet PNGs, lossless transparent animated WebP, **Metadata** (default on), and **Also Package ZIP**. Exports are organized under `<action>-<direction>/<size>/` with `animation.json`, top-level `character.json`, `SHA256SUMS.txt`, and per-clip `metadata.json`.
   - **Native ComfyUI** can be opened either from an action card's **Parameters → Sampler, Tiling & Native Workflow → Open Native ComfyUI** or from a completed job's **View Actual Parameters → Open Native ComfyUI**.

## Palette Post-Processing

**04 · Post-Processing** sits between Processing and Export and recolors all finished sprites using a single unified character palette. It is stored per project and defaults to **Off · Optional**. Toggle it directly on the card or click **Settings…** to open the full color workbench.

- **Non-destructive**: Underlying processed outputs remain untouched. Previews render from `post-cache/` and exports regenerate frames, sprite sheets, WebPs, and `animation.json`; turning it off restores original colors immediately.
- **Palette extraction**: Defaults to extracting colors from the current directional masters (falling back to frame 0 of each raw clip), with optional custom sample frames. Auto-extraction reserves slots for **accent colors** (small-area, high-contrast hues or brightest highlights, excluding border spill and dark outlines) and respects **Accent Absorption Range**. Locked colors stay across palette sizes; manual edits, deletions, or drag-to-merge switch to a fixed palette.
- **Color rules**: Click any pixel with the eyedropper to create a rule that runs before palette quantization—preserving or merging colors within a configurable ΔE similarity threshold with a live **Changes** diff view.
- **Mapping**: Inspect every final palette color alongside grouped source colors mapped to it, adjust **Absorption Range**, merge colors, or reassign a source cluster by clicking/dragging. Priority order: remapping → absorption range & explicit rules (in rule order) → nearest color.
- **Accent protection**: Checks each sprite cell against the exact pre-pixelized source frame sampled during processing and restores small accent colors whose coverage exceeds the threshold (without overwriting outlines).
- **Profiles**: Save, overwrite, export JSON, import JSON, or delete reusable profiles stored globally under `postprocess-profiles/`. Sharing a project bundles its active post-processing settings.
- **Export artifacts**: Adds top-level `palette.gpl` (GIMP/Aseprite), `palette.hex`, and `postprocess-profile.json` (all recorded in `SHA256SUMS.txt`), plus `palette_rgb` and `postprocess` metadata in each `animation.json`.
- **CLI**: `rift-frame postprocess FRAMES... --output DIR [--profile P.json] [--samples PNG...] [--originals PNG... --crop X0,Y0,X1,Y1]` applies any exported profile outside Studio.

## Frame Thinning (Cadence)

**05 · Cadence** sits between Palette Post-Processing and Export and defaults to off. It gives smooth AI animations the snappy hold and weight of traditional pixel art while cutting frame count and sprite-sheet size—strictly non-destructively, using only existing frames without synthesizing new in-betweens.

- **Global parameters**: **Sample Rate** (`1–60`, default `12 FPS`) controls how many frames per second are kept; **Playback Speed** (`0.1–4×`, default `1×`) scales playback speed afterward without changing frame count. For example, a 73-frame 24 fps idle becomes 37 frames / 3 s at `12 FPS · 1×`, or 37 frames / 6 s (double hold per frame) at `12 FPS · 0.5×`.
- **Per-animation overrides**: Below each Processing card preview, click **Adjust** in the **Cadence** row to override toggle, sample rate, or speed for that export row (or apply across all directions on Walk/Run cards). Overrides persist when reprocessing a new version and can even be enabled per clip while global cadence is off.
- **Custom frames (SG-06 Beat Cel)**: Click **Custom Frames…** to open the embedded **SG-06 Beat Cel** timing editor. Delete, duplicate, reorder, re-insert original frames, drag frame durations, or touch up pixels, then click **Use in Rift Frame** to send the timing back. Frame order and durations apply to all sizes; pixel touch-ups apply only to the edited resolution (selectable under **Adjust → Edit Size**). You can also exchange `.beatcel` files with the web version or set explicit indices and durations via `rift-frame cadence frames`.
- **Preview & export**: Thumbnails and enlarged previews play the thinned cadence (with a toggle back to all raw frames). Duplicate frames occupy only a single slot in exported sprite sheets, and `cadence` parameters are recorded in `animation.json` and `character.json`. Exported PNGs are losslessly compressed; internal project PNGs stay uncompressed for cross-platform hash determinism.

## Reference Motion

Drive an action card from a real-world or reference video clip without changing projects that do not use video.

- **Import**: Choose **Add Action → Create from Reference Video…** and pick an MP4, MOV, WebM, MKV, or M4V file (up to 4 GB; max 16 clips per project). Studio copies the video into `assets/`, builds a VP9 preview, and attaches a **Reference Motion** card under Character Reference. Uses the pinned FFmpeg bundle (auto-downloaded on first use, ~57–82 MB, or included in offline bundles).
- **Clip & source speed**: Set start/end timestamps and **Source Speed** (e.g., `0.3` for slow-motion footage); Studio converts to real-time speed, picks the largest valid H3 frame count (`17k+5`, `22–260`), and shows unused trailing seconds. Mark which side of the actor the camera sees (front, back, left, right) to guide skeleton-control direction matching.
- **Box actor & extract skeleton**: Drag a bounding box on frame 0 (or pick **Whole Frame**), choose **Tracked Region** (full body, upper body, right arm, left arm), and run **Extract Skeleton** (GPU task using RT-DETR + SDPose; requires the optional **Reference Motion Models** group). Changing clip bounds, speed, box, or tracking invalidates existing skeletons.
- **Review & confirm**: Watch the real-time loop alongside skeleton and overlay animations, inspect flagged out-of-bounds/jumpy frames, and click **Confirm Ready**.
- **Motion source**: On standalone action cards, open **Parameters → Motion Source** to choose **Prompt** (default), **Skeleton Control**, or **Reference Video** (not available on Walk/Run cards). Lowering frame count saves VRAM (e.g., 175 frames fits 12 GB VRAM at 768×768 whereas 260 frames can OOM).
  - **Skeleton Control**: Reads the character's own skeleton on the reference canvas, retargets the reference pose by body proportions and tracked region, and drives FunControlNet frame by frame (default strength `1`, no face keypoints on back views `N/NE/NW`, first-frame anchor by default). Enable **De-Smear** (half-speed generation + stride-2 sampling) to eliminate motion blur on fast swings at the cost of half the clip duration.
  - **Reference Video**: Feeds the full real-time clip into Singularity Ref2VA (12 steps, `euler`/`beta`, turbo LoRA; requires a character sheet, 2–15 s clip, and the optional **Reference Video Models** group).
- **Optional models & sharing**: Both model groups are optional and do not block H3 readiness (download or link in place under **Settings → H3 Generation → Advanced**; tela does not support reference motion). Share packages always include extracted skeletons and preview animations, while the source video is omitted unless **Include Source Reference Video** is checked.

## Editing H3 Prompts

Prompts compile along a three-tier inheritance chain: **Character Traits** (shared across all actions) → **Action Description** (shared across all directions of an action) → **Direction Supplement** (single direction only). Built-in generic walk/run prompts describe pure body motion with zero outfit or hair nouns.

- Enter invariant visual traits once under **Character Reference → Character Traits** so every action inherits them.
- Click **Prompts** on an action card to inspect each layer's effective text and source (Built-in Default, Character, Action, or Direction), click **Override** to customize, or **Reset to Default** to revert.
- Walk and Run cards provide 8 directional chips; selecting a chip chooses which direction's **Direction Supplement**, **Seed**, and preview are active. Leaving seeds blank uses built-in recommended seeds per direction; an action-level seed applies to all directions, and a per-direction seed takes highest priority.
- Expand **Actual Prompt Sent to H3** to inspect the exact text compiled for the active reference layout, frame anchors, and composited background color. Preview and queued jobs share the same compiler.
- **Advanced: Edit by H3 Sections (RAW)** allows direct editing of section names and bodies with **Restore Last Valid Edit** safety fallback. Legacy clips reopen with their archived verbatim prompt and can switch to structured layers at any time.

The compiler follows the [MiniMax H3 Ref2VA Guide](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/.agents/skills/h3-prompt-writing/references/ref-en.txt) structure: English protocol section keys with structured descriptions (`Ref2VA` 6-section layout when a global character sheet is present; aligned frame header + `integrated_multimodal_description` with directional reference only).

## CUDA & Models

The top bar displays live H3 readiness. An **H3 Runtime Environment** bundles Python, CUDA PyTorch, ComfyUI, and BiRefNet; model weights are referenced separately. Once both runtime and weights are ready, Studio launches the local H3 service in the background and enables generation buttons.

Click the top bar's H3 status indicator to open **Settings → H3 Generation**. You can close Settings while downloads or imports run in the background.

- **Import Offline Bundle**: Click **Get Offline Bundle** to open the official downloads page, transfer the matching folder for your Studio version and platform, and pick `rift-frame-offline-<version>-<platform>.json`. Keep the runtime manifest, `.partNN` chunks, and `models/` beside it.
- **Review Offline Bundle**: Inspect what will be imported or remains missing. With weights included, choose **Copy to Model Directory** (never overwrites existing files) or **Use in Place** (keep the bundle folder at that path afterward).
- **Download Online**: Shows estimated download size, verifies every runtime chunk and missing weight against pinned SHA-256 digests, and supports cancel and resume. Only an up-to-date NVIDIA driver is required (no CUDA Toolkit needed).
- **Advanced Settings** (collapsed by default): Select a local runtime, import legacy manifests, change the model folder (default `~/Models/shared` containing `diffusion_models/`, `text_encoders/`, `vae/`, and `toonout/toonout.pth` — ~51.8 GB total), manage optional Reference Motion model groups, and configure download mirrors. Model downloads default to **Auto** (ModelScope → `hf-mirror` → Hugging Face with resume and SHA-256 verification; enter `https://huggingface.co` to pin Hugging Face). Runtime packs, tela, and FFmpeg try public GitHub mirror endpoints first before falling back directly to GitHub, with every file verified against pinned SHA-256 hashes.

### Offline Bundle Format

An offline bundle consists of `rift-frame-offline-<version>-<platform>.json` alongside the runtime manifest + `.partNN` chunks (split for FAT32 compatibility and resumable transfers), an uncompressed `models/` tree, and optional `matting/`, `cadence/`, tela, and FFmpeg packages.

- The bundle JSON itself is untrusted: the runtime manifest must match the SHA-256 pinned inside the app, and every weight's ID, size, SHA-256, and path must match `models.lock.json`.
- Files are verified as they stream: copy mode writes `.part` files first; in-place mode verifies every weight before pointing the model directory to `models/`. Runtime chunks stream-extract without creating a temporary combined archive.
- `LICENSE`, `THIRD_PARTY.md`, `MiniMax-H3-LICENSE.txt`, and `NOTICE` ship in the bundle root and must be kept when copying bundles.
- If Windows security software blocks extracting a runtime/tela/FFmpeg binary (e.g., `vcruntime140.dll`), allow the file in your antivirus quarantine/logs, add the reported `workshop` folder to exclusions, and retry—downloaded chunks remain cached.

### H3 Engines

Under **Settings → H3 Generation → H3 Engine**, choose **ComfyUI** (default), **tela** (experimental native CUDA), or **External H3 API** (below). ComfyUI and tela share the exact same local weights, prompts, seeds, and sampling schedule, while ToonOut continues to run via the H3 runtime pack.

- **tela** is the native CUDA engine from [sfumato-ai/tela](https://github.com/sfumato-ai/tela), pinned by version and SHA-256 in `src/rift_frame/data/tela.lock.json`. Click **Download tela** on the same page or import an offline bundle containing tela (extracted to `engines/tela-<version>/`). Developers can point to a local build via `RIFT_FRAME_TELA_ENGINE`.
- **GPU support**: tela supports **RTX 20-series and newer** NVIDIA GPUs. **RTX 20-series is Beta** (including TITAN RTX, Quadro RTX, T4, CMP 40HX/50HX) and fetches a small matching compiled library into `engines/tela-<version>-rtx20/`; if a generation fails, switch back to ComfyUI and share `tela.log` from the job folder. GTX 16-series/older and A100 are not supported by tela.
- **Pinned FFmpeg & UTF-8 paths**: Studio downloads a pinned LGPL FFmpeg alongside tela (`engines/ffmpeg-<version>/`) and switches the C runtime to UTF-8 on Windows before loading `tela.dll`, so Chinese/Unicode project and model paths work cleanly.
- **VRAM / RAM limits**: Each tela render runs in an isolated subprocess that releases VRAM immediately before ToonOut. Automatic mode adapts down to 6 GB VRAM GPUs; manual caps (3–24 GB VRAM, 8/16 GB RAM) stream DiT blocks without altering output pixels. **Fast Sampling** enables sparse attention (off by default).
- **Capabilities**: tela supports the `simple` scheduler, `denoise=1`, and compatible samplers; incompatible settings are flagged clearly on action cards. Job folders store `tela-request.json`, `tela.log`, and an equivalent `workflow.api.json` so **Open Native ComfyUI** still works.

### External H3 API

Generate in the cloud using your own API key with no local GPU or 50 GB weights required. Under **Settings → H3 Generation → H3 Engine**, pick **External H3 API**, select a provider, and enter your key (first use downloads the pinned FFmpeg component to extract PNG frames from returned video).

| | MiniMax Official (China / Global) | ModelScope |
| --- | --- | --- |
| Endpoint | `/v2/video_generation`, `MiniMax-H3` | `/v1/videos/generations`, `MiniMax/MiniMax-H3` |
| Reference images | Sent directly with request (private) | Must be read from a public `modelscope.cn` URL |
| Anchored frames | First & last frame | First frame only |
| Duration | 4–15 seconds | 3, 5, or 10 seconds |
| Resolution | 768P | Action card canvas size |

- **Duration & compression**: APIs generate whole-second H.264 videos; Studio picks the shortest duration covering the requested frames and keeps all returned frames (lossy video has slightly lower fidelity than lossless local frames).
- **ModelScope temporary public uploads**: Each run creates a temporary public repo `rift-frame-ref-…` under your account for frame 0 and deletes it upon completion, failure, or cancellation. Explicit opt-in is required in Settings; any cleanup failure is logged under `cleanup_error` in `job.json`.
- **Unsupported features**: Global character sheet, pose guides, reference motion, and (on ModelScope) last-frame anchoring are flagged explicitly on action cards rather than silently ignored.
- **Matting**: Without a local GPU runtime for ToonOut, raw clips are generated and can be matted offline using **SG-02 Null Matte**.
- **Billing safety & key storage**: Each job is submitted at most once (unconfirmed submissions mark as Outcome Unknown and query instead of re-submitting). Canceling stops waiting locally, though the remote provider may still bill. Keys are stored locally in `api-keys.json` (user-readable only on Linux) and never written into projects, job receipts, or logs.

**Building an offline bundle**: On a machine with complete weights and runtime pack, run `python desktop/package.py offline-bundle --runtime-manifest <manifest> --models-root <models-dir> --output <empty-dir>`, optionally adding `--tela-archive`, `--ffmpeg-archive`, and `--tela-rtx20-archive`. Self-built bundles are for internal use only under [LICENSE](../../LICENSE).

## Command-Line Tool

Install the `rift-frame` command from **Settings → General → Command-Line Tool** for terminal and AI agent workflows; it shares projects, weights, and settings with the desktop app (see [CLI Reference](cli.md)).

- **Linux**: Installs to `~/.local/bin/rift-frame` (warns if not on `PATH`).
- **Windows**: Installs to `%LOCALAPPDATA%\Rift Frame\bin` and adds it to your user `PATH` (open a new terminal afterward). Cleaned up automatically on uninstall and preserved across upgrades.
- **AppImage**: Because each AppImage mount path is ephemeral, the bundled Python, code, and samples (~350 MB) copy to `cli/` beside the data directory and refresh automatically on upgrade.

Existing files not created by Rift Frame are never overwritten or deleted.

## Startup Failures & Data Directory Lock

Only one background service (either the desktop app or one CLI invocation) may hold a given data directory at a time. If locked, Studio waits 3 seconds and then shows a dialog identifying the holder, PID, and start time; click **Retry** once the other process exits. Locking uses the OS file lock `<data-dir>/studio.lock`, which releases automatically even on crash or kill (`studio-owner.json` is informational only). If startup fails, the dialog displays the error and the path to `worker.log`.

## Closing Studio

When idle, closing the window exits immediately and cancels any background H3 startup. If generation, processing, download, import, or export is active, Studio asks whether to **Keep Working** or **Stop & Quit**. Confirming stops dispatching and shuts down services started by this session while preserving finished outputs, queued jobs, and resumable downloads. External browsers and independently launched ComfyUI instances are never closed.

## Building & Verification

Development requires **Python 3.12**, **Node.js 24**, and **uv 0.9.28**. Run `make bootstrap` once, then `make dev` to build the UI and launch Electron from source. Run Python tests with `make test` and desktop E2E tests with `npm --prefix desktop test` (automatically runs headless under Xvfb/X11 on Linux).

Development builds locate H3 runtimes via Settings first, then `RIFT_FRAME_DEV_RUNTIME`, `workshop/runtimes/`, `workshop/dev-runtime.json`, and `.runtime/` in the repository root. You can also select a custom runtime directory or JSON config (`python`, `comfy`, `birefnet`) under **Settings → H3 Generation → Advanced** without restarting.

To package installers, run `python desktop/package.py runtime`, then `python desktop/package.py desktop --runtime-manifest MANIFEST` (optionally `--matting-tool DIR` and `--cadence-tool DIR`), followed by `npm --prefix desktop run pack`. See [Releasing](../releasing.md) *(zh-CN)* for the full release checklist.

### Null Matte & Beat Cel Host Protocol

Both **SG-02 Null Matte** (`chroma-key-workbench-web`) and **SG-06 Beat Cel** (`beat-cel`) release independently from Studio and are cached locally with strict SHA-256 verification instead of being loaded live from the internet.

- **Exchange format**: Null Matte exchanges PNG-sequence ZIPs (`frames/*.png` + `animation.json`, plus `h3studio.json` from Studio). Beat Cel exchanges `.beatcel` project files carrying the `source` version identifier.
- **Embedded protocols**: Null Matte uses `h3studio.matting/1` under `#host=h3studio` (`hello` → `load{job_id,label,zip}` → `result{job_id,zip,recipe,tool}` / `cancel`); Beat Cel uses `h3studio.cadence/1` with an additional preview `rate`. Desktop windows communicate over preload-injected `window.h3studioHost`.
- **Distribution & isolation**: Studio checks `studio-manifest.json` at most every 6 hours, validates protocol compatibility and SHA-256, and unpacks into `<home>/tools/<tool>/<version>/`. Each tool runs inside an isolated sandboxed Electron window and session partition served over `h3tool://<tool>/`, with external links sent to the OS browser, all permissions denied, and zero access to `window.studio`.

### Windows Hardware Verification Checklist

Automated Windows CI covers unit tests, CPU runtime startup, NSIS installation, and desktop E2E flows. Before declaring Windows GPU verified on physical NVIDIA hardware:

- Import the matching CUDA runtime pack via offline manifest and point to an existing local weights directory in place.
- Generate and process 8-direction walks, two idles, and a short dance end-to-end (H3 → ToonOut → pixel export) and inspect lossless WebPs frame by frame.
- Close Studio while idle, during active H3 inference, and with native ComfyUI open to verify only session-owned processes exit and queued/finished work persists across restarts.
