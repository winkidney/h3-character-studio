import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rift_frame import cli, setup


class SharedModelsTests(unittest.TestCase):
    def test_shared_layout_reuses_toonout_without_download(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            content = b"existing verified model"
            target = root / "toonout/toonout.pth"
            target.parent.mkdir()
            target.write_bytes(content)
            row = dict(id="toonout", subdir="toonout", filename="toonout.pth",
                       file="toonout.pth", size=len(content),
                       sha256=hashlib.sha256(content).hexdigest())
            with patch.object(setup, "models", return_value=[row]), \
                    patch.object(setup.urllib.request, "urlopen") as download:
                self.assertEqual(setup.download_models(root), {"toonout": str(target.resolve())})
                download.assert_not_called()
                target.write_bytes(b"different model bytes!")
                with self.assertRaisesRegex(ValueError, "Existing model changed"):
                    setup.download_models(root)
                download.assert_not_called()

    def test_model_commands_default_to_shared_home(self):
        for arguments in (["download-models"], ["prepare-runtime", "--runtime", ".runtime"]):
            args = cli.parser().parse_args(arguments)
            self.assertEqual(args.models_dir, Path.home() / "Models/shared")



class PreparedRuntimeTests(unittest.TestCase):
    def test_preparing_an_existing_runtime_again_writes_the_current_node_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            record = {"schema_version": 1, "python": "python", "sources": {}, "models": {}, "inference_verified": True}
            (runtime / "runtime.json").write_text(json.dumps(record))
            earlier = runtime / "data/custom_nodes/H3CharacterStudio"
            earlier.mkdir(parents=True)
            (earlier / "__init__.py").write_text("earlier release")
            with patch.object(setup, "verify_models") as verify, patch.object(setup.subprocess, "run") as run:
                result = setup.prepare(runtime, runtime / "models")
            verify.assert_not_called()
            run.assert_not_called()
            self.assertEqual(json.loads((runtime / "runtime.json").read_text()), record)
            self.assertEqual(result, dict(record, updated=["data/custom_nodes/RiftFrame"]))
            nodes = (runtime / "data/custom_nodes/RiftFrame/__init__.py").read_text()
            self.assertIn("from rift_frame.comfy_nodes import NODE_CLASS_MAPPINGS", nodes)
            self.assertEqual((earlier / "__init__.py").read_text(), "earlier release")
            with patch.object(setup.subprocess, "call", return_value=0) as call:
                setup.launch(runtime)
            command = call.call_args.args[0]
            self.assertEqual(command[command.index("--whitelist-custom-nodes") + 1], "RiftFrame")


if __name__ == "__main__":
    unittest.main()
