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
[public and composite example](docs/architecture/0002-publish-parquet-catalogs-as-stac.md#example-platform-with-keycloak).

## Release checks

The release workflow tests and scans saved artifacts before publication.
Daily scans check published releases with current vulnerability data.

### CI workflows

The [workflows](.github/workflows/) use the same Make targets as local checks.

| Workflow | Purpose |
| --- | --- |
| [pr-lint.yaml](.github/workflows/pr-lint.yaml) | Check Conventional Commit PR titles. |
| [pr.yaml](.github/workflows/pr.yaml) | Run checks for PRs and `main` pushes, manual runs, and release calls. |
| [security-check.yaml](.github/workflows/security-check.yaml) | Scan a supplied candidate and retain reports and inventories. |
| [go-vulnerabilities.yaml](.github/workflows/go-vulnerabilities.yaml) | Check Go source with govulncheck. |
| [tag.yaml](.github/workflows/tag.yaml) | Validate, build, scan, and publish a tagged release and its documentation. |
| [security-daily.yaml](.github/workflows/security-daily.yaml) | Rescan supported releases daily at 04:23 UTC, or manually. |
| [tool-updates.yaml](.github/workflows/tool-updates.yaml) | Report fixed-tool updates weekly, or manually. |

Full Tests runs include file and secret checks, Go and frontend lint, types,
strict documentation validation, units, Go race checks, API and browser tests,
a candidate build and smoke check, Trivy, and govulncheck.

Documentation-only changes run file, tooling, and documentation checks. Manual
Tests runs and release calls select all checks. `required_checks` rejects
failed, cancelled, missing, or unexpectedly skipped jobs. Require this status
in branch rules to block merges; workflow definitions alone do not establish
that merge rule. See the [test guide](tests/README.md) for suite scope.

### Candidate build

`make candidate` uses frozen frontend dependencies, embeds the frontend in the
Go binary with its signed DuckDB `httpfs` extension, and builds the Linux AMD64
OCI image. DuckDB requires CGO. Files are saved under `dist/candidate/`:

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
| HIGH without a fix | Report separately |
| MEDIUM, LOW, or UNKNOWN | Report |
| Unsupported image OS, scanner error, or missing required inventory, report, or SBOM | Block |

Required inventories include image OS packages, the versioned Go standard
library, and frontend production dependencies. All three reports and CycloneDX
JSON SBOMs must be present. Ignore lists do not suppress findings.

#### DuckDB native library

The image and binary inventories must identify DuckDB's driver, bindings,
and Linux AMD64 native module for the same DuckDB release. Bindings and native
module versions must match; both Go SBOMs and the summary record the native
module. These checks do not scan DuckDB's C++ code or extensions separately.
The candidate retains `httpfs` version, platform, archive and extracted-file
checksums, and license in `inputs/go/httpfs.json`. Runtime loading checks the
bundled checksums and DuckDB verifies the extension signature. Automatic
extension downloads are disabled.

### Temporary vulnerability exceptions

[scripts/vulnerability-exceptions.json](scripts/vulnerability-exceptions.json)
has an empty `exceptions` list until the repository owner accepts an image.
Schema 3 uses shared `owner`, `reason`, `mitigation`, `tracking`, `accepted_on`,
and `expires_on` fields. Complete these fields before adding an exact immutable
`image` reference such as `repository@sha256:<digest>`. A tag alone does not
qualify. Dates use ISO format; acceptance starts on `accepted_on` and ends at
the start of `expires_on`, in UTC.

An active exception accepts all blocking vulnerability findings in that exact
image scan until expiry, including newly discovered CRITICAL findings. It
cannot accept binary or frontend findings, govulncheck results, secrets,
unsupported OS, scanner failures, or missing inventory, reports, or SBOMs.

Scans retain complete reports, the policy, and its checksum. Summaries list
accepted findings, image identity, and expiry. Before publication,
`make security-verify` checks the current policy checksum and applies the
current policy and UTC date again. Any policy change requires another scan.
Expired or future acceptances leave findings blocking.

### Release gate

A pushed release tag starts this sequence:

1. Check default-branch protection. Reuse full Tests for the exact tagged
   commit from a `main` push, a manual `main` run, or an earlier release
   attempt. Wait up to 90 minutes for active main Tests. If only documentation
   checks ran, or no run exists, call the shared full Tests workflow at the
   tagged commit. A successful PR run alone does not qualify. Failed checks,
   unexpected skips, API errors, and timeouts block publication without a retry.
2. Recheck branch protection, then build and smoke-test the versioned candidate.
3. Scan it, retrieve the candidate and scan records by artifact ID, and run
   `make security-verify`. This checks saved contents and the current policy.
4. Copy the checked image without rebuilding it, preserve its digest, and
   publish the binary, manifest, three SBOMs, scan records, and release notes.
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
Retry a failed documentation job from the same run. Before retrying a release
job, inspect the saved candidate, manifest, and published assets: an existing
GitHub release can stop the retry. Do not substitute a new build. Complete
publication recovery is not automated.

### Sign commits

Use signed commits and unsigned Git tags. Configure an existing signing key
for this checkout; see [GitHub's GPG setup](https://docs.github.com/en/authentication/managing-commit-signature-verification/adding-a-gpg-key-to-your-github-account).
Keep the private key on your signing device.

```sh
git config --local user.signingkey YOUR_FULL_KEY_FINGERPRINT
git config --local commit.gpgsign true
```

CI does not verify commit or tag signatures. Signed-commit enforcement requires
the [GitHub signed commit rule](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-signed-commits).

### Create a release

Choose an unused version and add its changes under a matching
`## vnext.X.Y.Z - YYYY-MM-DD` heading in `CHANGELOG.md`. Check the notes:

```sh
release_tag=vnext.1.2.3
python3 scripts/release_notes.py "$release_tag"
```

Commit and push to `main`, and wait for its selected checks to pass. From a
clean checkout at that same commit, create and push the unsigned tag:

```sh
git -c tag.gpgSign=false tag "$release_tag"
git push origin "$release_tag"
```

The workflow reuses full validation or runs the missing full cycle. A
documentation-only commit needs no manual Tests run. The tag needs no message;
notes come from `CHANGELOG.md`. Later edits do not change a published release.

### Daily release scans

Daily scans select the latest stable `vnext` release plus the newest RC for a
newer version, or only the newest RC when no stable exists. They compare
versions numerically and skip drafts and superseded RCs.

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
findings, acceptances and expiry, policy and report checksums. `summary.md`
provides the job summary. govulncheck writes `build/security/govulncheck.txt`.

| Record | Retention |
| --- | --- |
| Candidate image, binary, manifest, and inputs | Actions artifacts, seven days |
| Trivy reports, policy, and SBOMs; govulncheck report | Actions artifacts, 90 days, including failed checks |
| Release binary, manifest, three SBOMs, and scan record archive | GitHub release assets |

### Limits

Scans detect known vulnerabilities in identified packages. Frontend development
and general build dependencies have no separate Trivy scan. Checksums identify
content, not who built it. CI does not sign images or generate build attestations.

External Actions and hooks use full SHAs; production base and Playwright images
use digests. Trivy and the shared rclone installer use fixed archive checksums.

## Developer checks

### Hooks

Install with `make hooks`. Commit hooks run file, Markdown, Dockerfile, secret,
Go, and frontend checks. They do not run tests, build the app, or check commit
messages or branch names. CI checks Conventional Commit PR titles separately.
Gitleaks scans staged content locally and repository files in CI, with redacted
output; neither scans full Git history.

Repository checks cover local documentation links, canonical URLs, strict link
validation, locked Python inputs, and immutable hook and Action references.
Appearance and wording are reviewed manually. After a documentation dependency
change, run `make docs-export` and review `docs/requirements.txt`.

Frontend lint caches unchanged files in `frontend/node_modules/.tmp/eslintcache`.
Delete that file to force a full lint run; type checks always cover the project.

### Run checks locally

Use the [required tools](README.md#setup). Full checks need Linux AMD64, Docker
Buildx, Skopeo, and a local daemon at `/var/run/docker.sock`. Screenshot
comparisons need the pinned Playwright CI container. From the repository root:

```bash
(
  set -e
  make check docs
  make setup-tests
  make test
  make vulncheck
  make candidate VERSION="snapshot-$(git rev-parse HEAD)"
  make smoke-candidate security security-verify
)
```

These targets do not publish. Saved candidates remain in `dist/candidate/`;
scan records remain in `build/security/`. See the [test guide](tests/README.md)
for individual suites and separate load tests.

Use `python3 scripts/ci-checks.py --base main`, or the known PR base, to select
checks. It includes committed, staged, unstaged, and untracked changes. For
`docs_only=true`, run `make lint-files test-tooling docs`; otherwise use the
full sequence above. Unknown files, empty or unavailable comparisons, dependency
and build inputs, and screenshot baselines require full checks.

For a local release rescan, put its source checkout at the release commit in
`build/release-source`, its published binary archive in
`build/release-metadata/linux-amd64-package-r.tar.gz`, and its manifest, when
available, in `build/release-metadata/security-manifest.json`. Run:

```bash
make security-rescan RELEASE_IMAGE='ghcr.io/versioneer-tech/package-r@sha256:<digest>'
```

Without a manifest, use the matching image tag instead of a digest.

### Cleanup

`make clean` removes binaries, build outputs, generated docs, and test reports.
It preserves downloaded fixtures, frontend and Python dependencies, and local
databases. Frontend `pnpm run clean` calls `make clean-frontend`.

### Dependency updates

[Dependabot](.github/dependabot.yml) checks image updates daily and language,
Action, hook, and Python dependencies monthly. Routine minor/patch updates are
grouped by ecosystem. Security-update PRs require the repository setting.
Publish a new release to deliver fixes.

The fixed-tool report checks `tools.mk`, [scripts/tools.json](scripts/tools.json),
and rclone versions without changing files. Run it with
`python3 scripts/check_tool_updates.py`. Review installer changes and checksums.
