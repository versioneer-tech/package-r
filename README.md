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

After downloading the binary and setting the S3 connection, open the `data`
bucket with:

```bash
export PACKAGE_R_DATABASE=./package-r.db
./package-r config init --root=data
./package-r users add admin 'choose-your-password'
./package-r
```

Open `http://127.0.0.1:8888` and sign in with that account. The
[installation guide](https://package-r.versioneer.at/latest/how-to-guides/get-started/)
includes storage settings, write permissions, sharing, and Docker setup.

## Development

The backend uses Go and CGO; the frontend uses Vue and pnpm. Run `make build`
from the repository root to build the frontend and embed it in `./package-r`.

See [Contributing](CONTRIBUTING.md) for prerequisites, local startup, tests,
CI, and releases. [Tests and performance](tests/README.md) describes suite
coverage and test data.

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
