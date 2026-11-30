"""Native build-host packaging. The end-user app never runs uv, pip or git."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import urllib.error

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "src"))
from h3_character_studio.workflow import COMFY_REVISION, NODE_REVISION

VERSION = "v0.2.0-rc.1"
PYTHON_VERSION = "3.12.12"
CODEX_TAG = "rust-v0.170.0"
PACK_LIMIT = 1536 * 1024**2
CODEX = {
    "linux": ("codex-x86_64-unknown-linux-musl.tar.gz", 119025052,
              "d054916ccd28a53820376b8d2f7c875184ca8f40fcd44bbabeb8ee240ce247f5"),
    "windows": ("codex-x86_64-pc-windows-msvc.exe.tar.gz", 130748680,
                "f32cad4e92e17f5ba1a4836f0bacca3950457cb204a4274dcb75fec99fbd82cd"),
}
OS = "windows" if sys.platform == "win32" else "linux"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(*args, **kw):
    return subprocess.run(list(map(str, args)), check=True, **kw)


def py(folder):
    return folder / ("python.exe" if OS == "windows" else "bin/python3")


def site(folder):
    return folder / ("Lib/site-packages" if OS == "windows" else "lib/python3.12/site-packages")


def managed_seed(uv, scratch):
    env = dict(os.environ, UV_PYTHON_INSTALL_DIR=str(scratch / "managed-python"))
    run(uv, "python", "install", PYTHON_VERSION, "--no-bin", env=env)
    seeds = [p for p in (scratch / "managed-python").glob(f"cpython-{PYTHON_VERSION}-*") if py(p).is_file()]
    if len(seeds) != 1:
        raise ValueError("Expected exactly one managed x64 Python seed")
    return seeds[0]


def python_tree(dest, seed, uv, lock, *, cache=None, gpu=False):
    shutil.copytree(seed, dest, symlinks=True)
    target = site(dest)
    if cache is not None:
        # Developer-only local wheel closure reuse. Release Actions use the checked-in locks.
        assert OS == "linux" and gpu
        shutil.copytree(cache, target, symlinks=False, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.pth", "asset_workbench*", "h3_character_studio*"))
        probe = "import torch, torchvision, numpy, PIL, yaml, pymatting; print(torch.__version__)"
        run(py(dest), "-I", "-B", "-c", probe)
    else:
        command = [uv, "pip", "install", "--target", target, "--python", py(dest), "--require-hashes", "--only-binary", ":all:", "-r", lock]
        if gpu:
            command += ["--index", "https://download.pytorch.org/whl/cu130"]
        run(*command)
    # Verify the copied interpreter owns its own runtime and doesn't resolve to the build machine's toolchain.
    prefix = subprocess.check_output([py(dest), "-I", "-B", "-c", "import sys; print(sys.prefix)"], text=True).strip()
    if Path(prefix).resolve() != dest.resolve():
        raise ValueError("Python seed is not relocatable")


def codex_bundle(target, scratch):
    asset, size, expected = CODEX[OS]
    archive = scratch / asset
    if not archive.exists():
        partial = archive.with_suffix(".part")
        with urllib.request.urlopen(f"https://github.com/openai/codex/releases/download/{CODEX_TAG}/{asset}", timeout=120) as source, partial.open("wb") as stream:
            shutil.copyfileobj(source, stream, 4 * 1024**2)
        if partial.stat().st_size != size or sha256(partial) != expected:
            raise ValueError("Codex official asset digest is incorrect")
        partial.replace(archive)
    if archive.stat().st_size != size or sha256(archive) != expected:
        raise ValueError("Cached Codex archive does not match its official SHA-256")
    target.mkdir(parents=True)
    with tarfile.open(archive, "r:gz") as tar:
        executable = next((item for item in tar if item.isfile() and Path(item.name).name.startswith("codex-")), None)
        if not executable:
            raise ValueError("Expected official Codex binary in the archive")
        name = target / ("codex.exe" if OS == "windows" else "codex")
        with tar.extractfile(executable) as binary, name.open("wb") as stream:
            shutil.copyfileobj(binary, stream)
        name.chmod(0o755)
    version = subprocess.check_output([name, "--version"], text=True).strip()
    if version != "codex-cli 0.170.0":
        raise ValueError("Packaged Codex CLI is not the pinned version")
    for license in ("LICENSE", "NOTICE"):
        url = f"https://raw.githubusercontent.com/openai/codex/{CODEX_TAG}/{license}"
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                (target / license).write_bytes(response.read(64 * 1024))
        except urllib.error.HTTPError as error:
            if license != "NOTICE" or error.code != 404:
                raise


def snapshot(dest, repo_url, revision, local, scratch):
    if local:
        source = local
    else:
        source = scratch / (dest.name + "-git")
        if not source.exists():
            run("git", "init", "-q", source)
            run("git", "-C", source, "fetch", "-q", "--depth=1", repo_url, revision)
            run("git", "-C", source, "checkout", "-q", "--detach", "FETCH_HEAD")
    actual = subprocess.check_output(["git", "-C", source, "rev-parse", "HEAD"], text=True).strip()
    if actual != revision:
        raise ValueError("Runtime source checkout does not match the pinned revision")
    dest.mkdir(parents=True)
    tar_path = scratch / (dest.name + "-source.tar")
    run("git", "-C", source, "archive", "--format=tar", "--output", tar_path, revision)
    with tarfile.open(tar_path, "r:") as tar:
        tar.extractall(dest, filter="data")
    tar_path.unlink()


def chunk(path, output, prefix):
    rows = []
    with path.open("rb") as source:
        while block := source.read(4 * 1024**2):
            index = len(rows) + 1
            name = f"{prefix}.tar.gz.part{index:02d}"
            hasher, size = hashlib.sha256(), 0
            with (output / name).open("wb") as part:
                while block:
                    part.write(block)
                    hasher.update(block)
                    size += len(block)
                    if size == PACK_LIMIT:
                        break
                    block = source.read(min(4 * 1024**2, PACK_LIMIT - size))
            rows.append(dict(name=name, size=size, sha256=hasher.hexdigest()))
    return rows


def make_desktop(args, stage, scratch, seed):
    python_tree(stage / "python", seed, args.uv, HERE / "locks/cpu.txt")
    shutil.copytree(REPO / "src/h3_character_studio", stage / "source/h3_character_studio", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(REPO / "examples/desktop", stage / "sample")
    shutil.copytree(REPO / "third_party", stage / "licenses")
    for file in ("LICENSE", "THIRD_PARTY.md"):
        shutil.copyfile(REPO / file, stage / "licenses" / file)
    codex_bundle(stage / "codex", scratch)
    if args.runtime_manifest:
        (stage / "runtime-pin.txt").write_text(sha256(args.runtime_manifest) + "\n", encoding="utf-8")


def make_runtime(args, stage, scratch, seed):
    lock = HERE / "locks" / f"runtime-{OS}.txt"
    python_tree(stage / "python", seed, args.uv, lock, cache=args.site_cache, gpu=True)
    snapshot(stage / "sources/comfy", "https://github.com/Comfy-Org/ComfyUI.git", COMFY_REVISION, args.comfy, scratch)
    snapshot(stage / "sources/birefnet", "https://github.com/lldacing/ComfyUI_BiRefNet_ll.git", NODE_REVISION, args.birefnet, scratch)
    shutil.copyfile(lock, stage / "dependency-lock.txt")
    shutil.copyfile(REPO / "THIRD_PARTY.md", stage / "THIRD_PARTY.md")
    platform = OS + "-x64-cu130"
    prefix = f"h3-runtime-{VERSION}-{platform}"
    archive = scratch / (prefix + ".tar.gz")
    with tarfile.open(archive, "w:gz", compresslevel=1) as tar:
        for item in sorted(stage.iterdir()):
            tar.add(item, arcname=item.name)
    args.output.mkdir(parents=True, exist_ok=True)
    parts = chunk(archive, args.output, prefix)
    archive.unlink()
    manifest = dict(schema_version=1, release=VERSION, platform=platform, comfy=COMFY_REVISION, birefnet=NODE_REVISION,
                    parts=parts, python=PYTHON_VERSION, build_source="local-cache" if args.site_cache else "locked-wheels",
                    dependency_lock_sha256=sha256(lock))
    (args.output / (prefix + ".json")).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("desktop", "runtime"))
    parser.add_argument("--output", required=True, type=lambda p: Path(p).resolve())
    parser.add_argument("--cache", required=True, type=lambda p: Path(p).resolve())
    parser.add_argument("--seed", type=lambda p: Path(p).resolve(strict=True))
    parser.add_argument("--uv", default="uv")
    parser.add_argument("--comfy", type=Path)
    parser.add_argument("--birefnet", type=Path)
    parser.add_argument("--site-cache", type=Path)
    parser.add_argument("--runtime-manifest", type=lambda p: Path(p).resolve(strict=True))
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)
    seed = args.seed or managed_seed(args.uv, args.cache)
    if args.kind == "desktop" and args.output.exists():
        parser.error("Remove or move the old generated resources before staging")
    if args.kind == "desktop":
        args.output.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = args.output.parent if args.kind == "desktop" else args.cache
    with tempfile.TemporaryDirectory(prefix="h3-pack-", dir=stage_parent) as directory:
        stage = Path(directory) / "stage"
        stage.mkdir()
        if args.kind == "desktop":
            make_desktop(args, stage, args.cache, seed)
            stage.replace(args.output)
        else:
            make_runtime(args, stage, args.cache, seed)


if __name__ == "__main__":
    main()
