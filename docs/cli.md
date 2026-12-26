# 命令行手册

> 🌐 [English](en/cli.md) | **简体中文**

`rift-frame` 覆盖桌面版的全部能力，两者用同一个 worker、同一个数据目录：命令里建的项目在桌面版里能直接打开，反过来也一样。参数以 `rift-frame <命令> --help` 为准，本文只写各命令共同的约定。

## 安装

- **桌面版**：设置 → 常规 → 命令行工具。它使用桌面版自带的 Python，桌面版升级后自动跟随；见[桌面版手册](desktop.md#命令行工具)。
- **uv**：`uv tool install --python 3.12 git+https://github.com/SlassGear/rift-frame`，安装主分支的最新代码；在网址后加 `@<版本标签>` 可固定到某个版本。这种安装不带 GPU 运行包的校验信息，不能在线安装运行包；默认数据目录里已有桌面版装好的运行包时会直接复用，也可以用 `rift-frame setup runtime` 指定本地环境，或使用 H3 API。

桌面版自带的 Python 没有 OpenCV，`normals`、`verify-normals`、`assemble`、`verify` 会报 `cli.package`，需要 uv 安装。

`rift-frame skill install` 把 Agent Skill 装到 `~/.claude/skills` 和 `~/.agents/skills`，`--agent` 只选一处，`--project DIR` 装进某个代码项目。升级后再运行一次即可更新；被改过或来自别处的文件不会覆盖，除非加 `--force`。

## 流程

```bash
rift-frame project new ./hero --name Hero --motions original
rift-frame image import front.png --role direction --direction S --fix
rift-frame action add idle-breathe --name Idle --directions S --seed 7
rift-frame generate Idle                       # 生成并自动抠图、加工
rift-frame clip sheet <版本 id> --out sheet.png  # 逐帧拼图，用来验收
rift-frame export run ./out --zip
```

没有显卡时，用 `rift-frame library list` 看在线案例，`rift-frame library open ID --example` 打开它的示例：成片已经做好，不需要 GPU。第一次需要联网取案例列表和下载示例，之后可以离线打开。用其他工具画好的帧从 `rift-frame source import` 进来。

| 命令组 | 用途 |
| --- | --- |
| `project` `image` `canvas` | 项目、角色描述、参考图、画布位置 |
| `action` `motion` | 动作卡及其提示词；参考视频 |
| `generate` `source` `pixels` | 生成、原片、抠图与加工 |
| `clip` `post` `export` | 拼图验收、统一色板、导出 |
| `queue` `status` | 任务；谁在使用数据目录 |
| `library` | 在线案例库、我的案例、分享项目 |
| `setup` `engine` `native` `matting` `update` | 运行包与权重、生成引擎、ComfyUI、抠图工坊、检查新版 |
| `skill` | 给 AI 代理用的 Skill |

不经过项目、直接处理文件的旧命令（`extract`、`normals`、`postprocess` 等）见 [Runbook](runbooks/01-install.md)。

## 约定

- **输出**：stdout 只有一个 JSON 文档，文件路径都是绝对路径。进度逐行写到 stderr，每行一个 JSON。
- **退出码**：0 成功，2 失败，130 被中止。失败时 stderr 最后一行是 `{"status": "error", "error", "key", "values"}`，`key` 不随语言变化。参数写错时由命令行解析器直接打印用法，退出码也是 2。任务执行失败时，stdout 仍给出各任务结果，`status` 为 `failed`。
- **指代**：动作、原片、完成版、图片和任务可以写完整 id、id 开头几位或完整名称。重名时报错并列出候选。
- **项目**：默认是最近打开的项目，`--project DIR` 指定另一个，并让它成为最近项目。
- **确认**：桌面版会再次询问的操作和大文件下载需要 `--yes`。
- **中止**：Ctrl+C 或 SIGTERM 取消这条命令自己排入的任务，其他任务保留；下载到一半的文件保留，下次续传。

## 任务与等待

角色明显矮于画布通常高度时，`image import` 和 `image set-master` 会停下，要求用 `--fit canvas`（适应画布）或 `--fit original`（保持原尺寸）说明用户的选择；`image check` 给出高度和两种首帧预览，`image fit S --to canvas` 可随时改选。

更换或删除参考图后，输出里的 `old_references` 列出仍在使用旧图的动作、等待中的任务和模板角色，以及各自的处理命令。

`queue delete` 和 `project delete` 永久删除记录和文件；不带 `--yes` 时只列出将删除的数量和空间。

`generate`、`pixels run`、`queue retry` 默认等到任务结束，并且只运行自己排入的任务，不会顺带运行以前留在队列里的任务。`--no-wait` 只排队，之后用 `rift-frame queue run` 运行项目里全部等待中的任务，或打开桌面版运行。

`generate` 先等 H3 就绪。缺运行包、权重或 API key 时直接报出缺什么，不留下任务。

## 与桌面版互斥

同一数据目录同时只能由桌面版或一条命令使用。被占用时命令等 3 秒，仍占用就报错并写明占用者：

- `startup.busyGui`：桌面版开着，关闭后重试；
- `startup.busyCli`：另一条命令在运行，等它结束或中止它。

`rift-frame status` 不受影响，长任务期间用它查看进度。0.10.0 及更早的桌面版不会登记占用，命令发现不了它们，请先升级桌面版。占用按数据目录计算，不要用两个 `--home` 打开同一个项目文件夹。

默认数据目录与桌面版相同。如果只有旧版 H3 Character Studio 的数据，命令会要求先打开一次桌面版完成搬迁。

## API key

`rift-frame engine api-key <服务>` 从环境变量 `RIFT_FRAME_API_KEY` 或 stdin 读取 key，不接受命令行参数，输出里也不显示。使用 `api` 引擎时每段生成都可能计费；魔搭会公开上传的参考图，需要先用 `rift-frame engine set --publish-pictures` 表示同意。
