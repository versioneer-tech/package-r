"""Prepare release artifacts and apply the same security policy in CI and locally."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import UTC, date, datetime
from html import escape
from pathlib import Path

import yaml

REPOSITORY = "ghcr.io/versioneer-tech/package-r"
APPLICATION_MODULE = "github.com/versioneer-tech/package-r"
VULNERABILITY_EXCEPTIONS = Path(__file__).resolve().parent / "vulnerability-exceptions.json"
RELEASE = re.compile(r"vnext\.(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
IMMUTABLE_IMAGE = re.compile(r"[^@\s]+@sha256:[0-9a-f]{64}")
ADVISORY = re.compile(r"(?:CVE-[0-9]{4}-[0-9]{4,}|GHSA(?:-[a-z0-9]{4}){3})")
SCOPES = ("image", "go", "frontend")
DUCKDB_MODULES = {
    "driver": "github.com/duckdb/duckdb-go/v2",
    "bindings": "github.com/duckdb/duckdb-go-bindings",
    "native": "go.duckdb.org/libduckdb/linux-amd64",
}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n")


def parse_vulnerability_exceptions(data: bytes) -> dict[tuple, dict]:
    policy = json.loads(data)
    if (not isinstance(policy, dict) or set(policy) != {"schema", "exceptions"} or
            policy["schema"] != 5 or not isinstance(policy["exceptions"], list)):
        raise ValueError("Invalid vulnerability acceptance policy")
    exceptions = {}
    required = {"type", "scope", "severity", "advisories", "accepted_on", "accepted_by"}
    dependency_fields = ("dependencies_sha256", "package", "installed_version")
    for entry in policy["exceptions"]:
        if not isinstance(entry, dict) or entry.get("type") not in ("image", "dependency"):
            raise ValueError("Invalid vulnerability exception type")
        dependency = entry["type"] == "dependency"
        fields = required.union(dependency_fields) if dependency else required
        if not fields <= entry.keys() or entry.keys() - fields - {"accepted_reason"}:
            raise ValueError("Invalid vulnerability exception fields")
        scope, severity = entry["scope"], entry["severity"]
        if (not isinstance(scope, str) or
                not (IMMUTABLE_IMAGE.fullmatch(scope) or dependency and scope in ("go", "frontend"))):
            raise ValueError("Vulnerability exceptions require an immutable image or a dependency scan scope")
        if severity not in ("HIGH", "CRITICAL") or (dependency and severity != "HIGH"):
            raise ValueError("Invalid vulnerability exception severity")
        accepted_on, accepted_by = entry["accepted_on"], entry["accepted_by"]
        if not isinstance(accepted_on, str) or date.fromisoformat(accepted_on).isoformat() != accepted_on:
            raise ValueError("Vulnerability exceptions need an acceptance date (YYYY-MM-DD)")
        if not isinstance(accepted_by, str) or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", accepted_by):
            raise ValueError("Vulnerability exceptions need an accepted_by email address")
        if "accepted_reason" in entry and (
                not isinstance(entry["accepted_reason"], str) or not entry["accepted_reason"].strip()):
            raise ValueError("An optional acceptance reason must be non-empty text")
        identity = ()
        if dependency:
            if any(not isinstance(entry[field], str) or not entry[field].strip() for field in dependency_fields):
                raise ValueError("Incomplete dependency exception")
            if not re.fullmatch(r"[0-9a-f]{64}", entry["dependencies_sha256"]):
                raise ValueError("Invalid dependency exception checksum")
            identity = tuple(entry[field] for field in dependency_fields)
        advisories = entry["advisories"]
        if not isinstance(advisories, list) or not advisories:
            raise ValueError("Vulnerability exceptions need CVE or GHSA advisories")
        for advisory in advisories:
            if not isinstance(advisory, str) or not ADVISORY.fullmatch(advisory):
                raise ValueError("Invalid vulnerability advisory identifier")
            key = (scope, severity, advisory, *identity)
            if key in exceptions:
                raise ValueError(f"Duplicate vulnerability exception: {scope} {severity} {advisory}")
            exceptions[key] = entry
    return exceptions


def apply_vulnerability_exceptions(assessment: dict, report: dict, scope: str | None,
                                   exceptions: dict[tuple, dict], today: date | None = None) -> dict:
    today = today or datetime.now(UTC).date()
    digest = dependency_checksum(scope or "image", report)
    result = {**assessment, "dependencies_sha256": digest, "blocking_findings": [], "accepted": []}
    for finding in [*assessment["blocking_findings"], *assessment["unfixed_high_findings"]]:
        key = (scope, finding["Severity"], finding["VulnerabilityID"])
        has_fix = bool((finding.get("FixedVersion") or "").strip())
        if finding["Severity"] == "HIGH" and not has_fix:
            key += (digest, finding.get("PkgName"), finding.get("InstalledVersion"))
        entry = exceptions.get(key)
        if entry and date.fromisoformat(entry["accepted_on"]) <= today and (not has_fix or entry.get("accepted_reason")):
            result["accepted"].append({**finding, "exception": entry})
        else:
            result["blocking_findings"].append(finding)
    result["blocking"] = len(result["blocking_findings"])
    result["ids"] = sorted({finding["VulnerabilityID"] for finding in result["blocking_findings"]})
    return result


def dependency_checksum(scope: str, report: dict) -> str:
    # Exclude scan paths and timestamps so rescans of the same inventory match.
    inventory = sorted(json.dumps({
        "type": result.get("Type"), "class": result.get("Class"),
        "purl": (package.get("Identifier") or {}).get("PURL"),
        **{key: package.get(key) for key in ("Name", "Version", "Epoch", "Release", "Arch",
                                           "SrcName", "SrcVersion", "SrcEpoch", "SrcRelease")},
    }, sort_keys=True) for result in report.get("Results") or [] for package in result.get("Packages") or []
        # The application's own module version embeds the commit being reviewed.
        if not (result.get("Type") in {"gobinary", "gomod"} and package.get("Name") == APPLICATION_MODULE))
    os_info = report.get("Metadata", {}).get("OS") or {}
    identity = {"scope": scope, "packages": inventory,
                "os": {key: os_info.get(key) for key in ("Family", "Name")}}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def inputs(source: Path, destination: Path) -> None:
    (destination / "go").mkdir(parents=True, exist_ok=True)
    (destination / "frontend").mkdir(parents=True, exist_ok=True)
    for filename in ("go.mod", "go.sum"):
        shutil.copyfile(source / filename, destination / "go" / filename)
    shutil.copyfile(source / "frontend/package.json", destination / "frontend/package.json")
    lock = (source / "frontend/pnpm-lock.yaml").read_text()
    application_documents = []
    # pnpm 12 puts its own tools in a separate YAML document.
    for document in re.split(r"(?m)^---[ \t]*(?:\r?\n|$)", lock):
        value = yaml.safe_load(document)
        if isinstance(value, dict) and value.get("importers", {}).get(".", {}).get("dependencies"):
            application_documents.append(document)
    if len(application_documents) != 1:
        raise ValueError("Expected one pnpm application lockfile document")
    (destination / "frontend/pnpm-lock.yaml").write_text(application_documents[0].lstrip("\n"))


def input_hashes(directory: Path) -> dict[str, str]:
    return {
        str(path.relative_to(directory)): sha256(path)
        for path in sorted(directory.rglob("*")) if path.is_file()
    }


def image_digest(archive: Path) -> str:
    with tarfile.open(archive) as bundle:
        index_file = bundle.extractfile("index.json")
        if index_file is None:
            raise ValueError("The candidate is not an OCI image archive")
        manifests = json.load(index_file)["manifests"]
        if len(manifests) != 1 or not DIGEST.fullmatch(manifests[0]["digest"]):
            raise ValueError("Expected one OCI image manifest")
        digest = manifests[0]["digest"]
        manifest_file = bundle.extractfile("blobs/sha256/" + digest.removeprefix("sha256:"))
        if manifest_file is None or hashlib.sha256(manifest_file.read()).hexdigest() != digest[7:]:
            raise ValueError("OCI manifest checksum does not match")
        return digest


def unpack_oci(archive: Path, directory: Path) -> None:
    with tarfile.open(archive) as bundle:
        for member in bundle:
            if member.isdir() and member.name in ("blobs", "blobs/sha256"):
                continue
            if not member.isfile() or not re.fullmatch(r"index\.json|oci-layout|blobs/sha256/[0-9a-f]{64}", member.name):
                raise ValueError("Unexpected OCI archive member")
            stream = bundle.extractfile(member)
            if stream is None:
                raise ValueError("OCI archive member has no data")
            destination = directory / member.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("wb") as output:
                shutil.copyfileobj(stream, output)


def unpack_binary(archive: Path, destination: Path) -> None:
    with tarfile.open(archive) as bundle:
        members = bundle.getmembers()
        if len(members) != 1 or members[0].name != "package-r" or not members[0].isfile():
            raise ValueError("Expected one package-r binary in the release archive")
        binary = bundle.extractfile(members[0])
        if binary is None:
            raise ValueError("Release archive has no binary")
        destination.write_bytes(binary.read())
        destination.chmod(0o755)


def prepare(source: Path, candidate: Path, version: str, commit: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Expected a full source commit SHA")
    candidate.mkdir(parents=True, exist_ok=True)
    inputs(source, candidate / "inputs")
    with tarfile.open(candidate / "linux-amd64-package-r.tar.gz", "w:gz") as bundle:
        bundle.add(source / "package-r", arcname="package-r")
    write_json(candidate / "security-manifest.json", {
        "version": version,
        "commit": commit,
        "image": REPOSITORY,
        "image_digest": image_digest(candidate / "image.tar"),
        "image_archive_sha256": sha256(candidate / "image.tar"),
        "binary_archive_sha256": sha256(candidate / "linux-amd64-package-r.tar.gz"),
        "inputs": input_hashes(candidate / "inputs"),
    })


def candidate_manifest(candidate: Path) -> dict:
    manifest = json.loads((candidate / "security-manifest.json").read_text())
    if manifest["image"] != REPOSITORY:
        raise ValueError("Candidate image repository changed")
    if manifest["image_archive_sha256"] != sha256(candidate / "image.tar"):
        raise ValueError("Candidate image archive changed")
    if manifest["binary_archive_sha256"] != sha256(candidate / "linux-amd64-package-r.tar.gz"):
        raise ValueError("Candidate binary archive changed")
    if manifest["image_digest"] != image_digest(candidate / "image.tar"):
        raise ValueError("Candidate image digest changed")
    if manifest["inputs"] != input_hashes(candidate / "inputs"):
        raise ValueError("Candidate dependency inputs changed")
    return manifest


def duckdb_inventory(results: list[dict]) -> dict:
    packages = [package for result in results if result.get("Type") == "gobinary"
                for package in result.get("Packages") or []]
    versions = {}
    releases = {}
    native_module = DUCKDB_MODULES["native"]
    for component, module in DUCKDB_MODULES.items():
        # Daily scans also check published releases that bundle DuckDB 1.x.
        if component == "native" and releases["driver"] < 20000:
            module = "github.com/duckdb/duckdb-go-bindings/lib/linux-amd64"
            native_module = module
        found = {package.get("Version") for package in packages if package.get("Name") == module}
        if len(found) != 1 or not all(found):
            raise ValueError("missing or ambiguous DuckDB inventory: " + module)
        version = found.pop()
        major = "2" if component == "driver" else "0"
        match = re.fullmatch(r"v" + major + r"\.([1-9]\d{4,})\.\d+", version)
        if match is None:
            raise ValueError("unsupported DuckDB module version: " + module + "@" + version)
        versions[component] = version
        releases[component] = int(match[1])
    if len(set(releases.values())) != 1 or versions["bindings"] != versions["native"]:
        raise ValueError("DuckDB driver, bindings, and native library versions do not match")
    # Upstream encodes major, minor, and patch in the module's minor version.
    release = releases["native"]
    return {
        "version": f"{release // 10000}.{release // 100 % 100}.{release % 100}",
        "native_module": native_module,
        "native_module_version": versions["native"],
        "bindings_version": versions["bindings"],
        "driver_version": versions["driver"],
    }


def check_sbom(scope: str, sbom: dict, assessment: dict) -> None:
    if sbom.get("bomFormat") != "CycloneDX" or not sbom.get("components"):
        raise ValueError(scope + ": empty SBOM")
    if "duckdb" in assessment:
        native = assessment["duckdb"]
        if not any(component.get("name") == native["native_module"] and
                   component.get("version") == native["native_module_version"]
                   for component in sbom["components"]):
            raise ValueError(scope + ": missing DuckDB native library in SBOM")


def assess(scope: str, report: dict, frontend: Path) -> dict:
    results = report.get("Results") or []
    packages = [package for result in results for package in result.get("Packages") or []]
    expected = {"image": "gobinary", "go": "gobinary", "frontend": "pnpm"}[scope]
    if not any(result.get("Type") == expected and result.get("Packages") for result in results):
        raise ValueError(f"{scope}: missing {expected} package inventory")
    if scope in ("image", "go") and not any(
        package.get("Name") == "stdlib" and package.get("Version")
        for result in results if result.get("Type") == "gobinary"
        for package in result.get("Packages") or []
    ):
        raise ValueError(scope + ": missing Go standard library version")
    if scope == "image":
        os_info = report.get("Metadata", {}).get("OS") or {}
        if not os_info.get("Family") or not os_info.get("Name"):
            raise ValueError("image: missing OS identification")
        if not any(result.get("Class") == "os-pkgs" and result.get("Packages") for result in results):
            raise ValueError("image: missing OS package inventory")
        if os_info.get("EOSL"):
            raise ValueError("image: OS has reached end of support")
    if scope == "frontend":
        production = set(json.loads(frontend.read_text())["dependencies"])
        missing = production - {package["Name"] for package in packages}
        if missing:
            raise ValueError("frontend: production dependencies missing: " + ", ".join(sorted(missing)))
    findings = [{**finding, "Target": result.get("Target", "")} for result in results
                for finding in result.get("Vulnerabilities") or []]
    blocking = [finding for finding in findings if finding["Severity"] == "CRITICAL" or
                (finding["Severity"] == "HIGH" and (finding.get("FixedVersion") or "").strip())]
    unfixed_high = [finding for finding in findings if finding["Severity"] == "HIGH" and
                    not (finding.get("FixedVersion") or "").strip()]
    assessment = {
        "packages": len(packages),
        "blocking": len(blocking),
        "blocking_findings": blocking,
        "ids": sorted({finding["VulnerabilityID"] for finding in blocking}),
        "unfixed_high": len(unfixed_high),
        "unfixed_high_findings": unfixed_high,
        "unfixed_high_ids": sorted({finding["VulnerabilityID"] for finding in unfixed_high}),
    }
    if scope in ("image", "go"):
        assessment["duckdb"] = duckdb_inventory(results)
    return assessment


def write_scan_summary(reports: Path, summary: dict) -> None:
    database = summary.get("scanner", {}).get("VulnerabilityDB") or {}
    database_updated = database.get("UpdatedAt") or "Unavailable"
    lines = ["# Security scan", "", "Result: **" + ("PASS" if summary["passed"] else "FAIL") + "**", "",
             f"Trivy vulnerability database updated: `{database_updated}`", ""]
    if summary.get("tag_only"):
        lines.extend(["Tag-only scan. The published image digest and artifact checksums are unverified.", ""])
    lines.extend(["Counts are package occurrences. Unfixed HIGH includes accepted findings.", "",
                  "| Scope | Packages | Blocking | Accepted | Unfixed HIGH |", "| --- | ---: | ---: | ---: | ---: |"])
    for scope, assessment in summary["scopes"].items():
        lines.append(f"| {scope} | {assessment['packages']} | {assessment['blocking']} | "
                     f"{len(assessment['accepted'])} | {assessment['unfixed_high']} |")
    blocking = [(scope, finding) for scope, assessment in summary["scopes"].items()
                for finding in assessment["blocking_findings"]]
    if blocking:
        lines.extend(["", "## Blocking vulnerabilities", "",
                      "| Scope | Advisory | Severity | Package | Installed version | Fixed version |",
                      "| --- | --- | --- | --- | --- | --- |"])
    for scope, finding in blocking:
        cells = (scope, finding["VulnerabilityID"], finding["Severity"], finding.get("PkgName") or "Unknown",
                 finding.get("InstalledVersion") or "Unknown", (finding.get("FixedVersion") or "").strip() or "No fix listed")
        lines.append("| " + " | ".join(escape(" ".join(cell.split())).replace("|", "&#124;") for cell in cells) + " |")
    findings = [finding for assessment in summary["scopes"].values() for finding in assessment["accepted"]]
    if findings:
        lines.extend(["", "## Accepted findings", ""])
    for finding in findings:
        entry = finding["exception"]
        lines.append(f"- `{entry['scope']}`: {finding['VulnerabilityID']} ({finding['Severity']}), "
                     f"`{finding.get('PkgName', '')}` `{finding.get('InstalledVersion', '')}`, "
                     f"accepted on {entry['accepted_on']} by {entry['accepted_by']}.")
    if summary["errors"]:
        lines.extend(["", "## Errors", "", *["- " + error for error in summary["errors"]]])
    lines.extend(["", "Full reports and policy are retained with scan-summary.json."])
    (reports / "summary.md").write_text("\n".join(lines) + "\n")


def scan(image: list[str], directory: Path, reports: Path, trivy: str, go_directory: Path, binding: str = "",
         image_reference: str | None = None, release: dict | None = None) -> int:
    try:
        reports.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise ValueError(f"Use a new report directory: {reports}") from error
    if release is not None:
        write_json(reports / "release.json", release)
    scanned_at = datetime.now(UTC)
    summary = {"passed": False, "candidate_manifest_sha256": binding, "scopes": {}, "errors": [],
               "image": image_reference, "scanned_at": scanned_at.isoformat()}
    if release is not None:
        summary["tag_only"] = release["tag_only"]
    exceptions = {}
    policy_path = reports / VULNERABILITY_EXCEPTIONS.name
    try:
        policy = VULNERABILITY_EXCEPTIONS.read_bytes()
        policy_path.write_bytes(policy)
        summary["vulnerability_exceptions_sha256"] = hashlib.sha256(policy).hexdigest()
        exceptions = parse_vulnerability_exceptions(policy)
    except (ValueError, OSError) as error:
        summary["errors"].append("vulnerability exception policy: " + str(error))
    if image_reference is not None and not IMMUTABLE_IMAGE.fullmatch(image_reference):
        summary["errors"].append("vulnerability exception policy: image scope requires an immutable image")
    targets = {"image": ["image", *image], "go": ["rootfs", str(go_directory / "package-r")], "frontend": ["fs", str(directory / "frontend")]}
    for scope, target in targets.items():
        report_path = reports / f"{scope}.json"
        sbom_path = reports / f"{scope}.cdx.json"
        try:
            subprocess.run([
                trivy, *target, "--config", "", "--cache-dir", "build/trivy-cache",
                "--scanners", "vuln", "--list-all-pkgs", "--ignore-unfixed=false",
                "--ignorefile", "/dev/null", "--exit-code", "0", "--timeout", "10m",
                "--severity", "UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL",
                *(["--include-dev-deps=false"] if target[0] == "fs" else []),
                "--format", "json", "--output", str(report_path),
            ], check=True)
            report = json.loads(report_path.read_text())
            # Save the inventory before applying the blocking policy.
            subprocess.run([trivy, "convert", "--format", "cyclonedx", "--output", str(sbom_path), str(report_path)], check=True)
            sbom = json.loads(sbom_path.read_text())
            assessment = assess(scope, report, directory / "frontend/package.json")
            check_sbom(scope, sbom, assessment)
            exception_scope = image_reference if scope == "image" else scope
            assessment = apply_vulnerability_exceptions(assessment, report, exception_scope, exceptions, scanned_at.date())
            summary["scopes"][scope] = assessment
            print(scope + ": " + json.dumps(summary["scopes"][scope]), flush=True)
        except (subprocess.CalledProcessError, ValueError, KeyError, TypeError, OSError) as error:
            summary["errors"].append(f"{scope}: {error}")
    try:
        version = subprocess.run(
            [trivy, "version", "--format", "json", "--cache-dir", "build/trivy-cache"],
            capture_output=True, text=True, check=True,
        )
        summary["scanner"] = json.loads(version.stdout)
    except (subprocess.CalledProcessError, ValueError, OSError) as error:
        summary["errors"].append("scanner metadata: " + str(error))
    summary["passed"] = not summary["errors"] and all(
        scope in summary["scopes"] and summary["scopes"][scope]["blocking"] == 0 for scope in SCOPES
    )
    report_names = {f"{scope}{suffix}" for scope in SCOPES for suffix in (".json", ".cdx.json")}
    report_names.add(VULNERABILITY_EXCEPTIONS.name)
    if release is not None:
        report_names.add("release.json")
    summary["reports"] = {name: sha256(reports / name) for name in sorted(report_names) if (reports / name).is_file()}
    write_json(reports / "scan-summary.json", summary)
    write_scan_summary(reports, summary)
    for error in summary["errors"]:
        print(error, file=sys.stderr)
    return 0 if summary["passed"] else 1


def verify(candidate: Path, reports: Path, today: date | None = None) -> dict:
    manifest = candidate_manifest(candidate)
    summary = json.loads((reports / "scan-summary.json").read_text())
    if summary.get("passed") is not True or summary.get("errors") or summary.get("candidate_manifest_sha256") != sha256(candidate / "security-manifest.json"):
        raise ValueError("The candidate has no matching successful scan")
    expected = {f"{scope}{suffix}" for scope in SCOPES for suffix in (".json", ".cdx.json")}
    expected.add(VULNERABILITY_EXCEPTIONS.name)
    if set(summary["reports"]) != expected:
        raise ValueError("The scan does not contain all reports and SBOMs")
    for name, digest in summary["reports"].items():
        if sha256(reports / name) != digest:
            raise ValueError("Security report changed: " + name)
    reference = manifest["image"] + "@" + manifest["image_digest"]
    if summary.get("image") != reference:
        raise ValueError("The scan image does not match the candidate")
    verify_scan_policy(summary, reports, reference, candidate / "inputs/frontend/package.json", today)
    return manifest


def verify_scan_policy(summary: dict, reports: Path, reference: str, frontend: Path,
                       today: date | None = None) -> None:
    # Publication rechecks the current policy and acceptance dates.
    today = today or datetime.now(UTC).date()
    policy = VULNERABILITY_EXCEPTIONS.read_bytes()
    policy_hash = hashlib.sha256(policy).hexdigest()
    if (summary.get("vulnerability_exceptions_sha256") != policy_hash or
            summary["reports"][VULNERABILITY_EXCEPTIONS.name] != policy_hash):
        raise ValueError("Vulnerability exception policy changed; rescan the candidate")
    exceptions = parse_vulnerability_exceptions(policy)
    for scope in SCOPES:
        sbom = json.loads((reports / f"{scope}.cdx.json").read_text())
        report = json.loads((reports / f"{scope}.json").read_text())
        assessment = assess(scope, report, frontend)
        check_sbom(scope, sbom, assessment)
        exception_scope = reference if scope == "image" else scope
        result = apply_vulnerability_exceptions(assessment, report, exception_scope, exceptions, today)
        if result["blocking"]:
            raise ValueError(f"Unaccepted findings remain: {scope}")


def read_release_manifest(path: Path, allow_tag_only: bool) -> dict | None:
    try:
        manifest = json.loads(path.read_bytes())
    except FileNotFoundError as error:
        if allow_tag_only:
            return None
        raise ValueError(f"Missing published security manifest: {path}") from error
    if (not RELEASE.fullmatch(manifest["version"]) or manifest["image"] != REPOSITORY or
            not DIGEST.fullmatch(manifest["image_digest"]) or not re.fullmatch(r"[0-9a-f]{40}", manifest["commit"])):
        raise ValueError("Invalid release manifest identity")
    return manifest


def release_ref(tag: str, manifest_path: Path, allow_tag_only: bool = False) -> None:
    if not RELEASE.fullmatch(tag):
        raise ValueError("Invalid release tag")
    manifest = read_release_manifest(manifest_path, allow_tag_only)
    if manifest is not None:
        if manifest["version"] != tag:
            raise ValueError("Release manifest does not match the requested release")
        print("commit=" + manifest["commit"])
        print("image=" + REPOSITORY + "@" + manifest["image_digest"])
    else:
        print("commit=" + tag)
        print("image=" + REPOSITORY + ":" + tag)


def select_releases(releases: list[dict], tags: str = "", allow_tag_only: bool = False) -> dict:
    published = {
        release["tag_name"]: release for release in releases
        if not release["draft"] and RELEASE.fullmatch(release["tag_name"])
    }
    if allow_tag_only and not tags.strip():
        raise ValueError("Tag-only scans require explicit published release tags")
    if tags.strip():
        selected = list(dict.fromkeys(re.split(r"[\s,]+", tags.strip())))
        missing = set(selected) - published.keys()
        if missing:
            raise ValueError("Unknown published release tags: " + ", ".join(sorted(missing)))
    else:
        def version(tag):
            return tuple(int(part) if part is not None else -1 for part in RELEASE.fullmatch(tag).groups())

        stable = [tag for tag, release in published.items()
                  if version(tag)[3] == -1 and not release["prerelease"]]
        selected = [max(stable, key=version)] if stable else []
        candidates = [tag for tag in published if version(tag)[3] != -1 and
                      (not selected or version(tag)[:3] > version(selected[0])[:3])]
        if candidates:
            selected.append(max(candidates, key=version))
    if not selected:
        raise ValueError("No published artifacts selected; a stable release or release candidate is required")
    include = []
    for tag in selected:
        manifest = any(asset["name"] == "security-manifest.json" for asset in published[tag]["assets"])
        include.append({"tag": tag, "manifest": manifest, "allow_tag_only": allow_tag_only and not manifest})
    return {"include": include}


def rescan_release(source: Path, binary: Path, image: str, manifest_path: Path, reports: Path,
                   trivy: str, allow_tag_only: bool) -> int:
    manifest = read_release_manifest(manifest_path, allow_tag_only)
    commit = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    binary_hash = sha256(binary)
    if manifest is not None:
        if commit != manifest["commit"]:
            raise ValueError("Source checkout does not match the published release commit")
        reference = REPOSITORY + "@" + manifest["image_digest"]
        if image != reference or binary_hash != manifest["binary_archive_sha256"]:
            raise ValueError("Published release image or binary archive does not match the manifest")
    else:
        reference = None
        prefix = REPOSITORY + ":"
        if not image.startswith(prefix) or not RELEASE.fullmatch(image.removeprefix(prefix)):
            raise ValueError("A tag-only scan requires a versioned packageR image tag")
    with tempfile.TemporaryDirectory(prefix="package-r-rescan-") as directory:
        staged = Path(directory)
        inputs(source, staged)
        hashes = input_hashes(staged)
        if manifest is not None and manifest["inputs"] != hashes:
            raise ValueError("Published release dependency inputs changed")
        unpack_binary(binary, staged / "go/package-r")
        release = {"commit": commit, "image": image, "inputs": hashes, "binary_archive_sha256": binary_hash,
                   "tag_only": manifest is None}
        return scan(["--image-src", "remote", "--platform", "linux/amd64", image], staged, reports, trivy,
                    go_directory=staged / "go", image_reference=reference, release=release)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare_parser = commands.add_parser("prepare")
    prepare_parser.add_argument("--source", type=Path, required=True)
    prepare_parser.add_argument("--candidate", type=Path, required=True)
    prepare_parser.add_argument("--version", required=True)
    prepare_parser.add_argument("--commit", required=True)
    for name in ("scan", "verify"):
        command = commands.add_parser(name)
        command.add_argument("--candidate", type=Path, required=True)
        command.add_argument("--reports", type=Path, required=True)
        if name == "scan":
            command.add_argument("--trivy", required=True)
    ref_parser = commands.add_parser("release-ref")
    ref_parser.add_argument("--tag", required=True)
    ref_parser.add_argument("--manifest", type=Path, required=True)
    ref_parser.add_argument("--allow-tag-only", action="store_true")
    releases_parser = commands.add_parser("releases")
    releases_parser.add_argument("--tags", default="", help="Published tags to scan instead of the supported releases.")
    releases_parser.add_argument("--allow-tag-only", action="store_true")
    rescan = commands.add_parser("rescan")
    rescan.add_argument("--source", type=Path, required=True)
    rescan.add_argument("--binary", type=Path, required=True)
    rescan.add_argument("--image", required=True)
    rescan.add_argument("--manifest", type=Path, required=True)
    rescan.add_argument("--reports", type=Path, required=True)
    rescan.add_argument("--trivy", required=True)
    rescan.add_argument("--allow-tag-only", action="store_true")
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.source, args.candidate, args.version, args.commit)
    elif args.command == "scan":
        manifest = candidate_manifest(args.candidate)
        with tempfile.TemporaryDirectory(prefix="package-r-binary-scan-") as directory:
            go_directory = Path(directory) / "go"
            image_directory = Path(directory) / "image"
            unpack_oci(args.candidate / "image.tar", image_directory)
            shutil.copytree(args.candidate / "inputs/go", go_directory, dirs_exist_ok=True)
            unpack_binary(args.candidate / "linux-amd64-package-r.tar.gz", go_directory / "package-r")
            return scan(["--input", str(image_directory)], args.candidate / "inputs", args.reports, args.trivy, go_directory,
                        sha256(args.candidate / "security-manifest.json"), manifest["image"] + "@" + manifest["image_digest"])
    elif args.command == "verify":
        verify(args.candidate, args.reports)
    elif args.command == "release-ref":
        release_ref(args.tag, args.manifest, args.allow_tag_only)
    elif args.command == "releases":
        releases = [release for page in json.load(sys.stdin) for release in page]
        print(json.dumps(select_releases(releases, args.tags, args.allow_tag_only)))
    elif args.command == "rescan":
        return rescan_release(args.source, args.binary, args.image, args.manifest, args.reports, args.trivy, args.allow_tag_only)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
