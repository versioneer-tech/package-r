# Package, share, and preview data

Operators create public shares before starting packageR. A share points to a
folder or a single file in object storage. Recipients can open the link
without a packageR account, subject to the deployment's access rules.
Signed-in users can find share links in the web interface; they cannot change
the shares.

A package is the file or folder you publish. A share is its configured name,
path, and access settings. In the platform example, an export is a set of
files exposed through a share and an S3 gateway.

A deployment can require sign-in for selected shares. The `public` segment in
the API paths does not mean that access is anonymous. A share password is a
separate check from the deployment's login rules.

## Package an object prefix

Run the share command before startup, after you create the database and owner
account. These examples use the owner `admin` with scope `/` and one bucket
in `PACKAGE_R_ROOT`. The share path is relative to that scope:

```bash
./package-r shares add admin public /deliverables/26-06 \
  --description="June 2026 deliverables" \
  --expiration=30d
./package-r shares add admin report /reports/report.tif
```

On a server at `https://example.lab.platform.acme.com`, these links are
`https://example.lab.platform.acme.com/share/public/` and `https://example.lab.platform.acme.com/share/report/`.

A folder share lets visitors browse its contents and subfolders. A file share
opens that file. Visitors cannot browse above the shared path.

The share name is part of its URL. It must contain 1 to 40 lowercase letters,
digits, dots, or hyphens. Shares with different names can use the same owner
and path, with separate settings.

Use `--description` to add a short label. Signed-in users see it with the
share link in **Share Management**. If the share has a catalog, its STAC
Collection uses the same description.

Use `--expiration` to set the share lifetime. Use a positive number with days
(`d`), calendar months (`m`), hours (`H`), or calendar years (`y`). For
example, use `10d`, `2m`, `3H`, or `2y`. Leave it empty to create a share
without an expiration.

Use a share password to limit access to recipients who know it. This adds a
check to any access rules set by the deployment.

![Public share directory](../imgs/screenshots/vienna-s2l2a-26-directory.png)

## Protect a package with a share password

Pass the password when you add the share:

```bash
./package-r shares add admin report /reports/report.tif \
  --password=my-password
```

The browser asks for the password before it opens the package. API clients send
the URL-encoded password in `X-SHARE-PASSWORD`. Read passwords from a deployment
secret and do not write them to logs.

## Maintain a share

A folder share shows the current contents of its path. New and changed objects
become available through the same link; the share is not a saved copy. Storage
listings can be cached, so changes may not appear at once.

Stop packageR before you change its database. Use the same `--database` path
or `PACKAGE_R_DATABASE` value as the server. List the configured shares with:

```bash
./package-r shares ls
```

Repeat `shares add` with the same name, owner, and path to replace its settings.
Supply every option you want to keep. Omitted options clear the password,
description, expiration, catalog path, asset mappings, and STAC metadata.
An expiration starts again from the time of this command. A protected share
also gets a new access token, even when its password stays the same.

