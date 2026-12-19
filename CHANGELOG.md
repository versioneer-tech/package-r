# Changelog

This changelog covers releases of [packageR](https://github.com/versioneer-tech/package-r).

## vnext.1.5.0 - 2026-12-19

- multi collection support for stac-geoparquet

- enable stac items pagination

- add field of the worlds example for vienna

## vnext.1.4.1 - 2026-12-16

- dependency and security upgrades

## vnext.1.4.0 - 2026-12-14

- enforce write permissions before replacing resumable uploads

- fix concurrent DuckDB initialization and preserve catalog geometry and encoded asset paths

- add unique Item links and normalize catalog time ranges

- clear omitted settings when replacing a share

- pin the scientific fixture scenes and boundary, and add small catalog regression fixtures

- add optional STAC authentication metadata, S3 storage schemes, and alternate asset URLs

- use share descriptions for STAC Collections and keep Item links and mapped asset paths consistent

- improve Parquet and GeoParquet loading, empty, and error states

- documentation update to clarify platform access rules, share configuration, and local setup

## vnext.1.3.0 - 2026-12-12

- established parquet file preview support #29

- harmonized layout

- dependency and security upgrades

## vnext.1.2.4 - 2026-12-04

- fix CVE-2026-107494 and CVE-2026-124709 with patched OpenSSL libraries

## vnext.1.2.3 - 2026-12-03

- dependency and security upgrades

## vnext.1.2.2 - 2026-12-02

- dependency and security upgrades

## vnext.1.2.1 - 2026-11-26

- dependency upgrades

## vnext.1.2.0 - 2026-11-21

- dependency upgrades and security hardenings (distroless)

- reworked test suites

## vnext.1.1.1 - 2026-10-06

- restore old /dl route for compatibility

## vnext.1.1.0 - 2026-10-02

- improve COG previews with raster statistics and automatic contrast stretching

- add configurable presign concurrency

- add configurable log levels and improve catalog and rclone diagnostics

## vnext.1.0.2 - 2026-09-30

- unify browsing capabilities for both authenticated and public (via sharing) cases

- allow cors configuration

- rework test-suite, esp. around STAC capabilities together with stac-browser

- cleanup (mime types, unused methods...)

## vnext.1.0.1 - 2026-09-28

- fix broken presign link in case of password protected share

## vnext.1.0.0 - 2026-09-26

- Inital set of capabilities to share S3 files and folders through a web interface with geospatial previews and STAC catalogs.

### Branch & API Compatibility

packageR now uses an embedded rclone VFS. It does not need an external FUSE
mount or a similar remount.

File Browser names were replaced with packageR names across the project. This
includes the binary, CLI, configuration paths, and environment variables.
Environment variables now use the `PACKAGE_R_*` prefix. Compatibility with the
now-deprecated File Browser project is no longer maintained.

Existing capabilities, including package sharing and dynamic STAC APIs, remain.
