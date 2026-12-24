<div align="center">

<p>
  <img src="docs/assets/sg-01-cart-256.png" width="96" height="96" alt="SG-01 Rift Frame Cartridge" />
  &nbsp;&nbsp;&nbsp;
  <img src="docs/assets/sg-01-unit-256.png" width="96" height="96" alt="SG-01 Rift Frame Utility Unit" />
</p>

# SG-01 · Rift Frame

**像素角色工坊 · Offline-First Pixel Character Animation Workshop**
<sub>Formerly <b>H3 Character Studio</b> · Part of the <a href="https://slassgear.com">SlassGear</a> creator suite</sub>

<p>
  <a href="https://github.com/SlassGear/rift-frame/actions/workflows/ci.yml"><img src="https://github.com/SlassGear/rift-frame/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/SlassGear/rift-frame/releases"><img src="https://img.shields.io/github/v/release/SlassGear/rift-frame?style=flat-square&labelColor=14171D&color=F43F5E" alt="Latest Release" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-FSL--1.1--MIT-3B82F6?style=flat-square&labelColor=14171D" alt="License: FSL-1.1-MIT" /></a>
  <a href="https://slassgear.com"><img src="https://img.shields.io/badge/SlassGear-SG--01-F43F5E?style=flat-square&labelColor=14171D" alt="SlassGear SG-01" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-252A34?style=flat-square&labelColor=14171D" alt="Windows and Linux" />
  <img src="https://img.shields.io/badge/Mode-Offline--First-252A34?style=flat-square&labelColor=14171D" alt="Offline-First" />
</p>

<img src="docs/assets/sg-01-3view.png" width="100%" alt="SG-01 Rift Frame Orthogonal Blueprint" />

> *背负八向动捕罗盘与双引擎槽的非标作业机。把角色参考校准为八向走跑、待机与游戏就绪像素序列帧。*
> *A non-standard utility frame with an eight-way motion compass and dual engine bays—calibrating character references into eight-way locomotion, idles, and game-ready pixel sprites.*

</div>

---

