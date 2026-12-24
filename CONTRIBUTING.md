# 参与开发

构建与测试命令见 [AGENTS.md](AGENTS.md)。

## 许可边界

主程序采用 [FSL-1.1-MIT](LICENSE)，ComfyUI 是 GPL-3.0，两者不能在同一个进程里运行：

- 在 ComfyUI 进程里运行的代码只放 `comfyui-rift-frame/`（MIT），不引用 `rift_frame`；
- `src/rift_frame/` 不导入 ComfyUI 的模块，也不导入 PyAV，读视频用 `ffprobe` 和 `ffmpeg` 程序；
- 两边只通过本机 HTTP 和运行目录里的文件交换数据。

`tests/test_comfy_plugin.py` 检查这几条。新增或升级第三方组件时，同一个 PR 更新 [THIRD_PARTY.md](THIRD_PARTY.md)。

## 桌面版与命令行功能对齐

这是项目要求：桌面版能做的事，`rift-frame` 命令也能做，反之亦然。改动一项能力时，在同一个 PR 里改完：

1. worker 的方法（`src/rift_frame/studio/worker.py`）；
2. 桌面界面；
3. 命令（`src/rift_frame/studio/cli/`）；
4. `src/rift_frame/studio/cli_parity.py` 里的对应关系，包括新增的每个参数；
5. `skills/rift-frame/references/cli.md` 的命令表；流程或规则变了，再改同目录的 `SKILL.md`。

确实只对窗口有意义的（文件选择框、主题、未保存提示等），在 `cli_parity.py` 里登记为 `GuiOnly` 并写明原因。

检查靠测试，不靠记忆：

- `tests/test_cli_parity.py`：worker 方法、Electron 通道、命令和参数都已登记且真实存在，每条命令都有说明和能解析的示例；
- `tests/test_skill.py`：每条命令都在 Skill 的命令表里，Skill 里写的命令和选项真实存在；
- 从源码运行时 worker 拒绝未登记的参数，所以桌面端测试会在界面多发一个参数时失败。正式版不做这项检查；
- `tests/fixtures/workspace-cases.json`：草稿规则（选哪个版本、新建和删除动作等）在界面用 TypeScript、在命令行用 Python 各写了一份，两边跑同一组用例。改规则时先改用例。
