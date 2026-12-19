# 第三方与来源

Electron 和前端依赖的版本锁在 `desktop/package-lock.json`。按需运行包分发固定的 ComfyUI 和 BiRefNet 源码及锁定的 Python 依赖，不含模型权重。桌面像素加工抽取清单位于 `src/h3_character_studio/data/desktop-pixel-source.json`，记录 Asset Workbench 提交以及抽取前后的摘要，保留 MIT 许可。

桌面使用官方 shadcn/ui Radix Nova 源码，保留[上游 MIT 许可](third_party/shadcn-ui-LICENSE)。各元件的来源与 registry 摘要记录于 `desktop/ui/components/ui/UPSTREAM.json`，本地调整包括导入路径、Lucide 图标和 Studio 的主题样式。

Studio Han 是 [Noto Sans CJK SC](https://github.com/notofonts/noto-cjk) 2.004 的重命名子集，使用 Fedora `google-noto-sans-cjk-vf-fonts-2.004-10.fc43` 的简中字体；仅保留应用简中界面和内置模板用到的字符，作为离线回退。文件 SHA-256 为 `b23ec61ebaf3f99f927a4dc843521dbf97e5aa68908b98d5657c6b6553c4648b`，保留 [SIL OFL 1.1](third_party/studio-han-OFL)。

本项目独立代码与文档使用 MIT。保留 AssetWorkbench 仓库原有 [MIT 许可](third_party/asset-workbench-LICENSE)，并在 SOURCE.json 记录抽取时的提交、工作区状态和文件摘要。AssetWorkbench 抽取时存在未提交修改，因此提交号不是全部来源的证明，文件摘要才标明本次使用的实际字节。

- ComfyUI 固定提交 `a8686f2b33fc540f137df50c0f0719953830a5e7`，独立下载至运行环境，保留上游 [LICENSE](https://github.com/Comfy-Org/ComfyUI/blob/a8686f2b33fc540f137df50c0f0719953830a5e7/LICENSE)。
- BiRefNet Comfy 节点固定提交 `5443a2aa16cfbd98bb2f7dcc8bdcb70439e08529`，安装时保留[上游仓库](https://github.com/lldacing/ComfyUI_BiRefNet_ll)的许可文件。
- tela 固定于 [sfumato-ai/tela](https://github.com/sfumato-ai/tela) 的发布版本，压缩包大小与 SHA-256 记录在 `src/h3_character_studio/data/tela.lock.json`，采用 [BUSL-1.1](https://github.com/sfumato-ai/tela/blob/main/LICENSE)（附带 LGPL-2.1 的 FFmpeg 库）。Studio 不内置 tela，选用该引擎时单独下载或随离线包导入；使用条件读取上游许可。
- FFmpeg 固定于 [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds) 的 LGPL 构建（`n8.1.4-18-g22b33bc196`，Windows 为 shared 版，Linux 为静态版），供 tela 读取图片，采用 [LGPL-2.1-or-later](https://ffmpeg.org/legal.html)。压缩包原样转存在本项目的 GitHub Release，大小与 SHA-256 记录在 `tela.lock.json`，包内附许可文本；对应源码为 [FFmpeg](https://git.ffmpeg.org/ffmpeg.git) 的 `n8.1.4-18-g22b33bc196` 与 BtbN 的构建脚本。
- H3 三份权重固定于 `Comfy-Org/MiniMax-H3`，使用 [MiniMax H3 社区许可](https://huggingface.co/Comfy-Org/MiniMax-H3)。本项目的 MIT 许可不覆盖这些权重；具体使用和再分发条件读取上游协议。
- 参考动作的两组可选权重固定在 `src/h3_character_studio/data/reference-models.lock.json`。安装包不含这些权重，可在设置里按需下载；0.6.1 起的离线包在 `models/` 下附带这两组权重，导入时选「原地使用」即可识别：SDPose 全身关键点和 RT-DETR v4 来自 `Comfy-Org/SDPose`，分别标注 [MIT](https://huggingface.co/Comfy-Org/SDPose) 和 Apache-2.0；FunControlNet 补丁与 ref2v turbo LoRA 来自 `Comfy-Org/MiniMax-H3`，使用 MiniMax H3 社区许可；Singularity Ref2VA 来自 [WarmBloodAban/Minimax-h3_Singularity](https://huggingface.co/WarmBloodAban/Minimax-h3_Singularity)，固定版本的模型页标注 Apache-2.0、基于 MiniMax-H3（2026-12-18 核对），使用条件以该模型页为准。参考动作的骨骼读取、修正、套用和绘制代码移植自 AssetWorkbench 的 `animation/motion*.py`，沿用其 MIT 许可。
- ToonOut 固定于 `joelseytre/toonout`，模型页标注 [MIT](https://huggingface.co/joelseytre/toonout)。文件路径、版本、大小与 SHA-256 随包保存。
- 几何向量、光流传播与法线编码函数来自用户本地 hd-2d-godot 角色制作工具。游戏场景、原角色图片和 SpriteLamp 移植 shader 未打包。新工具使用外部形体 YAML，未复制银饰少女专用的坐标和衣色分类。

模型页与许可链接于 2026-10-13 核对。安装包不包含模型、ComfyUI 源码、私有游戏或本机绝对路径配置；这些依赖在使用者机器上单独准备，离线包附带的模型权重见上文各条。三套随包角色参考已获作者的再分发授权。原图摘要、裁切关系及配方见 [角色清单](examples/presets/catalog.json)。补做方向图使用外部内置 ImageGen，Studio 桌面包不包含生图客户端。

## Z Labs Pixel 12px 字体

视频示例复用 jibijibi-game 当前可玩界面采用的 `ZLabsPixel_12px_M_CN.ttf`，来自 `Build_20260519`。采用 SIL OFL 1.1；字体原文件、许可正文和固定 SHA256 见 `examples/video/fonts/`。字体没有修改；文字在原生 12px 栅格绘制后，以最近邻整数倍缩放。
