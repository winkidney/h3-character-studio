# DeepSeek 大肥鱼 · 离线示例与质检

桌面端的 **打开离线示例** 会导入八张 128 px 母版与 16 段 H3 去背前景，再用项目的像素流程生成 128/256 px 版本。不需要账号、ComfyUI 或模型。如果打开的是旧版大肥鱼项目，再点一次 **打开离线示例** 即可打开新版。两个版本使用各自的项目 ID，不覆盖旧工程。

![大肥鱼八方向母版](masters.png)

| 方向 | 行走 | 尾摆待机 · 2.4 秒 |
| --- | --- | --- |
| N | [行走](../../desktop/previews/walk-N.webp) | [尾摆](../../desktop/previews/idle-tail-N.webp) |
| NE | [行走](../../desktop/previews/walk-NE.webp) | [尾摆](../../desktop/previews/idle-tail-NE.webp) |
| E | [行走](../../desktop/previews/walk-E.webp) | [尾摆](../../desktop/previews/idle-tail-E.webp) |
| SE | [行走](../../desktop/previews/walk-SE.webp) | [尾摆](../../desktop/previews/idle-tail-SE.webp) |
| S | [行走](../../desktop/previews/walk-S.webp) | [尾摆](../../desktop/previews/idle-tail-S.webp) |
| SW | [行走](../../desktop/previews/walk-SW.webp) | [尾摆](../../desktop/previews/idle-tail-SW.webp) |
| W | [行走](../../desktop/previews/walk-W.webp) | [尾摆](../../desktop/previews/idle-tail-W.webp) |
| NW | [行走](../../desktop/previews/walk-NW.webp) | [尾摆](../../desktop/previews/idle-tail-NW.webp) |

## 视角与步态

原设计的正、背两面与两张前斜母版按字节保留。原项目称为 east / west 的两个前斜视角在这里归入 SE / SW。E、W、NE、NW 是 ImageGen 分别画的四个视角，不用镜像替代。所有母版均以 y=120 为足底线，保持毛发、头饰、服装与尾巴的同一套识别特征。新视角的 [原始转面图](turnaround.png) 和 [提示词](turnaround.prompt.txt) 随制作记录保存。

NE、E、SE、SW、W、NW 使用早期审阅过的生成区间，像素加工只做有限的足底修正，不逐帧重新居中或改横坐标。第三版 N、S 行走不使用这些修正，保留完整生成序列。部分自动色键抠图的边缘没有通过质量门槛，相关候选用中性底重生成。

第三版只替换 N、S 行走。动画以 1254 px 原始像素大图制作起止与引导姿势，S 的开嘴只在输入阶段用内置 ImageGen 改成合嘴，[合嘴原图](cardinal-depth/S-closed-1254.png)只采用修改后的嘴部区域，其余原图像素保留。参照 E、W 的脚接触与对侧手臂前后摆动，正向手臂向镜头摆时更可见，背向则反过来。背向首个候选有裙边随袖口变形，调整参考图与提示词后重新生成才入选。

新版 N、S 各保留 H3 的 22 帧和原始 24 fps，不裁帧、不改时序、不做脸部、手脚、重心或足底修正。处理仅包含 ToonOut 去背、整幅最近邻缩放与导出。质检在前后两个支撑相位分别检查了手臂的前后关系及身体加载和抬升，也查看了 S 全部 22 帧的嘴部。输入与生成细节见[来源记录](cardinal-depth/source-provenance.json)、[合嘴输入提示词](cardinal-depth/S-mouth-edit.prompt.txt)和[H3 提示词](cardinal-depth/H3-prompts.json)。

## 尾摆与验收

待机从每个方向的 H3 前景量测尾鳍横向变化，用主频驱动原母版尾巴区域的一个侧摆周期。正面最大为 ±2 px，其他方向 ±3 px。起始帧就是原母版，头发、脸、衣服、手、腿和鞋袜逐像素不变，不作整体上下移动。256 px 版为 128 px 版的精确两倍最近邻放大。

[选择记录](selection.json) 注明每段采用的批次、原始帧范围与对照姿势。[来源记录](../../desktop/PROVENANCE.json) 保存母版、提示词、H3 图与原始帧的 SHA-256。[离线导出质检](../../desktop/QA.json) 检查实际 PNG、图集、WebP、精确时序、步态接触线与待机不动区域。走路接触线是固定画布内的检查，不等同游戏引擎中的世界坐标脚滑测试。测试与制作复核不替代美术批准。

## 复现

[中文 H3 试跑配方](h3-motion-prompts.zh-CN.json)包含八向行走和八向尾摆待机，使用方向原图和一张全局人设图。N 向行走用纯绿 `#00FF00` 合底，提示词也固定为同一底色。[同参复跑](../../../docs/experiments/2026-12-01-whale-girl-n-walk-ref2va.md#固定绿底复跑)与已获正面反馈的原片逐帧一致。其余 15 个配方的生成底色和提示词统一为洋红 `#FF00FF`，未全部完成视觉验收。历史原片保持原样。

现有试跑母版中，N、S、SE、SW 通过洋红色板预检。NE、E、W、NW 的色板与洋红键色冲突，使用这些母版去背时会被拦截。切换配方不改变母版、去背规则或已有原片的背景记录。

在 **H3 动作 → 已有配方** 选择任意方向的 **行走** 或 **尾摆待机**，点 **载入配方到编辑器**。载入后可换大图、添加一张全局人设图，并直接编辑提示词和采样参数。旧配方的中间引导不会自动加入。点 **排队生成** 才使用已验证的本地 CUDA 运行包与模型开始新版本，不覆盖旧动作或套用旧选段。

Linux 上 N/S 重生成复用了已验证的本地权重。新版离线项目导出 16 段并逐帧检查，只有 N、S 行走的配方和 WebP 摘要变化，其余 14 段保持不变，含旧版 S 尾摆。N/S 配方保留高分辨率起止参考和各自四个生成引导锚点。

也可以在仓库根目录离线重跑导出和检查。输出目录必须是新目录。

```sh
PYTHONPATH=src .venv/bin/python examples/tools/verify_whale_sample.py \
  --sample examples/desktop --output /tmp/h3-whale-verify
```

保留原始 Studio 批次工作目录时，可用 `examples/tools/build_whale_sample.py --help` 从选定帧重新组装示例。发行样例只包含入选前景、母版、必要引导及轻量预览，不包含模型、未选 H3 原帧或临时运行数据。
