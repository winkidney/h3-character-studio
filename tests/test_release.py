"""The version is written in several files; a release that misses one builds packs Studio refuses."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import release  # noqa: E402


class ReleaseTest(unittest.TestCase):
    def test_every_file_names_the_same_version(self):
        found = {version for rows in release.versions().values() for version in rows}
        self.assertEqual(len(found), 1, release.versions())


if __name__ == "__main__":
    unittest.main()
