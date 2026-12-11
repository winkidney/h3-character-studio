"""Convert the two shipped Gatekeeper examples into reviewed Studio share packages without running H3."""
import argparse
import json
from pathlib import Path
import tempfile

from verify_samples import ROOT, verify
from h3_character_studio.studio.worker import Studio


SAMPLE_IDS = ("gatekeeper-pixel64-v1", "gatekeeper-original-v1")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--author", required=True)
    parser.add_argument("--license", required=True)
    parser.add_argument("--revision", type=int, default=1)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sample_folder = ROOT / "examples/desktop"
    with tempfile.TemporaryDirectory(prefix="studio-library-seed-") as temp:
        report = []
        for ident in SAMPLE_IDS:
            work = Path(temp) / ident
            work.mkdir()
            result = verify(sample_folder, ident, work)
            with_app = Studio(work / "home", sample_folder, online_library=False)
            try:
                row = with_app.samples.entry(ident)
                p = with_app.open_sample(ident, "zh-CN")
                package = with_app.dispatch("library.export", {"project": p.get("id"), "folder": str(output),
                    "entry": {"id": row["preset"], "revision": args.revision, "name": row["name"],
                              "summary": row["summary"], "author": args.author, "license": args.license, "example": True}})
                report.append({"package": Path(package).name, "sample": ident, "clips": result["clips"]})
                print(Path(package).name, len(result["clips"]), "verified clips", flush=True)
            finally:
                with_app.close()
        (output / "seed-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
