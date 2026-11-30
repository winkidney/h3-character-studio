# H3 Character Studio 桌面版

Windows x64 下载 NSIS 的 `.exe`。Linux x64 下载 AppImage，赋予执行权限再打开。没有 FUSE 时，选择 `.tar.gz`，解压到自己的目录并运行 `h3-character-studio-desktop`。安装包含桌面和本地 CPU 加工环境，打开离线示例不需要账号、另外安装解释器或下载模型。预览版没有 Windows GPU 实测结论。

## 第一次制作

1. 打开 **Open offline sample**，在 **Playback Bench** 播放 Copper Courier。底部可比较原尺寸前景和 128/256 px 成品，显示支点，逐帧或循环。选择 **Sprite export** 可导出透明 PNG、图集、无损 WebP 预览及带精确时序的 JSON。
2. 创建工程时选择空目录。项目的 `studio.sqlite`、`assets/` 与 `runs/` 一起保存。选模板，修改 brief，再 **Save copy** 可另存。**Import PNG** 可离线使用原画，**+ Reference** 添加生成参考。
3. 要从 prompt 生图，打开 **Setup → Sign in with ChatGPT**，完成官方浏览器登录。Studio 使用自己的 Codex 设置目录和随包 CLI，不覆盖现有 `~/.codex`。返回后点 **Check sign-in**。生图需要联网和该账号的 ImageGen 能力。
4. 在 **Direction masters** 确认八个独立透明视角。原图保留，首次确认时规范画布和足底；生成帧不会分别重新对心。**H3 motion** 可以提交单项，也可一次提交八向行走、两种待机和短舞步。后续加工应优先复用生成原帧或已验证的 ToonOut 前景。
5. **Pixel finishing** 接受已抠图的 RGBA 序列，或用现有方向母版保护前景色、对 RGB 序列执行 ToonOut。导入按文件名自然排序，至少两帧，FPS 可替换为逐帧有理数秒。只在需要时显式选连续区间、设每帧时长或输入保留运动的区域。改设置会创建新版本。
6. 高级用户可从 **H3 motion → Advanced** 打开本机原生 ComfyUI，并从 Workflows 选 Studio 导出的副本。原生会话暂停 Studio 派发，原生队列清空后点 **Return to Studio dispatch**。未知自订节点在自有 ComfyUI 环境安装。把自订图和无损 PNG 带回 **Pixel finishing**，Studio 不会执行导入的图或替换默认流程。

## CUDA 与模型

- **Setup → Download runtime** 下载相应平台的运行包。离线安装将同一 Release 的 `h3-runtime-…json` 和全部 `.partNN` 放在同一目录，选 **Import offline manifest**。仅从项目 Release 取运行包，校验和与平台匹配后才启用。NVIDIA 驱动由系统提供，不需要 CUDA Toolkit。
- **Verify detected files** 复用 `~/Models/shared`。也可 **Choose model folder** 指向其他位置。清单路径是 `diffusion_models/`、`text_encoders/`、`vae/` 和 `toonout/toonout.pth`。按大小及 SHA-256 原地校验，不复制，不覆盖。**Download missing** 是手动操作，完整四份约 51.8 GB。
- 任务和失败记录保存在工程。暂停派发不终止当前任务。已知原生任务可查询，未确认的提交不会自动再跑。取消或失败可重试为新版本。CUDA 内存不足时减少 H3 画布、帧数或步数，并在 GPU 空闲时重试。

## 构建与验收

开发需要 Python 3.12、Node 24、uv 0.9.28。在项目目录 `make install`，再 `npm --prefix desktop ci`、`npm --prefix desktop run build`、`npm --prefix desktop start`。Python 验证用 `make test`，桌面验证用 `npm --prefix desktop test`，Linux 无显示环境可加 `xvfb-run -a`。

在目标平台先执行 `python desktop/package.py runtime --output desktop/release --cache BUILD_CACHE`，再执行 `python desktop/package.py desktop --output desktop/resources --cache BUILD_CACHE --runtime-manifest MANIFEST` 和 `npm --prefix desktop run pack`。`MANIFEST` 指前一步生成的平台 JSON，安装包内固定其 SHA-256。运行包构建复用检查过的依赖锁和固定 ComfyUI/BiRefNet 源码。Windows CI 的运行包验证使用 CPU 启动并检查真实节点，不是 CUDA 推理。

发布前核对 [ADR 的验证门槛](adr/0001-desktop-studio.md)、各平台 Release `SHA256SUMS` 及真实样品。样例的设计与 H3 来源见 `examples/desktop/PROVENANCE.json`。输出报告不代表视觉批准，不覆盖其他工程的正式美术资源。
