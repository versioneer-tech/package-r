# Rendered STAC examples

These are complete STAC documents from the local `public` and `composite` share
integration test. The local HTTP host is replaced with
`example.lab.platform.acme.com`. The hosts and token issuer are examples; the
links do not provide a running service.

| Share | Collection | Items |
| --- | --- | --- |
| `public` | [Collection](public/collection.json) | [February](public/S2B_T33UXP_20260218T100524_L2A.json), [May](public/S2B_T33UXP_20260519T100022_L2A.json), [August](public/S2B_T33UWP_20260814T095452_L2A.json) |
| `composite` | [Collection](composite/collection.json) | [February](composite/S2B_T33UXP_20260218T100524_L2A.json), [May](composite/S2B_T33UXP_20260519T100022_L2A.json), [August](composite/S2B_T33UWP_20260814T095452_L2A.json) |

Each share has three Items, one per acquisition. The public Items omit
`rgb.tif`. Each protected composite Item contains only that scene's `rgb.tif`.
The matching scene IDs and acquisition times let clients relate the Items
across the two Collections. Each Collection's `catalog` asset links to its
own filtered Parquet catalog.

The `public` Collection and Items declare the Storage and Alternate Assets
extensions. Their S3 alternates have no `auth:refs`, so the advertised S3
endpoint must permit unsigned reads. The `composite` Collection and Items also
declare the Authentication extension. Their HTTP links use a bearer token;
their S3 alternates describe token-backed S3 credentials. In the platform
example, HTTP asset links redirect to presigned URLs for the backing S3 service
at `storage.acme.com`.
The advertised S3 endpoint and virtual bucket names do not change those
backend URLs.

The integration test uses share passwords to protect the composite routes;
it checks the rendered token metadata without a live Keycloak or S3 gateway.
The Vienna demo in the screenshots uses the full fixture, including RGB,
rather than these separate exports.

See [ADR-002](../../architecture/0002-publish-parquet-catalogs-as-stac.md#example-platform-with-keycloak)
for the share inputs and Keycloak access rules. The protected example accepts
token audience `example`.
