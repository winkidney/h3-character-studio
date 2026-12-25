<div align="center">

<p>
  <img src="docs/assets/sg-01-logo.svg" width="96" height="96" alt="SG-01 Rift Frame Animated Cartridge" />
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="docs/assets/sg-01-unit-256.png" width="96" height="96" alt="SG-01 Rift Frame Utility Unit" />
</p>

# SG-01 · Rift Frame

<p>
  <strong>Offline-First Pixel Character Animation Workshop</strong><br />
  <sub>SG-01 像素角色工坊 · Formerly <b>H3 Character Studio</b> · Part of the <a href="https://slassgear.com">SlassGear</a> creator suite</sub>
</p>

<p>
  <a href="https://github.com/SlassGear/rift-frame/actions/workflows/ci.yml"><img src="https://github.com/SlassGear/rift-frame/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/SlassGear/rift-frame/releases"><img src="https://img.shields.io/github/v/release/SlassGear/rift-frame?style=flat-square&labelColor=14171D&color=F43F5E" alt="Latest Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-FSL--1.1--MIT-3B82F6?style=flat-square&labelColor=14171D" alt="License: FSL-1.1-MIT" /></a>
  <a href="https://slassgear.com"><img src="https://img.shields.io/badge/SlassGear-SG--01-F43F5E?style=flat-square&labelColor=14171D" alt="SlassGear SG-01" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-252A34?style=flat-square&labelColor=14171D" alt="Windows and Linux" />
  <img src="https://img.shields.io/badge/Mode-Offline--First-252A34?style=flat-square&labelColor=14171D" alt="Offline-First" />
</p>

<p>
  <strong>English</strong> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="#showcase">Showcase</a> ·
  <a href="#key-features">Features</a> ·
  <a href="#quick-start-desktop">Quick Start</a> ·
  <a href="#drive-rift-frame-with-ai-agents">AI Agent Skill</a> ·
  <a href="#cli--development">CLI</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="#license">License</a>
</p>

> *A non-standard utility frame with an eight-way motion compass and dual engine bays—calibrating character references into eight-way locomotion, idles, and game-ready pixel sprites.*

</div>

---

