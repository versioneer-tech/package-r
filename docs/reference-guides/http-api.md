# HTTP API

The packageR API supports object operations, public packages, presigned URLs,
and STAC catalogs. API paths start with `/api`. The Prometheus endpoint is
available at `/metrics`.

Examples use this base URL:

```bash
PACKAGE_R_URL=http://127.0.0.1:8888
```

URL-encode object path segments. Keep `/` as the path separator. Errors return
an HTTP status code and a short text message.

The [OpenAPI 3.1 specification](openapi.yaml) provides the supported API in a
machine-readable format.

## Metrics

`GET /metrics` returns Prometheus or OpenMetrics data. It does not require a
packageR session token. Restrict access with the deployment network or reverse
proxy.

The endpoint provides:

- HTTP request counts, duration, status, and in-flight requests
- Login results by authentication method and successful token renewals
- TUS upload lifecycle and presign results
- rclone transfer and error counters
- VFS cache bytes, queued and active uploads, errored files, and out-of-space
  state

Metrics use aggregate labels only. They do not include usernames, object
paths, buckets, shares, or tokens. Counters reset when the process restarts.

## Authentication

packageR supports two authentication methods. Both methods use `/api/login`
and return a signed packageR session token.

### Username and password

The default `json` method accepts a JSON body:

```bash
PACKAGE_R_TOKEN=$(curl -fsS \
  -X POST \
  -H 'Content-Type: application/json' \
  --data '{"username":"my-user","password":"my-password"}' \
  "$PACKAGE_R_URL/api/login")
```

### Proxy authentication

The `proxy` method reads the configured identity header. The header can
contain a trusted username or a JWT.

For a trusted username header:

```bash
PACKAGE_R_TOKEN=$(curl -fsS \
  -X POST \
  -H 'X-Username: my-user' \
  "$PACKAGE_R_URL/api/login")
```

The reverse proxy must remove any client-supplied value before it sets the
trusted header.

For a validated JWT:

```bash
PACKAGE_R_TOKEN=$(curl -fsS \
  -X POST \
  -H 'Authorization: Bearer <identity-token>' \
  "$PACKAGE_R_URL/api/login")
```

