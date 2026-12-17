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

See [CI](CONTRIBUTING.md#continuous-integration) and the
[local check procedure](CONTRIBUTING.md#run-checks-locally).

### Candidate build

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

### Scan policy

CRITICAL and HIGH findings block release until fixed or covered by a current
risk acceptance. All findings stay in the reports.

Secret findings, unsupported image OS, failed checks, and missing required
inventories, reports, or SBOMs also block release.

Keep temporary risk acceptances in
[vulnerability-exceptions.json](scripts/vulnerability-exceptions.json).
Record the acceptance date and reviewer email. All entries name the advisory
and severity. A dependency exception is required for an unfixed HIGH and must
match the scan scope, inventory checksum, package, and installed version.
An image exception for a CRITICAL or a fixable HIGH finding must match the
exact image digest. Give a reason when deferring an available fix. Review
entries periodically against the current candidate and supported releases.
Remove entries when these scans no longer need them.

### DuckDB native library

The image and binary inventories must identify DuckDB's driver, bindings,
and Linux AMD64 native module for the same DuckDB release. Bindings and native
module versions must match; both Go SBOMs and the summary record the native
module. These checks do not scan DuckDB's C++ code or extensions separately.

### Release gate

Follow the [release procedure](CONTRIBUTING.md#releases). Checking jobs have
read permissions. Publication jobs receive write permissions for their outputs.
Release checks apply to the saved candidate and cannot prevent registry tag
changes outside the workflow.

### Daily release scans

Daily scans select the latest stable `vnext` release plus the newest RC for a
newer version, or only the newest RC when no stable exists. They compare
versions numerically and skip drafts and superseded RCs. No selected published
artifacts is an error, including when the repository has no releases.

Scans require the release manifest and verify the source commit, binary archive
and dependency input checksums, and image digest. The
[manual rescan procedure](CONTRIBUTING.md#rescan-a-published-release) explains
how to select published tags and opt in to a tag-only scan for an older
release. Tag-only results cannot verify immutable release identity or use
digest-scoped exceptions.

Missing artifacts or blocking results fail the workflow. Scans do not rebuild,
remove, or replace releases. A finding can require a new release; a default-branch
fix does not change an existing artifact.

### Reports and retention

Trivy reports and CycloneDX JSON SBOMs are in `build/security/`.
`scan-summary.json` records findings, matching exceptions, scanner and database
versions, and policy and report checksums.
`summary.md` lists blocking findings and the Trivy database update time.
govulncheck writes `build/go-vulnerabilities/govulncheck.txt`.

| Record | Retention |
| --- | --- |
| Candidate image, binary, manifest, and inputs | Actions artifacts, seven days |
| Trivy reports, policy, and SBOMs; govulncheck report | Actions artifacts, 90 days, including failed checks |
| Release binary, manifest, three SBOMs, scan record archive, `publication.json`, and `release-checksums.txt` | GitHub release assets |

### Limits

Scans detect known vulnerabilities in identified packages. Frontend development
and general build dependencies have no separate Trivy scan. Checksums identify
content, not who built it. CI does not sign images or generate build attestations.

External Actions and hooks use full SHAs; production base and Playwright images
use digests. Trivy and the shared rclone installer use fixed archive checksums.
