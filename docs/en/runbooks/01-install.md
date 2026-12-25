# Installation, Models & Runtime Environment

> 🌐 **English** | [简体中文](../../runbooks/01-install.md)

## Tooling Environment

Prepare Linux x86_64, Python 3.12, Git, an NVIDIA driver capable of running CUDA 13.0 PyTorch, and FFmpeg. No root privileges are needed; system Python and any existing ComfyUI install remain untouched. CPU commands run inside the project's `.venv`, while the GPU server and matting commands run inside an isolated `.runtime/venv`.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/rift-frame --version
```

## Model Weights

Review the model licenses in [THIRD_PARTY.md](../../../THIRD_PARTY.md), and reserve ~52 GB for weights plus additional space for the runtime environment and rendered frames.

```sh
.venv/bin/rift-frame download-models
```

Downloads follow the pinned revisions, file sizes, and SHA-256 digests in `data/models.lock.json`. Files write to `.part` first and rename only after verification passes. Existing files that fail checksum verification are never overwritten; interrupted downloads retain `.part` files so you can inspect or resume without blindly redownloading large weights.

The default shared model directory is `~/Models/shared` (override with `--models-dir /absolute/path`). H3 weights organize under `diffusion_models/`, `text_encoders/`, and `vae/`, and ToonOut stores at `toonout/toonout.pth`. When sharing a directory with Asset Workbench, existing SHA-256-verified weights are reused automatically without redownloading.

## Pinned Sources & GPU Runtime

```sh
.venv/bin/rift-frame prepare-runtime --runtime .runtime --install-gpu
make wheel
.runtime/venv/bin/python -m pip install --no-deps dist/rift_frame-0.1.0-py3-none-any.whl
.runtime/venv/bin/python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'
```

The installer fetches pinned commits of ComfyUI and BiRefNet, creates an isolated virtual environment, and installs the bundled H3 dependency lock with `pip --require-hashes` against `https://download.pytorch.org/whl/cu130`. Always validate real GPU inference on a new machine—never equate "dependencies installed" with "inference verified".

For offline installations with a pre-populated wheelhouse, pass `--wheelhouse /path/to/wheelhouse` (the same hash lock still applies). Source repositories can also be staged offline via `--source-caches .local/source-caches.yaml` pointing to local `comfyui` and `birefnet` Git caches. Re-running `rift-frame prepare-runtime --runtime .runtime` against an already prepared runtime updates only the bundled `RiftFrame` custom-node folder after you install a newer wheel into `.runtime/venv`.

## Launching ComfyUI

```sh
.runtime/venv/bin/rift-frame serve --runtime .runtime --port 8197
# In a second terminal
.venv/bin/rift-frame doctor --runtime .runtime --url http://127.0.0.1:8197 --verify-models
```

Open `http://127.0.0.1:8197` in a browser. The service binds strictly to localhost, loads only the project's bundled `RiftFrame` custom nodes (copied from `comfyui-rift-frame/`), and keeps isolated `input`, `output`, `temp`, `user`, and database directories. Defaults enable `--lowvram`, `reserve-vram=1`, disabled previews, and disabled node caching, and refuse to hijack an already-occupied port.

Before stopping the server, check `/queue` to confirm no active or pending GPU jobs remain, then press `Ctrl+C` in the server terminal. Exiting an observer command never cancels a running GPU job—do not restart the server or resubmit just to re-attach observation.
