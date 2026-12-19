"""Check that fixture metadata describes the local files, not their sources."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixture_metadata import prune_source_metadata, update_asset_metadata


class FixtureMetadataTests(unittest.TestCase):
    def test_crop_omits_full_tile_metadata_and_unrelated_licenses(self):
        item = {
            "collection": "source-scenes",
            "properties": {
                "datetime": "2026-05-19T10:07:11Z", "platform": "sentinel-2b",
                "created": "2026-05-19T15:08:22Z", "eo:cloud_cover": 11,
                "proj:centroid": {"lat": 48.27, "lon": 16.88},
                "s2:nodata_pixel_percentage": 28, "processing:software": {"source": "1"},
                "proj:code": "EPSG:32633",
            },
            "assets": {"rgb": {"href": "scene/rgb.tif"}},
        }
        prune_source_metadata(item)
        self.assertEqual(set(item["properties"]), {"datetime", "platform", "license", "description"})
        self.assertNotIn("collection", item)
        self.assertEqual(item["properties"]["datetime"], "2026-05-19T10:07:11Z")
        expected_links = [{
            "rel": "license",
            "href": "https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice",
            "type": "application/pdf",
            "title": "Legal notice on the use of Copernicus Sentinel Data and Service Information",
        }]
        self.assertEqual(item["links"], expected_links)
        self.assertNotIn("CC BY 4.0", item["properties"]["description"])

        boundary = {
            "href": "vienna-boundary.geojson",
            "license": "CC-BY-4.0",
            "description": "City of Vienna Open Government Data, CC BY 4.0",
        }
        item["assets"]["vienna_boundary"] = boundary
        prune_source_metadata(item)
        self.assertEqual(item["links"], expected_links)
        self.assertNotIn("license", boundary)
        self.assertNotIn("CC BY 4.0", boundary["description"])
        self.assertIn("https://creativecommons.org/licenses/by/4.0/", item["properties"]["description"])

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
