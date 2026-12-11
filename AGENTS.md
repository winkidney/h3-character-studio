# H3 Character Studio

在仓库根目录执行。需要 Python 3.12 和 Node.js。

- `make bootstrap` 安装 Python 和桌面端依赖。
- `make dev` 构建并启动桌面端。
- `make test` 跑 Python 测试。已有虚拟环境时可用 `make test PYTHON=.venv/bin/python`。
- `npm --prefix desktop test` 跑 Electron 测试，Linux 需 Xvfb。

## 项目库封面

- 在线示例优先用能清楚看到角色脸部的 `S` 正面循环，其次用同样能看到脸部的 `SE` 或 `SW` 正斜向。没有合适的成片就用正面参考图，仍缺图就不设封面。
- 发布前打开预览确认脸部可见，不用背面素材补位。
