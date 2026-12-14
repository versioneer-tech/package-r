# Rendered STAC examples

These documents show the `public` and `composite` exports of the Vienna
Sentinel-2 scenes. URLs and identity settings are examples.

| Share | Collection | Items |
| --- | --- | --- |
| `public` | [Collection](public/collection.json) | [February](public/S2B_T33UXP_20260218T100524_L2A.json), [May](public/S2B_T33UXP_20260519T100022_L2A.json), [August](public/S2B_T33UWP_20260814T095452_L2A.json) |
| `composite` | [Collection](composite/collection.json) | [February](composite/S2B_T33UXP_20260218T100524_L2A.json), [May](composite/S2B_T33UXP_20260519T100022_L2A.json), [August](composite/S2B_T33UWP_20260814T095452_L2A.json) |

`public` permits anonymous HTTP and S3 reads and omits `rgb.tif`. The protected
`composite` export contains only `rgb.tif`. Both have the same three scene IDs
and acquisition times. Each Collection links to its filtered Parquet catalog.

## Authentication

The examples use existing and proposed fields from the
[STAC Authentication extension](https://github.com/stac-extensions/authentication),
with the Storage and Alternate Assets extensions.

`tokenRequest` and `credentialProvider` are proposed fields, outside the
Authentication v1.2.0 schema. Clients must support these fields to use the
token-acquisition settings shown here.

Both protected access paths reference `platform-identity`. Its `tokenRequest`
contains the client ID and scopes. In Items, find it under
`properties["auth:schemes"]["platform-identity"]`; Collections keep
`auth:schemes` at the root.

- HTTP uses the acquired access token as a bearer token.
- S3 uses `jwtSessionToken`, with the access token as `SessionToken` and the
  public signing values in `credentialProvider`. The gateway must support this
  convention.

STAC Browser 5.1.0 shows **Authentication required** in both the **Preferred**
(HTTP) and **s3** asset tabs.

![Protected composite Item in STAC Browser](../../imgs/screenshots/composite-stac-browser-auth.png)

The [platform recipe below](#example-platform-with-keycloak) shows the share
inputs and gateway rules. [ADR-002](../../architecture/0002-publish-parquet-catalogs-as-stac.md)
explains the catalog design.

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
Keep the composite files outside every anonymous shared tree, including
other shares of the bucket root. A filtered catalog does not restrict file
access through a share.

The platform creates the `default` owner with scope `/`, then calls `shares add`
with the export name and share path. It sets `--catalog-name=catalog.parquet`,
supplies the Collection description with `--description`, and passes `--stac-metadata`.
It omits expiration and asset mappings and sets no packageR password. See the
[metadata reference](../../reference-guides/http-api.md#stac-metadata)
for the supported fields.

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
endpoint must expose the export root as that bucket and permit unsigned reads.
Add the share before startup:

```bash
./package-r shares add default public /mybucket/public \
  --password= \
  --description="Vienna Sentinel-2 scenes" \
  --catalog-name=catalog.parquet \
  --stac-metadata='{"s3":{"endpointUrl":"https://example.lab.platform.acme.com","bucket":"public","region":"eu-central-1"}}'
```

Check the S3 route with an unsigned request:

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

The platform client `eoapi` must have the `s3_exports` scope configured.
This scope name is a platform convention. The renderer adds the OIDC schemes
from `identities`; HTTP and S3 both reference `platform-identity`. Clients
use its access token as an HTTP bearer token or an S3 session token. The S3
gateway must support the public signing values shown above. Each transport
can select alternative identities through `identityRefs`. The
[authentication notes](#authentication) describe
the proposed extension fields and client requirements.

The advertised S3 endpoint can differ from packageR's storage backend.
Presigned HTTP URLs use the backend's
endpoint, bucket, and object key. A URL for the February composite therefore
starts with
`https://storage.acme.com/mybucket/composite/S2B_T33UXP_20260218T100524_L2A/rgb.tif?`.

Protected HTTP links select `oauth2-token` through `auth:refs`; protected S3
alternates select `s3-export`. The schemes appear at the Collection root or
in Item properties. Public links have no generated authentication reference.
The Authentication extension has no standard accepted-audience or per-share
required-scope field, so those values appear in the scheme description.

Clients need the protected Collection URL and token requirements before their
first request. Supply these through the platform's discovery service without
tokens or client secrets.

The [rendered examples above](#rendered-stac-examples) show both
Collections and all six Items. Each Item links to its share Collection;
the source scene's collection value stays in `properties.collection`.
