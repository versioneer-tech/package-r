# Tests and performance

## Tests

Run this from the repository root on Linux:

```bash
make setup-tests && make test
```

Setup installs frontend dependencies and downloads missing Sentinel-2 test
data. If Chromium cannot launch, it installs the browser and required system
libraries. This can ask for `sudo`. Run setup again after a Playwright update.

### Requirements

Use the [prerequisites by task](../README.md#setup) for Go/CGO, frontend,
Python tools, local S3, Chromium, and fixture downloads. Candidate checks have
additional Docker requirements. All Python test tools use the root uv lock.

`make test-check` checks library versions and tools, then launches headless
Chromium. If a library is too old or a required tool or browser is missing,
`make test` stops before it builds the application or starts test services.
You can run individual suites on other systems. Those suites build against
the host libraries, so passing them does not check whether the release binary
can run on that host. If you set
`PLAYWRIGHT_BROWSERS_PATH`, use the same value for setup and tests.

### Test suites

`make test` runs every `test-*` target below, in order, and stops on failure.
CI uses the same `make setup-tests` and `make test` commands. Each suite can
also run on its own:

| Command | Checks |
| --- | --- |
| `make test-check` | C/C++ library versions, required tools, and a headless Chromium launch |
| `make test-tooling` | CI selection, secret-scan boundaries, installer and cleanup safety, and release/security gates |
| `make test-unit` | All Go unit tests |
| `make test-race` | Race detection in authentication, cache, HTTP, logging, metrics, and rclone storage code |
| `make test-integration` | API operations through local rclone S3 |
| `make test-frontend` | Playwright Chromium browser tests |

### Test data

API and browser tests copy `tests/data` to a temporary directory and use local
rclone S3 with test credentials. They leave the source data unchanged and do
not use cloud accounts.

`sample-files/sample.parquet` contains 2,820 OpenStreetMap street and path
segments near Monaco, filtered from Development Seed's [Lonboard fixture][sample-parquet].

[sample-parquet]: https://github.com/developmentseed/lonboard/blob/fc1620e59ffd6b32e0c10b77ee677e65d1ab0a4d/tests/fixtures/monaco_nofilter_noclip_compact.parquet

`make setup-tests` downloads the Vienna Sentinel-2 fixture to
`tests/data/vienna-s2l2a-26` if its Parquet catalog is missing. To download only
this fixture:

```bash
uv run --locked --only-group test \
  python scripts/download_sentinel2.py
```

The download needs network access. See the
[catalog guide](../docs/how-to-guides/share-and-preview-data.md#publish-a-stac-compatible-parquet-catalog)
for the source data and format.

### API integration tests

`make test-integration` starts rclone S3 and packageR on loopback addresses.
It supplies the STAC validator from the root uv lock. The harness
selects free ports, waits for readiness, and stops its own processes.

It checks:

- user, settings, sign-up, and share-management APIs are unavailable
- the share list exposes safe links within the user's scope
- service-root and bucket listings work with an explicit bucket catalog
- create, copy, rename, delete, and presigned reads work through rclone VFS
- TUS uploads can resume and abort, and use `HEAD` for offsets
- public shares support passwords, temporary tokens, and presigned URLs
- catalog routes return valid STAC Collections, Items, and mapped assets
- metrics omit object paths
- generated homes permit access to the owner's files and deny sibling homes

### Browser tests

To prepare and run only the browser suite:

```bash
make setup-tests && make test-frontend
```

Playwright starts rclone, packageR, and Vite on loopback addresses. It checks
login, settings, the share list, public shares, previews, and navigation.
The backend uses a temporary config path. The tests require their own servers
and refuse to reuse a running server.

The default ports are `8888` for packageR and `5173` for Vite. If either is in
use, select free ports:

```bash
PACKAGE_R_PORT=18888 PLAYWRIGHT_FRONTEND_PORT=15173 make test-frontend
```

Screenshot tests maintain the images used by the documentation. CI uses
Playwright's pinned Ubuntu 24.04 (`noble`) container. Use the same container
to compare or update these images. On other operating systems, the
screenshot tests are skipped with a warning; the other browser tests still run.
Follow
Playwright's [rendering environment guidance](https://playwright.dev/docs/test-snapshots)
for consistent comparisons. After an intended visual change, update the images
in the CI environment and review the diff:

```bash
make test-frontend PLAYWRIGHT_ARGS=--update-snapshots=changed
```

The HTML report is in `frontend/playwright-report/`. Failure details are in
`frontend/test-results/`. CI saves both for seven days when tests fail.
Open the report with `(cd frontend && pnpm exec playwright show-report)`.

The tests do not need a separate STAC Browser checkout. For a manual preview,
follow the [VS Code setup](../README.md#vs-code).

### Select checks for a change

Use the PR base commit, or the target branch for other changes:

```bash
python3 scripts/ci-checks.py --base main
```

Without `--head`, this includes committed, staged, unstaged, and untracked
changes. Empty or unavailable comparisons select full checks.

For `docs_only=true`, run `make lint-files test-tooling docs`. Otherwise,
also run `make test` and the applicable lint, build, and security checks.
CI uses the same selector. Manual CI runs and release calls use the full suite.
Browser screenshot baselines, Markdown test fixtures, and frontend assets
require full checks.

Lint, documentation, build, and vulnerability checks have separate Make targets.
See [release security checks](../SECURITY.md#release-checks) for `make vulncheck`
and Trivy.

## Performance (load tests)

Run this separately on an idle host, from the repository root:

```bash
make performance
```

It needs Go and the C/C++ toolchain. It uses test data and a simulated object
store, so you do not need `make setup-tests`, Sentinel-2 data, rclone, or
Playwright. These tests run only through `make performance`.

The command enables the `loadtest` build tag and runs four workloads: 1,000
and 10,000 password-protected public presign requests, each with concurrency
limits of 32 and 8. Request start times are spread across 30 seconds. The
simulated object-store operation takes 20 ms; HTTP 429 responses retry after
25 ms.

Each workload must finish within 31 seconds without failed requests. The
output reports latency, retries, and maximum active requests. The full run
takes about two minutes.
