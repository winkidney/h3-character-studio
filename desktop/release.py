"""Release chores that must not be done by hand; docs/releasing.md says when to run each.

    python desktop/release.py bump 0.15.0
    python desktop/release.py pin-runtime
    python desktop/release.py offline --models PREVIOUS_MODELS_DIR --output NEW_EMPTY_DIR

`pin-runtime` and `offline` read the published release of this checkout's version with `gh`.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path[:0] = [str(HERE), str(REPO / "src")]

GITHUB = "SlassGear/rift-frame"
WEB_TOOLS = {"matting": "https://slassgear.com/apps/matting/", "cadence": "https://slassgear.com/apps/cadence/"}
VERIFY = ".github/workflows/verify-desktop.yml"
# Every place that names the version: file, pattern around it, how often it occurs.
PLACES = (
    ("pyproject.toml", r'(?m)^(version = ")([\d.]+)(")', 1),
    ("src/rift_frame/__init__.py", r'(__version__ = ")([\d.]+)(")', 1),
    ("src/rift_frame/studio/install.py", r'(?m)^(RELEASE = "v)([\d.]+)(")', 1),
    ("desktop/package.py", r'(?m)^(VERSION = "v)([\d.]+)(")', 1),
    ("desktop/package.json", r'(?m)^(  "version": ")([\d.]+)(")', 1),
    ("desktop/package-lock.json", r'("name": "rift-frame-desktop",\s+"version": ")([\d.]+)(")', 2),
    ("docs/desktop.md", r"(例如 |`h3-runtime-v)(\d+\.\d+\.\d+)( 只用|-…`)", 2),
)


def versions():
    """The version named at each place, so a test can require that they agree."""
    found = {}
    for name, pattern, count in PLACES:
        rows = [match[1] for match in re.findall(pattern, (REPO / name).read_text(encoding="utf-8"))]
        if len(rows) != count:
            raise SystemExit(f"{name}: expected {count} version(s), found {len(rows)}")
        found[name] = rows
    return found


def current():
    return versions()["pyproject.toml"][0]


def replace(name, pattern, value):
    path = REPO / name
    text = path.read_text(encoding="utf-8")
    path.write_text(re.sub(pattern, lambda m: m[1] + value + m[3], text), encoding="utf-8", newline="\n")


def bump(args):
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        raise SystemExit("Give a version such as 0.15.0")
    versions()
    for name, pattern, _ in PLACES:
        replace(name, pattern, args.version)
    print("Version is now", args.version)


def gh(*args):
    subprocess.run(["gh", *args, "-R", GITHUB], check=True)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(tag, folder, *names):
    """Download release assets that are not in `folder` yet."""
    folder.mkdir(parents=True, exist_ok=True)
    missing = [name for name in names if not (folder / name).is_file()]
    if missing:
        gh("release", "download", tag, "--dir", str(folder), *(part for name in missing for part in ("--pattern", name)))


def published(folder, os_name):
    """The checksums the release build uploaded: file name -> SHA-256."""
    name = f"SHA256SUMS-{os_name}.txt"
    fetch("v" + current(), folder, name)
    return {row.split()[1].lstrip("*"): row.split()[0] for row in (folder / name).read_text(encoding="utf-8").splitlines()}


def pin_runtime(args):
    sums = published(args.cache / current(), "windows")
    value = sums[f"h3-runtime-v{current()}-windows-x64-cu130.json"]
    replace(VERIFY, r"(RUNTIME_SHA256: )([0-9a-f]{64})()", value)
    print("Pinned", value)


def web_tool(url, folder):
    folder.mkdir(parents=True, exist_ok=True)

    def get(name):
        with urllib.request.urlopen(url + name, timeout=60) as response:
            (folder / name).write_bytes(response.read())

    get("studio-manifest.json")
    get(Path(json.loads((folder / "studio-manifest.json").read_text(encoding="utf-8"))["zip"]).name)
    return folder  # package.py checks the ZIP against the manifest


def offline(args):
    """The Windows folder shared on Quark: the installer beside rift-frame-offline/ with everything Studio imports."""
    from package import place
    from rift_frame import setup

    version, out = current(), args.output
    if out.exists() and any(out.iterdir()):
        raise SystemExit("Choose an empty output folder")
    cache = args.cache / version
    sums = published(cache, "windows")
    names = [name for name in sums if name.endswith("-win-x64.exe") or name.startswith("h3-runtime-")]
    fetch("v" + version, cache, *names)
    for name in names:
        if digest(cache / name) != sums[name]:
            raise SystemExit(f"{name} does not match the release checksums; delete it and try again")
    lock = json.loads((REPO / "src/rift_frame/data/tela.lock.json").read_text(encoding="utf-8"))
    archives = {}
    for option, base, assets in (("--tela-archive", None, lock["assets"]), ("--tela-rtx20-archive", lock["rtx20"]["base"], lock["rtx20"]["assets"]),
                                 ("--ffmpeg-archive", lock["ffmpeg"]["base"], lock["ffmpeg"]["assets"])):
        name = assets["windows-x64"]["name"]
        base = base or f"https://github.com/{lock['repo']}/releases/download/{lock['version']}/"
        archives[option] = cache / name
        if not archives[option].is_file():
            subprocess.run(["curl", "-fL", "--retry", "3", "-C", "-", "-o", str(cache / name) + ".part", base + name], check=True)
            Path(str(cache / name) + ".part").replace(cache / name)
    tools = {f"--{name}-tool": web_tool(url, cache / name) for name, url in WEB_TOOLS.items()}
    bundle = out / "rift-frame-offline"
    options = {"--runtime-manifest": cache / f"h3-runtime-v{version}-windows-x64-cu130.json", "--models-root": args.models, **archives, **tools}
    # Checks every weight and archive against its lock; about 52 GB are read.
    subprocess.run([sys.executable, str(HERE / "package.py"), "offline-bundle", "--output", str(bundle),
                    *(str(part) for pair in options.items() for part in pair)], check=True)
    optional = []
    for model in (row for rows in setup.reference_models().values() for row in rows):
        relative = setup.model_path(Path("models"), model)
        source = setup.model_path(args.models, model)
        print("Verifying", model["id"], flush=True)
        if source.stat().st_size != model["size"] or digest(source) != model["sha256"]:
            raise SystemExit(f"Weight does not match the model lock: {source}")
        place(source, bundle / relative)
        optional.append(f"{model['sha256']}  {relative.as_posix()}\n")
    (bundle / "SHA256SUMS-optional-models.txt").write_text("".join(sorted(optional, key=lambda row: row.split()[1])), encoding="utf-8")
    text = (HERE / "offline-optional-models.txt").read_text(encoding="utf-8").replace("{version}", version)
    (bundle / "可选模型说明.txt").write_text(text, encoding="utf-8")
    installer = next(name for name in names if name.endswith(".exe"))
    place(cache / installer, out / installer)
    files = [path for path in out.rglob("*") if path.is_file()]
    print(f"{out}: {len(files)} files, {sum(path.stat().st_size for path in files)} bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("bump", help="Write a new version everywhere")
    command.add_argument("version")
    command.set_defaults(run=bump)
    command = sub.add_parser("pin-runtime", help="Point the Windows check at the published runtime")
    command.set_defaults(run=pin_runtime)
    command = sub.add_parser("offline", help="Build the Windows offline folder")
    command.add_argument("--models", required=True, type=lambda p: Path(p).expanduser().resolve(strict=True),
                         help="Folder with the four required and five optional weights, e.g. of the previous offline folder")
    command.add_argument("--output", required=True, type=lambda p: Path(p).expanduser().resolve())
    command.set_defaults(run=offline)
    for command in sub.choices.values():
        command.add_argument("--cache", type=lambda p: Path(p).expanduser().resolve(),
                             default=Path.home() / "agent-tmp/rift-frame/release", help="Downloads, kept between tries")
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
