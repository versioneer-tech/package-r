# Contributing

Use GitHub issues for bug reports and feature requests. For a bug, include the
affected version, steps to reproduce it, and the expected and actual results.
Use synthetic data and remove credentials, tokens, and presigned URLs.

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## Pull requests

Start from the latest `main` and keep each pull request focused on one change.
Explain the problem, how the change fixes it, and which checks you ran.
Use a Conventional Commit title, such as `fix: handle empty catalogs`.

Use the [setup below](#setup) and run the applicable
[local CI checks](#run-checks-locally). State any checks you could
not run and the reason.

Add tests for new behavior, bug fixes, and failures that could affect users or
releases. Use clear names and small examples. Check the result and avoid tests
that just repeat the code.

Update the documentation when public behavior changes. Preserve the
Apache-2.0 license and required upstream notices.

## Development

Run commands from the repository root. The backend uses Go and CGO; the
frontend uses Vue and pnpm. Python tools use the root uv lockfile.

### Setup

Install only the host tools needed for your task. Make installs the pinned Go
linters in `tools/bin/`. pnpm installs frontend tools from its frozen lockfile;
uv supplies the `docs`, `tools`, and `test` groups in `.venv`.

| Task | Prerequisites |
| --- | --- |
| Go build, unit tests, or race checks | Go from [go.mod](go.mod), a C/C++ toolchain, and binutils. DuckDB needs CGO. The full suite and release binary need glibc 2.38 or newer and libstdc++ with `GLIBCXX_3.4.32` support. |
| Frontend build or lint | Node.js and pnpm from [frontend/package.json](frontend/package.json). Allowed dependency build scripts are in [pnpm-workspace.yaml](frontend/pnpm-workspace.yaml). |
| Documentation and repository tools | Python 3.11 or newer and [uv](https://docs.astral.sh/uv/getting-started/installation/). Run `uv sync --locked`; no environment activation is needed. |
| Local app, API, or browser tests | rclone 1.76 or newer for loopback S3, plus curl and jq. Set `RCLONE_BIN` to an absolute path if needed. No cloud account is used. |
| Browser tests | Chromium and its system libraries. `make setup-tests` installs them if needed and can ask for `sudo`. CI supplies the pinned Playwright Ubuntu 24.04 container. |
| Scientific test fixtures | `make setup-tests` downloads missing Vienna Sentinel-2 data with locked Python tools. This needs network access. Tests copy the fixtures and keep the source data unchanged. |
| Production candidate and scans | Linux AMD64, Docker with Buildx, and Skopeo. Smoke checks need the local daemon at `/var/run/docker.sock`; Trivy is installed by Make after a checksum check. |

Prepare Python and frontend tools, then install the file hooks:

```bash
uv sync --locked
pnpm --dir frontend install --frozen-lockfile
make hooks
```

### Build and run

Build the frontend and embed it in `./package-r`:

```bash
make build
./package-r version
```

For a local run, start loopback S3 in a separate terminal:

```bash
mkdir -p local-s3/data
rclone serve s3 ./local-s3 --addr 127.0.0.1:19100 \
  --auth-key my-access-key,my-secret-key --config /dev/null
```

The `local-s3/data` directory is the `data` bucket. Put files there to make
them available to packageR.

In the packageR terminal, use synthetic credentials and a separate state path:

```bash
export AWS_ACCESS_KEY_ID=my-access-key
export AWS_SECRET_ACCESS_KEY=my-secret-key
export AWS_REGION=eu-central-1
export AWS_ENDPOINT_URL=http://127.0.0.1:19100
mkdir -p local-state
./package-r --database=local-state/package-r.db config init --root=data
./package-r --database=local-state/package-r.db users add admin my-password \
  --perm.create=true --perm.rename=true --perm.modify=true --perm.delete=true
./package-r --database=local-state/package-r.db --address=127.0.0.1
```

Open `http://127.0.0.1:8888` and sign in with `admin` and `my-password`.
Stop both processes with Ctrl+C. The database and local S3 files remain for
the next run.

### VS Code

Download the [test data](tests/README.md#test-data) first. In Terminal →
Run Task, run setup local development once. This task installs frontend
dependencies, builds the frontend and backend, and prepares the local database,
account, and Vienna demo share. It uses local S3 with synthetic credentials.
This demo includes the cropped source assets and upstream overviews. The
[public and enhanced examples](docs/examples/stac/index.md) use separate
exports with different access rules.

Then press F5 and select PackageR. Each launch starts local S3 and
builds the debug executable. It does not install dependencies or change the
database. Stop debugging to stop local S3. Sign in with `admin` and
`my-password`.

After Go changes, restart debugging. After frontend changes, run
`make build-frontend` and reload the browser. After frontend dependency
changes, run the same command to install from the lockfile and rebuild.
Rerun the setup task if the local database or frontend build is missing.

For PackageR & STAC Browser, prepare a STAC Browser checkout at
`~/stac-browser` and install its dependencies with
`pnpm --prefix ~/stac-browser install`. Run setup local development with
STAC Browser, then start that debug configuration. The setup tasks share
one database; rerun the matching setup task when you change the STAC Browser
option.

The debug configurations permit all CORS origins for local development.
Production CORS is disabled unless configured. If startup fails, check the
task output and ports `19100` (S3), `19101` (rclone control), and `8888`
(packageR). Rclone output is in `.vscode/local-s3.log`; cache data is in
`.vscode/cache`. The database is `.vscode/package-r.db`.

To start or stop local S3 without VS Code, run
`./scripts/local_s3.sh serve` or `./scripts/local_s3.sh stop`. `serve` stays
in the foreground. Set `RCLONE_BIN` to an absolute path to use another rclone
binary.

### Checks

| Command | Result and services |
| --- | --- |
| `make check docs` | File, dependency pin, Go, frontend, type, OpenAPI, and strict documentation checks; no app service. |
| `make test-tooling test-unit test-race` | Repository tests, Go units, and race checks; no external service. First catalog use can download DuckDB's `httpfs` extension. |
| `make setup-tests && make test` | Full test suite. API and browser tests start and stop their own loopback rclone S3 and app services. |
| `make candidate VERSION=snapshot-local` | Saved production binary and OCI image in `dist/candidate/`; needs Docker Buildx. |
| `make smoke-candidate security security-verify REPORTS_DIR=build/local-candidate` | Saved-artifact smoke checks through loopback S3 and security scans. Use a new report directory for each scan. |

See [test scope and data](tests/README.md) and the
[full local CI sequence](#run-checks-locally). Screenshot comparisons
need the pinned CI container.

## Continuous integration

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

Use the [required tools](#setup). Full checks need Linux AMD64, Docker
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
  run_dir="$(mktemp -d build/candidate-check.XXXXXX)"
  make smoke-candidate security security-verify REPORTS_DIR="$run_dir/reports"
)
```

`make candidate` saves the Linux AMD64 binary archive, OCI image, manifest, and
locked dependency inputs in `dist/candidate/`. The smoke checks start the
saved binary and image against loopback rclone S3, then check version, health,
embedded JavaScript, and a public-share read. They clean up their temporary
processes and resources. Read `reports/summary.md` under the run directory
for scan results. See the [scan policy](SECURITY.md#scan-policy) for release
blockers and the [test guide](tests/README.md) for individual suites.

Use `python3 scripts/ci-checks.py --base main`, or the known PR base, to select
checks. It includes committed, staged, unstaged, and untracked changes. For
`docs_only=true`, run `make lint-files test-tooling docs`; otherwise use the
full sequence above. Unknown files, empty or unavailable comparisons, dependency
and build inputs, and screenshot baselines require full checks.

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

## Releases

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

The workflow checks default-branch protection and release ancestry. It reuses
full Tests for the exact tagged commit from a `main` push, a manual `main` run,
or an earlier release attempt. It waits up to 90 minutes for active main Tests.
If only documentation checks ran, or no run exists, it calls the shared full
workflow at the tagged commit. A successful PR run alone does not qualify.
Failed or incomplete full Tests, unexpected skips, API errors, and timeouts
block publication without an automatic retry.

After qualification, CI rechecks the branch and commit, builds and smoke-tests
the versioned candidate, and scans it. The publication job retrieves the
candidate and reports by artifact ID and checks their contents and current
policy. It uploads the binary, manifest, three SBOMs, scan records, checksums,
and artifact IDs to a draft release. It copies the saved image with its checked
digest to the release tag and the `-amd64` tag, then publishes the draft and
versioned documentation. `required_publication` checks the whole sequence.

Publication is queued. Before moving `latest`, CI checks the numeric version
against GitHub releases, versioned documentation, and the current image label.
Only a current stable release can advance those aliases. RCs are prereleases.
The release notes use the matching changelog section and GitHub's generated
notes. An RC can use the base version's changelog section.

### Retry publication

For a failed release or documentation job, use **Re-run failed jobs** in the
same Actions run. Successful candidate and security jobs keep their outputs,
so publication retrieves the same candidate/report artifact IDs. Do not use
**Re-run all jobs** after a draft or versioned image exists: a new build or scan
is a different pair and cannot replace the saved release content.

The release job reapplies the [scan policy](SECURITY.md#scan-policy), compares
existing asset bytes, and resumes missing draft uploads. It checks both versioned
image tags before copying. A published release must already have every checked asset.
The job can then retry the `latest` image alias and documentation steps.

Use the release's `publication.json` to identify the saved pair and
`release-checksums.txt` to verify its assets. Candidates expire after seven days.
If the pair is unavailable or fails the current scan policy, stop recovery and
prepare a new version with current checks. Keep existing assets and tags intact.

### Rescan a published release

Run the [daily workflow](.github/workflows/security-daily.yaml) manually to scan
published tags. Use a comma-separated `release-tags` list or leave it empty for
the [default selection](SECURITY.md#daily-release-scans). Unknown tags fail.
For an older release without a security manifest, enter its tag explicitly
and enable `allow-tag-only`.

For a local rescan, check out the manifest's commit in
`build/release-source` and save the published binary archive and
`security-manifest.json` in `build/release-metadata/`. Use the manifest's
image digest and a new report directory.

```bash
mkdir -p build
run_dir="$(mktemp -d build/release-rescan.XXXXXX)"
make security-rescan REPORTS_DIR="$run_dir/reports" \
  RELEASE_IMAGE='ghcr.io/versioneer-tech/package-r@sha256:<digest>'
```

For a tag-only rescan, check out the source at the published tag, use the
matching image tag, and set `ALLOW_TAG_ONLY=true`. Set `RELEASE_SOURCE_DIR`
and `RELEASE_METADATA_DIR` to use other checkouts and downloads. See the
[scan policy](SECURITY.md#daily-release-scans) for coverage limits.
