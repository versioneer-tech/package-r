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

Use the [prerequisites by task](../CONTRIBUTING.md#setup) for Go/CGO, frontend,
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
| `make test-race` | Race detection in authentication, catalog initialization, cache, HTTP, logging, metrics, and rclone storage code |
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

The download uses three fixed scene IDs and the saved Vienna boundary at
`scripts/fixtures/vienna-boundary.geojson.gz`
([City of Vienna Open Government Data](https://data.wien.gv.at/daten/geo),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). It needs network
access for the scene metadata and assets.
Core catalog unit tests create small local Parquet files without the Vienna
download. DuckDB still needs its `httpfs` extension in the configured cache;
the first use installs it if missing. See the
[catalog guide](../docs/how-to-guides/share-and-preview-data.md#publish-a-stac-compatible-parquet-catalog)
for the source data and format.

The download also writes one enhanced RGB COG per date and a separate catalog
under `tests/data/vienna-s2l2a-26-enhanced`. `make setup-tests` creates or
refreshes these outputs from cached source data. To use another cloud cutoff:

```bash
uv run --locked --only-group test \
  python scripts/sentinel_enhance.py --cloud-threshold 50
```

This command uses only local fixture files and writes `<scene-id>/rgb.tif`.
The [STAC examples](../docs/examples/stac/index.md) describe the rendering and
masking. The source fixture keeps the upstream overview for the local browser demo.

#### Vienna field parcels

`tests/data/vienna-parcels/catalog.parquet` contains one STAC Item per parcel
and one Collection per edition from `2015` through `2026`. It uses the same
saved Vienna boundary as the Sentinel-2 fixture. Parcels that cross the boundary
are clipped to it. Each Item keeps its source ID, crop attributes, and original
area in `ftw:source_area`. Its STAC time interval describes the edition year.

To regenerate the fixture from the repository root:

```bash
uv run --locked --only-group test python scripts/download_vienna_parcels.py
```

The script uses HTTP range reads and GeoParquet bounding-box statistics to
skip row groups outside Vienna. It reads each edition's CRS from its metadata
and reprojects the selected parcels to longitude and latitude before clipping.
It reports per-edition parcel counts and transferred bytes. Regeneration needs
access to Source Cooperative.

The source is [FTW's Austria field boundaries][ftw-austria] under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Credit Agrarmarkt
Austria, the European Commission Joint Research Centre's EuroCropsV2 for
2015–2017, and City of Vienna Open Government Data for the boundary.

[ftw-austria]: https://source.coop/ftw/harmonized-field-data/at

### API integration tests

`make test-integration` starts rclone S3 and packageR on loopback addresses.
It supplies the STAC validator from the root uv lock. The harness
selects free ports, waits for readiness, and stops its own processes.

It checks:

- user, settings, sign-up, and share-management APIs are unavailable
- the share list exposes safe links within the user's scope
- service-root and bucket listings work without a configured bucket list
- create, copy, rename, delete, and presigned reads work through rclone VFS
- TUS uploads can resume and abort, and use `HEAD` for offsets
- public shares support passwords, share access tokens, and presigned URLs
- the public and enhanced exports each contain three Items; public Items
  omit `rgb.tif`, while protected enhanced Items sign URLs for their own
  storage paths and return the expected file bytes
- catalog routes return valid STAC Collections and Items with mapped assets,
  Storage, Alternate Assets, and authentication metadata where configured
- the parcel catalog publishes all twelve annual Collections, paginates Items
  by year, and supports range reads of the shared GeoParquet asset. The fixture
  check verifies that parcel geometries stay inside Vienna
- metrics omit object paths
- generated homes permit access to the owner's files and deny sibling homes

The harness uses share passwords to protect the enhanced and OIDC-only test
shares. It checks authentication metadata without a Keycloak gateway and does
not verify the example platform's token or S3 access rules.

The `public` and `enhanced` exports use separate temporary directories and
catalogs. The enhanced export uses the three observations from the Vienna fixture;
the browser and VS Code demo share keeps the cropped source assets. The
[saved STAC examples](../docs/examples/stac/index.md) show the separate exports.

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
to compare or update these images. On other hosts, the image comparisons are
skipped with a warning; the same cases still check the application behavior.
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
follow the [VS Code setup](../CONTRIBUTING.md#vs-code).

### Select checks for a change

Follow the [local CI sequence](../CONTRIBUTING.md#run-checks-locally) to select and
run checks. It covers the shared selector, documentation-only changes,
builds, and security scans.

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
simulated object-store operation takes 20 ms. HTTP 429 retries use random
delays, first 25–50 ms, then 50–100 ms, and at most 100–200 ms.

Each workload must finish within 31 seconds without failed requests. The
output reports latency, retries, and maximum active requests. The full run
takes about two minutes.

### STAC catalog benchmark

Run `make performance-catalog` on an idle Linux host with Go, Docker using
cgroup v2, and the pinned rclone binary in `tools/bin/`. The command builds a
development binary. On first run, the benchmark downloads and verifies the
300,000-row Landsat STAC GeoParquet partition at
`tests/data/landsat-c2-l2-2023-06/catalog.parquet`.
Later runs reuse the checksum-verified file. The file stays outside Git
tracking. Source Cooperative mirrored the partition from Microsoft Planetary
Computer.
[Dataset source](https://source.coop/cholmes/stac-geoparquet-public)

The test starts packageR and rclone S3 on loopback. Each container has a
4 GiB hard memory limit and zero swap. It verifies an HTTP range read of the
Parquet footer and measures the share Collection, one Item, and the first,
next, and last Item pages. It reports response sizes, request and JSON decode
times, memory peaks, and OOM kills. It leaves scene asset URLs untouched.

To test an existing binary and enforce a one-second Item budget on your host,
run this command from the repository root:

```bash
python3 tests/performance/catalog.py --binary /path/to/package-r --max-item-seconds 1
```

See `--help` for the sample count and request timeout options.
