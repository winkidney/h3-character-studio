# ComfyUI-RiftFrame

Rift Frame 在 ComfyUI 进程内使用的节点和队列闸门，采用 [MIT 许可](LICENSE)，可以单独使用、修改和再分发。

The nodes and the queue gate Rift Frame uses inside ComfyUI, under the [MIT license](LICENSE): use, change and redistribute this folder on its own.

- 这个目录只引用 ComfyUI 和自身模块，不引用 `rift_frame`。Rift Frame 主程序采用[另一份许可](../LICENSE)，只通过 `127.0.0.1` 上的 HTTP 接口和本次运行的输入、输出目录与 ComfyUI 交换数据。
- ComfyUI 采用 GPL-3.0。把本目录和 ComfyUI 合在一起分发时，整体按 GPL-3.0 处理。
- 启动运行环境时，主程序把本目录复制到 `custom_nodes/RiftFrame`。单独使用时，把它放进 ComfyUI 的 `custom_nodes/` 即可；没有设置 `RIFT_FRAME_RUNTIME_*` 环境变量时不启用队列闸门。

| 文件 | 内容 |
| --- | --- |
| `frames.py` | 参考图准备、无损原始帧输出 |
| `motion.py`、`poses.py` | 参考动作：读入采样帧、跟踪人物、保存坐标、用 ComfyUI 的 `keypoint_draw.py` 画控制图 |
| `bridge.py` | Studio 与原生模式切换、退出前的队列闸门 |
