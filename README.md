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
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-252A34?style=flat-square&labelColor=14171D" alt="MIT License" /></a>
  <a href="https://slassgear.com"><img src="https://img.shields.io/badge/SlassGear-SG--01-F43F5E?style=flat-square&labelColor=14171D" alt="SlassGear SG-01" /></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-252A34?style=flat-square&labelColor=14171D" alt="Windows and Linux" />
  <img src="https://img.shields.io/badge/Mode-Offline--First-252A34?style=flat-square&labelColor=14171D" alt="Offline-First" />
</p>

<img src="docs/assets/sg-01-3view.png" width="100%" alt="SG-01 Rift Frame Orthogonal Blueprint" />

> *背负八向动捕罗盘与双引擎槽的非标作业机。把角色参考校准为八向走跑、待机与游戏就绪像素序列帧。*
> *A non-standard utility frame with an eight-way motion compass and dual engine bays—calibrating character references into eight-way locomotion, idles, and game-ready pixel sprites.*

</div>

---

**Rift Frame**（原 **H3 Character Studio**）是一款面向独立游戏开发者的**开源、离线优先像素角色动画桌面工坊**，支持 Windows 与 Linux。在无限制作画布上完成角色参考管理、八向走跑与独立动作生成、抠图、真像素采样、色板后处理、逐帧预览与游戏图集导出；同时提供独立 Python CLI（主命令 `rift-frame`，完整保留 `h3-character` 兼容别名）支持批处理与法线／材质蒙版生产流程。

An open-source, offline-first desktop workshop (Windows & Linux) for authoring character references, generating eight-direction walks, runs, and standalone actions, matting, native pixel sampling, palette post-processing, and exporting game-ready sprite sheets and Godot-friendly metadata.

## 核心特性

- **无限制作画布**：从角色参考、八向母版、多动作节点、像素加工、色板后处理到项目导出全流程可视化连线，实时追踪每个分支的版本与任务状态。
- **双本地推理引擎，一套权重**：支持标准 **ComfyUI** 与原生 CUDA **tela**（支持显存／内存上限配置，低至 6 GB 显存可运行），均复用同一套本地权重。
- **内置 ToonOut + SG-02 宿主无缝抠图**：GPU 环境下可自动 ToonOut 去背并做暗边保护修复；也可一键以宿主模式唤起 [**SG-02 Null Matte**](https://github.com/SlassGear/null-matte) 序列帧抠图工坊，手动取色后无缝回传为新版本（无需 GPU）。
- **参考视频动作驱动**：支持从参考视频提取骨骼（SDPose / RT-DETR / FunControlNet）或使用参考视频直驱，并支持半速去拖影。
- **真像素加工与色板后处理**：统一锚点与支点，支持 64×64 / 128×128 / 256×256 输出与原裁切尺寸导出；内置纯 NumPy 色板归并、吸管保留规则与实时前后对比。
- **离线优先与零破坏无损升级**：内置五套可离线体验的角色预设与示例（无需 GPU 即可预览、加工与导出）；从旧版 **H3 Character Studio** 升级时，首次启动自动检测并无损继承原有偏好、约 50 GB 模型目录与已装运行包，离线包导入同时兼容新 `rift-frame-offline-*.json` 与旧 `h3-offline-*.json`。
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
   - **离线包导入（推荐）**：选择离线包内的 `rift-frame-offline-*.json`（同样兼容旧版 `h3-offline-*.json`），支持「复制到模型目录」或「原地使用」。
   - **联网补齐**：在设置内一键续传下载缺失的运行包与模型权重（国内可在高级设置切换 ModelScope 镜像，所有文件均做固定 SHA-256 校验）。
   - **老用户无损升级**：已安装过 H3 Character Studio 的机器启动 Rift Frame 时会自动继承旧配置与 50 GB 权重路径，无需重新下载。
4. **导出游戏资源**：在项目导出卡一键导出透明 PNG 序列、图集 PNG、无损透明动态 WebP、`character.json`、逐段 `metadata.json` 与 `SHA256SUMS.txt`。

详细操作手册见 [桌面版手册](docs/desktop.md) 与 [用户流程说明](docs/desktop-ux.md)。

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

主命令为 `rift-frame`，同时保留 `h3-character` 兼容既有脚本与 Runbook：

```bash
make install
.venv/bin/rift-frame --help
# 兼容别名：.venv/bin/h3-character --help

# 下载固定版本与固定 SHA-256 校验的模型权重（默认目录 ~/Models/shared）
.venv/bin/rift-frame download-models

# 准备独立 CUDA 运行环境并复用已校验权重
.venv/bin/rift-frame prepare-runtime --runtime .runtime --install-gpu

# 构建 wheel 并启动本地推理服务
make wheel
.runtime/venv/bin/python -m pip install --no-deps dist/h3_character_studio-*.whl
.runtime/venv/bin/rift-frame serve --runtime .runtime
```

> 硬件边界说明：完整 H3 权重约 50.92 GB，ToonOut 约 0.89 GB；下载与运行时请额外预留软件、缓存与输出空间。模型推理具有随机性，实际可用性以本机 GPU 与驱动环境为准。

## 文档导航

| 主题 | 文档 |
| :--- | :--- |
| 桌面端使用手册 | [docs/desktop.md](docs/desktop.md) |
| 桌面端交互流程 | [docs/desktop-ux.md](docs/desktop-ux.md) |
| 角色动作与像素验收标准 | [docs/animation-quality.md](docs/animation-quality.md) |
| CLI 全流程 Runbook | [01 安装](docs/runbooks/01-install.md) · [02 角色设计](docs/runbooks/02-character-design.md) · [03 生成与抽帧](docs/runbooks/03-generation.md) · [04 法线与材质](docs/runbooks/04-normals.md) · [05 Godot 导出](docs/runbooks/05-godot-video.md) |
| 项目当前状态与案例记录 | [docs/production-status.md](docs/production-status.md) · [青绿少女实录](docs/jade-traveler-production.md) |
| 第三方许可与来源说明 | [THIRD_PARTY.md](THIRD_PARTY.md) · [SOURCE.json](SOURCE.json) |

## 开源许可

本项目代码与文档采用 [**MIT License**](LICENSE)。ComfyUI、BiRefNet、tela、FFmpeg 及模型权重各自遵循其原始许可协议，详见 [THIRD_PARTY.md](THIRD_PARTY.md)。模型权重不随源码仓库分发。

## More from SlassGear

- **[SG-00 Magi Dock](https://github.com/SlassGear/magi-dock)** — 代理指挥台 · Multi-agent AI coding workbench (`#F59E0B`)
- **[SG-01 Rift Frame](https://github.com/SlassGear/rift-frame)** *(this repo)* — 像素角色工坊 · Pixel character animation workshop (`#F43F5E`)
- **[SG-02 Null Matte](https://github.com/SlassGear/null-matte)** — 序列帧抠图工坊 · Browser-native sprite sheet chroma-key workbench (`#22D3EE`)
- **[SG-03 Tape Deck](https://github.com/SlassGear/tape-deck)** — 本地作曲工坊 · Offline local AI music studio (`#4ADE80`)

<sub>Tool hangar & downloads: <a href="https://slassgear.com">slassgear.com</a> · Made by <b>winkidney</b></sub>