**Rift Frame** 是一款面向独立游戏开发者的**离线优先像素角色动画桌面工坊**，支持 Windows 与 Linux，**Fair Source（源码可见）· 免费商用 · 禁止收费倒卖、套壳竞品和收费托管**。在无限制作画布上完成角色参考管理、八向走跑与独立动作生成、抠图、真像素采样、色板后处理、逐帧预览与游戏图集导出；桌面版的全部功能都有对应的 `rift-frame` 命令，并附带 Agent Skill，可以[让 AI 代理代为操作](#让-ai-代理使用-rift-frame)。

A Fair Source (source-available), offline-first desktop workshop (Windows & Linux), free for personal and commercial use with no commercial competing use, paid reselling, or hosted substitutes, for authoring character references, generating eight-direction walks, runs, and standalone actions, matting, native pixel sampling, palette post-processing, and exporting game-ready sprite sheets and Godot-friendly metadata. Everything the app does is also a `rift-frame` command, and the bundled Agent Skill lets [AI agents drive it](#让-ai-代理使用-rift-frame).

## 核心特性

- **无限制作画布**：从角色参考、八向母版、多动作节点、像素加工、色板后处理到项目导出全流程可视化连线，实时追踪每个分支的版本与任务状态。
- **双本地推理引擎，一套权重**：支持标准 **ComfyUI** 与原生 CUDA **tela**（支持显存／内存上限配置，低至 6 GB 显存可运行；RTX 20 系为 Beta），均复用同一套本地权重；没有合适的显卡时，也可以填自己的 key 使用 MiniMax 官方或魔搭的 **H3 API**。
- **内置 ToonOut + SG-02 宿主无缝抠图**：GPU 环境下可自动 ToonOut 去背并做暗边保护修复；也可一键以宿主模式唤起 [**SG-02 Null Matte**](https://github.com/SlassGear/null-matte) 序列帧抠图工坊，手动取色后无缝回传为新版本（无需 GPU）。
- **参考视频动作驱动**：支持从参考视频提取骨骼（SDPose / RT-DETR / FunControlNet）或使用参考视频直驱，并支持半速去拖影。
- **真像素加工与色板后处理**：统一锚点与支点，支持 64×64 / 128×128 / 256×256 输出与原裁切尺寸导出；可选抽帧，以更少的帧做出传统像素动画的停顿感，并可在内嵌的 **SG-06 Beat Cel** 像素动画节拍台里逐帧调整；内置纯 NumPy 色板归并、吸管保留规则与实时前后对比。
- **离线优先**：内置五套可离线体验的角色预设与示例（无需 GPU 即可预览、加工与导出）；从 H3 Character Studio 0.8.0 及更早版本升级时，首次启动把旧的数据文件夹整体搬到 Rift Frame 名下，偏好、约 50 GB 模型权重的目录设置和 tela 都保留，权重无需重新下载；GPU 运行包按版本固定，需要按提示重新下载或导入新版离线包。
- **可选 SlassGear 暗色主题**：默认明暗主题保持不变，设置内可选深炭底 `#14171D` + 板岩面板 `#252A34` + 绯红 `#F43F5E` 的 SlassGear 工业暗色主题。

## 界面预览

| SlassGear 暗色画布 & SG-02 宿主抠图入口 | About 机体铭牌卡（`[SG-01]` 点击呼出） |
| :---: | :---: |
| <img src="docs/assets/ui-canvas-slassgear.png" alt="Rift Frame SlassGear Dark Canvas" /> | <img src="docs/assets/ui-about-nameplate.png" alt="SG-01 Rift Frame About Nameplate" /> |

## 快速上手（桌面版）

1. **下载安装**：前往 [GitHub Releases](https://github.com/SlassGear/rift-frame/releases) 或 [slassgear.com 下载页](https://slassgear.com/downloads/#h3-character-studio) 获取对应平台安装包：
   - Windows x64：`Rift-Frame-<version>-win-x64.exe`
   - Linux x64：`Rift-Frame-<version>-linux-x64.AppImage`（或无 FUSE 环境使用 `.tar.gz`）
2. **零 GPU 体验内置示例**：打开软件后可从首页项目库直接打开内置离线示例（阿澄、DeepSeek 大肥鱼、月饰少女、守门人等），沿画布顶部引导条体验加工与导出。
3. **准备本地生成引擎（NVIDIA GPU）**：点击顶栏引擎状态灯（`ComfyUI / tela`）进入设置：
   - **离线包导入（推荐）**：选择离线包内的 `rift-frame-offline-*.json`，支持「复制到模型目录」或「原地使用」。
   - **联网补齐**：在设置内一键续传下载缺失的运行包与模型权重（模型依次尝试 ModelScope、hf-mirror 和 Hugging Face，运行包先走国内镜像再回到 GitHub，所有文件均做固定 SHA-256 校验）。
   - **从 H3 Character Studio 升级**：首次启动时搬迁旧数据（见上）。Windows 上旧版不会被自动卸载，确认 Rift Frame 能打开后到「设置 → 应用」卸载 H3 Character Studio 即可，详见[桌面版手册](docs/desktop.md#从-h3-character-studio-升级)。
4. **导出游戏资源**：在项目导出卡一键导出透明 PNG 序列、图集 PNG、无损透明动态 WebP、`character.json`、逐段 `metadata.json` 与 `SHA256SUMS.txt`。

详细操作手册见 [桌面版手册](docs/desktop.md) 与 [用户流程说明](docs/desktop-ux.md)。

## 让 AI 代理使用 Rift Frame

Claude Code、Codex 等 AI 代理可以通过 `rift-frame` 命令完成从参考图到图集的全部步骤。

1. **安装命令**：在桌面版的 **设置 → 常规 → 命令行工具** 点 **安装命令**，然后打开新的终端。没有桌面版时用 [uv 安装](#独立-cli-使用)。
2. **安装 Skill**，两种方式任选其一：

   ```bash
   npx skills add SlassGear/rift-frame   # 自选代理
   rift-frame skill install              # Claude Code、Codex 等；Rift Frame 升级后再运行一次即可更新
   ```

3. **新开一个代理会话**，直接说要做什么，例如：
   - 「用 Rift Frame 打开内置示例，统一色板后导出图集到 `./out`。」
   - 「用 `refs/` 里的八张方向图建一个 Rift Frame 项目，先生成南向行走给我看。」
   - 「把 `frames/` 里的攻击动作帧做成 64 和 128 像素的精灵，导出给 Godot 用。」

> 桌面版和命令行不能同时使用同一份数据：代理工作时请先关闭桌面版，完成后再打开就能看到结果。使用 H3 API（可能计费）、公开上传图片或下载模型权重前，Skill 要求代理先征得你的同意；API key 由你自己在终端里填写。

## 命令行（CLI）与开发构建

环境要求：**Python 3.12** 与 **Node.js 24+**。

### 开发与测试

```bash
# 安装 Python 与 Electron 桌面端依赖
make bootstrap

# 构建前端并启动桌面端
make dev

# 运行 Python 单元测试
make test PYTHON=.venv/bin/python

# 运行前端构建与无头 Electron 端到端测试（Linux 自动使用 Xvfb）
npm --prefix desktop run build
npm --prefix desktop test
```

### 独立 CLI 使用

桌面版在 **设置 → 常规 → 命令行工具** 里一键安装 `rift-frame` 命令。没有桌面版时用 [uv](https://docs.astral.sh/uv/) 安装（约 180 MB，含内置示例）：

```bash
uv tool install --python 3.12 git+https://github.com/SlassGear/rift-frame
rift-frame --help
```

| | 桌面版自带 | uv 安装 |
| --- | --- | --- |
| 项目、加工、导出、H3 API | ✓ | ✓ |
| 在线安装 GPU 运行包 | ✓ | 复用桌面版已装好的运行包，或用 `rift-frame setup runtime` 指定本地环境 |
| 法线、交付包等需要 OpenCV 的批处理命令 | — | ✓ |

桌面版的每项功能都有对应命令，用法和约定见 [命令行手册](docs/cli.md)。

不经过项目的批处理流程（法线、材质、自备 CUDA 环境）从源码安装后使用：

```bash
make install

# 下载固定版本与固定 SHA-256 校验的模型权重（默认目录 ~/Models/shared）
.venv/bin/rift-frame download-models

# 准备独立 CUDA 运行环境并复用已校验权重
.venv/bin/rift-frame prepare-runtime --runtime .runtime --install-gpu

# 构建 wheel 并启动本地推理服务
make wheel
.runtime/venv/bin/python -m pip install --no-deps dist/rift_frame-*.whl
.runtime/venv/bin/rift-frame serve --runtime .runtime
```

> 硬件边界说明：完整 H3 权重约 50.92 GB，ToonOut 约 0.89 GB；下载与运行时请额外预留软件、缓存与输出空间。模型推理具有随机性，实际可用性以本机 GPU 与驱动环境为准。

## 文档导航

| 主题 | 文档 |
| :--- | :--- |
| 桌面端使用手册 | [docs/desktop.md](docs/desktop.md) |
| 桌面端交互流程 | [docs/desktop-ux.md](docs/desktop-ux.md) |
| 命令行手册 | [docs/cli.md](docs/cli.md) |
| 角色动作与像素验收标准 | [docs/animation-quality.md](docs/animation-quality.md) |
| CLI 全流程 Runbook | [01 安装](docs/runbooks/01-install.md) · [02 角色设计](docs/runbooks/02-character-design.md) · [03 生成与抽帧](docs/runbooks/03-generation.md) · [04 法线与材质](docs/runbooks/04-normals.md) · [05 Godot 导出](docs/runbooks/05-godot-video.md) |
| 项目当前状态与案例记录 | [docs/production-status.md](docs/production-status.md) · [青绿少女实录](docs/jade-traveler-production.md) |
| 第三方许可与来源说明 | [THIRD_PARTY.md](THIRD_PARTY.md) · [SOURCE.json](SOURCE.json) |

## 许可 / License

**简体中文说明**：本软件采用 **[`FSL-1.1-MIT`](LICENSE)**（功能源许可，2 年后自动转 MIT），以英文许可正文为准。个人、独立团队和公司都可以免费使用，包括商用；保留版权和许可声明即可免费转发。每个版本发布后 2 年内，禁止收费倒卖、套壳竞品和收费托管；满 2 年后该版本自动转为 MIT。SlassGear 对你的产出不主张任何权利；第三方组件和 AI 模型各按 [THIRD_PARTY.md](THIRD_PARTY.md) 所列的原许可。旧版本不变：v0.11.0 及更早版本永久保持 MIT，v0.12.0–v0.14.0 按各自随附的 SlassGear 协议，v0.14.0 之后发布的版本采用 FSL-1.1-MIT。 `comfyui-rift-frame/` 插件仍是 [MIT](comfyui-rift-frame/LICENSE)，tela 的免费商用有收入门槛。

Rift Frame is licensed under the **[Functional Source License, Version 1.1, MIT Future License (`FSL-1.1-MIT`)](LICENSE)** (Fair Source / Source-Available):

- **Free for personal & commercial use**: individuals, indie teams and studios may use it free of charge, and may pass on free copies that keep the copyright notice and the license.
- **No commercial competing use, paid reselling, or hosted substitutes**: for 2 years from each version's release, you may not sell it, repackage or rebrand it as a competing commercial product, or offer it as a paid hosted service.
- **Converts to MIT after 2 years**: each version becomes available under the MIT License on the second anniversary of its release.
- **Your outputs**: SlassGear claims no rights or royalties over what you create.
- **Third-party components and models** stay under their own licenses, listed in [THIRD_PARTY.md](THIRD_PARTY.md).
- **Earlier versions**: versions up to v0.11.0 were released under MIT and stay under MIT permanently; v0.12.0–v0.14.0 remain under the SlassGear license shipped with them; versions released after v0.14.0 use FSL-1.1-MIT.
- **ComfyUI plugin**: `comfyui-rift-frame/` stays under [MIT](comfyui-rift-frame/LICENSE).

### MiniMax H3

Motion generation uses MiniMax H3. By using these features you agree to the [MiniMax H3 Community License](third_party/minimax-h3-LICENSE), including its Acceptable Use Policy; these limits cover H3 and its outputs, not Rift Frame's own code:

- **Region**: not licensed for the United States, the European Union, the United Kingdom or South Korea. H3 and its outputs may not be used, copied, distributed or displayed there.
- **Outputs**: may not be used to improve any other AI model, and must be clearly disclosed as machine-generated when published.
- **Revenue**: products and services earning more than US$20 million a year need prior written authorization from MiniMax.

**MiniMax H3 使用限制**：使用 H3 功能即表示同意 [MiniMax H3 社区许可](third_party/minimax-h3-LICENSE)及其可接受使用政策。H3 未授权在美国、欧盟、英国和韩国使用，其输出也不能在这些地区使用、复制、分发或展示；不得用输出改进其他 AI 模型；公开发布的输出要明确标注由 AI 生成；相关产品或服务年收入超过 2000 万美元须先取得 MiniMax 书面授权。

## More from SlassGear

- **[SG-00 Magi Dock](https://github.com/SlassGear/magi-dock)** — 代理指挥台 · Multi-agent AI coding workbench (`#F59E0B`)
- **[SG-01 Rift Frame](https://github.com/SlassGear/rift-frame)** *(this repo)* — 像素角色工坊 · Pixel character animation workshop (`#F43F5E`)
- **[SG-02 Null Matte](https://github.com/SlassGear/null-matte)** — 序列帧抠图工坊 · Browser-native sprite sheet chroma-key workbench (`#22D3EE`)
- **[SG-03 Tape Deck](https://github.com/SlassGear/tape-deck)** — 本地作曲工坊 · Offline local AI music studio (`#4ADE80`)
- **SG-06 Beat Cel** — 像素动画节拍台 · Browser-native timing editor for pixel animation (`#F472B6`)

<sub>Tool hangar & downloads: <a href="https://slassgear.com">slassgear.com</a> · Made by <b>winkidney</b></sub>
