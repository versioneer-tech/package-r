"""Publish the saved candidate and reports without replacing existing bytes."""

import argparse
import gzip
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

import release_checks
import security


def run(arguments, **options):
    return subprocess.run([str(value) for value in arguments], check=True, **options)


def report_archive(reports: Path, target: Path) -> None:
    # File order and headers must not change when the same reports are retried.
    with target.open("wb") as output, gzip.GzipFile(fileobj=output, mode="wb", mtime=0, filename="") as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as bundle:
            for path in sorted(reports.rglob("*")):
                if path.is_symlink() or (not path.is_file() and not path.is_dir()):
                    raise ValueError("Unexpected security report member")
                if path.is_file():
                    member = tarfile.TarInfo("scan-records/" + path.relative_to(reports).as_posix())
                    member.size = path.stat().st_size
                    member.mode = 0o644
                    with path.open("rb") as source:
                        bundle.addfile(member, source)


def image_digest(reference: str, authfile: Path) -> str | None:
    result = subprocess.run([
        "skopeo", "inspect", "--authfile", str(authfile), "--format", "{{.Digest}}", "docker://" + reference,
    ], capture_output=True, text=True, check=False)
    if result.returncode:
        if any(message in result.stderr.lower() for message in
               ("manifest unknown", "manifest_unknown", "name unknown", "name_unknown")):
            return None
        raise ValueError("Cannot establish whether the release image exists: " + reference)
    digest = result.stdout.strip()
    if not security.DIGEST.fullmatch(digest):
        raise ValueError("Invalid registry image digest: " + reference)
    return digest


def check_images(references: list[str], expected: str, authfile: Path) -> None:
    for reference in references:
        actual = image_digest(reference, authfile)
        if actual is not None and actual != expected:
            raise ValueError("Existing release image has another digest: " + reference)


def upload_assets(repository: str, tag: str, assets: list[Path], notes: Path) -> bool:
    view = ["gh", "release", "view", tag, "--repo", repository, "--json", "isDraft,assets"]
    result = subprocess.run(view, capture_output=True, text=True, check=False)
    if result.returncode:
        if "release not found" not in result.stderr.lower():
            raise ValueError("Cannot establish whether the release exists")
        run(["gh", "release", "create", tag, "--repo", repository, "--verify-tag", "--draft",
             "--title", tag, "--generate-notes", "--notes-file", notes,
             "--prerelease=" + str("-rc." in tag).lower()])
        result = run(view, capture_output=True, text=True)
    info = json.loads(result.stdout)
    existing = [asset["name"] for asset in info["assets"]]
    expected = {path.name for path in assets}
    if len(set(existing)) != len(existing) or set(existing) - expected:
        raise ValueError("Release has unexpected or duplicate assets")
    if existing and "publication.json" not in existing:
        raise ValueError("Existing assets have no saved candidate/report identity")
    if not info["isDraft"] and set(existing) != expected:
        raise ValueError("Published release is missing a checked asset")
    # Compare every existing asset before uploading anything else.
    with tempfile.TemporaryDirectory(prefix="package-r-release-assets-") as temporary:
        for path in assets:
            if path.name in existing:
                run(["gh", "release", "download", tag, "--repo", repository,
                     "--pattern", path.name, "--dir", temporary])
                if security.sha256(Path(temporary) / path.name) != security.sha256(path):
                    raise ValueError("Existing release asset differs: " + path.name)
        for path in assets:
            if path.name not in existing:
                run(["gh", "release", "upload", tag, "--repo", repository, path])
    return info["isDraft"]


def publish(repository: str, tag: str, commit: str, candidate: Path, reports: Path,
            candidate_id: str, reports_id: str, notes: Path, authfile: Path, promote_latest: bool) -> None:
    if not security.RELEASE.fullmatch(tag) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid release identity")
    if not all(re.fullmatch(r"[1-9][0-9]*", value) for value in (candidate_id, reports_id)):
        raise ValueError("Saved candidate and report artifact IDs are required")
    manifest = security.verify(candidate, reports)
    if manifest["version"] != tag or manifest["commit"] != commit:
        raise ValueError("Candidate does not match the release tag and commit")
    release_checks.require_protected_branch(repository, commit)
    references = [manifest["image"] + ":" + tag + suffix for suffix in ("-amd64", "")]
    check_images(references, manifest["image_digest"], authfile)
    with tempfile.TemporaryDirectory(prefix="package-r-publication-") as temporary:
        directory = Path(temporary)
        publication = directory / "publication.json"
        security.write_json(publication, {
            "candidate_artifact_id": candidate_id, "reports_artifact_id": reports_id,
            "commit": commit, "image_digest": manifest["image_digest"],
            "candidate_manifest_sha256": security.sha256(candidate / "security-manifest.json"),
            "scan_summary_sha256": security.sha256(reports / "scan-summary.json"),
        })
        archive = directory / "security-reports.tar.gz"
        report_archive(reports, archive)
        # Upload identity first so even an interrupted draft is tied to this pair.
        assets = [publication, candidate / "linux-amd64-package-r.tar.gz", candidate / "security-manifest.json",
                  *[reports / f"{scope}.cdx.json" for scope in security.SCOPES], archive]
        checksums = directory / "release-checksums.txt"
        checksums.write_text("".join(f"{security.sha256(path)}  {path.name}\n"
                                     for path in sorted(assets, key=lambda path: path.name)))
        assets.append(checksums)
        draft = upload_assets(repository, tag, assets, notes)
        for reference in references:
            check_images([reference], manifest["image_digest"], authfile)
            if image_digest(reference, authfile) is None:
                run(["skopeo", "copy", "--all", "--preserve-digests", "--authfile", authfile,
                     "oci-archive:" + str(candidate / "image.tar"), "docker://" + reference])
            if image_digest(reference, authfile) != manifest["image_digest"]:
                raise ValueError("Registry did not preserve the checked image digest")
        if draft:
            run(["gh", "release", "edit", tag, "--repo", repository, "--draft=false",
                 "--latest=" + str(promote_latest and "-rc." not in tag).lower()])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repository", "tag", "commit", "candidate-id", "reports-id"):
        parser.add_argument("--" + name, required=True)
    for name, default in (("candidate", "dist/candidate"), ("reports", "build/security"),
                          ("notes", "dist/release-notes.md")):
        parser.add_argument("--" + name, type=Path, default=Path(default))
    parser.add_argument("--authfile", type=Path, required=True)
    parser.add_argument("--promote-latest", choices=("true", "false"), required=True)
    args = parser.parse_args()
    publish(args.repository, args.tag, args.commit, args.candidate, args.reports, args.candidate_id,
            args.reports_id, args.notes, args.authfile, args.promote_latest == "true")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
