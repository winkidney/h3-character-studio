# 第三方与来源

Rift Frame 在 v0.14.0 之后发布的版本采用 [FSL-1.1-MIT](LICENSE)；v0.12.0–v0.14.0 按随附的 SlassGear Source-Available License，v0.11.0 及更早版本永久保持 MIT。FSL-1.1-MIT 只覆盖 Rift Frame 自己的代码、文档和素材。下面列出的第三方组件、模型权重和单独授权的插件各按自己的许可使用，它们给你的权利不受影响。

## 组件许可一览

| 组件 | 许可 | 在哪里 |
| --- | --- | --- |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI)、comfyui-frontend-package、comfyui-embedded-docs、comfy-aimdo | GPL-3.0 | GPU 运行包 |
| comfy-kitchen / comfyui-workflow-templates / comfy-angle | Apache-2.0 / MIT / BSD-3-Clause | GPU 运行包 |
| [PyAV](https://github.com/PyAV-Org/PyAV)（`av`） | BSD-3-Clause；wheel 内附 FFmpeg 库及 GPL 的 x264、x265 | 只在 GPU 运行包，供 ComfyUI 使用 |
| PyTorch 与 NVIDIA CUDA 库 | BSD-3-Clause；NVIDIA 专有许可 | GPU 运行包 |
| [ComfyUI_BiRefNet_ll](https://github.com/lldacing/ComfyUI_BiRefNet_ll) | MIT | GPU 运行包 |
| [ComfyUI-RiftFrame 插件](comfyui-rift-frame/README.md) | [MIT](comfyui-rift-frame/LICENSE) | 源码仓库、wheel、安装包 |
| [FFmpeg](https://github.com/BtbN/FFmpeg-Builds) LGPL 构建 | LGPL-3.0（上游源码为 LGPL-2.1-or-later） | 按需下载或随离线包 |
| [tela](https://github.com/sfumato-ai/tela) | BUSL-1.1，有收入门槛 | 按需下载或随离线包 |
| MiniMax H3 权重 | [MiniMax H3 社区许可](third_party/minimax-h3-LICENSE)，有地域和收入限制 | 按需下载或随离线包 |
| ToonOut、SDPose / RT-DETR v4 权重 | MIT、MIT / Apache-2.0 | 按需下载或随离线包 |
| Asset Workbench、shadcn/ui 源码 | MIT | 主程序 |
| Electron、React 等前端依赖 | 见 `desktop/package-lock.json`，Electron 和 Chromium 的许可文件在安装目录 | 主程序 |
| Studio Han、Z Labs Pixel 12px 字体 | SIL OFL 1.1 | 主程序、视频示例 |
| SG-02 Null Matte 编译版 | v0.5.1 之后为 FSL-1.1-MIT，v0.5.1 按随附的 SlassGear EULA，v0.5.0 及更早为 MIT；不含源码 | 联网下载、安装包或离线包 |
| SG-06 Beat Cel 编译版 | v0.2.1 起为 SlassGear 闭源许可，v0.2.0 为 MIT；不含源码 | 联网下载、安装包或离线包 |

## 主程序和 GPL 组件的边界

- 主程序不导入 ComfyUI，也不导入 PyAV。它把 ComfyUI 作为独立进程启动，两者只通过 `127.0.0.1` 上的 HTTP 接口和本次运行的输入、输出目录交换数据。
- 在 ComfyUI 进程里运行的代码只有 `comfyui-rift-frame/`。它用 MIT 单独授权，不引用 `rift_frame`；启动时复制到 `custom_nodes/RiftFrame`，ComfyUI 的模块搜索路径里没有主程序。
- 主程序自己读视频时，调用独立的 `ffprobe` 和 `ffmpeg` 程序。
- 固定版本的 ComfyUI 在依赖里要求 `av>=17.0.0`，自己的节点也导入它，所以 `av` 留在 GPU 运行包，没有从锁文件删除。
- ToonOut 抠图进程只加载 MIT 的 BiRefNet 节点，不加载 ComfyUI。
- GPU 运行包和主程序安装包是分开的文件，运行包里的组件各按自己的许可分发。ComfyUI 以源码形式放在运行包的 `sources/`；PyAV 所带 FFmpeg、x264、x265 的源码和构建脚本见 [pyav-ffmpeg](https://github.com/PyAV-Org/pyav-ffmpeg)。

以上边界由 `tests/test_comfy_plugin.py` 检查。

## MiniMax H3 的使用限制

MiniMax H3 is licensed under the MiniMax H3 Community License Agreement, Copyright © 2026 MiniMax. All Rights Reserved.

使用 H3 功能即表示同意[许可全文](third_party/minimax-h3-LICENSE)，包括其中的使用限制（第 V 节）和可接受使用政策（Exhibit A）。这些限制针对 H3 及其输出，与 Rift Frame 自己的 FSL-1.1-MIT 分开适用。以下几条最容易忽略，以原文为准：

- **地域**：许可不覆盖欧盟、英国、韩国和美国。不能在这些地区使用、复制、分发或展示 H3 及其输出（V.4）。
- **收入**：年收入超过 2000 万美元的公司，商用前需向 MiniMax 取得书面授权（IV.1）。
- **输出**：不能用 H3 的输出训练或改进其他 AI 模型（V.3）；公开发布时要明确标注由 AI 生成（Exhibit A 第 12 条）。
- **转交他人**：把权重交给别人时，要附上许可全文和 NOTICE，并让对方同样遵守使用限制（III、V.2）。

离线包根目录附有 `MiniMax-H3-LICENSE.txt` 和 `NOTICE`。用 MiniMax 官方或魔搭的 H3 API 时，另外适用服务商的条款。

## tela 的使用条件

tela 采用 BUSL-1.1，不是开源许可。只有当年收入、累计融资和年度预算中最高的一项（含关联公司）低于 100 万美元时，才能免费用于生产；也不能用它提供与其竞争的托管服务。固定的 v0.5.26 在 2030-12-07 转为 Apache-2.0。超过门槛时请向上游取得授权，或改用 ComfyUI 引擎。以[上游许可](https://github.com/sfumato-ai/tela/blob/main/LICENSE)为准。

## 来源与固定版本

Electron 和前端依赖的版本锁在 `desktop/package-lock.json`。按需运行包分发固定的 ComfyUI 和 BiRefNet 源码及锁定的 Python 依赖，不含模型权重。桌面像素加工抽取清单位于 `src/rift_frame/data/desktop-pixel-source.json`，记录 Asset Workbench 提交以及抽取前后的摘要，保留 MIT 许可。

桌面使用官方 shadcn/ui Radix Nova 源码，保留[上游 MIT 许可](third_party/shadcn-ui-LICENSE)。各元件的来源与 registry 摘要记录于 `desktop/ui/components/ui/UPSTREAM.json`，本地调整包括导入路径、Lucide 图标和 Studio 的主题样式。

Studio Han 是 [Noto Sans CJK SC](https://github.com/notofonts/noto-cjk) 2.004 的重命名子集，使用 Fedora `google-noto-sans-cjk-vf-fonts-2.004-10.fc43` 的简中字体；仅保留应用简中界面和内置模板用到的字符，作为离线回退。文件 SHA-256 为 `b23ec61ebaf3f99f927a4dc843521dbf97e5aa68908b98d5657c6b6553c4648b`，保留 [SIL OFL 1.1](third_party/studio-han-OFL)。

保留 AssetWorkbench 仓库原有 [MIT 许可](third_party/asset-workbench-LICENSE)，并在 SOURCE.json 记录抽取时的提交、工作区状态和文件摘要。AssetWorkbench 抽取时存在未提交修改，因此提交号不是全部来源的证明，文件摘要才标明本次使用的实际字节。

- ComfyUI 固定提交 `a8686f2b33fc540f137df50c0f0719953830a5e7`，独立下载至运行环境，采用 GPL-3.0，保留上游 [LICENSE](https://github.com/Comfy-Org/ComfyUI/blob/a8686f2b33fc540f137df50c0f0719953830a5e7/LICENSE)。
- BiRefNet Comfy 节点固定提交 `5443a2aa16cfbd98bb2f7dcc8bdcb70439e08529`，安装时保留[上游仓库](https://github.com/lldacing/ComfyUI_BiRefNet_ll)的许可文件。
- tela 固定于 [sfumato-ai/tela](https://github.com/sfumato-ai/tela) 的发布版本，压缩包大小与 SHA-256 记录在 `src/rift_frame/data/tela.lock.json`。官方发布包不含 RTX 20 系的代码，这一部分的 tela 库由 SlassGear 用同一版本的未修改源码编译（[工作流](.github/workflows/tela-rtx20.yml)），放在本项目的 GitHub Release，包内附上游许可和构建说明，不是官方构建。两者都采用 [BUSL-1.1](https://github.com/sfumato-ai/tela/blob/main/LICENSE)（附带 LGPL-2.1 的 FFmpeg 库）。Studio 不内置 tela，选用该引擎时单独下载或随离线包导入；使用条件见上文。
- FFmpeg 固定于 [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) 的 LGPL 构建（`n8.1.4-18-g22b33bc196`，Windows 为 shared 版，Linux 为静态版），供 tela 读取图片，也供主程序读取参考视频和 H3 API 返回的视频。构建启用了 version3，未启用 x264 和 x265，按 LGPL-3.0 分发（[上游说明](https://ffmpeg.org/legal.html)）。压缩包原样转存在本项目的 GitHub Release，大小与 SHA-256 记录在 `tela.lock.json`，包内附许可文本；对应源码为 [FFmpeg](https://git.ffmpeg.org/ffmpeg.git) 的 `n8.1.4-18-g22b33bc196` 与 BtbN 的构建脚本。
- H3 三份权重固定于 `Comfy-Org/MiniMax-H3`，使用 [MiniMax H3 社区许可](third_party/minimax-h3-LICENSE)。许可全文取自 [MiniMaxAI/MiniMax-H3](https://huggingface.co/MiniMaxAI/MiniMax-H3)，SHA-256 为 `59b99642b95ea21630e311198ddbfffbfe05aadba0c2f5d884cbdf4efcc90f44`。
- 参考动作的两组可选权重固定在 `src/rift_frame/data/reference-models.lock.json`。安装包不含这些权重，可在设置里按需下载；0.6.1 起的离线包在 `models/` 下附带这两组权重，导入时选「原地使用」即可识别：SDPose 全身关键点和 RT-DETR v4 来自 `Comfy-Org/SDPose`，分别标注 [MIT](https://huggingface.co/Comfy-Org/SDPose) 和 Apache-2.0；FunControlNet 补丁与 ref2v turbo LoRA 来自 `Comfy-Org/MiniMax-H3`，使用 MiniMax H3 社区许可；Singularity Ref2VA 来自 [WarmBloodAban/Minimax-h3_Singularity](https://huggingface.co/WarmBloodAban/Minimax-h3_Singularity)，固定版本的模型页标注 Apache-2.0、基于 MiniMax-H3（2026-12-18 核对），使用条件以该模型页为准。参考动作的骨骼读取、修正、套用和绘制代码移植自 AssetWorkbench 的 `animation/motion*.py`，沿用其 MIT 许可。
- ToonOut 固定于 `joelseytre/toonout`，模型页标注 [MIT](https://huggingface.co/joelseytre/toonout)。ModelScope 上的 [winkidney/toonout](https://modelscope.cn/models/winkidney/toonout) 是本项目的原样转存，附 MIT 许可全文。文件路径、版本、大小与 SHA-256 随包保存。
- 几何向量、光流传播与法线编码函数来自用户本地 hd-2d-godot 角色制作工具。游戏场景、原角色图片和 SpriteLamp 移植 shader 未打包。新工具使用外部形体 YAML，未复制银饰少女专用的坐标和衣色分类。

模型页与许可链接于 2026-10-13 核对，MiniMax H3、tela 和 GPU 运行包组件的许可于 2026-12-24 核对。安装包不包含模型、ComfyUI 源码、私有游戏或本机绝对路径配置；这些依赖在使用者机器上单独准备，离线包附带的模型权重见上文各条。三套随包角色参考已获作者的再分发授权。原图摘要、裁切关系及配方见 [角色清单](examples/presets/catalog.json)。补做方向图使用外部内置 ImageGen，Studio 桌面包不包含生图客户端。

## Z Labs Pixel 12px 字体

视频示例复用 jibijibi-game 当前可玩界面采用的 `ZLabsPixel_12px_M_CN.ttf`，来自 `Build_20260519`。采用 SIL OFL 1.1；字体原文件、许可正文和固定 SHA256 见 `examples/video/fonts/`。字体没有修改；文字在原生 12px 栅格绘制后，以最近邻整数倍缩放。
