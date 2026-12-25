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
from rift_frame.setup import PLUGIN
from rift_frame.workflow import COMFY_REVISION, NODE_REVISION

VERSION = "v0.14.1"
PYTHON_VERSION = "3.12.12"
PACK_LIMIT = 1536 * 1024**2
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
            "__pycache__", "*.pyc", "*.pth", "asset_workbench*", "rift_frame*"))
        probe = "import torch, torchvision, numpy, PIL, yaml, pymatting; print(torch.__version__)"
        run(py(dest), "-I", "-B", "-c", probe)
    else:
        command = [uv, "pip", "install", "--target", target, "--python", py(dest), "--require-hashes", "--only-binary", ":all:", "-r", lock]
        run(*command)
    # Verify the copied interpreter owns its own runtime and doesn't resolve to the build machine's toolchain.
    prefix = subprocess.check_output([py(dest), "-I", "-B", "-c", "import sys; print(sys.prefix)"], text=True).strip()
    if Path(prefix).resolve() != dest.resolve():
        raise ValueError("Python seed is not relocatable")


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
    shutil.copytree(REPO / "src/rift_frame", stage / "source/rift_frame", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    # Copied into ComfyUI at start; it keeps its own MIT license and never shares a process with source/.
    shutil.copytree(REPO / PLUGIN, stage / PLUGIN, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(REPO / "examples/desktop", stage / "sample")
    shutil.copytree(REPO / "examples/presets", stage / "presets")
    shutil.copytree(REPO / "skills", stage / "skills")
    shutil.copytree(REPO / "third_party", stage / "licenses")
    for file in ("LICENSE", "THIRD_PARTY.md"):
        shutil.copyfile(REPO / file, stage / "licenses" / file)
    if args.runtime_manifest:
        (stage / "runtime-pin.txt").write_text(sha256(args.runtime_manifest) + "\n", encoding="utf-8")
    for name, folder in web_tools(args):
        copy_web_tool(folder, stage / name)


def web_tools(args):
    return [(name, folder) for name, folder in (("matting", args.matting_tool), ("cadence", args.cadence_tool)) if folder]


def copy_web_tool(folder, target):
    """Copy a verified studio-manifest.json and its ZIP: the first-run copy of a tool that runs in its own window."""
    manifest = json.loads((folder / "studio-manifest.json").read_text(encoding="utf-8"))
    zip_path = folder / Path(manifest["zip"]).name
    if zip_path.stat().st_size != manifest["size"] or sha256(zip_path) != manifest["sha256"]:
        raise SystemExit(f"The ZIP in {folder} does not match studio-manifest.json")
    target.mkdir(parents=True)
    shutil.copyfile(folder / "studio-manifest.json", target / "studio-manifest.json")
    shutil.copyfile(zip_path, target / zip_path.name)
    return [(f"{target.name}/studio-manifest.json", sha256(target / "studio-manifest.json")),
            (f"{target.name}/{zip_path.name}", manifest["sha256"])]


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


def place(source, target):
    """Hard links keep a local bundle build from doubling ~52 GB of weights on the same disk."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, target)
    except OSError as error:
        # Btrfs subvolumes and other disks refuse hard links (EXDEV); say so before a long full copy.
        print(f"Copying {source.name} ({source.stat().st_size / 1e9:.1f} GB): cannot hard-link ({error.strerror})", flush=True)
        shutil.copyfile(source, target)


# Every offline bundle carries these beside its JSON, whatever else is inside. The MiniMax H3 license (section III)
# asks for its full text and a file named NOTICE with every copy of the weights.
BUNDLE_NOTICES = {"LICENSE": "LICENSE", "THIRD_PARTY.md": "THIRD_PARTY.md", "NOTICE": "third_party/minimax-h3-NOTICE",
                  "MiniMax-H3-LICENSE.txt": "third_party/minimax-h3-LICENSE"}


def bundle_notices(out):
    for name, source in BUNDLE_NOTICES.items():
        shutil.copyfile(REPO / source, out / name)
    return {name: sha256(out / name) for name in BUNDLE_NOTICES}


def make_bundle(args):
    """Offline bundle: one JSON beside runtime parts and unpacked weights (docs/desktop.md, section 离线包格式)."""
    from rift_frame import setup
    out = args.output
    if out.exists() and any(out.iterdir()):
        raise SystemExit("Choose an empty output folder for the offline bundle")
    if not args.runtime_manifest and not args.models_root and not args.tela_archive:
        raise SystemExit("Give --runtime-manifest, --models-root, --tela-archive or a combination")
    out.mkdir(parents=True, exist_ok=True)
    platform = OS + "-x64-cu130"
    info = dict(schema="rift-frame-offline-bundle", schema_version=1, release=VERSION, platform=platform, runtime=None, models=[])
    sums = bundle_notices(out)
    if args.runtime_manifest:
        manifest = json.loads(args.runtime_manifest.read_text(encoding="utf-8"))
        if manifest.get("release") != VERSION:
            raise SystemExit("Runtime manifest belongs to another release")
        platform = info["platform"] = manifest["platform"]
        for row in manifest["parts"]:
            part = args.runtime_manifest.parent / row["name"]
            if part.stat().st_size != row["size"] or sha256(part) != row["sha256"]:
                raise SystemExit(f"Runtime part does not match its manifest: {part.name}")
            place(part, out / row["name"])
            sums[row["name"]] = row["sha256"]
        place(args.runtime_manifest, out / args.runtime_manifest.name)
        sums[args.runtime_manifest.name] = sha256(args.runtime_manifest)
        info["runtime"] = {"manifest": args.runtime_manifest.name}
    if args.models_root:
        for row in setup.models():
            source = setup.model_path(args.models_root, row)
            if not source.is_file():
                if args.allow_partial:
                    print("Skipping missing weight", row["id"], flush=True)
                    continue
                raise SystemExit(f"Missing weight {row['id']}: {source}")
            print("Verifying", row["id"], flush=True)
            if source.stat().st_size != row["size"] or sha256(source) != row["sha256"]:
                raise SystemExit(f"Weight does not match the model lock: {row['id']}")
            relative = "models/" + setup.model_path(Path(""), row).as_posix()
            place(source, out / relative)
            info["models"].append(dict(id=row["id"], path=relative, size=row["size"], sha256=row["sha256"]))
            sums[relative] = row["sha256"]
    if args.tela_archive:
        # Only the archive this build pins; Studio unpacks it on import (see src/.../data/tela.lock.json).
        lock = json.loads((REPO / "src/rift_frame/data/tela.lock.json").read_text(encoding="utf-8"))
        asset = lock["assets"][platform.rsplit("-", 1)[0]]
        if (args.tela_archive.name != asset["name"] or args.tela_archive.stat().st_size != asset["size"]
                or sha256(args.tela_archive) != asset["sha256"]):
            raise SystemExit(f"tela archive does not match the pinned {lock['version']} {asset['name']}")
        place(args.tela_archive, out / asset["name"])
        info["tela"] = {"archive": asset["name"], "size": asset["size"], "sha256": asset["sha256"],
                        "version": lock["version"]}
        sums[asset["name"]] = asset["sha256"]
        # tela runs ffmpeg and ffprobe by name and ships neither; the pinned LGPL build travels with it.
        tools = lock["ffmpeg"]["assets"][platform.rsplit("-", 1)[0]]
        source = args.ffmpeg_archive
        if (not source or source.name != tools["name"] or source.stat().st_size != tools["size"]
                or sha256(source) != tools["sha256"]):
            raise SystemExit(f"Give --ffmpeg-archive with the pinned {tools['name']}")
        place(source, out / tools["name"])
        info["tela"]["ffmpeg"] = dict(tools, version=lock["ffmpeg"]["version"])
        sums[tools["name"]] = tools["sha256"]
        if args.tela_rtx20_archive:
            library, source = lock["rtx20"]["assets"][platform.rsplit("-", 1)[0]], args.tela_rtx20_archive
            if (source.name != library["name"] or source.stat().st_size != library["size"]
                    or sha256(source) != library["sha256"]):
                raise SystemExit(f"--tela-rtx20-archive is not the pinned {library['name']}")
            place(source, out / library["name"])
            info["tela"]["rtx20"] = dict(library)
            sums[library["name"]] = library["sha256"]
    for name, folder in web_tools(args):
        sums.update(copy_web_tool(folder, out / name))
    name = f"rift-frame-offline-{VERSION}-{platform}.json"
    (out / name).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    sums[name] = sha256(out / name)
    (out / "SHA256SUMS.txt").write_text("".join(f"{digest}  {path}\n" for path, digest in sorted(sums.items())),
                                         encoding="utf-8")
    print(out / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("desktop", "runtime", "offline-bundle"))
    parser.add_argument("--output", required=True, type=lambda p: Path(p).resolve())
    parser.add_argument("--cache", type=lambda p: Path(p).resolve())
    parser.add_argument("--models-root", type=lambda p: Path(p).expanduser().resolve(strict=True))
    parser.add_argument("--ffmpeg-archive", type=lambda p: Path(p).expanduser().resolve(strict=True))
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--seed", type=lambda p: Path(p).resolve(strict=True))
    parser.add_argument("--uv", default="uv")
    parser.add_argument("--comfy", type=Path)
    parser.add_argument("--birefnet", type=Path)
    parser.add_argument("--site-cache", type=Path)
    parser.add_argument("--runtime-manifest", type=lambda p: Path(p).resolve(strict=True))
    parser.add_argument("--tela-archive", type=lambda p: Path(p).resolve(strict=True),
                        help="The pinned tela release archive; the bundle then also serves the tela engine")
    parser.add_argument("--tela-rtx20-archive", type=lambda p: Path(p).resolve(strict=True),
                        help="With --tela-archive: the pinned tela library for RTX 20-series cards")
    parser.add_argument("--matting-tool", type=lambda p: Path(p).resolve(strict=True),
                        help="Folder from Null Matte `pnpm build:studio` (output/studio)")
    parser.add_argument("--cadence-tool", type=lambda p: Path(p).resolve(strict=True),
                        help="Folder from Beat Cel `pnpm build:studio` (output/studio)")
    args = parser.parse_args()
    if args.kind == "offline-bundle":
        return make_bundle(args)
    if not args.cache:
        parser.error("--cache is required to build desktop resources or runtime packs")
    args.cache.mkdir(parents=True, exist_ok=True)
    seed = args.seed or managed_seed(args.uv, args.cache)
    if args.kind == "desktop" and args.output.exists():
        parser.error("Remove or move the old generated resources before staging")
    if args.kind == "desktop":
        args.output.parent.mkdir(parents=True, exist_ok=True)
    stage_parent = args.output.parent if args.kind == "desktop" else args.cache
    with tempfile.TemporaryDirectory(prefix="rift-frame-pack-", dir=stage_parent) as directory:
        stage = Path(directory) / "stage"
        stage.mkdir()
        if args.kind == "desktop":
            make_desktop(args, stage, args.cache, seed)
            stage.replace(args.output)
        else:
            make_runtime(args, stage, args.cache, seed)


if __name__ == "__main__":
    main()
