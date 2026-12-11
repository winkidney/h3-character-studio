"""Verify the published Gatekeeper catalogue, frame hashes, settings and downloaded offline copies."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import urllib.request
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from h3_character_studio.studio import library, samples  # noqa: E402
from h3_character_studio.studio.worker import Studio  # noqa: E402


def require(condition, label):
    if not condition:
        raise ValueError(label)


def verify(base, origin):
    requested = []
    opener = urllib.request.build_opener(library.NoRedirect())

    def request(original, timeout):
        path = original.full_url.removeprefix(library.ORIGIN)
        requested.append(path)
        return opener.open(origin + path, timeout=timeout)

    home = base / "studio"
    sample_folder = ROOT / "examples/desktop"
    with_sample = Studio(home, sample_folder, library_opener=request)
    report = {}
    try:
        catalogue = with_sample.dispatch("library.refresh", {})
        require(catalogue["status"] == "ready", "Slassgear catalog did not refresh")
        for ident, sizes in (("gatekeeper-pixel64", [64]), ("gatekeeper-original", [128, 256])):
            versions = next(row for row in catalogue["items"] if row["id"] == ident)["versions"]
            rev = next(v["revision"] for v in versions if v["location"] == "online")
            entry = with_sample.library.online(ident, rev)
            # Serve verified previews using the same fetch path as the desktop.
            with_sample.dispatch("library.preview", {"id": ident, "revision": rev})
            blank = base / f"{ident}-template"
            blank.mkdir()
            with_sample.dispatch("library.open", {"id": ident, "revision": rev, "mode": "template", "path": str(blank)})
            require(entry["results"]["path"] not in requested, "Template unexpectedly downloaded the example")
            template = with_sample.active
            require(len(template.get("masters")) == 8 and template.get("identity"), "Template lost its artwork")
            require(template.get("canvas_draft")["export_sizes"] == sizes and not template.items("render"), "Wrong template sizes")
            with_sample.dispatch("library.open", {"id": ident, "revision": rev, "mode": "example"})
            example = with_sample.active
            snapshot = example.snapshot()
            require(not snapshot["jobs"] and len(snapshot["renders"]) == 8, "Example requires processing or lost completed scenes")
            with zipfile.ZipFile(sample_folder / "samples" / f"{ident}-v1.zip") as original:
                evidence = json.loads(original.read("PROVENANCE.json"))
                meta = json.loads(original.read("sample.json"))
            output = base / ident
            output.mkdir()
            example.export(output, [r["id"] for r in snapshot["renders"]], sizes)
            for render in snapshot["renders"]:
                key = "walk-" + render["direction"]
                clip = next(row for row in meta["clips"] if row["key"] == key)
                known = evidence[key]
                source = example.artifact(render["source"], "source")
                recipe = source["provenance"]["shared_recipe"]
                require(recipe["settings"] == known["settings"] and recipe["seed"] == known["seed"], f"{key}: H3 settings drift")
                require(hashlib.sha256(recipe["final_prompt"].encode()).hexdigest() == known["prompt_sha256"],
                        f"{key}: archived prompt drift")
                require(recipe["generation_reference"]["sha256"] == known["direction_sha256"]
                        and recipe["identity_reference"]["sha256"] == known["identity_sha256"], f"{key}: reference drift")
                require(sorted(v["size"] for v in render["variants"]) == sizes, f"{key}: output sizes drift")
                for variant in render["variants"]:
                    digests = []
                    for frame in variant["frames"]:
                        with Image.open(example.asset_path(frame["path"])) as image:
                            require(image.mode == "RGBA", "Finished PNG lost transparency")
                            digests.append(samples.rgba_digest(image))
                    require(digests == known["final_frame_rgba"][str(variant["size"])], f"{key}: changed final frames")
                    require([Fraction(f["duration"]) for f in variant["frames"]] == list(map(Fraction, clip["durations"])),
                            f"{key}: changed timing")
            report[ident] = {"revision": rev, "clips": len(snapshot["renders"]), "sizes": sizes,
                             "definition_bytes": entry["definition"]["size"], "example_bytes": entry["results"]["size"]}
    finally:
        with_sample.close()
    offline = Studio(home, sample_folder, online_library=False)
    try:
        for ident, data in report.items():
            offline.dispatch("library.open", {"id": ident, "revision": data["revision"], "mode": "example"})
            require(len(offline.active.items("render")) == 8, "Cached example failed to open offline")
            target = base / f"{ident}-offline"
            target.mkdir()
            offline.dispatch("library.open", {"id": ident, "revision": data["revision"], "mode": "template", "path": str(target)})
            require(offline.active.get("canvas_draft")["export_sizes"] == data["sizes"], "Cached template failed to open offline")
            data["offline"] = True
    finally:
        offline.close()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default=library.ORIGIN, help="Use loopback when testing a staged static site")
    args = parser.parse_args()
    if args.origin != library.ORIGIN and not args.origin.startswith("http://127.0.0.1:"):
        parser.error("Only the official Slassgear site or a loopback fixture can be verified")
    with tempfile.TemporaryDirectory(prefix="verify-studio-library-") as tmp:
        print(json.dumps(verify(Path(tmp), args.origin), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
