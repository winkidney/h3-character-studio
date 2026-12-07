# 鲸鱼娘 N 向行走 · H3 双参考提示词对照

日期为 2026-12-01，任务时间以 Asia/Shanghai 记录。用户在桌面试跑项目运行了 N 向行走。13:51 版本使用中文 Ref2VA 提示词，原片背景取样 56 帧均为绿色，用户反馈「这次这个效果不错喔」。相关决策见 [ADR 0002](../adr/0002-h3-structured-pixel-motion-prompts.md)。

## 过程与对照

当天 11:03、11:14、11:49 有三次中文自由文本灰底试跑，使用种子 `2110213890`，不作为这次同参对照。根据实际 N 向图，将「后侧视角」具体化为正背面，按 Ref2VA 区分两个输入的角色。第一次结构化改写保留了历史提示词的灰底说明，但那次实际前端背景是绿底。第二次改为中文，统一纯绿，缩减否定句，并按落脚和换重描述对侧摆臂及身体起伏。

| 任务 | 实际提示词 | 前端背景 | 原片背景取样 |
| --- | --- | --- | --- |
| 12:32:33 · `r-80014c0063c04bd2abe1cc52c4b85189` | 英文 Ref2VA，文字要求 `#808080` | `#00FF00` | 2 帧绿，54 帧灰 |
| 13:51:32 · `r-cd0729ef53fc459ca78a4f38bd050baf` | 中文 Ref2VA，文字要求 `#00FF00` | `#00FF00` | 56 帧绿 |

两个任务都只提交一次且已完成。核对两份 `workflow.api.json`，移除提示词字段并归一化任务 ID 后完全一致。两份原图、已确认母版和随机种子也相同。语言、背景描述与动作措辞在第二版同时调整，因此对照结果不能区分各项改动对步态的单独影响。

## 实际配方

| 参数 | 两次运行共用值 |
| --- | --- |
| 动作与画布 | 行走 · N，768 × 768 |
| 帧数与时序 | 56 帧，24 fps，播放时长约 2.33 秒 |
| 步数与种子 | 40 步，`2110212803` |
| 采样 | `res_multistep`，`simple`，去噪 1.0 |
| 解码分块 | 空间 256 px，重叠 64 px。时域 64 帧，重叠 8 帧 |
| 参考与关键帧 | `MiniMaxH3ReferenceToVideo` 双参考，同一方向图仅锚定帧索引 0、55，无中间引导 |
| 处理 | 原文直送，方向图不放大，关闭自动去背与像素加工 |

方向参考图 `<Picture 1>` 是小小人间 `art/source/whale-girl-20261021/north-redesign/north-original-v1.png` 的原始 1254 × 1254 正背图。全局人设图 `<Picture 2>` 是该项目 `art/source/whale-girl-20261021/references/reference-02.png` 的 1448 × 1086 设定图，只用于角色与服装。两张源图均与运行目录内留存的字节一致。

已确认的 N 向母版在试跑项目的 `assets/r-01c5e616f2ba495fab89435aa2a67c63/master.png`，与模型实际收到的方向参考图分开存放。

| 输入 | SHA-256 |
| --- | --- |
| 方向参考图 `master.png` | `f81c15aeb927cc73373a80dca06e6da4ed798792ce5c274c824ec67828a5908a` |
| 全局人设图 `identity.png` | `c7b83908212910ba3ed00ce16631bb4b3c8ed665c8698cfc803cb69e166e17a2` |
| 项目已确认 N 向母版，非第三张生成参考 | `3150a85b690efb4e21d9adf11476287638f8e9ed466da055d25bdb2b685ae686` |

运行使用 Linux CUDA、RTX 4070 SUPER、PyTorch `2.14.0+cu130` 和 ComfyUI `0.36.0`，与两次回执指向的同一服务日志核对。Studio 基于 `8de85bf099` 的本地开发构建，包含未提交的动作编辑器。运行包的 ComfyUI 固定版本为 `a8686f2b33fc540f137df50c0f0719953830a5e7`。实际图没有 LoRA 或 ToonOut 节点。模型来自项目固定的 `Comfy-Org/MiniMax-H3` 修订 `7e75982b97cd5a41d2dcfa1904ee88d0686d6fd1`，使用本地已登记权重。

