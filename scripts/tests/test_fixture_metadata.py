"""Check that fixture metadata describes the local files, not their sources."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixture_metadata import update_asset_metadata


class FixtureMetadataTests(unittest.TestCase):
    def test_local_bytes_replace_source_metadata_and_cover_generated_assets(self):
        with tempfile.TemporaryDirectory(prefix="test-fixture-metadata-") as directory:
            root = Path(directory)
            (root / "clipped.tif").write_bytes(b"test")
            (root / "rgb.tif").write_bytes(b"test")
            assets = {
                "red": {"href": "clipped.tif", "file:size": 100, "file:checksum": "old"},
                "rgb": {"href": "rgb.tif"},
            }
            self.assertTrue(update_asset_metadata(assets, root))
            for asset in assets.values():
                self.assertEqual(asset["file:size"], 4)
                self.assertEqual(
                    asset["file:checksum"],
                    "12209f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
                )
            self.assertFalse(update_asset_metadata(assets, root))
