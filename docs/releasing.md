# 发布

代理按本页执行。用户说「发布」就是授权下面全部步骤：GitHub Release、离线包、夸克和百度网盘、官网，不用逐步再问。用户指定了范围（例如只出测试版、先不更新官网）时，以用户说的为准。

**先问用户**：没说发正式版还是 Pre-release；发布说明要宣称没验证过的能力；要重启服务器上的 Caddy；要删除或替换已经公开的文件。

版本号按语义化版本：有新功能升次版本，只修问题升修订号。

## 1. 准备

1. 确认 `main` 是最新的，要发布的 PR 都已合并。从 `git log <上个标签>..origin/main` 整理发布内容。
2. 改过 `src/`、`desktop/` 或锁文件，先在 `main` 上跑过 Python 测试和桌面 e2e。1024×768 也要跑，见[项目笔记](agent-project-notes.md)。
3. 改过 tela 引擎或 H3 流程，先在 NVIDIA 显卡上从应用里完整生成一段，包括 ToonOut。
4. 在 worktree 里从 `origin/main` 建分支 `release/desktop-studio-v<主>.<次>`，执行 `python desktop/release.py bump <版本>`，提交为 `chore(release): <版本>`。

## 2. 构建

1. 用英文写发布说明：先一句话概括，再列用户能感受到的变化，最后写 GPU 运行包要重新下载、权重是否保留。没在真机上验证的能力写明 Beta 和未验证的范围。格式参考上一版。
2. 推送发布分支，再建草稿，目标必须是**完整的提交 SHA**：

   ```bash
   gh release create v<版本> --draft --target "$(git rev-parse HEAD)" --title "Rift Frame <版本>" --notes-file <说明>
   ```

   推送会触发 `desktop.yml`，两个平台各约 25–45 分钟。只有草稿目标等于所构建的提交时才上传资产。补了提交就要用 `gh release edit --target` 更新草稿，再等新的构建。
3. 构建失败先看日志找原因，不要直接重跑。

## 3. 公开

1. 两个平台都成功后核对草稿：3 个安装包、Windows `.blockmap`、两个平台的运行包 JSON 和全部分卷、两份 `SHA256SUMS`。只看文件是否齐全，不用再核对 SHA-256。
2. `tela.lock.json` 的 `rtx20` 指向的 Release 必须已经公开。它的文件不能重新构建或替换，因为校验值写在应用里。升级 tela 时先用 `tela-rtx20.yml` 构建，在新标签下另建一个 Pre-release。
3. `gh release edit v<版本> --draft=false --latest`。Pre-release 改用 `--prerelease --latest=false`，并跳过第 4、5 步。
4. 发布分支开 PR，用 **merge commit** 合回 `main`，让标签留在主线历史里，然后删除远端分支。
5. 在 `main` 上手动运行 `verify-desktop.yml`。它按版本号自动取刚发布的运行包，不用改文件。

## 4. 离线包和网盘

1. 制作 Windows 离线文件夹：

   ```bash
   python desktop/release.py offline --models <上一版离线包>/rift-frame-offline/models --output ~/rift-frame-offline-<版本>-windows
   ```

   脚本下载发布资产，权重用硬链接，不重复占空间，但会完整读一遍权重校验。结尾打印的文件数和字节数用来核对上传。
2. 用本版代码导入一次，确认 JSON 可用、权重齐全。
3. 请夸克助手上传：`magi-dock ask quark "…"`。写明本地路径、文件数、总字节数、相对上一版哪些文件变了（没变的可以在网盘内复制，不用重传），并要求放进长期分享「H3 Character Studio ｜ 持续更新」的子文件夹 `rift-frame-offline-<版本>-windows`，不新建分享，传完核对数量和大小。
4. 请百度助手上传同一个文件夹：`magi-dock ask baidu-netdisk "…"`。要写明的内容和核对方式与夸克相同，长期分享是「Rift Frame ｜ 游戏角色动画工坊 ｜ 持续更新」。权重原样上传，不分卷。
5. 上一版的本地离线包先保留，由用户决定何时删除。

## 5. 官网

在 `slassgear-home` 仓库操作：

1. `content/downloads.json` 的 `h3-character-studio`：改版本、标签、资产名和离线包说明，在说明列表里加一条以 `<版本>：` 开头的中文更新说明。应用的新版本提示会读这一条。
2. `node scripts/build.mjs --refresh`，再运行 `node scripts/site-files.mjs upload`，由服务器直接从 GitHub 下载安装包到本站直链。
3. 先 `git fetch` 并基于最新的 `origin/main` 重建，再提交、推送、运行 `bash scripts/deploy.sh`。其他工具的会话也会改这个站点，用 `magi-dock sessions` 看有没有人正在部署。
4. 核对线上：`latest.json` 是新版本；三个本站直链能下载，大小和 Release 一致。
5. 网盘还没传完时，可以先更新安装包，离线包那一项写明哪个网盘正在上传、暂用联网补齐，传完再改。
6. 两个网盘都核对无误、官网也指向新版后，请两个助手删除旧版的 `rift-frame-offline-<旧版本>-windows` 子文件夹。只删子文件夹，删掉总文件夹会让分享链接失效。助手会在自己的会话里请用户确认，删完要再核对一次新版。

## 6. 收尾

- 清理本次的 worktree 和 `~/agent-tmp` 里自己的文件，`~/agent-tmp/rift-frame/release/` 下的下载缓存也删掉。
- 向用户说明发布了什么、实际验证了什么、哪些没有验证。
- 流程有变化就在同一次发布里更新本页。
