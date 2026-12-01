"""Import the actual packaged runtime on the host, and boot ComfyUI without weights."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from h3_character_studio import core, generation
from h3_character_studio.studio import install, runtime


def run(manifest):
    with tempfile.TemporaryDirectory(prefix="H3 runtime 匯入 ") as temporary:
        home = Path(temporary)
        pack = install.RuntimePack(home, core.digest(manifest))
        assert pack.install(manifest, print)["ready"]
        implementation = Path(runtime.__file__).resolve().parents[2]
        service = runtime.Runtime(home, implementation, install.Models(home), pack)
        try:
            layout = service.layout()
            version = subprocess.check_output([layout.python, "-I", "-B", "-c",
                "import torch, torchvision, pymatting; assert torch.version.cuda.startswith('13.'); print(torch.__version__)"], text=True).strip()
            tests = Path(__file__).resolve().parents[1] / "tests"
            subprocess.run([layout.python, "-B", "-m", "unittest", "discover", "-s", str(tests),
                            "-p", "test_edge_finish.py", "-q"], check=True, env=runtime.env_for(home, implementation))
            state = service.ensure(cpu=True)
            nodes = generation.request(state["url"], "/object_info")
            assert {"MiniMaxH3ImageToVideo", "H3CharacterRawFrames", "H3CharacterReference"} <= nodes.keys()
            queue = generation.request(state["url"], "/queue")
            assert not (queue["queue_running"] or queue["queue_pending"])
            print(json.dumps({"scope": "CPU-only runtime import, edge finishing and launch, no model downloads or GPU inference",
                              "platform": install.platform_id(), "torch": version, "node_count": len(nodes)}))
        finally:
            service.close()


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(strict=True))
