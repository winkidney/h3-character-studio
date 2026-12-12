# tela 引擎与 ComfyUI 的 H3 对照

用 [sfumato-ai/tela](https://github.com/sfumato-ai/tela) v0.5.20 官方 Linux 发布包重跑三段已有的 ComfyUI H3 片段，比较效果、时间、显存和内存。权重与 Studio 相同（`minimax_h3_fl2va_pruned_int8_convrot`、`qwen3vl_32b_minimax_h3_int8_convrot`、`minimax_h3_video_vae_int8_convrot`），不加 LoRA，`audio=none`。参考图、提示词、种子、尺寸、帧数、采样器和 simple 日程与原运行一致，由 `examples/tools/tela_compare.py` 从运行目录的 `workflow.api.json` 读出。两种引擎的噪声生成器不同，同一种子不会逐像素相同。

机器：RTX 4070 SUPER 12 GB（桌面常驻约 2.5 GB）、30 GB 内存、驱动 580.178.04。显存峰值是整卡占用减去开跑前的占用；内存是进程峰值 RSS。

## 片段

| 片段 | 模式 | 规格 |
| --- | --- | --- |
| 金毛·打坐 E | 首尾帧 | 768²，56 帧，40 步，res_multistep，种子 41 |
| 月饰少女 | 全局设计图 + 首尾帧 | 768²，56 帧，40 步，种子 43 |
| 大肥鱼·吃白饭 | 全局设计图 + 首尾帧 | 107 帧，12 fps，40 步 |

## 时间与显存

| 片段 | 引擎与设置 | 总时间 | 每步 | 显存峰值 |
| --- | --- | --- | --- | --- |
| 金毛 | ComfyUI（原运行，冷启动） | 297 s | — | — |
| 金毛 | ComfyUI（今日 Studio 队列） | 236 s + 服务启动 10.5 s | 5.21 s | 9.1 GB（含 ToonOut） |
| 金毛 | tela 自动 | 185 s | 3.72 s | 8.7 GB |
| 金毛 | tela 8 GB | 161 s* | 3.68 s | 7.3 GB |
| 金毛 | tela 6 GB | 164 s* | 3.69 s | 5.4 GB |
| 金毛 | tela 8 GB + spark | 142 s* | 3.23 s | 7.3 GB |
| 月饰少女 | ComfyUI（原运行） | 247 s | — | — |
| 月饰少女 | tela 自动 | 196 s | 4.29 s | 8.8 GB |
| 月饰少女 | tela 8 GB + spark | 177 s | 3.81 s | 7.4 GB |
| 大肥鱼 | ComfyUI（原运行） | 499 s | — | — |
| 大肥鱼 | tela 6 GB | 440 s | 10.15 s | 5.5 GB |
| 大肥鱼 | tela 8 GB + spark | 294 s* | 6.89 s | 7.4 GB |

\* 命中 tela 的提示词缓存，编码约 0.6 s；冷编码约 13 s。总时间含 tela 加载约 9 s。

- 自动、8 GB、6 GB 三种上限输出逐像素相同，每步时间几乎不变：上限只改变常驻显存的 DiT 块数（19/15/10 of 50），其余块从内存流式读取。8 GB 显卡选 6 GB 上限即可，留出桌面占用。
- 56 帧片段单次生成快 1.27–1.34 倍；spark 每步再快 11–13%，合计 1.4–1.5 倍。107 帧片段不开 spark 只快 1.13 倍；注意力在长片段中占主导，spark 每步快 32%，合计约 1.7 倍。
- 主机内存见下节。

## 8 GB 显卡与主机内存

用另一进程占住 4091 MiB 显存，使 12 GB 卡只剩 8 GB 卡的 8191 MiB，其中桌面还占 2.5 GB。同一个金毛任务走完整 Studio 队列（生成、ToonOut、像素加工）：

| 引擎 | H3 | 每步 | 全流程 | 进程树峰值内存 |
| --- | --- | --- | --- | --- |
| ComfyUI | 357 s（+ 服务启动 9.5 s） | 8.29 s（异步卸载权重） | 像素加工停在边缘确认 | 4.8 GB |
| tela 自动上限 | 176 s | 3.7 s | 265 s，精灵完整 | 18.4 GB |

- 8 GB 显存下 tela 的 H3 约快 2 倍，ComfyUI 比 12 GB 时慢 51%。tela 自身显存约 4.7 GB，ToonOut 也能完成。
- tela 内存几乎都是匿名内存（RssAnon 18.0 GB，文件映射 0.3 GB）：它把 DiT 权重放进自己的主机堆。ComfyUI 通过可回收的页缓存读权重，进程只占 4.8 GB。
- tela 按物理内存选择策略。用 `H3_HOST_RAM_MB=16384` 模拟 16 GB 内存的机器（同时只剩 8 GB 显存）：匿名内存降到 7.3 GB，耗时 223 s，仍比 ComfyUI 的 357 s 快；输出与 12 GB 卡、30 GB 内存时逐像素相同。
- 在 12 GB 卡上限定主机内存（tela 的 `H3_HOST_RAM_MB`）：16 GB 时匿名内存 13.0 GB、166 s；12 GB 时 7.6 GB、205 s；8 GB 时 5.4 GB、207 s；6 GB 时 5.3 GB、207 s（ComfyUI 236 s）。输出都与不限定时逐像素相同。约 5.3 GB 是下限，所以设置只提供 16 GB 和 8 GB 两档，另有不限制。默认 8 GB：输出不变，内存与 ComfyUI 相当，所有实测场景仍快于 ComfyUI；16 GB 再快约 20%。
- 三段都按「只剩 8 GB 显存 + 内存上限 8 GB」走完整 Studio 队列，生成与像素加工均完成：

  | 片段 | H3 | 全流程 | 进程树峰值内存 |
  | --- | --- | --- | --- |
  | 金毛 56 帧 | 226 s | 313 s | 7.5 GB |
  | 月饰少女 56 帧 | 230 s | 343 s | 7.6 GB |
  | 大肥鱼 107 帧 | 358 s（每步 8.56 s） | 414 s | 7.7 GB |

  进程树含 Studio 和 ToonOut；tela 渲染本身约 5.4 GB。ComfyUI 在 12 GB 卡上的原运行为 297 s、247 s、499 s，只剩 8 GB 显存时金毛为 357 s。
- 12 GB 卡上走金毛全流程：默认（内存上限 8 GB）H3 212 s、全流程 299 s、进程树峰值内存 5.7 GB；16 GB 时 173 s、13.3 GB；不限制时 176 s、18.4 GB。ComfyUI 为 236 s、4.8 GB。
- 整机内存限制：用 `systemd-run --user --scope -p MemoryMax=… -p MemorySwapMax=0` 把 Studio、引擎和 ToonOut 放进同一个 cgroup，页缓存也计入上限，模拟小内存机器。金毛全流程，tela 用内存上限 8 GB：

  | 整机内存 | ComfyUI H3 | tela H3 |
  | --- | --- | --- |
  | 12 GB | 306 s（每步 6.97 s） | 210 s，全流程 297 s |
  | 8 GB | 300 s（每步 6.87 s） | 213 s，全流程 299 s |

  ComfyUI 的进程只占 4.7 GB，但依赖页缓存读权重；页缓存受限后每步从 5.21 s 慢到约 6.9 s。两种引擎在 8 GB 整机内存下都能完成，tela 仍快约 1.4 倍。
- 结论：显存需求显著降低，8 GB 显卡上 tela 更快。主机内存默认比 ComfyUI 高；内存上限 8 GB 时 tela 渲染约 5.4 GB，与 ComfyUI 进程的 4.8 GB 相当，速度比不限定慢约 20%，仍快于 ComfyUI。

## 效果

- 三段的动作、角色身份、像素描边、配色和纯色背景与 ComfyUI 原片一致：金毛都在坐下、呼吸后起身，月饰少女都在原地踏步，大肥鱼都在端碗吃饭。逐帧平均变化量（ComfyUI / tela / tela spark）：金毛 6.19 / 5.02 / 5.06，月饰少女 3.52 / 3.48 / 3.32，大肥鱼 1.78 / 2.22 / 2.05；首尾帧差相近。
- 768² 局部放大后，毛发、项圈和描边的细节水平相当。
- spark 输出与非 spark 接近，三段动作一致，个别帧的尾巴姿态、发丝和表情时机不同；默认关闭，在设置中作为加速选项。

## 姿势引导

金毛任务加一张姿势引导：ComfyUI 原片第 11 帧（坐姿抬起前爪）放在第 40 帧。两种引擎都在第 40 帧做出抬爪坐姿，之后提前起身；第 40 帧与引导图的平均差 ComfyUI 4.3、tela 4.45，无引导时为 18.9 和 23.8。H3 耗时 ComfyUI 254 s、tela 205 s。

## Studio 全流程

同一个金毛任务分别用两种引擎跑完整个 Studio 队列（生成、ToonOut、像素加工），见 `~/h3-tela-lab/scripts/studio_e2e.py`：

- tela：引擎就绪 0.5 s（加载探测），H3 176 s，像素加工 90 s，128/256 px 精灵帧完整、透明边缘干净。来源记录引擎和版本，任务目录保留 `tela-request.json` 与等价的 `workflow.api.json`。
- ComfyUI：服务启动 10.5 s，H3 236 s；像素加工在边缘检查处要求人工确认（`Ambiguous edge requires review`），这是该次原片的结果，与引擎接入无关。

## 离线包

- 只含 tela 的离线包与「运行包 + tela」离线包都用 `desktop/package.py offline-bundle --tela-archive` 制作，审阅时分别列出运行包和 tela。
- 「运行包（v0.3.0 发布件）+ tela」包导入空的 Studio 数据目录用时 32 s，随后以发布版方式（固定运行包清单 SHA-256、不用源码运行环境）启动，选 tela 跑完金毛全流程：H3 169 s，像素加工完成。

## 未验证

- Windows 版 tela（`bin/tela.dll`）只按压缩包目录核对了加载路径，未在 Windows 真机运行。
- 没有实体 8 GB 显卡，8 GB 结论来自占用显存后的 12 GB 卡；16 GB 内存同样是模拟。