| 图中实际加载的权重 | 固定 SHA-256 |
| --- | --- |
| `minimax_h3_fl2va_pruned_int8_convrot.safetensors` | `e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a` |
| `qwen3vl_32b_minimax_h3_int8_convrot.safetensors` | `bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923` |
| `minimax_h3_video_vae_int8_convrot.safetensors` | `52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e` |

## 产物与验证

两个任务各输出 56 张 768 × 768 原始 PNG。逐帧核对项目记录里的 SHA-256 和时序。逐帧从外圈空白处取 24 点，分别算 RGB 中位数。768 px 画布上取横纵坐标 `3, 12, 384, 755, 764` 的笛卡尔积，去掉中心点。若 G ≥ 200 且 G 比 R、B 都至少高 100 则记为绿，若三通道的最大差不超过 8 则记为灰。该检验能看出背景跳色，不是逐像素纯色或抠图质量验收。

| 取样位置 | 12:32 对照 RGB 中位数 | 13:51 版本 RGB 中位数 |
| --- | --- | --- |
| 首帧 | (0, 255, 0) | (2, 247, 1) |
| 第 29 帧 | (168, 168, 167) | (3, 246, 0) |
| 末帧 | (0, 247, 0) | (3, 246, 0) |

13:51 版本 56 帧的外圈中位数范围为 R 2–3、G 246–247、B 0–1。用户评价只对应这次 N 向原片，未验证 S 向、其他朝向、成品循环接缝或像素导出。

运行证据在本地 `output/whale-girl/motion-editor-test/project/runs/<任务 ID>/`，不随源码提交。目录内的 `job.json` 对应提交回执，`workflow.api.json` 是实际请求，`frozen-request.json` 是冻结配方，`prompt.txt` 是最终提示词，`raw-source/00000.png` 至 `raw-source/00055.png` 是原片。另有 `history.json` 可查 ComfyUI 完成状态。两个任务的提示词和工作流摘要均与回执核对。

| 任务 | 提示词 SHA-256 | 实际图 SHA-256 |
| --- | --- | --- |
| 12:32 | `6a3d5c9f994226c049038b21e3d4907446175cb596214538abfe128baa953047` | `56df495b18edb513161929362518d2ce3a52d6b0ef0ca17dbcee74a9f3aa9146` |
| 13:51 | `267e37f9fc9e4c0fe0dace5eb0db1de1b6a56c4d07c252c05e3a0864ea4f004b` | `1c78390aa8d2c4d7afca73fef691c078833526d1d0aa8e751b0c55456a2920db` |

## 固定绿底复跑

18:45 的复跑任务 `r-3429a8225a7a4085abcbae322d171f1d` 使用上述两张原图、40 步和同一种子，仍关闭自动像素加工。相比 17:53 的洋红任务 `r-73df4dc40064486286c6f495d2bb8b97`，除任务 ID 和上传文件名外，工作流只改了方向图的合底参数和提示词里的背景句。首尾都用同一方向图，文字恢复为「从首帧到末帧，背景始终是均匀的 #00FF00 纯绿。」

复跑只提交一次。56 帧外圈抽样均为绿色，56 张原始 PNG 的 SHA-256 与 13:51 绿底版逐帧一致。工作流的 SHA-256 为 `de4e0ee41622b9be3641f35b617929ea0c85501b38075e41f1acc1a1908f9643`。原片未去背、选段或修正，本地无损 WebP 和取样记录在任务的 `review/` 下。本次未验证其他方向。

## 复现

启动鲸鱼娘试跑项目，在「H3 动作 → 已有配方」选择 13:51 或 18:45 的行走 · N 历史任务，再载入配方。核对两张 PNG、绿底、原文直送和上表参数，再排队。离开原试跑项目也可以按上表手动登记两张源图和母版，并复制以下提示词。两份原始提示词均为 UTF-8，无文件末尾换行。

