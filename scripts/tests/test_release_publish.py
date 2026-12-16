"""Exercise partial publication and immutable retries without remote services."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_publish
import security


class PublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="test-publication-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.candidate = self.root / "candidate"
        self.reports = self.root / "reports"
        self.candidate.mkdir()
        self.reports.mkdir()
        self.manifest = {"image": security.REPOSITORY, "image_digest": "sha256:" + "a" * 64,
                         "version": "vnext.1.2.3", "commit": "b" * 40}
        security.write_json(self.candidate / "security-manifest.json", self.manifest)
        (self.candidate / "linux-amd64-package-r.tar.gz").write_bytes(b"checked binary")
        for name in ("scan-summary.json", "image.cdx.json", "go.cdx.json", "frontend.cdx.json"):
            (self.reports / name).write_bytes(b"checked report")
        self.assets = {}
        self.images = {}
        self.draft = None
        self.writes = []
        self.fail_upload = None
        self.inspect_error = None
        for target, options in (
            ("release_publish.subprocess.run", {"side_effect": self.command}),
            ("release_publish.security.verify", {"return_value": self.manifest}),
            ("release_publish.release_checks.require_protected_branch", {"return_value": "main"}),
        ):
            mock = patch(target, **options)
            mock.start()
            self.addCleanup(mock.stop)

    def command(self, arguments, **options):
        arguments = [str(argument) for argument in arguments]
        if arguments[:2] == ["skopeo", "inspect"]:
            reference = arguments[-1].removeprefix("docker://")
            if self.inspect_error or reference not in self.images:
                return subprocess.CompletedProcess(arguments, 1, stderr=self.inspect_error or "manifest unknown")
            return subprocess.CompletedProcess(arguments, 0, stdout=self.images[reference])
        if arguments[:2] == ["skopeo", "copy"]:
            reference = arguments[-1].removeprefix("docker://")
            self.images[reference] = self.manifest["image_digest"]
            self.writes.append("image:" + reference)
        elif arguments[:2] == ["gh", "release"]:
            operation = arguments[2]
            if operation == "view":
                if self.draft is None:
                    return subprocess.CompletedProcess(arguments, 1, stderr="release not found")
                return subprocess.CompletedProcess(arguments, 0, stdout=json.dumps({
                    "isDraft": self.draft, "assets": [{"name": name} for name in self.assets],
                }))
            if operation == "download":
                name = arguments[arguments.index("--pattern") + 1]
                directory = Path(arguments[arguments.index("--dir") + 1])
                (directory / name).write_bytes(self.assets[name])
            elif operation == "create":
                self.assertIn("--draft", arguments)
                self.draft = True
                self.writes.append("draft")
            elif operation == "upload":
                path = Path(arguments[-1])
                if path.name == self.fail_upload:
                    raise subprocess.CalledProcessError(1, arguments)
                self.assertTrue(self.draft)
                self.assertNotIn(path.name, self.assets)
                self.assets[path.name] = path.read_bytes()
                self.writes.append("asset:" + path.name)
            elif operation == "edit":
                self.assertEqual(len(self.assets), 8)
                self.assertEqual(len(self.images), 2)
                self.draft = False
                self.writes.append("publish")
            else:
                self.fail("Unexpected release command: " + operation)
        else:
            self.fail("Unexpected command")
        return subprocess.CompletedProcess(arguments, 0, stdout="")

    def publish(self, candidate_id="11", reports_id="22"):
        release_publish.publish("test/project", "vnext.1.2.3", "b" * 40, self.candidate, self.reports,
                                candidate_id, reports_id, self.root / "notes.md", self.root / "auth.json", True)

    def test_partial_draft_and_published_retries_use_the_same_pair_and_bytes(self):
        self.fail_upload = "security-reports.tar.gz"
        with self.assertRaises(subprocess.CalledProcessError):
            self.publish()
        self.assertTrue(self.draft)
        self.assertEqual(self.writes[:2], ["draft", "asset:publication.json"])
        self.assertEqual(self.images, {})
        self.fail_upload = None
        self.images[security.REPOSITORY + ":vnext.1.2.3-amd64"] = self.manifest["image_digest"]
        self.publish()
        self.assertFalse(self.draft)
        publication = json.loads(self.assets["publication.json"])
        self.assertEqual((publication["candidate_artifact_id"], publication["reports_artifact_id"]), ("11", "22"))
        for line in self.assets["release-checksums.txt"].decode().splitlines():
            digest, name = line.split("  ")
            self.assertEqual(security.hashlib.sha256(self.assets[name]).hexdigest(), digest)
        writes = self.writes.copy()
        for path in self.reports.iterdir():
            os.utime(path, (100, 100))
            path.chmod(0o600)
        self.publish()
        self.assertEqual(self.writes, writes)

    def test_changed_pairs_and_existing_assets_block_without_overwriting(self):
        self.publish()
        writes = self.writes.copy()
        for candidate_id, reports_id in (("12", "22"), ("11", "23")):
            with self.subTest(candidate_id=candidate_id, reports_id=reports_id), \
                    self.assertRaisesRegex(ValueError, "Existing release asset differs: publication.json"):
                self.publish(candidate_id, reports_id)
        self.assets["frontend.cdx.json"] = b"different bytes"
        with self.assertRaisesRegex(ValueError, "Existing release asset differs: frontend.cdx.json"):
            self.publish()
        self.assertEqual(self.writes, writes)
        self.assets.pop("frontend.cdx.json")
        with self.assertRaisesRegex(ValueError, "missing a checked asset"):
            self.publish()

    def test_conflicting_image_tags_and_registry_errors_block_before_asset_upload(self):
        reference = security.REPOSITORY + ":vnext.1.2.3"
        self.images[reference + "-amd64"] = self.manifest["image_digest"]
        self.images[reference] = "sha256:" + "c" * 64
        with self.assertRaisesRegex(ValueError, "another digest"):
            self.publish()
        self.inspect_error = "unauthorized"
        with self.assertRaisesRegex(ValueError, "Cannot establish"):
            self.publish()
        self.assertEqual(self.writes, [])

    def test_policy_or_ancestry_failure_prevents_publication(self):
        for target in ("release_publish.security.verify", "release_publish.release_checks.require_protected_branch"):
            with self.subTest(target=target), patch(target, side_effect=ValueError("blocked")), \
                    self.assertRaisesRegex(ValueError, "blocked"):
                self.publish()
        self.assertEqual(self.writes, [])


if __name__ == "__main__":
    unittest.main()
