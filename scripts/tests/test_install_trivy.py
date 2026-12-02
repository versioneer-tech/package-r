"""Check fixed archive selection and rejection of changed downloads."""

import hashlib
import importlib.util
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("install_trivy", Path(__file__).resolve().parents[1] / "install_trivy.py")
INSTALLER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(INSTALLER)


class TrivyInstallerTests(unittest.TestCase):
    def test_platform_selection_and_unsupported_hosts(self):
        platforms = json.loads(INSTALLER.TOOLS.read_text())["trivy"]["platforms"]
        for system, machine, key in (
            ("Linux", "x86_64", "linux-amd64"), ("Linux", "aarch64", "linux-arm64"),
            ("Linux", "arm64", "linux-arm64"), ("Darwin", "x86_64", "darwin-amd64"),
            ("Darwin", "arm64", "darwin-arm64"), ("Darwin", "aarch64", "darwin-arm64"),
        ):
            with self.subTest(system=system, machine=machine):
                self.assertEqual(INSTALLER.load_spec(system, machine), platforms[key])
        for system, machine in (("Windows", "x86_64"), ("Linux", "ppc64le")):
            with self.subTest(system=system, machine=machine), self.assertRaisesRegex(ValueError, "No fixed Trivy archive"):
                INSTALLER.load_spec(system, machine)

    def test_only_the_checked_binary_is_installed(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            for name, content in (("trivy", b"test binary"), ("../outside", b"unrelated member")):
                member = tarfile.TarInfo(name)
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
        payload = data.getvalue()
        spec = {"url": "https://example.com/test-trivy.tar.gz", "sha256": hashlib.sha256(payload).hexdigest(), "member": "trivy"}
        with tempfile.TemporaryDirectory(prefix="test-trivy-") as directory:
            root = Path(directory)
            target = root / "bin/trivy"
            with patch.object(INSTALLER.urllib.request, "urlopen", return_value=io.BytesIO(payload)) as download:
                INSTALLER.install(spec, target)
            download.assert_called_once_with(spec["url"], timeout=60)
            self.assertEqual(target.read_bytes(), b"test binary")
            self.assertEqual(target.stat().st_mode & 0o777, 0o755)
            self.assertFalse((root / "outside").exists())

    def test_changed_download_cannot_replace_the_installed_binary(self):
        spec = {"url": "https://example.com/test-trivy.tar.gz", "sha256": "0" * 64, "member": "trivy"}
        with tempfile.TemporaryDirectory(prefix="test-trivy-") as directory:
            target = Path(directory) / "trivy"
            target.write_bytes(b"existing binary")
            with patch.object(INSTALLER.urllib.request, "urlopen", return_value=io.BytesIO(b"changed archive")):
                with self.assertRaisesRegex(ValueError, "checksum does not match"):
                    INSTALLER.install(spec, target)
            self.assertEqual(target.read_bytes(), b"existing binary")

    def test_missing_fixed_checksum_prevents_download(self):
        with patch.object(INSTALLER.urllib.request, "urlopen") as download:
            for expected in (None, "", "abc", "g" * 64):
                with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, "fixed SHA-256"):
                    INSTALLER.install({"sha256": expected}, Path("unused-trivy"))
            download.assert_not_called()

    def test_archive_link_cannot_select_another_member(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as archive:
            member = tarfile.TarInfo("trivy")
            member.type = tarfile.SYMTYPE
            member.linkname = "other"
            archive.addfile(member)
        payload = data.getvalue()
        spec = {"url": "https://example.com/test-trivy.tar.gz", "sha256": hashlib.sha256(payload).hexdigest(), "member": "trivy"}
        with tempfile.TemporaryDirectory(prefix="test-trivy-") as directory:
            target = Path(directory) / "trivy"
            with patch.object(INSTALLER.urllib.request, "urlopen", return_value=io.BytesIO(payload)):
                with self.assertRaisesRegex(ValueError, "not a regular file"):
                    INSTALLER.install(spec, target)
            self.assertFalse(target.exists())