**Rift Frame (`SG-01`)** is an **offline-first pixel character animation desktop workshop** for indie game developers on **Windows and Linux** — **Fair Source (source-available), free for personal and commercial use** (no commercial competing use, paid reselling, or hosted substitutes). Author character references, generate eight-direction walks, runs, and standalone actions, remove backgrounds, sample native pixel art (`64×64` / `128×128` / `256×256` or original HD 2D crop), unify palettes, dial in retro pixel cadence, and export game-ready sprite sheets with Godot-friendly metadata on one infinite production canvas. Everything the desktop app does is also a `rift-frame` CLI command, and the bundled Agent Skill lets [AI agents drive it](#drive-rift-frame-with-ai-agents).

---

## Showcase

### Eight-Direction Locomotion & Live Infinite Canvas

<p align="center">
  <img src="docs/assets/showcase-8dir-walk.webp" width="100%" alt="SG-01 Rift Frame eight-direction walk showcase (Moon Charm Girl)" />
</p>

<p align="center">
  <img src="docs/assets/demo-workflow.webp" width="100%" alt="Rift Frame live workflow: infinite canvas, directional preview, pixel processing, palette and export" />
</p>

### Multi-Character Styles, Resolutions & Retro Pixel Cadence

<p align="center">
  <img src="docs/assets/showcase-characters.webp" width="100%" alt="Multi-character showcase: A-Cheng wave, DeepSeek Whale Girl idle, Gatekeeper 64x64 true pixel, and Gatekeeper HD 2D" />
</p>

<p align="center">
  <img src="docs/assets/showcase-cadence-ab.webp" width="100%" alt="Retro pixel cadence A/B comparison: 24 FPS native vs 8 FPS hold" />
</p>

---

## Key Features

- **Infinite Production Canvas**: Visually connect character references, 8-direction masters, multi-action nodes, pixel processing, palette post-processing, cadence thinning, and project export in one live board—tracking per-branch versions, parameters, and job status at a glance.
- **Dual Local Inference Engines, One Set of Weights**: Run standard **ComfyUI** or native CUDA **tela** (configurable VRAM/RAM caps down to 6 GB VRAM; RTX 20-series in Beta) on the exact same local weights. No NVIDIA GPU? Plug in your own API key to generate via MiniMax Official or ModelScope **External H3 API**.
- **Built-in ToonOut + Seamless SG-02 Host Matting**: Automatically remove backgrounds on NVIDIA GPUs with ToonOut and dark-edge protection/recovery—or launch [**SG-02 Null Matte**](https://github.com/SlassGear/null-matte) in embedded host mode (zero GPU required) to chroma-key solid or semi-transparent VFX frames and send derived versions straight back.
- **Reference-Video Motion Control**: Extract full-body skeletons from reference videos (RT-DETR + SDPose + FunControlNet) or drive actions directly via reference video (`Singularity Ref2VA`), with optional half-speed **De-Smear** for crisp fast swings.
- **True Pixel Sampling, Retro Cadence & Palette Post-Processing**: Shared foot baseline and anchors across all directions; export `64×64`, `128×128`, `256×256`, or pre-pixelized **Original Size (Cropped Region)** for HD 2D games. Thin smooth clips into snappy classic pixel holds non-destructively—or hand-edit frame timing and repair pixels inside embedded [**SG-06 Beat Cel**](https://github.com/SlassGear/beat-cel). Unify character colors with pure-NumPy palette quantization, eyedropper preservation rules, and live before/after diffs.
- **Offline-First & Seamless Migration**: Ships with **five offline character samples** you can preview, process, and export with zero GPU. Upgrading from H3 Character Studio `0.8.0` or earlier automatically renames the old data folder in place—preserving preferences, ~50 GB of model weights, and tela without redownloading (GPU runtime packs are pinned per version and refresh via online download or offline bundle import).
- **Bilingual UI & SlassGear Industrial Dark Theme**: Instant `English` / `简体中文` switching alongside System, Light, Dark, and the optional **SlassGear** theme (`#14171D` charcoal / `#252A34` slate / `#F43F5E` crimson) with live SVG motion VI.

---

## Interface & SlassGear VI

| Infinite Production Canvas (SlassGear Dark · English) | Palette Post-Processing Workbench |
| :---: | :---: |
| <img src="docs/assets/ui-canvas-en.png" alt="Rift Frame SlassGear Dark Canvas (English)" /> | <img src="docs/assets/ui-postprocess-en.png" alt="Rift Frame Palette Post-Processing Dialog (English)" /> |

| About Unit Nameplate (`[SG-01]` Click Trigger) | Live Cartridge Loading Animation (`sg-01-loading.svg`) |
| :---: | :---: |
| <img src="docs/assets/ui-about-nameplate-en.png" alt="SG-01 Rift Frame About Nameplate (English)" /> | <img src="docs/assets/sg-01-loading.svg" width="160" height="160" alt="SG-01 Rift Frame Animated Cartridge Loading" /> |

<details>
<summary><b>SG-01 Rift Frame Orthogonal Blueprint</b></summary>
<p align="center">
  <img src="docs/assets/sg-01-3view.png" width="100%" alt="SG-01 Rift Frame Orthogonal Blueprint" />
</p>
</details>

---

## Quick Start (Desktop)

1. **Download & Install**: Grab the installer for your platform from [GitHub Releases](https://github.com/SlassGear/rift-frame/releases) or [slassgear.com Downloads](https://slassgear.com/downloads/#h3-character-studio):
   - Windows x64: `Rift-Frame-<version>-win-x64.exe`
   - Linux x64: `Rift-Frame-<version>-linux-x64.AppImage` (or `.tar.gz` on environments without FUSE)
2. **Try Offline with Zero GPU**: Open any of the five built-in offline samples (**A-Cheng**, **DeepSeek Whale Girl**, **Moon Charm Girl**, **Dungeon Gatekeeper 64×64**, or **Original Proportions**) from the Home library and follow the top guidance bar to process and export.
3. **Set Up Local Generation (NVIDIA GPU)**: Click the top-bar engine status indicator (`ComfyUI / tela`) to open Settings:
   - **Import Offline Bundle (Recommended)**: Select `rift-frame-offline-*.json` from an offline bundle to **Copy to Model Directory** or **Use in Place**.
   - **Download Online**: One-click resumable download of missing runtime packs and weights (automatically falls back across ModelScope, `hf-mirror`, and Hugging Face; every file is checked against pinned SHA-256 digests).
   - **Upgrading from H3 Character Studio**: Existing data migrates automatically on first launch. On Windows, uninstall the old H3 Character Studio entry from **Settings → Apps** once Rift Frame opens cleanly; see [Desktop Manual — Upgrading](docs/en/desktop.md#upgrading-from-h3-character-studio).
4. **Export Game Assets**: Click **Export** on the Project Export card to output transparent PNG sequences, sprite sheet PNGs, lossless transparent animated WebPs, `character.json`, per-clip `metadata.json`, and `SHA256SUMS.txt`.

Full guides: [Desktop Manual](docs/en/desktop.md) · [Desktop Workflow](docs/en/desktop-ux.md)

---

## Drive Rift Frame with AI Agents

Claude Code, Codex, and other AI coding agents can drive the entire pipeline—from reference PNGs to game-ready sprite sheets—through the `rift-frame` CLI.

1. **Install the CLI**: In the desktop app, open **Settings → General → Command-Line Tool** and click **Install Command**, then open a new terminal. Without the desktop app, install via [uv](#standalone-cli).
2. **Install the Agent Skill** (pick either method):

   ```bash
   npx skills add SlassGear/rift-frame   # Pick your agent interactively
   rift-frame skill install              # Claude Code, Codex, etc. (re-run after upgrading Rift Frame)
   ```

3. **Start a fresh agent session** and describe what you want, for example:
   - *"Open the built-in Moon Charm Girl sample in Rift Frame, unify its palette, and export sprite sheets to `./out`."*
   - *"Create a Rift Frame project from the eight directional PNGs in `refs/` and generate a south-facing walk for me to inspect."*
   - *"Turn the attack frames in `frames/` into 64×64 and 128×128 sprites and export them for Godot."*

> The desktop app and CLI cannot hold the same data directory simultaneously: close the desktop app while an agent runs, then reopen it to inspect the results. Before using the paid External H3 API, uploading public reference images, or downloading large weights, the Skill instructs the agent to ask for your approval first; API keys are entered directly by you in the terminal.

---

## CLI & Development

Requirements: **Python 3.12** and **Node.js 24+**.

### Development & Testing

```bash
# Install Python and Electron desktop dependencies
make bootstrap

# Build frontend and launch desktop app
make dev

# Run Python unit tests
make test PYTHON=.venv/bin/python

# Build frontend and run headless Electron E2E tests (uses Xvfb automatically on Linux)
npm --prefix desktop run build
npm --prefix desktop test
```

### Standalone CLI

The desktop app installs `rift-frame` in one click under **Settings → General → Command-Line Tool**. Without the desktop app, install with [uv](https://docs.astral.sh/uv/) (~180 MB, including built-in samples):

```bash
uv tool install --python 3.12 git+https://github.com/SlassGear/rift-frame
rift-frame --help
```

| Capability | Bundled with Desktop | Installed via `uv` |
| --- | --- | --- |
| Projects, processing, export, External H3 API | ✓ | ✓ |
| Online GPU runtime pack installation | ✓ | Reuses desktop runtime pack, or point locally via `rift-frame setup runtime` |
| OpenCV batch commands (normals, delivery packs) | — | ✓ |

Every desktop feature has a matching CLI command; see the [CLI Reference](docs/en/cli.md).

For standalone file-based batch workflows (normals, materials, self-managed CUDA runtime) from source:

```bash
make install

# Download pinned, SHA-256-verified model weights (default: ~/Models/shared)
.venv/bin/rift-frame download-models

# Prepare an isolated CUDA runtime reusing verified weights
.venv/bin/rift-frame prepare-runtime --runtime .runtime --install-gpu

# Build wheel and launch the local inference service
make wheel
.runtime/venv/bin/python -m pip install --no-deps dist/rift_frame-*.whl
.runtime/venv/bin/rift-frame serve --runtime .runtime
```

> Hardware note: Complete H3 weights require ~50.92 GB and ToonOut ~0.89 GB; reserve extra disk space for the runtime, caches, and rendered outputs. Generative inference is stochastic and actual performance depends on your local GPU and driver environment.

---

## Documentation

| Topic | English | 简体中文 |
| --- | --- | --- |
| Desktop Manual | [docs/en/desktop.md](docs/en/desktop.md) | [docs/desktop.md](docs/desktop.md) |
| Desktop Workflow | [docs/en/desktop-ux.md](docs/en/desktop-ux.md) | [docs/desktop-ux.md](docs/desktop-ux.md) |
| CLI Reference | [docs/en/cli.md](docs/en/cli.md) | [docs/cli.md](docs/cli.md) |
| Animation Quality & Acceptance Criteria | [docs/en/animation-quality.md](docs/en/animation-quality.md) | [docs/animation-quality.md](docs/animation-quality.md) |
| Pixel Character Animation Guide | [docs/en/pixel-animation-guide.md](docs/en/pixel-animation-guide.md) | [docs/pixel-animation-guide.md](docs/pixel-animation-guide.md) |
| CLI Pipeline Runbooks | [01 Install](docs/en/runbooks/01-install.md) · [02 Design](docs/en/runbooks/02-character-design.md) · [03 Generation](docs/en/runbooks/03-generation.md) · [04 Normals](docs/en/runbooks/04-normals.md) · [05 Godot](docs/en/runbooks/05-godot-video.md) · [06 Editing](docs/en/runbooks/06-editing.md) | [01 安装](docs/runbooks/01-install.md) · [02 角色设计](docs/runbooks/02-character-design.md) · [03 生成与抽帧](docs/runbooks/03-generation.md) · [04 法线与材质](docs/runbooks/04-normals.md) · [05 Godot 导出](docs/runbooks/05-godot-video.md) · [06 剪辑](docs/runbooks/06-editing.md) |
| Production Case Study & Notes | — | [生产状态](docs/production-status.md) · [青绿少女实录](docs/jade-traveler-production.md) |
| Third-Party Licenses & Provenance | [THIRD_PARTY.md](THIRD_PARTY.md) · [SOURCE.json](SOURCE.json) | [THIRD_PARTY.md](THIRD_PARTY.md) · [SOURCE.json](SOURCE.json) |

---

## License

Rift Frame is licensed under the **[Functional Source License, Version 1.1, MIT Future License (`FSL-1.1-MIT`)](LICENSE)** (Fair Source / Source-Available):

- **Free for personal & commercial use**: Individuals, indie teams, and studios may use it free of charge and pass on free copies that keep the copyright notice and license.
- **No commercial competing use, paid reselling, or hosted substitutes**: For 2 years from each version's release, you may not sell it, repackage or rebrand it as a competing commercial product, or offer it as a paid hosted service.
- **Converts to MIT after 2 years**: Each version automatically becomes available under the MIT License on the second anniversary of its release.
- **Your outputs**: SlassGear claims no rights or royalties over what you create.
- **Third-party components and models** remain under their own licenses, listed in [THIRD_PARTY.md](THIRD_PARTY.md) (note that tela's free commercial use has a revenue threshold).
- **Earlier versions**: Versions up to `v0.11.0` stay under MIT permanently; `v0.12.0`–`v0.14.0` remain under the SlassGear license shipped with them; versions released after `v0.14.0` use `FSL-1.1-MIT`.
- **ComfyUI plugin**: `comfyui-rift-frame/` remains under [MIT](comfyui-rift-frame/LICENSE).

### MiniMax H3

Motion generation uses MiniMax H3. By using these features you agree to the [MiniMax H3 Community License](third_party/minimax-h3-LICENSE), including its Acceptable Use Policy; these terms govern H3 and its outputs, not Rift Frame's own code:

- **Region**: Not licensed for the United States, the European Union, the United Kingdom, or South Korea. H3 and its outputs may not be used, copied, distributed, or displayed there.
- **Outputs**: May not be used to improve any other AI model, and must be clearly disclosed as machine-generated when published.
- **Revenue**: Products and services earning more than US$20 million a year require prior written authorization from MiniMax.

---

## More from SlassGear

- **[SG-00 Magi Dock](https://github.com/SlassGear/magi-dock)** — Local-first web command dock for Claude Code, Codex & Antigravity CLIs (`#F59E0B`)
- **[SG-01 Rift Frame](https://github.com/SlassGear/rift-frame)** *(this repo)* — Offline-first pixel character animation workshop (`#F43F5E`)
- **[SG-02 Null Matte](https://github.com/SlassGear/null-matte)** — Browser-local sprite sheet chroma-key & alpha-matting workbench (`#22D3EE`)
- **[SG-03 Tape Deck](https://github.com/SlassGear/tape-deck)** — Local-first AI music & SFX workshop powered by ACE-Music (`#4ADE80`)
- **[SG-04 Shot Rail](https://github.com/SlassGear/shot-rail-releases)** — Local AI video director's desk on one timeline (`#A855F7`)
- **[SG-05 The Silent Cartographer](https://github.com/SlassGear/silent-cartographer)** — Local image & style workshop for game and concept art (`#3B82F6`)
- **[SG-06 Beat Cel](https://github.com/SlassGear/beat-cel)** — Browser-local frame timing editor for pixel animation (`#F472B6`)

<sub>Tool hangar & downloads: <a href="https://slassgear.com">slassgear.com</a> · Made by <b>winkidney</b></sub>
