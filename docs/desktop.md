# H3 Character Studio 桌面版

Windows x64 下载 NSIS 的 `.exe`。Linux x64 下载 AppImage，赋予执行权限再打开。没有 FUSE 时，选择 `.tar.gz`，解压到自己的目录并运行 `h3-character-studio-desktop`。安装包含桌面和本地 CPU 加工环境，打开离线示例不需要账号、另外安装解释器或下载模型。预览版没有 Windows GPU 实测结论。

## 界面设置

在原有的 **Settings / 设置** 对话框上方切换明暗主题和 `English` / `简体中文`。切换立即生效，保留当前画布、播放位置和未保存的输入。新套用的内置模板采用当前语言，既有项目文字、输入、输出和原生 ComfyUI 不翻写。Codex、运行包与权重配置仍在同一对话框。新图标见 [Copper Courier 图标来源](../desktop/branding/PROVENANCE.md)。

## 第一次制作

1. 打开 **Open offline sample**，在 **Playback Bench** 播放 DeepSeek 大肥鱼的八向行走和八向尾摆待机。底部可比较 H3 去背后的原尺寸前景和 128/256 px 成品，显示支点，逐帧或循环。选择 **Sprite export** 可导出透明 PNG、图集、无损 WebP 预览及带精确时序的 JSON。
2. 创建工程时选择空目录。项目的 `studio.sqlite`、`assets/` 与 `runs/` 一起保存。选模板，修改 brief，再 **Save copy** 可另存。**Import PNG** 可离线使用原画，**+ Reference** 添加生成参考。
3. 要从 prompt 生图，打开 **Settings → Sign in with ChatGPT**，完成官方浏览器登录。Studio 使用自己的 Codex 设置目录和随包 CLI，不覆盖现有 `~/.codex`。返回后点 **Check sign-in**。生图需要联网和该账号的 ImageGen 能力。
4. 在 **Direction masters** 确认八个独立透明视角。原图保留，首次确认时规范画布和足底；生成帧不会分别重新对心。**H3 motion** 可以提交单项，也可一次提交八向行走、两种待机和短舞步。
5. **Pixel finishing** 接受已抠图的 RGBA 序列，或用现有方向母版保护前景色、对 RGB 序列执行 ToonOut。导入按文件名自然排序，至少两帧，FPS 可替换为逐帧有理数秒。只在需要时显式选连续区间、设每帧时长或输入保留运动的区域。改设置会创建新版本。

   新 ToonOut 任务默认开启 **边缘保护 + BOX**。通过整段亮绿／亮洋红验证时，先在原尺寸恢复有神经蒙版支持的近黑描边。其他底色在原去背质检通过后只做 BOX。两种情况都在缩放之后以 128/255 二值化 Alpha。关闭开关回到原来的最近邻。已透明的 RGBA 默认最近邻，也可手动选 BOX。历史任务及随包样例仍使用原配方。

   **高级描边参数** 默认收起，包含 AW 的六项阈值。调整它们会复用来源、蒙版和基础去背回执，不重生成视频。旧任务的蒙版只有在来源和顺序吻合时才复制并记录新摘要。缺少蒙版时只补跑本地 ToonOut。失败不会跳过质检或换用最近邻。预览的同源版本对比会标明实际工艺。

   对 ToonOut 原片，可在 **边缘质检** 中调节 **边缘拟合误差上限**，默认 `0.04`。它只改变已验证绿底或洋红底的颜色拟合误差判断，不改变远边缘距离、色板冲突或残色检查。选好源片，调整后点 **渲染像素版本**，不用再跑 H3。任务队列中的 **重试** 仍使用该任务冻结的设置。
6. 高级用户可从 **H3 motion → Advanced** 打开本机原生 ComfyUI，并从 Workflows 选 Studio 导出的副本。原生会话暂停 Studio 派发，原生队列清空后点 **Return to Studio dispatch**。未知自订节点在自有 ComfyUI 环境安装。把自订图和无损 PNG 带回 **Pixel finishing**，Studio 不会执行导入的图或替换默认流程。

## 从已有动作开始调参

在 **H3 动作 → 已有配方** 选择任务历史或离线示例，点 **载入配方到编辑器**。载入不启动推理。方向参考图和全局人设图都能从项目图库选择，也可以各自导入 PNG。没有手动选择方向图时，用已确认母版的原始上传图，默认不放大。全局人设不会变成时间轴上的姿势，旧配方的中间引导也不会自动加入新任务。

可以更改宽高、帧数、步数、种子和完整提示词。展开 **采样、输出与背景** 还能修改采样器、调度器、去噪强度、背景、VAE 分块与重叠、输出帧率和首尾参考策略。H3 原生推理仍为 24 fps，输出帧率只改变播放速度。**原文直送** 不加 Studio 模板前后缀。

