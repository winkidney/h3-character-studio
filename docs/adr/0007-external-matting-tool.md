---
status: accepted
---

# 抠图工坊独立发版，Studio 内嵌打开并自动更新

ToonOut 需要 H3 运行环境和 GPU，对纯色底的原片又不一定比手动取色好。抠图工坊（chroma-key-workbench-web）已经是独立的网页工具，所以 Studio 不再复制它的抠图逻辑，而是把它当作独立版本的外部工具：工坊改进后发布到网站，Studio 不需要重新打包。

**交换格式**：双方都用工坊已有的 PNG 序列 ZIP，即 `frames/*.png` 加 `animation.json`（`version:1,size,loop,frames[{path,duration_ms}]`）。Studio 导出的 ZIP 另附 `h3studio.json`，记录来源原片和每帧哈希。毫秒时长按累计时间取整，总时长不漂移。任何能读写这个格式的工具都能用文件往返；导入时帧数、尺寸必须和原片一致且确实含透明像素，结果成为同一原片的新版本（`provider: external-matte`、`derived_from`、`tool`），沿用方向、时序、循环和动作。

**内嵌协议 `h3studio.matting/1`**：工坊在 `#host=h3studio` 下启用。工坊发 `hello`，Studio 发 `load{job_id,label,zip}`，工坊回 `result{job_id,zip,recipe,tool}` 或 `cancel`。传的是同一种 ZIP，所以内嵌和文件往返共用一条导入路径。桌面窗口通过 preload 注入的 `window.h3studioHost` 通信；网页嵌入时工坊改用 `postMessage`，结果只发回送来原帧的来源。导入记录的工具名和版本取自 Studio 已校验的工具清单，不信页面自报。

**分发与更新**：工坊的 `pnpm build:studio` 生成 `matting-web-<版本>.zip`（不含网站示例，约 400 KB）和 `studio-manifest.json`（版本、协议、大小、SHA-256），随网站发布到 `https://slassgear.com/apps/matting/`。Studio 打开工坊前，若距上次检查超过 6 小时，就读一次清单；版本更新、协议兼容、哈希一致才解压到 `<home>/tools/matting/<版本>/`，`tool.json` 最后写入，缺它的目录不会被使用。检查失败不影响打开已校验的副本。候选来源还有安装包内置的一份和离线包的 `matting/` 目录，都按同样规则校验。协议升级时，旧 Studio 拒绝新清单并继续用已安装的版本。请求只带通用的 User-Agent，不带用户或项目信息。

**隔离**：工坊在独立的 sandbox 窗口和独立会话分区中运行，地址是特权协议 `h3tool://matting/`（支持 fetch、模块 Worker 和 WASM），只服务当前版本目录内的文件。窗口不能跳出该协议，外部链接交给系统浏览器，权限请求一律拒绝。工坊页面看不到 Studio 的 `window.studio` 接口。

**第二个工具**：像素动画节拍台（SG-06，beat-cel）用同一套清单、校验、更新和隔离规则，目录和网址里的 `matting` 换成 `cadence`，协议是 `h3studio.cadence/1`：`load` 多带一个预览用的 `rate`，来回传的都是 `.beatcel` 工程，里面的 `source` 字段原样带回，用来认出所属的加工版本。

不选的方案：把工坊源码并入 Studio（两边会各自演化、重复测试）；直接加载线上网页（离线不可用，也无法固定版本和校验内容）。