The proxy authentication settings select the header, username claim, and JWT
validation rules. The identity JWT is only the login credential. A successful
login returns a separate packageR session token. See
[Configuration](../how-to-guides/configuration.md#authentication-and-authorization)
for the required proxy settings.

Send the packageR session token with authenticated API requests:

```bash
curl -fsS \
  -H "X-Auth: $PACKAGE_R_TOKEN" \
  "$PACKAGE_R_URL/api/resources/"
```

| Method | Path | Result |
| --- | --- | --- |
| `POST` | `/api/login` | Authenticate with the configured method and return a packageR session token. |
| `POST` | `/api/renew` | Replace a valid packageR session token. |

## Profile

`PATCH /api/profile` updates the signed-in user's display preferences and
returns `204 No Content`. Send `X-Auth` and a JSON object with one or more
fields from the OpenAPI `ProfileUpdate` schema. Empty updates, invalid values,
and user-management fields such as permissions return `400 Bad Request`
without changing stored preferences.

## Resources

Resource paths are relative to the user's scope within the configured storage
root.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/resources/{path}` | List a directory or get file metadata. |
| `POST` | `/api/resources/{path}` | Upload a file. A trailing `/` creates a directory. |
| `PUT` | `/api/resources/{path}` | Replace an existing file. |
| `PATCH` | `/api/resources/{path}` | Copy or move an object. |
| `DELETE` | `/api/resources/{path}` | Delete a file or directory tree. |

The request needs `X-Auth` and permission for the action. These query values
control common operations:

- `checksum=md5|sha1|sha256|sha512` calculates one checksum
- `presign=true` adds a GET `presignedURL` to file metadata
- `followRedirect=true` with `presign=true` returns `307 Temporary Redirect`
- `override=true` permits replacement when the action allows it
- `action=copy|rename` with a URL-encoded `destination` copies or moves an
  object in a `PATCH` request

Presigned object URLs send file content directly from object storage. They are
valid for at most seven days.

## Chunked uploads

Use `/api/tus/{path}` for resumable uploads through the rclone VFS write
cache.

| Method | Purpose |
| --- | --- |
| `POST` | Create the upload target. Use `override=true` to replace an existing file. |
| `HEAD` | Return the current byte position in `Upload-Offset`. |
| `PATCH` | Append `application/offset+octet-stream` data at `Upload-Offset`. |
| `DELETE` | Abort the upload and remove the partial object. |

Send the total byte count in `Upload-Length` with `POST` and `PATCH` requests
to record upload completion. The web interface sends this header.

The web interface sends `DELETE` when a user cancels an upload. A successful
request removes the partial object. If a `PATCH` is interrupted or `DELETE`
fails, the partial object can remain. An API client can use `HEAD` to find its
offset and continue with `PATCH`, or delete it.

## Shares

Create shares before starting the server. Signed-in users can list the public
shares available in their scope:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/shares` | Return safe, read-only public share links. |

The response includes the source root, path, expiry, description, catalog,
asset mappings, and whether the share has a password.

## Public shares

Share resources do not require a packageR session token. A deployment gateway
can require a session or bearer token for selected shares, including their
catalog and asset routes. The `public` path segment does not select an access
policy. See the [public and composite example](../examples/stac/index.md#example-platform-with-keycloak).

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` or `HEAD` | `/api/public/share/{hash}/{path}` | List or inspect a shared resource. |

For a password-protected share, send the URL-encoded share password in
`X-SHARE-PASSWORD` with each request. No preliminary request is necessary.

```bash
curl -fsS \
  -H 'X-SHARE-PASSWORD: my-password' \
  "$PACKAGE_R_URL/api/public/share/my-share/"
```

Public file metadata accepts the [checksum and presign query values](#resources).
Both `follow=true` and `followRedirect=true` request a presign redirect.
Use `preview=true` to include `stacBrowserURL` when the share has a catalog and
a STAC Browser is configured.
Use `GET` for presign requests; `HEAD` with
`presign=true` is rejected. Public shares do not provide a packageR download
or directory archive endpoint.

## Public catalogs

For a share with a Parquet catalog, use these paths to get the complete catalog
or the entries below a package path:

```text
/api/public/catalog/{hash}
/api/public/catalog/{hash}/items
/api/public/catalog/{hash}/items/{itemId}
/api/public/catalog/{hash}/collections
/api/public/catalog/{hash}/collections/{collectionId}
/api/public/catalog/{hash}/collections/{collectionId}/items
/api/public/catalog/{hash}/collections/{collectionId}/items/{itemId}
/api/public/catalog/{hash}/{path}
```

These requests accept `GET` and `HEAD`. The share's access rules also apply here.
For a password-protected share, send the URL-encoded password in
`X-SHARE-PASSWORD` with each request. A gateway bearer token does not replace a
configured share password.

| Request | Response | Media type |
| --- | --- | --- |
| Catalog root with one Collection | STAC `Collection` with an `items` link | `application/json` |
| Catalog root with multiple Collections | STAC `Catalog` with `child` links and a `data` link to the Collection index | `application/json` |
| Collection index | Object with a `collections` array and `links` | `application/json` |
| Collection URL | STAC `Collection` with an `items` link and a link back to the root | `application/json` |
| `items` list | STAC `FeatureCollection`, even for zero or one Item | `application/geo+json` |
| Item URL | One STAC `Feature`, or `404` for an unknown Item | `application/geo+json` |
| Path with one matching row | STAC `Feature` | `application/geo+json` |
| Path with zero or multiple matching rows | STAC `FeatureCollection` | `application/geo+json` |

The Collection index and Collection-scoped paths are available for shares with
multiple Collections. An Item list accepts a positive integer `limit` (default
100, maximum 1000) and a nonnegative `offset`. Follow `next` to read another
page. Collections summarize extent and licensing and link to pages without
embedding an Item link for each row. These endpoints publish linked STAC
objects without advertising STAC API Features conformance.

Each Item can also be requested at the share root with `?item={id}`. This
returns `409` if the ID occurs in multiple Collections. Encode each identifier
as a URL path segment or query value as appropriate. Follow the published
links for identifiers equal to `.` or `..` or beginning with `~`, which use
an extra `~` in the path. Catalog URLs reserve the
`items` and `collections` route shapes above. For an asset folder that would
otherwise match one of those shapes, include a trailing slash.

The Parquet catalog does not need full STAC GeoParquet compliance. Each row
must contain:

1. A nonempty string `id`, unique within the published Collection
2. `assets` as a JSON object whose entries contain `href`
3. An RFC 3339 `datetime`, or both `start_datetime` and `end_datetime` in time
   order, either flattened or in `properties`. Range-only Items receive
   `datetime: null`. Missing or invalid time data fails the catalog request.

If all three time fields are absent, a valid `created` timestamp supplies
`datetime`.

Rows can also contain `geometry`, `bbox`, `properties`, and `repository`.
packageR moves flattened Item metadata into `properties`, supplies the STAC
version and required empty link arrays, and derives missing geometry from
`bbox` when possible.

packageR uses the row's `collection` column when present. Rows without a
Collection ID use the share name. If that ID is already in use, packageR adds
an `-unassigned` suffix and a number if needed. Each Item links back to its
published Collection. A source collection value also stays in
`properties.collection`. Item URLs also work for Items with external assets or
a shared asset directory. Path requests select rows by their local assets.

packageR checks all assets when it selects rows. Matching `href` values become
public share URLs that redirect to presigned object URLs. Other absolute URLs
stay unchanged. [ADR-002](../architecture/0002-publish-parquet-catalogs-as-stac.md)
defines the matching rules.

Optional [share metadata](#stac-metadata)
adds HTTP token descriptions and S3 alternate locations. It describes the
gateway and S3 service policies; packageR does not enforce them.

Asset mappings map nonstandard URL prefixes to paths inside a share. Each
mapping contains `from` and `to` strings. The `to` path must be relative and
stay inside the share.

Catalog queries have these requirements:

- The catalog must be inside the shared tree
- The catalog file must not exceed 256 MiB
- Up to four catalog queries run at once per process; other requests wait for
  a slot or request cancellation
- DuckDB reads the catalog through a signed URL with HTTP range requests,
  without saving a copy on local disk
- The internal catalog URL is valid for at most 15 minutes

## STAC metadata

Pass `--stac-metadata` as one JSON object when you add a share. These fields
describe the Collection title and access through an external gateway and S3 service. They do not change
packageR authentication or the source Parquet catalog. See the
[platform recipe](../examples/stac/index.md#example-platform-with-keycloak)
for complete public and protected share commands.

`tokenRequest` and `credentialProvider` are proposed authentication fields;
they are not defined by the Authentication v1.2.0 schema. Clients need
explicit support for them.

| STAC metadata field | Use |
| --- | --- |
| `title` | Optional readable Collection title. Defaults to the share ID. Item titles come from `properties.title` in the source catalog. |
| `httpAuth` | Add only when HTTP routes require a bearer token. |
| `httpAuth.issuerUrl`, `httpAuth.audience` | Required when `httpAuth` is set. Describe the token issuer and accepted audience. |
| `httpAuth.identityRefs` | Optional list of names in `identities`. The HTTP bearer scheme references these alternative token sources. |
| `identities` | Shared map of named OIDC token sources. Names use letters, digits, `.`, `_`, or `-`; `oauth2-token` and `s3-export` are reserved. |
| `identities.<name>.discoveryUrl` | Required OIDC configuration URL; rendered as `openIdConnectUrl`. |
| `identities.<name>.tokenRequest` | Proposed field: required `client_id` for a configured client and optional space-separated `scope`. An omitted or empty scope leaves scope selection to that client. |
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

The S3 endpoint must expose the share root as the configured bucket root.
With a direct S3 endpoint, the share must cover the full bucket. Metadata
cannot add a bucket prefix or change the endpoint's access policy.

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
