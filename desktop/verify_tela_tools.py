"""Release check: the pinned FFmpeg installs and answers the calls tela makes for its first and last frames.

tela v0.5.20 starts `ffprobe` and `ffmpeg` by name and ships neither; 0.4.0 failed on every Windows render
because of that. This runs on each release runner with the packaged Python, without a GPU.

    python desktop/verify_tela_tools.py <pinned FFmpeg archive>
"""
from pathlib import Path
import subprocess
import sys
import tempfile

from PIL import Image

from h3_character_studio.studio import install, tela


def main(archive):
    with tempfile.TemporaryDirectory(prefix="h3-ffmpeg-") as home:
        pack = install.TelaPack(home)
        pack.install_tools(Path(archive), lambda _: None, lambda: False, 1, 1)
        folder = pack.tools_dir()
        if not folder:
            raise SystemExit("The pinned FFmpeg tools did not install")
        tela.use_tools(folder)  # what tela_worker does before loading libtela
        picture = Path(home) / "frame.png"
        Image.new("RGB", (64, 48), (200, 10, 10)).save(picture)
        # Started by bare name, as tela does, so the lookup goes through this process's PATH.
        size = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                               "stream=width,height", "-of", "csv=p=0", str(picture)],
                              capture_output=True, text=True, check=True).stdout.strip()
        if size != "64,48":
            raise SystemExit(f"ffprobe read {size!r}, expected 64,48")
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(picture), "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
        if len(raw) != 64 * 48 * 3 or raw[:3] != bytes((200, 10, 10)):
            raise SystemExit(f"ffmpeg decoded {len(raw)} bytes starting {raw[:3]!r}")
        print("FFmpeg tools ready for tela:", folder)


if __name__ == "__main__":
    main(sys.argv[1])
