import io
import json
import shutil
import sys
import tarfile
import tempfile
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import security


class ReleaseSelectionTests(unittest.TestCase):
    @staticmethod
    def release(tag, **values):
        return {"tag_name": tag, "draft": False, "prerelease": "-rc." in tag,
                "assets": [{"name": "security-manifest.json"}], **values}

    def test_latest_stable_and_newest_active_candidate_are_selected(self):
        releases = [self.release(tag) for tag in (
            "vnext.1.9.0", "vnext.1.10.0-rc.1", "vnext.1.10.0",
            "vnext.1.11.0-rc.2", "vnext.1.11.0-rc.10", "vnext.1.11.0-rc.3",
        )]
        releases.append(self.release("vnext.2.0.0", draft=True))
        releases.append(self.release("vnext.3.0.0", prerelease=True))
        self.assertEqual(security.select_releases(releases), {"include": [
            {"tag": "vnext.1.10.0", "manifest": True, "allow_tag_only": False},
            {"tag": "vnext.1.11.0-rc.10", "manifest": True, "allow_tag_only": False},
        ]})

    def test_stable_publication_retires_its_candidates(self):
        releases = [self.release(tag) for tag in (
            "vnext.1.1.0-rc.1", "vnext.1.1.0", "vnext.1.2.0-rc.1", "vnext.1.2.0",
        )]
        self.assertEqual(security.select_releases(releases), {"include": [
            {"tag": "vnext.1.2.0", "manifest": True, "allow_tag_only": False},
        ]})

    def test_first_release_candidate_and_empty_repository(self):
        with self.assertRaisesRegex(ValueError, "No published artifacts selected"):
            security.select_releases([])
        self.assertEqual(security.select_releases([self.release("vnext.1.0.0-rc.1")]), {"include": [
            {"tag": "vnext.1.0.0-rc.1", "manifest": True, "allow_tag_only": False},
        ]})

    def test_manual_selection_can_scan_an_old_release_and_rejects_unknown_tags(self):
        releases = [self.release("vnext.1.0.0", assets=[]), self.release("vnext.1.2.0")]
        self.assertEqual(security.select_releases(releases, "vnext.1.0.0, vnext.1.0.0", allow_tag_only=True), {"include": [
            {"tag": "vnext.1.0.0", "manifest": False, "allow_tag_only": True},
        ]})
        with self.assertRaisesRegex(ValueError, "Unknown published release tags"):
            security.select_releases(releases, "vnext.9.0.0")
        with self.assertRaisesRegex(ValueError, "require explicit"):
            security.select_releases(releases, " ", allow_tag_only=True)
        self.assertEqual(security.select_releases(releases[:1])["include"][0],
                         {"tag": "vnext.1.0.0", "manifest": False, "allow_tag_only": False})


class SecurityGateTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="test-security-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.policy_path = self.root / "vulnerability-exceptions.json"
        shutil.copyfile(security.VULNERABILITY_EXCEPTIONS, self.policy_path)
        self.policy_patch = patch.object(security, "VULNERABILITY_EXCEPTIONS", self.policy_path)
        self.policy_patch.start()
        self.addCleanup(self.policy_patch.stop)
        self.source = self.root / "source"
        self.candidate = self.root / "candidate"
        self.reports = self.root / "reports"
        (self.source / "frontend").mkdir(parents=True)
        self.candidate.mkdir()
        self.reports.mkdir()
        (self.source / "go.mod").write_text("module example.com/test-app\n\ngo 1.27.0\n")
        (self.source / "go.sum").write_text("")
        (self.source / "package-r").write_text("test binary")
        security.write_json(self.source / "frontend/package.json", {"dependencies": {"test-runtime": "1.0.0"}})
        (self.source / "frontend/pnpm-lock.yaml").write_text(
            "---\nlockfileVersion: '9.0'\nimporters:\n  .:\n    packageManagerDependencies:\n      pnpm: {version: 12.6.0}\n"
            "---\nlockfileVersion: '9.0'\nimporters:\n  .:\n    dependencies:\n      test-runtime: {version: 1.0.0}\n"
        )
        manifest = b'{"schemaVersion":2,"layers":[]}'
        digest = security.hashlib.sha256(manifest).hexdigest()
        index = json.dumps({"manifests": [{"digest": "sha256:" + digest}]}).encode()
        with tarfile.open(self.candidate / "image.tar", "w") as archive:
            for name, content in (("index.json", index), ("blobs/sha256/" + digest, manifest)):
                member = tarfile.TarInfo(name)
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
        security.prepare(self.source, self.candidate, "vnext.1.2.3", "a" * 40)
        manifest = json.loads((self.candidate / "security-manifest.json").read_text())
        self.reference = manifest["image"] + "@" + manifest["image_digest"]
        self.image = {
            "Metadata": {"OS": {"Family": "debian", "Name": "12"}},
            "Results": [
                {"Type": "gobinary", "Packages": [{"Name": "test-go", "Version": "1.0.0"}, {"Name": "stdlib", "Version": "v1.27.1"}]},
                {"Class": "os-pkgs", "Type": "debian", "Packages": [{"Name": "test-os"}]},
            ],
        }
        self.go = {"Results": [
            {"Type": "gomod", "Packages": [{"Name": "test-go"}]},
            {"Type": "gobinary", "Packages": [{"Name": "test-go"}, {"Name": "stdlib", "Version": "v1.27.1"}]},
        ]}
        self.duckdb_packages = [
            {"Name": module, "Version": "v2.20000.0" if component == "driver" else "v0.20000.0"}
            for component, module in security.DUCKDB_MODULES.items()
        ]
        for report in (self.image, self.go):
            next(result for result in report["Results"] if result["Type"] == "gobinary")["Packages"].extend(self.duckdb_packages)
        self.frontend = {"Results": [{"Type": "pnpm", "Packages": [{"Name": "test-runtime", "Version": "1.0.0"}]}]}
        for name, report in (("image", self.image), ("go", self.go), ("frontend", self.frontend)):
            security.write_json(self.reports / f"{name}.json", report)
            security.write_json(self.reports / f"{name}.cdx.json", self.sbom())
        shutil.copyfile(self.policy_path, self.reports / self.policy_path.name)
        self.summary = {
            "passed": True,
            "candidate_manifest_sha256": security.sha256(self.candidate / "security-manifest.json"),
            "image": self.reference,
            "vulnerability_exceptions_sha256": security.sha256(self.policy_path),
            "reports": {path.name: security.sha256(path) for path in self.reports.iterdir()},
        }
        security.write_json(self.reports / "scan-summary.json", self.summary)

    def sbom(self):
        return {"bomFormat": "CycloneDX", "components": [
            {"name": package["Name"], "version": package["Version"]} for package in self.duckdb_packages
        ]}

    def accept_image(self, reference=None, **fields):
        entry = {
            "type": "image", "scope": reference or self.reference, "severity": "CRITICAL",
            "advisories": ["CVE-2026-1234", "GHSA-abcd-efgh-2345"],
            "accepted_on": "2026-12-02", "accepted_by": "maintainer@example.com", **fields,
        }
        policy = {"schema": 5, "exceptions": [entry]}
        security.write_json(self.policy_path, policy)
        return policy

    def scan_candidate(self, failed_command=None):
        def trivy(arguments, check, **options):
            if arguments[1] == failed_command:
                raise security.subprocess.CalledProcessError(2, arguments)
            if arguments[1] == "version":
                return security.subprocess.CompletedProcess(arguments, 0, stdout=json.dumps({
                    "Version": "test", "VulnerabilityDB": {"UpdatedAt": "2026-12-03T00:00:00Z"},
                }))
            output = Path(arguments[arguments.index("--output") + 1])
            if arguments[1] == "convert":
                security.write_json(output, self.sbom())
            else:
                report = {"image": self.image, "rootfs": self.go, "fs": self.frontend}[arguments[1]]
                security.write_json(output, report)

        with patch.object(security.subprocess, "run", side_effect=trivy), patch.object(security, "datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 3, tzinfo=UTC)
            self.reports = Path(tempfile.mkdtemp(dir=self.root)) / "reports"
            return security.scan(
                ["--input", str(self.candidate / "image.tar")], self.candidate / "inputs", self.reports,
                "test-trivy", self.candidate / "inputs/go", security.sha256(self.candidate / "security-manifest.json"),
                self.reference,
            )

    def test_invalid_vulnerability_policies_are_rejected(self):
        policy = {"schema": 5, "exceptions": []}
        security.write_json(self.policy_path, policy)
        self.assertEqual(security.parse_vulnerability_exceptions(self.policy_path.read_bytes()), {})
        for value in (None, [], {**policy, "schema": 4}, {"schema": 5},
                      {**policy, "exceptions": {}}, {**policy, "assessments": []},
                      *[{**policy, "exceptions": [entry]} for entry in (
                          None, {}, {"type": "unknown"}, {"image": self.reference},
                      )]):
            with self.subTest(policy=value):
                security.write_json(self.policy_path, value)
                with self.assertRaises(ValueError):
                    security.parse_vulnerability_exceptions(self.policy_path.read_bytes())

    def test_invalid_image_exceptions_are_rejected(self):
        policy = self.accept_image()
        entry = policy["exceptions"][0]
        for changes in (
            {"accepted_by": ""}, {"accepted_by": "Maintainer <maintainer@example.com>"},
            {"accepted_reason": ""}, {"accepted_on": ""}, {"accepted_on": "2026-99-99"},
            {"severity": "MEDIUM"}, {"expires_on": "2026-12-09"}, {"scope": "test-image:latest"},
            {"scope": "test-image@sha256:abc"}, {"advisories": []}, {"advisories": "CVE-2026-1234"},
            {"advisories": ["*"]}, {"advisories": ["CVE-2026-1234"] * 2}, {"advisories": [None]},
        ):
            with self.subTest(changes=changes):
                security.write_json(self.policy_path, {**policy, "exceptions": [{**entry, **changes}]})
                with self.assertRaises(ValueError):
                    security.parse_vulnerability_exceptions(self.policy_path.read_bytes())
        security.write_json(self.policy_path, {**policy, "exceptions": [entry, entry]})
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            security.parse_vulnerability_exceptions(self.policy_path.read_bytes())

    def test_image_exception_accepts_only_listed_advisories_at_the_matching_severity(self):
        policy = self.accept_image()
        entry = policy["exceptions"][0]
        policy["exceptions"] = [{**entry, "advisories": [advisory]} for advisory in entry["advisories"]]
        security.write_json(self.policy_path, policy)
        findings = [
            {"VulnerabilityID": "CVE-2026-1234", "Severity": "CRITICAL", "PkgName": "test-os", "InstalledVersion": "1"},
            {"VulnerabilityID": "GHSA-abcd-efgh-2345", "Severity": "CRITICAL"},
        ]
        self.image["Results"][1]["Vulnerabilities"] = findings
        self.assertEqual(self.scan_candidate(), 0)
        summary = json.loads((self.reports / "scan-summary.json").read_text())
        assessment = summary["scopes"]["image"]
        self.assertEqual(assessment["blocking"], 0)
        self.assertEqual([item["VulnerabilityID"] for item in assessment["accepted"]],
                         [item["VulnerabilityID"] for item in findings])
        for item in assessment["accepted"]:
            self.assertEqual(item["exception"]["accepted_by"], "maintainer@example.com")
            self.assertEqual(item["exception"]["scope"], self.reference)
        self.assertEqual(json.loads((self.reports / "image.json").read_text()), self.image)
        security.verify(self.candidate, self.reports, date(2026, 12, 3))

        findings.extend([
            {"VulnerabilityID": "CVE-2026-9999", "Severity": "CRITICAL"},
            {"VulnerabilityID": "CVE-2026-1234", "Severity": "HIGH"},
        ])
        self.assertEqual(self.scan_candidate(), 1)
        summary = json.loads((self.reports / "scan-summary.json").read_text())
        self.assertEqual(summary["scopes"]["image"]["ids"], ["CVE-2026-1234", "CVE-2026-9999"])
        scan_notes = (self.reports / "summary.md").read_text()
        self.assertIn("2026-12-03T00:00:00Z", scan_notes)
        self.assertIn("CVE-2026-9999", scan_notes)

    def test_fix_availability_requires_matching_exception_type_and_reason(self):
        finding = {"VulnerabilityID": "CVE-2026-1234", "Severity": "HIGH",
                   "PkgName": "test-go", "InstalledVersion": "1.0.0"}
        self.image["Results"][0]["Vulnerabilities"] = [finding.copy()]
        self.go["Results"][1]["Vulnerabilities"] = [finding.copy()]
        policy = self.accept_image(severity="HIGH")
        policy["exceptions"].append({
            **policy["exceptions"][0], "type": "dependency", "scope": "go",
            "dependencies_sha256": security.dependency_checksum("go", self.go),
            "package": "test-go", "installed_version": "1.0.0",
        })
        security.write_json(self.policy_path, policy)
        self.assertEqual(self.scan_candidate(), 1)
        summary = json.loads((self.reports / "scan-summary.json").read_text())
        self.assertEqual(summary["scopes"]["image"]["blocking"], 1)
        self.assertEqual(summary["scopes"]["go"]["blocking"], 0)
        self.image["Results"][0]["Vulnerabilities"][0]["FixedVersion"] = "2.0.0"
        self.go["Results"][1]["Vulnerabilities"][0]["FixedVersion"] = "2.0.0"
        self.assertEqual(self.scan_candidate(), 1)
        summary = json.loads((self.reports / "scan-summary.json").read_text())
        for scope in ("image", "go"):
            self.assertEqual(summary["scopes"][scope]["blocking"], 1)
        for entry in policy["exceptions"]:
            entry["accepted_reason"] = "Awaiting a rebuilt artifact."
        security.write_json(self.policy_path, policy)
        self.assertEqual(self.scan_candidate(), 1)
        summary = json.loads((self.reports / "scan-summary.json").read_text())
        self.assertEqual(summary["scopes"]["image"]["blocking"], 0)
        self.assertEqual(summary["scopes"]["go"]["blocking"], 1)

    def test_dependency_exceptions_require_exact_inventory_and_findings(self):
        finding = {"VulnerabilityID": "CVE-2026-1234", "Severity": "HIGH",
                   "PkgName": "test-runtime", "InstalledVersion": "1.0.0"}
        targets = (("image", self.reference, self.image), ("go", "go", self.go), ("frontend", "frontend", self.frontend))
        entries = []
        for scan_scope, scope, report in targets:
            report["Results"][0]["Vulnerabilities"] = [finding.copy()]
            entries.append({"type": "dependency", "scope": scope, "severity": "HIGH",
                            "dependencies_sha256": security.dependency_checksum(scope, report),
                            "advisories": [finding["VulnerabilityID"], "CVE-2026-4321"],
                            "package": finding["PkgName"], "installed_version": finding["InstalledVersion"],
                            "accepted_on": "2026-12-02", "accepted_by": "maintainer@example.com"})
            if scan_scope != "frontend":
                binary_result = next(result for result in report["Results"] if result["Type"] == "gobinary")
                binary_result["Packages"].append({"Name": security.APPLICATION_MODULE, "Version": "new-commit"})
        self.assertEqual(self.scan_candidate(), 1)
        security.write_json(self.policy_path, {"schema": 5, "exceptions": entries})
        self.assertEqual(self.scan_candidate(), 0)
        security.verify(self.candidate, self.reports, date(2026, 12, 3))

        exceptions = security.parse_vulnerability_exceptions(self.policy_path.read_bytes())
        for scan_scope, scope, report in targets:
            frontend = self.source / "frontend/package.json"
            assessment = security.assess(scan_scope, report, frontend)
            other_scope = "go" if scope != "go" else "frontend"
            result = security.apply_vulnerability_exceptions(assessment, report, other_scope, exceptions,
                                                             date(2026, 12, 3))
            self.assertEqual(result["blocking"], 1)
            changed = report["Results"][0]["Vulnerabilities"][0]
            for field, value in (("VulnerabilityID", "CVE-2026-9999"), ("PkgName", "other-package"),
                                 ("InstalledVersion", "2.0.0"), ("Severity", "CRITICAL")):
                with self.subTest(scope=scope, field=field), patch.dict(changed, {field: value}):
                    assessment = security.assess(scan_scope, report, frontend)
                    result = security.apply_vulnerability_exceptions(assessment, report, scope, exceptions,
                                                                     date(2026, 12, 3))
                    self.assertEqual(result["blocking"], 1)
            with patch.dict(changed, VulnerabilityID="CVE-2026-4321"):
                assessment = security.assess(scan_scope, report, frontend)
                result = security.apply_vulnerability_exceptions(assessment, report, scope, exceptions,
                                                                 date(2026, 12, 3))
                self.assertEqual(result["blocking"], 0)
            package = report["Results"][0]["Packages"][0]
            with patch.dict(package, Version="changed-dependency"):
                assessment = security.assess(scan_scope, report, frontend)
                result = security.apply_vulnerability_exceptions(assessment, report, scope, exceptions,
                                                                 date(2026, 12, 3))
                self.assertEqual(result["blocking"], 1)

    def test_invalid_dependency_exceptions_are_rejected(self):
        entry = {"type": "dependency", "scope": "go", "severity": "HIGH",
                 "dependencies_sha256": security.dependency_checksum("go", self.go),
                 "advisories": ["CVE-2026-1234"], "package": "test-go", "installed_version": "1.0.0",
                 "accepted_on": "2026-12-02", "accepted_by": "maintainer@example.com"}
        for changes in ({"scope": "image"}, {"dependencies_sha256": "test-image:latest"},
                        {"package": ""}, {"installed_version": ""}):
            with self.subTest(changes=changes):
                security.write_json(self.policy_path, {"schema": 5, "exceptions": [{**entry, **changes}]})
                with self.assertRaises(ValueError):
                    security.parse_vulnerability_exceptions(self.policy_path.read_bytes())
        overlapping = {**entry, "advisories": ["CVE-2026-1234", "CVE-2026-4321"]}
        security.write_json(self.policy_path, {"schema": 5, "exceptions": [entry, overlapping]})
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            security.parse_vulnerability_exceptions(self.policy_path.read_bytes())

    def test_exception_requires_the_exact_image_reference(self):
        self.image["Results"][1]["Vulnerabilities"] = [{"VulnerabilityID": "CVE-2026-1234", "Severity": "CRITICAL"}]
        self.assertEqual(self.scan_candidate(), 1)
        for reference in (security.REPOSITORY + "@sha256:" + "b" * 64,
                          "registry.example.com/test-other@" + self.reference.split("@")[1]):
            with self.subTest(reference=reference):
                self.accept_image(reference)
                self.assertEqual(self.scan_candidate(), 1)
                summary = json.loads((self.reports / "scan-summary.json").read_text())
                self.assertEqual(summary["scopes"]["image"]["accepted"], [])

    def test_image_exception_cannot_accept_binary_or_frontend_findings(self):
        self.accept_image()
        for scope, report in (("go", self.go), ("frontend", self.frontend)):
            with self.subTest(scope=scope):
                report["Results"][0]["Vulnerabilities"] = [{"VulnerabilityID": "CVE-2026-1234", "Severity": "CRITICAL"}]
                self.assertEqual(self.scan_candidate(), 1)
                summary = json.loads((self.reports / "scan-summary.json").read_text())
                self.assertEqual(summary["scopes"][scope]["blocking"], 1)
                self.assertEqual(summary["scopes"][scope]["accepted"], [])
                summary["passed"] = True
                security.write_json(self.reports / "scan-summary.json", summary)
                with self.assertRaisesRegex(ValueError, "Unaccepted findings"):
                    security.verify(self.candidate, self.reports, date(2026, 12, 3))
                report["Results"][0].pop("Vulnerabilities")

    def test_scan_and_publication_check_acceptance_dates(self):
        self.accept_image(accepted_on="2026-12-04")
        self.image["Results"][1]["Vulnerabilities"] = [{"VulnerabilityID": "CVE-2026-1234", "Severity": "CRITICAL"}]
        self.assertEqual(self.scan_candidate(), 1)
        self.accept_image(accepted_on="2026-12-03")
        self.assertEqual(self.scan_candidate(), 0)
        with self.assertRaisesRegex(ValueError, "Unaccepted findings"):
            security.verify(self.candidate, self.reports, date(2026, 12, 2))
        security.verify(self.candidate, self.reports, date(2026, 12, 3))
        security.verify(self.candidate, self.reports, date(2027, 12, 3))

    def test_tag_based_scans_cannot_use_digest_exceptions(self):
        self.accept_image()
        self.image["Results"][1]["Vulnerabilities"] = [{"VulnerabilityID": "CVE-2026-1234", "Severity": "CRITICAL"}]
        assessment = security.assess("image", self.image, self.source / "frontend/package.json")
        current = security.apply_vulnerability_exceptions(
            assessment, self.image, None, security.parse_vulnerability_exceptions(self.policy_path.read_bytes()),
            date(2026, 12, 3))
        self.assertEqual(current["blocking"], 1)
        self.assertEqual(current["accepted"], [])

    def test_policy_changes_require_another_scan(self):
        policy = self.accept_image()
        self.assertEqual(self.scan_candidate(), 0)
        policy["exceptions"][0]["accepted_reason"] = "Changed review"
        security.write_json(self.policy_path, policy)
        with self.assertRaisesRegex(ValueError, "policy changed; rescan"):
            security.verify(self.candidate, self.reports, date(2026, 12, 3))
        self.assertEqual(self.scan_candidate(), 0)
        security.verify(self.candidate, self.reports, date(2026, 12, 3))

    def test_invalid_policy_fails_the_scan_and_retains_all_reports(self):
        policy = self.accept_image()
        for changes in ({"accepted_by": ""}, {"exceptions": [{"type": "dependency"}]}):
            with self.subTest(changes=changes):
                security.write_json(self.policy_path, {**policy, **changes})
                self.assertEqual(self.scan_candidate(), 1)
                summary = json.loads((self.reports / "scan-summary.json").read_text())
                self.assertTrue(any("vulnerability exception policy" in error for error in summary["errors"]))
                for scope in security.SCOPES:
                    self.assertTrue((self.reports / f"{scope}.json").is_file())
                    self.assertTrue((self.reports / f"{scope}.cdx.json").is_file())

    def test_exception_does_not_bypass_scanner_or_inventory_errors(self):
        self.accept_image()
        for command in ("image", "convert", "version"):
            with self.subTest(command=command):
                self.assertEqual(self.scan_candidate(failed_command=command), 1)
                if command == "image":
                    for scope in ("go", "frontend"):
                        self.assertTrue((self.reports / f"{scope}.json").is_file())
                        self.assertTrue((self.reports / f"{scope}.cdx.json").is_file())
                summary = json.loads((self.reports / "scan-summary.json").read_text())
                summary["passed"] = True
                security.write_json(self.reports / "scan-summary.json", summary)
                with self.assertRaisesRegex(ValueError, "no matching successful scan"):
                    security.verify(self.candidate, self.reports, date(2026, 12, 3))
        self.image["Metadata"]["OS"]["EOSL"] = True
        self.assertEqual(self.scan_candidate(), 1)
        self.image["Metadata"]["OS"].pop("EOSL")
        self.image["Results"][1]["Packages"] = []
        self.assertEqual(self.scan_candidate(), 1)
        self.image["Results"][1]["Packages"] = [{"Name": "test-os"}]
        self.duckdb_packages[-1]["Version"] = ""
        self.assertEqual(self.scan_candidate(), 1)

    def test_pnpm_application_document_is_selected_without_changing_source(self):
        original = (self.source / "frontend/pnpm-lock.yaml").read_bytes()
        staged = (self.candidate / "inputs/frontend/pnpm-lock.yaml").read_text()
        self.assertIn("test-runtime", staged)
        self.assertNotIn("packageManagerDependencies", staged)
        self.assertEqual((self.source / "frontend/pnpm-lock.yaml").read_bytes(), original)

    def test_severity_and_fix_policy(self):
        for severity, fix, blocking, unfixed_high in (
            ("CRITICAL", None, 1, 0), ("CRITICAL", "1.1.0", 1, 0),
            ("HIGH", "1.1.0", 1, 0), ("HIGH", None, 0, 1),
            ("MEDIUM", "1.1.0", 0, 0),
        ):
            with self.subTest(severity=severity, fix=fix):
                self.go["Results"][0]["Vulnerabilities"] = [
                    {"Severity": severity, "VulnerabilityID": "CVE-2026-1234", "FixedVersion": fix}
                ]
                assessment = security.assess("go", self.go, self.source / "frontend/package.json")
                self.assertEqual(assessment["blocking"], blocking)
                self.assertEqual(assessment["ids"], ["CVE-2026-1234"] if blocking else [])
                self.assertEqual(assessment["unfixed_high"], unfixed_high)
                self.assertEqual(assessment["unfixed_high_ids"], ["CVE-2026-1234"] if unfixed_high else [])

    def test_oci_archive_cannot_write_outside_its_directory(self):
        archive_path = self.root / "test-unsafe.tar"
        with tarfile.open(archive_path, "w") as archive:
            member = tarfile.TarInfo("../test-outside")
            member.size = 1
            archive.addfile(member, io.BytesIO(b"x"))
        with self.assertRaisesRegex(ValueError, "Unexpected OCI archive member"):
            security.unpack_oci(archive_path, self.root / "unpacked")
        self.assertFalse((self.root / "test-outside").exists())

    def test_empty_inventory_and_unsupported_os_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "missing pnpm"):
            security.assess("frontend", {"Results": []}, self.source / "frontend/package.json")
        self.image["Metadata"]["OS"]["EOSL"] = True
        with self.assertRaisesRegex(ValueError, "end of support"):
            security.assess("image", self.image, self.source / "frontend/package.json")

    def test_missing_production_dependency_is_rejected(self):
        self.frontend["Results"][0]["Packages"] = [{"Name": "test-dev-tool"}]
        with self.assertRaisesRegex(ValueError, "test-runtime"):
            security.assess("frontend", self.frontend, self.source / "frontend/package.json")

    def test_missing_go_standard_library_is_rejected(self):
        self.go["Results"][1]["Packages"] = [{"Name": "test-go"}]
        with self.assertRaisesRegex(ValueError, "standard library version"):
            security.assess("go", self.go, self.source / "frontend/package.json")

    def test_native_duckdb_release_is_recorded(self):
        for encoded, release, native_module in (
            ("20000", "2.0.0", "go.duckdb.org/libduckdb/linux-amd64"),
            ("10505", "1.5.5", "github.com/duckdb/duckdb-go-bindings/lib/linux-amd64"),
        ):
            for package, component in zip(self.duckdb_packages, security.DUCKDB_MODULES):
                package["Version"] = ("v2." if component == "driver" else "v0.") + encoded + ".0"
            self.duckdb_packages[-1]["Name"] = native_module
            for scope, report in (("image", self.image), ("go", self.go)):
                with self.subTest(scope=scope, release=release):
                    inventory = security.assess(scope, report, self.source / "frontend/package.json")["duckdb"]
                    self.assertEqual(inventory["version"], release)
                    self.assertEqual(inventory["native_module"], native_module)
                    self.assertEqual(inventory["native_module_version"], "v0." + encoded + ".0")

    def test_duckdb_native_module_must_match_release(self):
        self.duckdb_packages[-1]["Name"] = "github.com/duckdb/duckdb-go-bindings/lib/linux-amd64"
        with self.assertRaisesRegex(ValueError, "DuckDB inventory"):
            security.assess("go", self.go, self.source / "frontend/package.json")

    def test_missing_or_unversioned_duckdb_native_library_is_rejected(self):
        for scope, report in (("image", self.image), ("go", self.go)):
            for version in (None, ""):
                with self.subTest(scope=scope, version=version):
                    packages = next(result for result in report["Results"] if result["Type"] == "gobinary")["Packages"]
                    packages[:] = [package for package in packages if package["Name"] != security.DUCKDB_MODULES["native"]]
                    if version is not None:
                        packages.append({"Name": security.DUCKDB_MODULES["native"], "Version": version})
                    with self.assertRaisesRegex(ValueError, "DuckDB inventory"):
                        security.assess(scope, report, self.source / "frontend/package.json")

    def test_inconsistent_or_unknown_duckdb_versions_are_rejected(self):
        for version in ("v0.20001.0", "v0.20000.1", "v0.3.5"):
            with self.subTest(version=version):
                native = self.duckdb_packages[-1]
                native["Version"] = version
                with self.assertRaisesRegex(ValueError, "DuckDB"):
                    security.assess("go", self.go, self.source / "frontend/package.json")

    def test_missing_native_library_in_sbom_prevents_publication(self):
        sbom = self.sbom()
        sbom["components"].pop()
        security.write_json(self.reports / "go.cdx.json", sbom)
        self.summary["reports"]["go.cdx.json"] = security.sha256(self.reports / "go.cdx.json")
        security.write_json(self.reports / "scan-summary.json", self.summary)
        with self.assertRaisesRegex(ValueError, "missing DuckDB native library in SBOM"):
            security.verify(self.candidate, self.reports)

    def test_checked_artifacts_pass_and_substitutions_are_rejected(self):
        security.verify(self.candidate, self.reports)
        for name, message in (
            ("linux-amd64-package-r.tar.gz", "binary archive changed"),
            ("image.tar", "image archive changed"),
            ("inputs/frontend/package.json", "dependency inputs changed"),
        ):
            with self.subTest(artifact=name):
                path = self.candidate / name
                original = path.read_bytes()
                path.write_bytes(b"changed artifact")
                with self.assertRaisesRegex(ValueError, message):
                    security.verify(self.candidate, self.reports)
                path.write_bytes(original)

    def test_release_manifest_cannot_select_another_repository(self):
        manifest_path = self.candidate / "security-manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["image"] = "registry.example.com/test-other"
        security.write_json(manifest_path, manifest)
        with self.assertRaisesRegex(ValueError, "manifest identity"):
            security.release_ref("vnext.1.2.3", manifest_path)

    def test_rescan_requires_the_published_manifest_and_matching_inputs(self):
        manifest_path = self.candidate / "security-manifest.json"
        binary = self.candidate / "linux-amd64-package-r.tar.gz"
        changed_binary = self.root / "changed.tar.gz"
        changed_binary.write_bytes(b"different binary archive")
        reports = self.root / "rescan-reports"
        for manifest, commit, image, archive, message in (
            (self.root / "missing.json", "a" * 40, self.reference, binary, "Missing published security manifest"),
            (manifest_path, "b" * 40, self.reference, binary, "published release commit"),
            (manifest_path, "a" * 40, self.reference, changed_binary, "binary archive does not match"),
            (manifest_path, "a" * 40, security.REPOSITORY + ":vnext.1.2.3", binary, "image or binary archive"),
            (manifest_path, "a" * 40, self.reference, binary, None),
        ):
            arguments = ["security.py", "rescan", "--source", str(self.source), "--binary", str(archive),
                         "--image", image, "--manifest", str(manifest), "--reports", str(reports), "--trivy", "test-trivy"]
            with self.subTest(message=message), patch.object(sys, "argv", arguments), \
                    patch.object(security.subprocess, "check_output", return_value=commit + "\n"), \
                    patch.object(security, "scan", return_value=0) as scan:
                if message:
                    with self.assertRaisesRegex(ValueError, message):
                        security.main()
                    scan.assert_not_called()
                else:
                    self.assertEqual(security.main(), 0)
                    self.assertEqual(scan.call_args.kwargs["image_reference"], self.reference)
                    self.assertEqual(scan.call_args.kwargs["release"]["commit"], commit)
                    self.assertFalse(scan.call_args.kwargs["release"]["tag_only"])

    def test_explicit_tag_only_scan_does_not_claim_a_verified_digest(self):
        manifest = self.root / "missing.json"
        image = security.REPOSITORY + ":vnext.1.2.3"
        with patch.object(security.subprocess, "check_output", return_value="a" * 40 + "\n"), \
                patch.object(security, "scan", return_value=0) as scan:
            self.assertEqual(security.rescan_release(self.source, self.candidate / "linux-amd64-package-r.tar.gz",
                                                    image, manifest, self.root / "rescan-reports", "test-trivy", True), 0)
        self.assertIsNone(scan.call_args.kwargs["image_reference"])
        self.assertTrue(scan.call_args.kwargs["release"]["tag_only"])

    def test_new_scan_preserves_existing_reports(self):
        summary = self.reports / "scan-summary.json"
        saved = summary.read_bytes()
        with self.assertRaisesRegex(ValueError, "Use a new report directory"):
            security.scan([], self.candidate / "inputs", self.reports, "test-trivy", self.candidate / "inputs/go")
        self.assertEqual(summary.read_bytes(), saved)

    def test_failed_scan_cannot_authorize_publication(self):
        self.summary["passed"] = False
        security.write_json(self.reports / "scan-summary.json", self.summary)
        with self.assertRaisesRegex(ValueError, "no matching successful scan"):
            security.verify(self.candidate, self.reports)

    def test_saved_sbom_and_policy_cannot_be_removed_or_changed(self):
        for name in ("image.cdx.json", self.policy_path.name):
            with self.subTest(record=name):
                path = self.reports / name
                original = path.read_bytes()
                path.unlink()
                with self.assertRaises(OSError):
                    security.verify(self.candidate, self.reports)
                path.write_text("{}")
                with self.assertRaisesRegex(ValueError, "report changed"):
                    security.verify(self.candidate, self.reports)
                path.write_bytes(original)


if __name__ == "__main__":
    unittest.main()
