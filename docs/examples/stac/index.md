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

See [ADR-002](../../architecture/0002-publish-parquet-catalogs-as-stac.md#example-platform-with-keycloak)
for share inputs and gateway configuration.