There is no share-removal command or runtime API. To remove a share or change
its owner or path, remove the old definition from the deployment configuration
and prepare a new database with the users and shares you want to keep. Start
packageR with that database. Existing sessions and saved display preferences
are lost. See [runtime state](configuration.md#runtime-state).

| Access value | Lifetime |
| --- | --- |
| Share link | Until the share expires or its database definition is removed. No expiration is set by default. |
| Share access token used by viewers | Until the protected share is replaced, expires, or is removed. It has no separate short lifetime. |
| packageR login session | Two hours by default; the operator can change it. Replacing the database ends sessions. |
| Presigned object URL | At most seven days, limited by share expiration and storage credentials. Changing a share password or removing a share does not revoke a URL already issued. |

## Use a direct object URL

Authenticated files and public shares use the same browser interface. Public
shares are read-only and do not show upload, change, delete, download, or
directory archive actions.

To download a file, select it in the directory list, then select **Info**
and **Show** next to **Presigned URL**.
Open the displayed link to read the file directly from S3. Supported viewers
also use presigned URLs for previews.

The URL uses the configured storage backend's bucket and object key. Its host
and path can differ from the public share or advertised S3 endpoint.

![Public file links](../imgs/screenshots/vienna-s2l2a-26-presign.png)

The API can also return a `307 Temporary Redirect` to the direct URL. See the
[HTTP API](../reference-guides/http-api.md#public-shares).

## Preview a COG

Open a TIFF or GeoTIFF object from the file list or public share. The viewer
uses the presigned URL and byte-range requests to load the required image
parts.

If the viewer does not load, ask the operator to check
[object-storage CORS and range requests](configuration.md#browser-access).

![Authenticated image preview](../imgs/screenshots/authenticated-image-preview.png)

## Preview Parquet and GeoParquet

Open a `.parquet` object from the file list or a public share.
The **Data** tab shows 100 rows per page. Use **Columns** to select columns
and expand a cell to inspect nested values or long text. **Schema and metadata**
shows the file structure and metadata.

![Parquet table with selected columns](../imgs/screenshots/parquet-data-preview.png)

For GeoParquet, **Map sample** shows supported geometry from the first 1,000
rows. It supports WKB geometry in WGS 84 longitude and latitude. Select a
geometry, then **Show in table** to open its table page.

![GeoParquet map sample](../imgs/screenshots/geoparquet-map-preview.png)

The example shows streets near Monaco from
[OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

Previews use byte-range requests. If a size limit is reached, select fewer
columns or use the metadata tab. If the map cannot load, the table remains
available. For connection errors, see
[browser access](configuration.md#browser-access).

## Publish a STAC-compatible Parquet catalog

Put a Parquet catalog inside the shared directory and set `--catalog-name`
when you add the share. Each row describes one Item and its assets. The
[HTTP API](../reference-guides/http-api.md#public-catalogs) lists supported
fields and limits. This example uses the `data` bucket and `admin` owner from
[Download and run](get-started.md). It needs Python with PyArrow, the AWS CLI,
and jq.

Create one text asset and a catalog row:

```bash
mkdir -p catalog-example
printf 'Hello from packageR.\n' > catalog-example/hello.txt
python3 - <<'PY'
import json
import pyarrow as pa
import pyarrow.parquet as pq

rows = [{
    "id": "hello",
    "datetime": "2026-01-01T00:00:00Z",
    "bbox": [16.2, 48.1, 16.3, 48.2],
    "assets": json.dumps({"data": {"href": "hello.txt", "type": "text/plain"}}),
}]
pq.write_table(pa.Table.from_pylist(rows), "catalog-example/catalog.parquet")
PY
aws s3 cp catalog-example/ s3://data/catalog-example/ --recursive
```

The AWS CLI uses the storage connection set in Download and run. Stop packageR,
add the share to the same database, then start it again:

```bash
./package-r shares add admin catalog-example /catalog-example \
  --catalog-name=catalog.parquet
./package-r
```

In another terminal, follow the Collection's `items` link and download the
first Item's asset:

```bash
base_url=http://127.0.0.1:8888
items_url=$(curl -fsS "$base_url/api/public/catalog/catalog-example" | \
  jq -r '.links[] | select(.rel == "items") | .href')
asset_url=$(curl -fsS "$items_url" | jq -r '.features[0].assets.data.href')
curl -fL "$asset_url"
```

The last command prints `Hello from packageR.`. The asset request redirects
to a presigned object URL.

### Vienna example

The `vienna-s2l2a-26` example contains three Sentinel-2 Collection 1 Level-2A
scenes from [Earth Search by Element 84](https://earth-search.aws.element84.com/v1/),
clipped to Vienna. Its catalog follows the
[STAC GeoParquet specification](https://github.com/radiantearth/stac-geoparquet-spec/blob/main/stac-geoparquet-spec.md).

The screenshots and command below use the full `vienna-s2l2a-26` demo,
including the upstream overviews. The [public and enhanced exports](#describe-http-and-s3-access)
use separate directories and catalogs to give RGB files different access rules.

In a source checkout, [prepare the fixture](https://github.com/versioneer-tech/package-r/blob/main/tests/README.md#test-data),
then upload it to the `data` bucket used above:

```bash
aws s3 cp tests/data/vienna-s2l2a-26/ s3://data/vienna-s2l2a-26/ --recursive
```

Use relative asset paths when possible. packageR also resolves root-relative,
HTTP(S), and `s3://` paths that identify an object inside the share. External
URLs stay unchanged. See [ADR-002](../architecture/0002-publish-parquet-catalogs-as-stac.md)
for the matching rules.

Set the relative catalog path when you add the share:

```bash
./package-r shares add admin vienna-s2l2a-26 /vienna-s2l2a-26 \
  --catalog-name=vienna-s2l2a-26.parquet
```

Use `--asset-mappings` when packageR cannot match an asset URL to a file in the
share. [ADR-002](../architecture/0002-publish-parquet-catalogs-as-stac.md#decision)
shows the JSON format and a mapping example.

If `--catalog-name` is empty or omitted, the share has no catalog endpoint.

For the Vienna share, request the STAC Collection:

```text
/api/public/catalog/vienna-s2l2a-26
```

Add a path below the share to select matching catalog entries:

```text
/api/public/catalog/vienna-s2l2a-26/S2B_T33UXP_20260218T100524_L2A/
```

Use the absolute endpoint URL in a STAC Browser. Operators can
[configure STAC Browser links](configuration.md#catalogs) in packageR.
Use HTTPS for both services in a hosted deployment to avoid
[mixed-content errors](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Mixed_content).

Open the public share and select **Info** to get the Collection preview link.
Open an acquisition directory and select **Info** to get its Item preview link.
For a file, the link appears above the presigned object URL. In each case,
select **Show** next to **STAC Browser URL**.

![STAC Browser preview URL](../imgs/screenshots/vienna-s2l2a-26-preview-url.png)

Open the link to inspect the Item, its Vienna footprint, metadata, and assets in
the configured STAC Browser.

![Vienna Sentinel-2 Item in STAC Browser](../imgs/screenshots/vienna-s2l2a-26-stac-browser.png)

### Describe HTTP and S3 access

Use `--stac-metadata` to describe a gateway's HTTP token requirements and S3
alternate locations. The gateway and S3 service must enforce those policies.
See the [metadata reference](../reference-guides/http-api.md#stac-metadata)
for supported fields and proposed authentication fields.

The [platform recipe](../examples/stac/index.md#example-platform-with-keycloak)
uses separate `public` and `enhanced` exports. The anonymous export contains
Vienna scenes without `rgb.tif`; the protected export contains only those RGB
files. Keep protected files outside every anonymous shared tree. Removing an
asset from a catalog does not prevent access to the file through a share.
