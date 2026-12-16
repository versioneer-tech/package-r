# Security policy

## Supported releases

Security fixes apply to the latest stable packageR release.

## Report a vulnerability

Send reports to `oss@versioneer.at`. Do not open a public issue. Include the
affected version, expected and actual behavior, reproduction steps, and impact.
Do not include credentials, tokens, presigned URLs, or private data.

## Share access

Share and catalog routes do not need a packageR session token. A share password
adds a separate check. For a share protected by the platform, the gateway must protect
the browser, catalog, and asset routes and prevent direct access to packageR
that bypasses it. STAC authentication metadata only describes these rules.
S3 access requires its own policy. A presigned URL permits reads until it
expires, without another packageR or gateway login check.

Keep private files outside every anonymous shared tree. Omitting an asset
from a catalog does not restrict file access. See the
[public and enhanced example](docs/examples/stac/index.md#example-platform-with-keycloak).

## Release checks

The release workflow tests and scans saved artifacts before publication.
Daily scans check published releases with current vulnerability data.

### CI workflows

See [Contributing](CONTRIBUTING.md#continuous-integration) for workflow scope
and [local checks](CONTRIBUTING.md#run-checks-locally). The final
`required_checks` job rejects failed, cancelled, missing, or unexpectedly
skipped jobs. Merge enforcement also needs a branch rule that requires this
status; workflow definitions alone do not establish that rule.

### Candidate build

`make candidate` uses frozen frontend dependencies, embeds the frontend in the
Go binary, and builds the Linux AMD64 OCI image. DuckDB requires CGO. Files are
saved under `dist/candidate/`:

| File | Contents |
| --- | --- |
| `image.tar` | OCI image archive |
| `linux-amd64-package-r.tar.gz` | Production binary |
| `security-manifest.json` | Version, source commit, image digest, and checksums |
| `inputs/` | Go and frontend dependency scan inputs |

Before upload, `make smoke-candidate` runs the saved binary and image against
loopback rclone S3. It checks startup, version, health, embedded JavaScript,
and a public-share read. It removes its temporary processes and resources.
Later jobs retrieve artifacts by ID and verify their checksums and image digest.

The runtime image uses Distroless C++ for Debian 13 and runs without a shell
as UID 1000 and GID 100. The build supplies Debian's patched `libzstd1`,
OpenSSL libraries, legacy provider, and package records. The standalone binary needs the host libraries listed in the
[download guide](docs/how-to-guides/get-started.md#binary).

### Candidate scans

`make security` installs Trivy with the fixed version and archive checksums in
[scripts/tools.json](scripts/tools.json), then scans the saved candidate.
Manifest or installer changes trigger reinstallation.

| Scan | Coverage |
| --- | --- |
| Image | OS packages, compiled Go dependencies, and Go standard library |
| Standalone binary | Compiled Go dependencies and Go standard library |
| Frontend | Production dependencies from the pnpm lockfile |

The frontend scan uses the application lockfile document without changing the
source file. It excludes development dependencies. The image scan alone does
not cover the embedded frontend.

### Go source checks

`make vulncheck` runs pinned govulncheck with CGO enabled. Findings and scanner
errors fail independently of the Trivy severity policy. Full Tests runs check
the current commit; scheduled source checks use the default branch and do not
replace scans of published artifacts.

### Blocking policy and reports

All Trivy scans retain every severity and use this policy:

| Finding | Result |
| --- | --- |
| CRITICAL, with or without a fix | Block |
| HIGH with a fix | Block |
| HIGH without a fix | Block without a matching, current assessment; report separately |
| MEDIUM, LOW, or UNKNOWN | Report |
| Unsupported image OS, scanner error, or missing required inventory, report, or SBOM | Block |

[scripts/unfixed-high-assessments.json](scripts/unfixed-high-assessments.json)
contains separate assessment records in a schema 1 `assessments` list. Each
record needs `scope`, `dependencies_sha256`, `advisory`, `package`, `installed_version`,
`owner`, `reason`, and `expires_on`. Supply `mitigation` or a justified
`mitigation_unavailable_reason`. Advisory IDs must be CVE or GHSA identifiers.

Records match the advisory, package, installed version, and scope (`image`,
`go`, or `frontend`). `dependencies_sha256` is the scope's exact package
inventory checksum from `scan-summary.json`: package types, names, versions,
PURLs, source-package versions, architecture, and OS identity. It excludes scan
paths, timestamps, and the application's own Go module version, which embeds
the commit. A changed dependency inventory needs a new assessment. This permits
review before a release commit without embedding its future artifact digest.

The saved reports remain bound to the exact candidate. Missing, mismatched, or expired
assessments block the scan and publication. Expiry is the start of `expires_on`
in UTC. Publication checks the current records and date again; changed records
require another scan. These records cannot accept CRITICAL or fixable HIGH
findings. An empty assessment list grants no acceptance and needs no dates.

Required inventories include image OS packages, the versioned Go standard
library, and frontend production dependencies. All three reports and CycloneDX
JSON SBOMs must be present. Ignore lists do not suppress findings.

#### DuckDB native library

The image and binary inventories must identify DuckDB's driver, bindings,
and Linux AMD64 native module for the same DuckDB release. Bindings and native
module versions must match; both Go SBOMs and the summary record the native
module. These checks do not scan DuckDB's C++ code or extensions separately.

### Temporary vulnerability exceptions

[scripts/vulnerability-exceptions.json](scripts/vulnerability-exceptions.json)
has an empty `exceptions` list until the repository owner accepts an image.
Schema 4 uses shared `owner`, `reason`, `mitigation`, `tracking`, `accepted_on`,
and `expires_on` fields. Complete these fields before adding an exact immutable
`image` reference such as `repository@sha256:<digest>`. Each entry must also
contain a nonempty `cves` list of unique CVE or GHSA identifiers. A tag alone
does not qualify. An empty exception policy needs no assessment fields or
review dates. Dates use ISO format; acceptance starts on `accepted_on` and ends at
the start of `expires_on`, in UTC.

An active exception accepts only the listed advisories in that exact image
scan until expiry. Newly discovered advisories remain blocking. It
cannot accept binary or frontend findings, govulncheck results, secrets,
unsupported OS, scanner failures, or missing inventory, reports, or SBOMs.

Scans retain complete reports, the policy, and its checksum. Summaries list
accepted findings, image identity, and expiry. Before publication,
`make security-verify` checks the current policy checksum and applies the
current policy and UTC date again. Any policy change requires another scan.
Expired or future acceptances leave findings blocking.

### Release gate

A pushed release tag starts this sequence:

1. Check default-branch protection and verify that the release commit is an
   ancestor of its current head. Reuse full Tests for the exact tagged
   commit from a `main` push, a manual `main` run, or an earlier release
   attempt. Wait up to 90 minutes for active main Tests. If only documentation
   checks ran, or no run exists, call the shared full Tests workflow at the
   tagged commit. A successful PR run alone does not qualify. Failed checks,
   incomplete prior full-test attempts, unexpected skips, API errors, and
   timeouts block publication without an automatic full-CI fallback.
2. Recheck branch protection and ancestry, then build and smoke-test the versioned candidate.
3. Scan it, retrieve the candidate and scan records by artifact ID, and run
   `make security-verify`. This checks saved contents and the current policy.
4. Recheck protection, ancestry, and security policy. Reject versioned image
   tags with a different digest. Upload the binary, manifest, three SBOMs,
   scan records, checksums, and artifact IDs to a draft release. Copy the
   checked image without rebuilding it, preserve its digest, then publish the draft.
5. Publish versioned documentation after the artifacts.

`required_publication` rejects failed, cancelled, missing, or unexpectedly
skipped jobs. Only the optional full Tests cycle can be skipped when CI is reused.

Publication is queued without cancelling an active release. Before moving
`latest`, jobs compare numeric versions in GitHub releases, documentation,
and the current image label. Older stable releases and RCs cannot move stable
aliases backward. Documentation retries check current versions again.
Checking jobs have read permissions; only publication jobs receive writes.

Notes use the matching CHANGELOG section plus GitHub's generated notes. RCs
can use the base version's section. A missing or empty section blocks release.
Images receive the release tag and an additional `-amd64` tag; RCs are prereleases.

If publication fails partway, some destinations can already contain artifacts.
Retries compare existing asset bytes and versioned image digests. They do not
replace differing content or add missing assets to an already published release.
`publication.json` binds the draft to the saved candidate/report artifact IDs
and hashes. The report archive has fixed headers and file order, so retries
produce the same bytes. See [release recovery](CONTRIBUTING.md#retry-publication)
for the supported retry procedure. These checks do not lock registry tags
against changes made outside this workflow.

### Daily release scans

Daily scans select the latest stable `vnext` release plus the newest RC for a
newer version, or only the newest RC when no stable exists. They compare
versions numerically and skip drafts and superseded RCs. No selected published
artifacts is an error, including when the repository has no releases.

For older published versions, set the manual `release-tags` input to
comma-separated tags. Empty input uses the default selection; unknown tags fail.
Scans use the release manifest's source commit, hashes, and immutable image
digest. Without a manifest, they use the image tag, published binary, and tagged
dependency inputs; tag-based scans cannot use image exceptions.

Missing artifacts or blocking results fail the workflow. Scans do not rebuild,
remove, or replace releases. A finding can require a new release; a default-branch
fix does not change an existing artifact.

### Reports and retention

Trivy reports and CycloneDX JSON SBOMs are in `build/security/`.
`scan-summary.json` records results, scanner/database versions, unfixed HIGH
findings, assessments, acceptances and expiry, policy and report checksums. `summary.md`
provides the job summary. govulncheck writes `build/security/govulncheck.txt`.

| Record | Retention |
| --- | --- |
| Candidate image, binary, manifest, and inputs | Actions artifacts, seven days |
| Trivy reports, policies, and SBOMs; govulncheck report | Actions artifacts, 90 days, including failed checks |
| Release binary, manifest, three SBOMs, scan record archive, `publication.json`, and `release-checksums.txt` | GitHub release assets |

### Limits

Scans detect known vulnerabilities in identified packages. Frontend development
and general build dependencies have no separate Trivy scan. Checksums identify
content, not who built it. CI does not sign images or generate build attestations.

External Actions and hooks use full SHAs; production base and Playwright images
use digests. Trivy and the shared rclone installer use fixed archive checksums.
