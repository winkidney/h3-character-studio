# SG-01 Rift Frame

在仓库根目录执行。需要 Python 3.12 和 Node.js。

- `make bootstrap` 安装 Python 和桌面端依赖。
- `make dev` 构建并启动桌面端。
- `make test` 跑 Python 测试。已有虚拟环境时可用 `make test PYTHON=.venv/bin/python`。
- `npm --prefix desktop test` 跑 Electron 测试，Linux 需 Xvfb。

桌面版和 `rift-frame` 命令的功能必须对齐，改动能力前先读 [CONTRIBUTING.md](CONTRIBUTING.md)。

发布新版本按 [docs/releasing.md](docs/releasing.md) 执行，从构建一直做到离线包和官网。

用 Studio 写 H3 提示词、做待机动画、抠图或导出前，先读 [docs/pixel-animation-guide.md](docs/pixel-animation-guide.md)。
