# H3 Character Studio 桌面版

Windows x64 下载 NSIS 的 `.exe`。Linux x64 下载 AppImage，赋予执行权限再打开。没有 FUSE 时，选择 `.tar.gz`，解压到自己的目录并运行 `h3-character-studio-desktop`。安装包含桌面和本地 CPU 加工环境，打开离线示例不需要账号、另外安装解释器或下载模型。预览版没有 Windows GPU 实测结论。

## 界面设置

在原有的 **Settings / 设置** 中切换明暗主题和 `English` / `简体中文`。切换不重置画布、播放位置或未保存的输入。CUDA 运行包与本地权重也在这个对话框中管理。

## 新建、保存与打开

在首页或 **新建项目** 选择阿澄、DeepSeek 大肥鱼或月饰少女，选择空目录后，一次导入完整人设、八方向原图和动作配方。也可以新建空白工程导入自己的 PNG。原图、`studio.sqlite`、`assets/` 与 `runs/` 一起保存在项目目录。**保存项目** 或 Ctrl+S 提交当前草稿，**打开** 可从最近项目或其他目录进入。**打开离线示例** 仍可在无模型时查看大肥鱼的历史原片和成品。

## 输入、生成和输出

1. **输入**查看或更换人设和方向图。新增 H3 动作用一张方向图设置首帧，按选项复用为末帧，只用全局人设核对身份和服装。标准流程不添加中间参考图。
2. **动作**可新建、复制或移除节点，设置一个或多个方向。共用中文动作描述填在主区，展开 **方向覆盖** 改某一方向的提示词、种子和图片。一次排队当前方向、全部选中方向，或同时排队八向行走和待机。帧数用于 H3，输出帧率只改变播放时长。40 步、采样器、背景、分块、路线等设置默认收起。自动底色优先选不与该方向角色颜色冲突的色键，需要时使用中性灰。直接选了冲突色键并开启自动加工时，入队前会提示更换。**原文直送**不会改写历史提示词，手改背景或参考图时需同步修改文字。
3. 默认对有透明通道的方向原图统一站姿高度与脚底线。该角色所有已设置方向共同约束版式，单方向复跑与同配方的八向批量使用同一版式。在原图文件之外保存实际送入 H3 的画布，默认只缩小和留边。此步骤不调整任何生成帧的大小或位置。
4. **输出**区按动作或方向筛选新旧生成版本，并在同一版本下切换原片与加工结果。可以加载历史配方为一个新节点，或查看实际生成参数。修改草稿不会改写已提交的原片或加工版本。
5. **像素加工**从一个原片选连续帧段。ToonOut、描边恢复、BOX、边缘拟合阈值、裁切、支点、逐帧时长和动作区域在高级区。新 ToonOut 任务仍使用边缘保护与 BOX，已透明 RGBA 默认最近邻。去背质检失败有原始诊断，不自动回退。重新加工不重新生成。
6. **输出节点**选需要的版本，选择 `128×128`、`256×256` 或两种。导出透明 PNG、图集、无损 WebP 和含精确时序的 JSON。在动作的高级区可打开原生 ComfyUI；其自定义图和 PNG 可从加工节点导回，Studio 不执行导入的图或替换默认工作流。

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
