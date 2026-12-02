# H3 Character Studio 桌面版

Windows x64 下载 NSIS 的 `.exe`。Linux x64 下载 AppImage，赋予执行权限再打开。没有 FUSE 时，选择 `.tar.gz`，解压到自己的目录并运行 `h3-character-studio-desktop`。安装包含桌面和本地 CPU 加工环境，打开离线示例不需要账号、另外安装解释器或下载模型。预览版没有 Windows GPU 实测结论。

## 界面设置

在原有的 **Settings / 设置** 中切换明暗主题和 `English` / `简体中文`。切换不重置画布、播放位置或未保存的输入。CUDA 运行包与本地权重也在这个对话框中管理。

## 新建、保存与打开

在首页或 **新建项目** 选择阿澄、DeepSeek 大肥鱼或月饰少女，选择空目录后，一次导入完整人设、八方向原图和动作配方。也可以新建空白工程导入自己的 PNG。原图、`studio.sqlite`、`assets/` 与 `runs/` 一起保存在项目目录。**保存项目** 或 Ctrl+S 提交当前草稿，**打开** 可从最近项目或其他目录进入。**打开离线示例** 仍可在无模型时查看大肥鱼的历史原片和成品。

## 输入、生成和输出

1. 在**角色参考**卡查看或更换人设和方向图。一张有效方向图就能开始该方向。H3 使用一张方向图作首帧，可复用为末帧，全局人设只用于核对身份和服装。默认不加中间参考图。
2. 在**动作**卡填写中文动作描述，勾方向并选生成范围。**生成**只出原片，**生成并加工**会带上提交时的动作加工配方。展开方向覆盖、采样或管理区可修改单向提示词、图片与种子，调整 H3 帧数、40 步默认值、分块、背景，或复制动作。色键底与人物颜色冲突时，生成并加工会在入队前提示。**原文直送**保留原提示词，若手改背景，需同步核对文字。
3. 同一角色所有已配置的透明方向图共同约束站姿高度和脚底线。单向复跑沿用同样的版式规则，保存实际送入 H3 的参考画布。默认只缩小或留边，不在生成后缩放、扶正任何一帧。
4. 在**加工**卡先配默认配方，不必等原片。原片就绪后，点**使用这版**再单独选段、裁切或微调；推荐的最新版不会自动替换手选。卡内可点播，从放大预览可逐帧、切尺寸或比较同原片的加工版本。ToonOut 的边缘拟合、描边恢复、BOX、支点与时序设置在高级区，透明 RGBA 默认最近邻。加工失败保留质检诊断，重加工不重跑 H3。
5. 在**项目导出**卡勾选已有加工版，然后选 `128×128`、`256×256` 或两种。输出透明 PNG、图集、无损 WebP 和精确时序 JSON。左侧素材入口和画布工具条都能导入外部 PNG，独立支线可与其他动作一起导出。原生 ComfyUI 仍从设置或动作高级区打开，可把原始图和帧导回，Studio 不执行导入的图。

画布可拖动卡片、缩放、适应全部内容和定位卡片。左右边栏默认是 Mini，可展开和拖宽。顶部的任务计数一直可见，点开右栏能筛项目历史、查看失败原因，定位原片或成品，必要时把冻结配方复制成新动作。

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

Windows 的自动验证范围为 GitHub Actions 单测、离线运行包的 CPU 启动、NSIS 实际安装和桌面操作。验证分支不创建或更新 GitHub Release。安装包可从对应提交通过的工作流运行下载，先核对随包的 `SHA256SUMS-windows.txt`。

- 在实体 Windows NVIDIA 机器上，使用既有驱动。安装后以离线 manifest 导入对应 CUDA 运行包，再选择已有权重目录原地校验，不重新下载四份模型。
- 实际从 Studio 队列生成动作，覆盖八向行走、两种待机和短舞步。检查 H3 原帧到 ToonOut 和像素导出的完整路径，保留无损 WebP 和逐帧数据供视觉复核。
- 分别在空闲、H3 推理中和原生 ComfyUI 开着时关闭 Studio，确认只退出本会话拥有的进程，重开仍保留排队任务和已完成输出。
