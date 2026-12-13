# Package, share, and preview data

Operators create public shares before starting packageR. A share points to a
folder or a single file in object storage. Recipients can open the link
without a packageR account, subject to the deployment's access rules.
Signed-in users can find share links in the web interface; they cannot change
the shares.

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

The package name is part of its URL. It must contain 1 to 40 lowercase letters,
digits, dots, or hyphens. Shares with different names can use the same owner
and path, with separate settings.

Use `--description` to add a short label. Signed-in users see it with the
share link in **Settings**. If the share has a catalog, its STAC Collection
uses the same description.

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

The `vienna-s2l2a-26` example contains three Sentinel-2 Collection 1 Level-2A
scenes from [Earth Search by Element 84](https://earth-search.aws.element84.com/v1/),
clipped to Vienna. Its catalog follows the
[STAC GeoParquet specification](https://github.com/radiantearth/stac-geoparquet-spec/blob/main/stac-geoparquet-spec.md).

The screenshots and basic command below use the full `vienna-s2l2a-26` demo,
including `rgb.tif`. The [public and composite exports](#describe-http-and-s3-access)
use separate directories and catalogs to give RGB files different access rules.

Place the Parquet catalog inside the shared directory. Each row needs `id`,
STAC time data, and an `assets` JSON object with `href` values. The
[HTTP API](../reference-guides/http-api.md#public-catalogs) lists all supported
fields and limits.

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

Use `--stac-metadata` when a deployment needs HTTP token descriptions or S3
alternate locations in its STAC documents. Pass one JSON object per share.
These fields describe access; the gateway and S3 service enforce it.

In the platform example, the anonymous `public` export contains the Vienna
scenes without `rgb.tif`. The protected `composite` export contains only each
scene's `rgb.tif`. Each export has its own `catalog.parquet`, with the same
three scene IDs and acquisition times. Keep protected files outside every
anonymous shared directory. Removing an asset from a catalog does not prevent
access to the file through a share.

For example, a gateway can expose `/mybucket/public` as the S3 bucket `public`:

```bash
./package-r shares add default public /mybucket/public \
  --password= \
  --description="Vienna Sentinel-2 scenes" \
  --catalog-name=catalog.parquet \
  --stac-metadata='{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"public","region":"eu-central-1"}}'
```

This example needs an existing `default` owner with scope `/` and
`PACKAGE_R_ROOT=/`. The S3 endpoint must expose the share directory as the root
of bucket `public` and permit unsigned reads. For a direct S3 endpoint, use this option only
when the share covers the full bucket. The metadata cannot add a bucket
prefix or change the endpoint's access policy.

| STAC metadata field | Use |
| --- | --- |
| `httpAuth` | Add only when HTTP routes require a bearer token. |
| `httpAuth.issuerUrl`, `httpAuth.audience` | Required when `httpAuth` is set. Describe the token issuer and accepted audience. |
| `httpAuth.identityRefs` | Optional list of names in `identities`. The HTTP bearer scheme references these alternative token sources. |
| `identities` | Shared map of named OIDC token sources. Names use letters, digits, `.`, `_`, or `-`; `oauth2-token` and `s3-export` are reserved. |
| `identities.<name>.discoveryUrl` | Required OIDC configuration URL; rendered as `openIdConnectUrl`. |
| `identities.<name>.tokenRequest` | Required `client_id` for a configured client and optional space-separated `scope`. An omitted or empty scope leaves scope selection to that client. |
| `s3.endpointUrl`, `s3.bucket` | Required when `s3` is set. Give the client endpoint and bucket that expose the share root. |
| `s3.region` | Optional S3 region; pass it when the endpoint uses one. |
| `s3.auth` | Describe the S3 access policy with the same fields as `httpAuth`. Required for a protected alternate without `s3.credentialProvider`. |
| `s3.signingId` | Optional, with `s3.auth`. Use when the endpoint requires one fixed value as both the AWS access key ID and secret access key. |
| `s3.credentialProvider` | Optional proposed S3 credential settings. Requires `type: jwtSessionToken`, public `signingKeyId` and `signingValue`, and at least one name in `s3.identityRefs`. Cannot be combined with `s3.signingId`. |
| `s3.identityRefs` | Names in `identities` that become alternatives in `s3-export.auth:refs`. Requires `s3.credentialProvider`. |
| `discoveryUrl` | Optional field in either auth object. It appears in the scheme description. |
| `requiredScopes`, `requiredRoles` | Optional fields in either auth object. List only checks the gateway or S3 service applies. |
| `loginScopes` | Optional field in either auth object. Describe scopes a client can request to get a token; these are not endpoint checks. With identity references, put request scopes in each identity's `tokenRequest.scope` instead. |

The renderer adds an S3 alternate for each relative asset without an existing
S3 alternate. Asset mappings also apply to these paths. Absolute asset URLs
do not produce new S3 alternates. With S3 metadata, the Collection includes
the source Parquet catalog as an asset with HTTP and S3 URLs.

For protected routes, `auth:refs` selects the declared scheme. Issuer,
audience, required scopes, and roles remain descriptive policy hints.
With `httpAuth.identityRefs`, clients follow the bearer scheme's `auth:refs`
to an OIDC identity, obtain its OAuth access token, and send
`Authorization: Bearer <access_token>`. Each reference list contains
alternatives. HTTP and S3 can reference the same identity or different ones.
With `jwtSessionToken`, clients use a configured identity to obtain an OAuth
access token, then copy it unchanged to the S3 session token. The renderer sets
`subjectTokenType` to `urn:ietf:params:oauth:token-type:access_token`.
It does not log in, inspect tokens, or exchange S3 credentials. Client grants,
redirect URLs, and client authentication remain external configuration.
Issuer, discovery, and endpoint URLs
must use HTTP(S) without credentials, a query, or a fragment. Pass policy
metadata only, never tokens or client secrets.

The `credentialProvider` signing names and `tokenRequest` follow the
[authentication metadata in the examples](../examples/stac/index.md#authentication).
They are not defined by the listed Authentication v1.2.0 schema.

See the [rendered STAC documents](../examples/stac/index.md) and
[ADR-002](../architecture/0002-publish-parquet-catalogs-as-stac.md#example-platform-with-keycloak)
for the `example` lab on a platform protected by Keycloak. The lab endpoint is
`https://example.lab.platform.acme.com`, with token audience `example`. The ADR
includes the command for the protected `composite` share and its gateway rules.