**中文结构化模板** 按实际输入选结构。有全局人设图用 Ref2VA 六段，无全局人设图用 H3 首帧或首尾帧格式。字段名、参考标签和基础模式的固定关键帧对齐行沿用官方写法，动作正文为中文，背景色来自实际运行设置。已有任务仍载入已发送的原文。离线示例为新任务生成中文稿，旧文本留作原动画的制作证据。

修改后可 **添加动作分支** 保存这组设置，或 **排队生成** 创建新任务。关闭自动去背时，可在 **动画预览** 直接播放原片，之后到 **像素加工** 选段和导出。批量入口使用各方向原图和中文模板。若从 **原文直送** 改背景或增减参考图，需同步修改文字或切回模板模式。

## CUDA 与模型

- **Settings → Download runtime** 下载相应平台的运行包。离线安装将同一 Release 的 `h3-runtime-…json` 和全部 `.partNN` 放在同一目录，选 **Import offline manifest**。仅从项目 Release 取运行包，校验和与平台匹配后才启用。NVIDIA 驱动由系统提供，不需要 CUDA Toolkit。
- **Verify detected files** 复用 `~/Models/shared`。也可 **Choose model folder** 指向其他位置。清单路径是 `diffusion_models/`、`text_encoders/`、`vae/` 和 `toonout/toonout.pth`。按大小及 SHA-256 原地校验，不复制，不覆盖。**Download missing** 是手动操作，完整四份约 51.8 GB。
- 任务和失败记录保存在工程。暂停派发不终止当前任务。已知原生任务可查询，未确认的提交不会自动再跑。取消或失败可重试为新版本。CUDA 内存不足时减少 H3 画布、帧数或步数，并在 GPU 空闲时重试。

## 关闭 Studio

空闲时关闭窗口会直接退出。正在生成、处理、下载、导入或导出时，会先询问「继续工作」或「停止并退出」。仅在 Studio 队列等待的任务不触发确认。确认后 Studio 停止派发和本会话启动的服务，保留已完成的产物、排队任务与可续传下载；结果未知的 H3 提交不会自动重送。外部浏览器与另行启动的 ComfyUI 不会关闭。升级前已遗留的旧版 Studio 服务通过验证身份的接口关闭。若旧服务不响应，不猜测或强杀进程，重开后设置中会显示提示。

## 构建与验收

开发需要 Python 3.12、Node 24、uv 0.9.28。在项目目录 `make install`，再 `npm --prefix desktop ci`、`npm --prefix desktop run build`、`npm --prefix desktop start`。Python 验证用 `make test`，桌面验证用 `npm --prefix desktop test`，Linux 无显示环境可加 `xvfb-run -a`。

在目标平台先执行 `python desktop/package.py runtime --output desktop/release --cache BUILD_CACHE`，再执行 `python desktop/package.py desktop --output desktop/resources --cache BUILD_CACHE --runtime-manifest MANIFEST` 和 `npm --prefix desktop run pack`。`MANIFEST` 指前一步生成的平台 JSON，安装包内固定其 SHA-256。运行包构建复用检查过的依赖锁和固定 ComfyUI/BiRefNet 源码。Windows CI 的运行包验证使用 CPU 启动并检查真实节点，不是 CUDA 推理。

发布前核对 [ADR 的验证门槛](adr/0001-desktop-studio.md)、各平台 Release `SHA256SUMS` 及真实样品。大肥鱼的 [制作与质检记录](../examples/authoring/whale-girl/README.md) 说明了母版来源、动作选择和逐帧验证。输出报告不代表视觉批准，不覆盖其他工程的正式美术资源。

### Windows 真机跟进

这一轮 Windows 只在 GitHub Actions 验证单元测试、离线运行包的 CPU 启动，以及 NSIS 实际安装和桌面操作。验证分支不创建或更新 GitHub Release。安装包可从通过的工作流运行下载，先核对随包的 `SHA256SUMS-windows.txt`。

- 在实体 Windows NVIDIA 机器上，使用既有驱动。安装后以离线 manifest 导入对应 CUDA 运行包，再选择已有权重目录原地校验，不重新下载四份模型。
- 实际从 Studio 队列生成动作，覆盖八向行走、两种待机和短舞步。检查 H3 原帧到 ToonOut 和像素导出的完整路径，保留无损 WebP 和逐帧数据供视觉复核。
- 分别在空闲、H3 推理中和原生 ComfyUI 开着时关闭 Studio，确认只退出本会话拥有的进程，重开仍保留排队任务和已完成输出。
