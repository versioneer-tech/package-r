"""Check extension pins, archive integrity, and reuse without downloads."""

import gzip
import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_httpfs


class HTTPFSPreparationTests(unittest.TestCase):
    def test_driver_update_requires_matching_extension_pins(self):
        with tempfile.TemporaryDirectory(prefix="test-httpfs-") as directory:
            root = Path(directory)
            (root / "catalog").mkdir()
            (root / "catalog/httpfs.json").write_text(prepare_httpfs.MANIFEST.read_text())
            (root / "go.mod").write_text("require github.com/duckdb/duckdb-go/v2 v2.20000.0\n")
            with self.assertRaisesRegex(ValueError, "does not match go.mod"):
                prepare_httpfs.load_spec("Linux", "x86_64", root)
        for system, machine in (("Linux", "x86_64"), ("Linux", "aarch64"),
                                ("Darwin", "x86_64"), ("Darwin", "arm64"), ("Windows", "AMD64")):
            with self.subTest(system=system, machine=machine):
                self.assertIn("sha256", prepare_httpfs.load_spec(system, machine))
        with self.assertRaisesRegex(ValueError, "No fixed DuckDB httpfs"):
            prepare_httpfs.load_spec("Linux", "riscv64")

    def test_checked_archive_is_reused_and_changed_downloads_are_rejected(self):
        extension = b"test httpfs extension"
        archive = gzip.compress(extension)
        spec = {"url": "https://extensions.example/httpfs.gz",
                "sha256": hashlib.sha256(archive).hexdigest(),
                "extension_sha256": hashlib.sha256(extension).hexdigest()}
        with tempfile.TemporaryDirectory(prefix="test-httpfs-") as directory:
            target = Path(directory) / "httpfs.gz"
            with patch.object(prepare_httpfs.urllib.request, "urlopen", return_value=io.BytesIO(archive)):
                prepare_httpfs.prepare(spec, target)
            self.assertEqual(target.read_bytes(), archive)
            with patch.object(prepare_httpfs.urllib.request, "urlopen") as download:
                prepare_httpfs.prepare(spec, target)
                download.assert_not_called()
            for checksum in ("sha256", "extension_sha256"):
                changed = {**spec, checksum: "0" * 64}
                target.write_bytes(b"old archive")
                with self.subTest(checksum=checksum), patch.object(
                        prepare_httpfs.urllib.request, "urlopen", return_value=io.BytesIO(archive)):
                    with self.assertRaisesRegex(ValueError, "checksum does not match"):
                        prepare_httpfs.prepare(changed, target)
                self.assertEqual(target.read_bytes(), b"old archive")

    def test_missing_fixed_checksums_prevent_downloads(self):
        with patch.object(prepare_httpfs.urllib.request, "urlopen") as download:
            for expected in (None, "", "abc", "g" * 64):
                with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, "fixed SHA-256"):
                    prepare_httpfs.prepare({"sha256": expected}, Path("unused-httpfs"))
            download.assert_not_called()
