# <img src="frontend/public/img/logo.png" height="48" alt="packageR logo" /> packageR

[![CI & Trivy](https://img.shields.io/github/actions/workflow/status/versioneer-tech/package-r/pr.yaml?branch=main&event=push&label=CI%20%26%20Trivy)](https://github.com/versioneer-tech/package-r/actions/workflows/pr.yaml?query=branch%3Amain+event%3Apush)
[![Latest release](https://img.shields.io/github/v/release/versioneer-tech/package-r)](https://github.com/versioneer-tech/package-r/releases/latest)
[![License](https://img.shields.io/github/license/versioneer-tech/package-r)](LICENSE)
[![Go version](https://img.shields.io/github/go-mod/go-version/versioneer-tech/package-r)](go.mod)

packageR lets you share files and folders from S3-compatible storage through
a web interface. Recipients open a share link without a packageR account,
subject to the deployment's access rules. You can also set a share password.

The web interface supports directory navigation, uploads, downloads, and
object operations. It previews JSON, Markdown, PDF, common image formats,
Cloud Optimized GeoTIFF (COG), Parquet, and GeoParquet. Shares can expose
Parquet catalogs as STAC JSON, subject to the same access rules. Authenticated
users and public shares can request time-limited download URLs.

All users access storage through one S3 identity. Its storage policy controls
which buckets and objects packageR can access. User scopes, path rules, and
permissions further limit what each user can do.

## Documentation

See the [packageR documentation](https://package-r.versioneer.at/) for usage
and configuration.

- [Download and run](https://package-r.versioneer.at/latest/how-to-guides/get-started/):
  connect S3 storage and start the binary or Docker image.
- [Work with objects](https://package-r.versioneer.at/latest/how-to-guides/work-with-objects/):
  browse, upload, and manage files.
- [Share and preview data](https://package-r.versioneer.at/latest/how-to-guides/share-and-preview-data/):
  publish packages and catalogs, with separate public and protected exports.
- [Configuration](https://package-r.versioneer.at/latest/how-to-guides/configuration/)
  and [HTTP API](https://package-r.versioneer.at/latest/reference-guides/http-api/).

## Development

Run commands from the repository root. The backend uses Go and CGO; the
frontend uses Vue and pnpm. Python tools use the root uv lockfile.

### Setup

Install only the host tools needed for your task. Make installs the pinned Go
linters in `tools/bin/`. pnpm installs frontend tools from its frozen lockfile;
uv supplies the `docs`, `tools`, and `test` groups in `.venv`.

| Task | Prerequisites |
| --- | --- |
| Go build, unit tests, or race checks | Go from [go.mod](go.mod), a C/C++ toolchain, binutils, and Python 3.11 or newer. DuckDB needs CGO. The full suite and release binary need glibc 2.38 or newer and libstdc++ with `GLIBCXX_3.4.32` support. |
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

Make downloads the signed DuckDB `httpfs` extension for the build host and
checks its fixed checksums before embedding it. The pins and license are in
[catalog/httpfs.json](catalog/httpfs.json) and must match the DuckDB release in
`go.mod`. Build preparation needs network access once. Before direct Go
commands, run `make prepare-httpfs`; a valid archive is reused offline.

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
mkdir -p build/dev
./package-r --database=build/dev/package-r.db config init --root=data
./package-r --database=build/dev/package-r.db users add admin my-password \
  --perm.create=true --perm.rename=true --perm.modify=true --perm.delete=true
./package-r --database=build/dev/package-r.db --address=127.0.0.1
```

Open `http://127.0.0.1:8888` and sign in with `admin` and `my-password`.
Stop both processes with Ctrl+C. The database and local S3 files remain for
the next run.

### VS Code

Download the [test data](tests/README.md#test-data) first. In Terminal →
Run Task, run setup local development once. This task installs frontend
dependencies, builds the frontend and backend, and prepares the local database,
account, and Vienna demo share. It uses local S3 with synthetic credentials.
This demo includes all fixture assets, including `rgb.tif`. The
[public and composite examples](docs/examples/stac/index.md) use separate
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
| `make test-tooling test-unit test-race` | Repository tests, Go units, and race checks; no external service. |
| `make setup-tests && make test` | Full test suite. API and browser tests start and stop their own loopback rclone S3 and app services. |
| `make candidate VERSION=snapshot-local` | Saved production binary and OCI image in `dist/candidate/`; needs Docker Buildx. |
| `make smoke-candidate security security-verify` | Saved-artifact smoke checks through loopback S3 and security scans; needs Docker and Skopeo. |

See [test scope and data](tests/README.md) and the
[full local CI sequence](SECURITY.md#run-checks-locally). Screenshot comparisons
need the pinned CI container.

See [Contributing](CONTRIBUTING.md) for issues and pull requests.

## Security

See [SECURITY.md](SECURITY.md) for supported releases, private vulnerability
reports, and release checks.

## Thanks

The OpenAerialMap sample images are licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

packageR is based on the now-deprecated
[File Browser](https://github.com/filebrowser/filebrowser) project and still
uses many of its dependencies. It relies heavily on
[rclone](https://rclone.org/) and on tools and standards from the
[Cloud-Native Geospatial Foundation](https://cloudnativegeo.org/) ecosystem.

packageR is used in the
[EOEPCA Reference Architecture](https://eoepca.readthedocs.io/projects/architecture/en/latest/),
an [ESA](https://www.esa.int/)-supported approach to building Earth
observation platforms.

## License

[Apache 2.0](LICENSE)