### 13:51 · 中文优化版

```text
subject_definitions:
<Subject 1> 是 <Picture 1> 中的像素鲸鱼少女。角色比例、正背轮廓和像素画风以 <Picture 1> 为准。<Picture 2> 仅用于核对同一角色的身份和服装细节。
<Picture 1> 是 [Shot 1] 的首帧与末帧参考。

summary:
[keyframe completion + reference generation] <Subject 1> 在固定的正背全身镜头中，以轻松、均匀的步态原地行走，从 <Picture 1> 的姿势自然迈步，并在末步接回同一姿势。

retention_analysis:
<Subject 1> (appears in [Shot 1]): fully_preserved - 保留原有比例、清晰的像素色块和描边、蓝色长发、白色腰后蝴蝶结、服装配色及一条与身体相连的鲸尾。
<Picture 1> ([Shot 1] first and last frames): fully_preserved - 首尾沿用同一个正背姿势、角色尺寸和构图。

detailed_description:
从首帧到末帧，背景始终是均匀的 #00FF00 纯绿。

[Shot 1] 镜头锁定在角色正后方，全身、头饰和尾鳍始终完整入镜，角色在画面中的位置和比例保持稳定。<Subject 1> 背对镜头，连续交替迈出自然的短步。前脚轻触地面并承重，后脚蹬离地面，低抬并贴近地面向前摆过，随后交换支撑脚。髋部在落脚换重时略降，在摆动脚经过支撑脚旁时略升。

双臂由肩部带动，在髋部两侧沿身体的前后方向小幅摆动。右脚前迈时，左手向前，也就是远离镜头，右手稍向后，也就是靠近镜头。左脚前迈时左右交换。双手保持在腰线以下，靠近镜头的手在髋侧更容易看见。

鲸尾随换重稍晚一点轻摆，尾鳍留在画面右侧，与脚踝保持间隙。最后一步完成换重后，角色自然回到 <Picture 1> 的姿势，与开头衔接。

overall_soundscape:
N/A

non_diegetic_music:
N/A
```

<details>
<summary>12:32 · 英文灰底文字对照原文</summary>

```text
subject_definitions:
<Subject 1> is the single pixel-art whale maid in <Picture 1>, with long blue hair, a white waist bow, and one attached whale tail. Use <Picture 2> only to confirm her identity and costume. Take her pixel style, proportions, and rear silhouette from <Picture 1>.
<Picture 1> anchors the opening and closing pose of [Shot 1].

summary:
[keyframe completion + reference generation] <Subject 1> walks in place at a relaxed, steady pace in one fixed, direct rear view, beginning and ending in the pose from <Picture 1>.

retention_analysis:
<Subject 1> (appears in [Shot 1]): fully_preserved - retain her proportions, crisp pixel clusters, palette, outfit, and single attached tail throughout the walk.
<Picture 1> ([Shot 1] first and last frames): fully_preserved - use the same rear-facing stance, scale, and framing at both ends.

detailed_description:
Native pixel art with crisp outlines and stable color clusters. A uniform #808080 background fills the square frame.

[Shot 1] A locked full-body shot opens from <Picture 1>. <Subject 1> faces straight away from the camera throughout. She takes short, alternating steps in place. Each advancing shoe passes close to the ground, touches down, and takes weight before the opposite foot lifts. Her hips settle slightly as the leading foot accepts weight, then rise slightly as the other foot passes. Keep the steps even and the bounce small.

As her right foot steps forward, her left arm swings gently forward away from the camera, while her right hand swings slightly back toward the camera. Reverse the motion on the next step. Keep both hands low beside the hips. The swing travels front to back from the shoulders, without upward pumping or sideways flaring.

Her attached tail follows the weight shift a fraction later with a small sway, staying on screen right and clear of the ankles. Keep her whole silhouette in frame, at the same scale and position. The final weight transfer brings her smoothly back to the stance in <Picture 1>, without a snap or a held pause. No camera motion, cuts, drawn floor, shadows, text, or props.

overall_soundscape:
N/A

non_diegetic_music:
N/A
```

</details>
