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

packageR checks every asset in each candidate row. A row matches a catalog
path when an internal asset is at or below that path. The full catalog endpoint
includes all rows that contain an asset `href`.

packageR resolves and rewrites an asset in this order:

1. Apply the first matching explicit asset mapping.
2. Resolve a safe relative `href` from the share root.
3. Match a root-relative object path against the shared path.
4. Match the path of an absolute HTTP(S) URL against the shared path.
5. Match an `s3://` bucket and object path against the shared path.
6. Leave the URL unchanged when it does not identify an object in the share.

Path matching uses complete names: `data` does not match `database`.
Relative and mapped paths cannot use `..` to leave the share. When the server
root is `/`, packageR treats HTTP(S) URLs as external because they do not
identify a bucket.
An `s3://` URL includes the bucket, so packageR can resolve it in this mode.

An explicit mapping is part of one share. Set it when you add the share. The
`--asset-mappings` value is a JSON array:

```bash
./package-r shares add admin my-share / \
  --catalog-name=openaerialmap-assets.parquet \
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
links. The catalog root returns a STAC `Collection` as `application/json`.
A path with one match returns a STAC `Feature`; zero or multiple matches return
a STAC `FeatureCollection`. Path responses use `application/geo+json`.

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

A platform at `https://platform.acme.com` uses
[Keycloak](https://www.keycloak.org/securing-apps/oidc-layers) at
`https://identity.acme.com` for login and `https://storage.acme.com` for S3 storage.
Its `example` lab exposes packageR and an S3 gateway at
`https://example.lab.platform.acme.com`. Protected routes accept tokens with
audience `example`. The lab serves an anonymous `public` share and a protected
`composite` share. The STAC metadata tells clients which routes need a
token and how to reach the same files through S3. These are example policies;
packageR renders them, while the platform gateway enforces them.

The platform creates one packageR share per export, with `catalog.parquet`
at the export root. With `PACKAGE_R_ROOT=/`, each share path includes the
physical bucket:

| Export and share | packageR share path | Contents | HTTP access |
| --- | --- | --- | --- |
| `public` | `/mybucket/public` | Scene assets without `rgb.tif` | Anonymous |
| `composite` | `/mybucket/composite` | Only `rgb.tif` for each scene | Keycloak session or bearer token with audience `example` |

Exports can use separate physical buckets or different prefixes in one bucket,
as here; the gateway exposes each export as a virtual bucket.

The `public` export contains three Vienna Sentinel-2 scenes without `rgb.tif`
files. The separate `composite` export contains one RGB Item per scene. Both
catalogs use the same scene IDs and acquisition times. Assets use safe paths
relative to the export root, such as
`./S2B_T33UXP_20260218T100524_L2A/overview.tif` and
`./S2B_T33UXP_20260218T100524_L2A/rgb.tif`.
No `assets/` directory or deployment metadata is needed in the Parquet file.
Keep the composite files outside every anonymous shared tree, including
other shares of the bucket root. A filtered catalog does not restrict file
access through a share.

The platform creates the `default` owner with scope `/`, then calls `shares add`
with the export name and share path. It sets `--catalog-name=catalog.parquet`,
supplies the Collection description with `--description`, and passes `--stac-metadata`.
It omits expiration and asset mappings and sets no packageR password. See the
[sharing guide](../how-to-guides/share-and-preview-data.md#describe-http-and-s3-access)
for the command and metadata fields.

The Collection URLs are `/api/public/catalog/public` and
`/api/public/catalog/composite`. Assets use `/api/public/share/{share}/...`.
The gateway must allow anonymous requests to `/share/public/`, its subpaths,
and all `public` Collection, Item, and asset routes. It must require
authentication for `/share/composite/`, its subpaths, and the corresponding
`composite` API routes. Direct access to packageR must not bypass these rules.
The `public` segment in the API path does not select that rule.
Browser requests can start a login redirect; API requests without a valid
session or bearer token return an authentication error. S3 access has a
separate policy. After an asset request redirects to a signed object URL,
that URL remains usable until it expires.

For `public`, the platform supplies the external S3 endpoint, virtual bucket
`public`, and region when known. It omits `httpAuth` and `s3.auth`. The S3
endpoint must expose the export root as that bucket and permit unsigned reads:

```bash
aws --endpoint-url https://example.lab.platform.acme.com --region eu-central-1 \
  --no-sign-request s3 cp s3://public/catalog.parquet ./catalog.parquet
```

After the gateway rules are in place, add `composite` with this metadata:

```bash
./package-r shares add default composite /mybucket/composite \
  --password= \
  --description="Vienna RGB composites" \
  --catalog-name=catalog.parquet \
  --stac-metadata='{
  "httpAuth": {
    "issuerUrl": "https://identity.acme.com/realms/acme",
    "audience": "example",
    "identityRefs": ["platform-identity"]
  },
  "identities": {
    "platform-identity": {
      "discoveryUrl": "https://identity.acme.com/realms/acme/.well-known/openid-configuration",
      "tokenRequest": {
        "client_id": "eoapi",
        "scope": "openid s3_exports"
      }
    }
  },
  "s3": {
    "endpointUrl": "https://example.lab.platform.acme.com",
    "bucket": "composite",
    "region": "eu-central-1",
    "auth": {
      "issuerUrl": "https://identity.acme.com/realms/acme",
      "audience": "example"
    },
    "credentialProvider": {
      "type": "jwtSessionToken",
      "signingKeyId": "example.s3.composite",
      "signingValue": "example.s3.composite"
    },
    "identityRefs": ["platform-identity"]
  }
}'
```

The platform client `eoapi` must have the shared `s3_exports` scope configured.
The gateway accepts the resulting access token as the S3 session token.
Both signing values are public identifiers for this export. The renderer adds
the referenced OIDC schemes from the shared `identities` map. Both the HTTP
bearer scheme and `s3-export` reference `platform-identity`. A client uses
the access token in the HTTP Authorization header or as the S3 session token.
Each transport can select multiple identities through its `identityRefs`.
The
[STAC examples](../examples/stac/index.md#authentication) describe
the proposed extension fields and client requirements.

The issuer is a Keycloak realm; the accepted audience is `example`. Use the
actual issuer and policy values for each deployment. The advertised S3 endpoint
can differ from packageR's storage backend. Presigned HTTP URLs use the backend's
endpoint, bucket, and object key. A URL for the February composite therefore
starts with
`https://storage.acme.com/mybucket/composite/S2B_T33UXP_20260218T100524_L2A/rgb.tif?`.
In this example, the platform login client requests `s3_exports` for its
assigned exports. This scope name is a platform convention, not a Keycloak
default. The S3 endpoint enforces its token policy. Its clients use the OAuth access token
as the AWS session token. The public signing values identify this export to
the S3 gateway.

Protected HTTP links select `oauth2-token` through `auth:refs`; protected S3
alternates select `s3-export`. The schemes appear at the Collection root or
in Item properties. Public links have no generated authentication reference.
The Authentication extension has no standard accepted-audience or per-share
required-scope field, so those values appear in the scheme description.

The platform can publish share names, Collection URLs, and access modes in
an API, subject to its access rules. This discovery source must supply
or link to the HTTP token requirements so clients can authenticate before
requesting a protected Collection. It must not contain tokens or client
secrets. packageR does not need an anonymous entry document.

The [complete rendered examples](../examples/stac/index.md) show both
Collections and all six Items. Each Item links to its share Collection;
the source scene's collection value stays in `properties.collection`.

Datalab is one intended consumer of this setup. Passing per-export metadata
and applying the matching gateway rules there remain planned integration work.

## Consequences

Share configuration contains the share name, object path, catalog filename,
optional password, optional asset mappings, and optional STAC rendering
metadata. Catalogs can use relative, HTTP(S), or S3 asset URLs. External asset
URLs remain external.

A catalog can use any asset key. DuckDB reads rows before packageR filters
them by path.

Mappings apply only to the share that contains them. Use a `from` prefix that
matches only the intended files and a `to` path relative to the share root.

## Alternatives considered

Require relative asset paths. This rejects common STAC catalogs that use
absolute object or CDN URLs.

Rewrite every absolute URL. This can send an external asset through a share
where the object does not exist. packageR rewrites only URLs that it can
resolve inside the share or through an explicit mapping.
