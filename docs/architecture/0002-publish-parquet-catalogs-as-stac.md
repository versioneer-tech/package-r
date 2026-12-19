# ADR-002: Publish Parquet catalogs as STAC

> Written: 30.08.2026. Revised: 13.12.2026.

## Status

Accepted.

## Context

packageR shares files and folders from object storage. Recipients can open a
share without a packageR account. A shared folder can also contain a Parquet
catalog that describes its files.

Catalogs use different asset `href` forms:

- a path relative to the shared directory
- a path from an object-storage root
- an absolute HTTP(S) object URL
- an `s3://` URL
- a CDN URL whose path does not match the object path

The API must return valid STAC JSON even when the Parquet file does not meet
the full STAC GeoParquet specification. Asset URLs must stay inside the share
unless the catalog refers to an external resource.

On a platform protected by Keycloak, STAC clients also need to know which
HTTP links require a token and which audience the gateway accepts. HTTP and
S3 can have different access rules for the same share. These settings belong
to the deployment, so the source Parquet catalog can stay independent of it.

## Decision

A share stores the path to its catalog. packageR finds matching assets and
creates their public URLs.

DuckDB filters rows by Collection and Item ID for Item requests. Item list
queries apply page limits before packageR renders Items. Collection summaries
read only the columns needed for extent and licensing and link to the Item
list. Each of these queries selects rows with an asset `href`.

A row matches a storage path when an internal asset is at or below that path.
packageR checks the assets in each candidate row for this path filter.

packageR resolves and rewrites an asset in this order:

1. Apply the first matching explicit asset mapping.
2. Resolve a safe relative `href` from the share root.
3. Match a root-relative object path against the shared path.
4. Match the path of an absolute HTTP(S) URL against the shared path.
5. Match an `s3://` bucket and object path against the shared path.
6. Leave the URL unchanged when it does not identify an object in the share.

Path matching uses complete names: `data` does not match `database`.
Relative and mapped paths cannot use `..` to leave the share. When the share
path is `/`, packageR treats HTTP(S) URLs as external. Use an explicit mapping
to resolve them in this case. An `s3://` URL includes the bucket, so packageR
can resolve it at the share root.

An explicit mapping is part of one share. Set it when you add the share. The
`--asset-mappings` value is a JSON array:

```bash
./package-r shares add admin my-share / \
  --catalog-name=catalog.parquet \
  --asset-mappings='[{"from":"s3://data/","to":"."}]'
```

The `from` value is an exact string prefix. The `to` value is relative to each
configured share. Here, `s3://data/item.tif` maps to `item.tif` at the share
root. Keep a trailing slash on URI prefixes to prevent partial bucket-name
matches. Use mappings only when automatic matching cannot identify the object
path.

For each returned row, packageR supplies or normalizes required STAC Item
fields. It moves flattened metadata into `properties`, supplies
`stac_version`, normalizes geometry and bounding boxes when possible, and adds
links. The catalog root returns a STAC `Collection` for a single Collection
or a STAC `Catalog` that links to several Collections. Rows can share a Parquet
file while keeping separate Collection and Item identities. The
[HTTP API guide](../reference-guides/http-api.md#public-catalogs) defines
the paths, response shapes, and rules for missing Collection IDs.

The catalog file must be inside the share. packageR checks the file through the
scoped rclone VFS and gives DuckDB a short-lived signed read URL. DuckDB uses
HTTP range requests. The [HTTP API guide](../reference-guides/http-api.md#public-catalogs)
lists the size, concurrency, and URL lifetime limits.

A share can also supply HTTP authentication and S3 location metadata through
`--stac-metadata`. packageR adds it to the rendered JSON; it does not change
the Parquet file or enforce the described access policy.

Protected HTTP links use a bearer scheme from the STAC
[Authentication extension](https://github.com/stac-extensions/authentication).
Its description gives the issuer, accepted audience, and supplied scopes,
roles, or discovery URL. Token acquisition and Collection discovery belong
to the deployment. S3 metadata can also supply named OIDC identities with
client request settings and the proposed `jwtSessionToken` provider.

For relative assets, the [Alternate Assets extension](https://github.com/stac-extensions/alternate-assets)
adds an S3 URL. The [Storage extension](https://github.com/stac-extensions/storage)
gives its endpoint and optional region. The configured S3 bucket must expose
the same files from the same root as the share. Asset mappings also apply to
these S3 paths. Absolute asset URLs do not produce new S3 alternates; existing
alternates stay unchanged. With S3 metadata, the Collection also exposes the
source Parquet catalog as an asset with HTTP and S3 URLs.

## Example platform with Keycloak

See the [platform recipe](../examples/stac/index.md#example-platform-with-keycloak)
for the public and protected export layout, share commands, and gateway rules.
The [HTTP API reference](../reference-guides/http-api.md#stac-metadata) defines
the metadata fields.

## Consequences

Share configuration contains the share name, object path, catalog filename,
optional password, optional asset mappings, and optional STAC rendering
metadata. Catalogs can use relative, HTTP(S), or S3 asset URLs. External asset
URLs remain external.

A catalog can use any asset key. A storage-path preview still reads candidate
rows so packageR can apply the asset mappings and match the path.

Mappings apply only to the share that contains them. Use a `from` prefix that
matches only the intended files and a `to` path relative to the share root.

## Alternatives considered

Require relative asset paths. This rejects common STAC catalogs that use
absolute object or CDN URLs.

Rewrite every absolute URL. This can send an external asset through a share
where the object does not exist. packageR rewrites only URLs that it can
resolve inside the share or through an explicit mapping.
