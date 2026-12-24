"""Release check: our tela library for RTX 20-series cards replaces the one in the official package.

    python desktop/verify_tela_library.py <official tela archive> <libtela.so or tela.dll>

Needs no GPU. The library may only depend on what the official one does, and must load from inside that package with
the ABI and structures Studio uses.
"""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from rift_frame.studio import install, tela


def dependencies(library):
    if library.suffix == ".dll":
        text = subprocess.run(["dumpbin", "/nologo", "/dependents", str(library)], capture_output=True, text=True,
                              check=True).stdout
        return {name.lower() for name in re.findall(r"^\s+(\S+\.dll)\s*$", text, re.M | re.I)}
    text = subprocess.run(["readelf", "-d", "-V", str(library)], capture_output=True, text=True, check=True).stdout
    # Versioned symbols too: a newer GLIBC than the official build needs would not load on older systems.
    glibc = max((tuple(map(int, v.split("."))) for v in re.findall(r"GLIBC_([\d.]+)", text)), default=(0,))
    return set(re.findall(r"\(NEEDED\).*\[(.+)\]", text)) | {("GLIBC", glibc)}


def main(archive, library):
    with tempfile.TemporaryDirectory(prefix="tela-rtx20-", ignore_cleanup_errors=True) as folder:
        root = Path(folder)
        install.unpack(Path(archive), root, root, lambda: False)
        entries = list(root.iterdir())
        if len(entries) == 1 and entries[0].is_dir():
            root = entries[0]
        target = tela.library_path(root)
        official, ours = dependencies(target), dependencies(Path(library))
        limit = next((row[1] for row in official if isinstance(row, tuple)), (0,))
        extra = {row for row in ours - official if not (isinstance(row, tuple) and row[1] <= limit)}
        if extra:
            raise SystemExit(f"The library needs more than the official one: {sorted(map(str, extra))}")
        shutil.copyfile(library, target)
        # A child process, because Windows cannot delete a loaded DLL.
        subprocess.run([sys.executable, "-c", "import sys; from rift_frame.studio import tela; "
                        "print('ABI', tela.load(sys.argv[1]).tela_abi_version())", str(root)], check=True)
    print("The library loads inside", Path(archive).name)


if __name__ == "__main__":
    main(*sys.argv[1:])
