# 项目专用约束

按任务读取相关小节；文中代码路径相对本项目目录。

## 示例与演示素材

- 示例、演示、宣传图和视频只用用户确认过的那一版成片，用原始尺寸的 PNG 序列。不用像素化后的结果，也不用更早的版本。
- 不确定是哪个文件时先问用户，不要按文件名或修改时间猜。

原因：同一角色常有多轮原片和多个加工尺寸，名字相近；曾三次因用错版本被用户纠正。

## 项目库封面

- 在线示例优先用能清楚看到角色脸部的 `S` 正面循环，其次用同样能看到脸部的 `SE` 或 `SW` 正斜向。没有合适的成片就用正面参考图，仍缺图就不设封面。
- 发布前打开预览确认脸部可见，不用背面素材补位。

## E2E 与截图

- 测试和截图一律无头运行，不在开发者桌面上弹窗。Playwright 浏览器保持默认的 headless，不加 `--headed`。
- Electron 测试用 `npm --prefix desktop test`：`desktop/tests/headless.mjs` 在 Linux 上放进 Xvfb 并删掉 `WAYLAND_DISPLAY`，`desktop/tests/desktop.spec.mjs` 启动时传 `--ozone-platform=x11`。新增的启动或截图脚本照此处理。
- 在 git worktree 里跑桌面测试时，用 `RIFT_FRAME_PYTHON=<主检出>/.venv/bin/python` 指向已有的虚拟环境，worktree 里没有 `.venv`。
- 判断测试通过与否看完整输出和退出码，不要只看 `| tail` 截出的几行。
- 发版构建会在 Windows runner 上跑同一套 e2e，屏幕只有 1024×768，本地 Xvfb 默认是 1600×1000。新加或改动的 e2e 用例发版前在小屏下也跑一遍，命令是在 `desktop/` 下执行 `xvfb-run -a -s "-screen 0 1024x768x24" npx playwright test`（同样要去掉 `WAYLAND_DISPLAY`）。点击前确认目标在可视区内：滚动容器里的大图要先滚进来，卡片要先用「定位卡片」居中。原因：0.5.0 的两次 Windows 构建都只因为点到了可视区外的元素而失败。

原因：开发者常在同一台机器的桌面会话里跑测试。Wayland 会话下只用 `xvfb-run` 不够，Electron 会选 Wayland，在真实屏幕上开窗。

## 打包

桌面包里的 Python 只装 `desktop/locks/cpu.txt`（由 `cpu.in` 编译）。`src/` 中会被 Studio 加载的代码新增第三方 import 时，要么加进 CPU 锁，要么改用已有依赖。原因：PR CI 的 `cpu-package` 不启动打包后的应用，缺依赖只会在发版构建或用户机器上暴露；0.3.0 的第一次构建就因缺 `cv2` 失败。
