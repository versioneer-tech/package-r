#!/usr/bin/env bash

set -euo pipefail

INTEGRATION_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${INTEGRATION_DIR}/../.." && pwd)"
FIXTURE_DIR="${REPO_ROOT}/tests/data"
RCLONE_BIN="${RCLONE_BIN:-rclone}"

readonly ACCESS_KEY_ID=my-access-key
readonly SECRET_ACCESS_KEY=my-secret-key
readonly BUCKET=my-bucket
readonly SHARE_NAME=vienna-s2l2a-26
readonly SHARE_PASSWORD=my-password
readonly DATASET=vienna-s2l2a-26
readonly ITEM_ID=S2B_T33UXP_20260218T100524_L2A
readonly CATALOG_PATH="${DATASET}/${DATASET}.parquet"
readonly STAC_S3_ENDPOINT=https://example.lab.platform.acme.com
readonly ASSET_MAPPINGS="[{\"from\":\"${ITEM_ID}/\",\"to\":\"mapped-assets/${ITEM_ID}\"}]"
readonly CURL_CONNECT_TIMEOUT_SECONDS=2
readonly CURL_MAX_TIME_SECONDS=30

tmp_dir=""
rclone_pid=""
package_r_pid=""

log() {
  printf '\n==> %s\n' "$*"
}

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    printf 'Missing required command: %s\n' "$1" >&2
    exit 1
  fi
}

free_port() {
  python3 - <<'PY'
import socket

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
    sock.bind(("127.0.0.1", 0))
    print(sock.getsockname()[1])
PY
}

stop_process() {
  local pid="${1:-}"
  if [[ -n "${pid}" ]]; then
    kill "${pid}" >/dev/null 2>&1 || true
    wait "${pid}" >/dev/null 2>&1 || true
  fi
}

show_log() {
  local name="$1"
  local path="$2"
  if [[ -f "${path}" ]]; then
    printf '\n--- %s ---\n' "${name}" >&2
    sed -n '1,240p' "${path}" >&2 || true
  fi
}

cleanup() {
  local status=$?
  trap - EXIT INT TERM

  stop_process "${package_r_pid}"
  stop_process "${rclone_pid}"

  if ((status != 0)) && [[ -n "${tmp_dir}" ]]; then
    show_log "packageR log" "${tmp_dir}/package-r.log"
    show_log "packageR user-directory log" "${tmp_dir}/home-mode.log"
    show_log "rclone log" "${tmp_dir}/rclone.log"
    show_log "database preparation log" "${tmp_dir}/init.log"
  fi

  if [[ -n "${tmp_dir}" && "${PACKAGE_R_KEEP_TEST_DATA:-false}" == "true" ]]; then
    log "Kept integration data at ${tmp_dir}"
  elif [[ -n "${tmp_dir}" ]]; then
    rm -rf "${tmp_dir}"
  fi

  exit "${status}"
}
trap cleanup EXIT INT TERM

wait_for_http() {
  local url="$1"
  local name="$2"
  local log_file="$3"
  local pid="$4"
  local expected_status="$5"
  local status="000"

	local attempt
	for ((attempt = 1; attempt <= 120; attempt++)); do
	  status="$(curl --connect-timeout "${CURL_CONNECT_TIMEOUT_SECONDS}" --max-time 2 \
		-sS -o /dev/null -w '%{http_code}' "${url}" 2>/dev/null || true)"
    if [[ "${expected_status}" == "any" && "${status}" != "000" ]] ||
      [[ "${status}" == "${expected_status}" ]]; then
      return 0
    fi
    if ! kill -0 "${pid}" >/dev/null 2>&1; then
      printf '%s exited before it became ready.\n' "${name}" >&2
      show_log "${name} log" "${log_file}"
      return 1
    fi
    sleep 0.25
  done

  printf 'Timed out waiting for %s at %s; last HTTP status: %s\n' \
    "${name}" "${url}" "${status}" >&2
  show_log "${name} log" "${log_file}"
  return 1
}

curl_test() {
  curl --connect-timeout "${CURL_CONNECT_TIMEOUT_SECONDS}" \
	--max-time "${CURL_MAX_TIME_SECONDS}" "$@"
}

start_rclone() {
  local attempt
  for ((attempt = 1; attempt <= 3; attempt++)); do
	rclone_port="$(free_port)"
	rclone_url="http://127.0.0.1:${rclone_port}"
	log "Starting rclone S3 on ${rclone_url}"
	env -i \
	  HOME="${tmp_dir}/home" \
	  PATH="${PATH}" \
	  "${RCLONE_BIN}" serve s3 "${tmp_dir}/rclone" \
	  --addr "127.0.0.1:${rclone_port}" \
	  --auth-key "${ACCESS_KEY_ID},${SECRET_ACCESS_KEY}" \
	  --config /dev/null \
	  >"${tmp_dir}/rclone.log" 2>&1 &
	rclone_pid=$!

	if wait_for_http "${rclone_url}" "rclone" "${tmp_dir}/rclone.log" "${rclone_pid}" any; then
	  return 0
	fi
	stop_process "${rclone_pid}"
	rclone_pid=""
	if ((attempt < 3)); then
	  log "Retrying rclone with a new loopback port (${attempt}/3)"
	fi
  done

  return 1
}

json_field() {
  local field="$1"
  python3 -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "${field}"
}

fetch_and_compare() {
  local url="$1"
  local expected="$2"
  local output="$3"
	shift 3

	curl_test -fsSL "$@" "${url}" --output "${output}"
  cmp "${expected}" "${output}"
}

for command_name in cmp curl go python3 stac-check; do
  require_command "${command_name}"
done
require_command "${RCLONE_BIN}"
"${REPO_ROOT}/scripts/check-rclone.sh" "${RCLONE_BIN}"

if [[ ! -f "${FIXTURE_DIR}/${CATALOG_PATH}" || \
  ! -f "${FIXTURE_DIR}/${DATASET}/${ITEM_ID}/rgb.tif" || \
  ! -f "${FIXTURE_DIR}/${DATASET}/vienna-boundary.geojson" ]]; then
  printf '%s\n' \
    'Sentinel-2 test data is not materialized.' \
    'Run scripts/download_sentinel2.py before running the integration tests.' \
    'It downloads Vienna data from February, May, and August 2026 from the' \
    'Earth Search Sentinel-2 Collection 1 Level-2A catalog:' \
    'https://earth-search.aws.element84.com/v1' >&2
  exit 1
fi

python3 - "${FIXTURE_DIR}/${CATALOG_PATH}" <<'PY'
import sys
from urllib.parse import urlsplit

import pyarrow.parquet as pq

for row in pq.read_table(sys.argv[1], columns=["assets"]).to_pylist():
    for asset in row["assets"].values():
        if asset and asset.get("href"):
            assert not any(key.startswith("storage:") for key in asset), asset["href"]
            href = asset["href"]
            url = urlsplit(href)
            assert not (url.scheme or url.netloc or url.query or url.fragment)
            assert not href.startswith("/") and ".." not in url.path.split("/")
PY

tmp_dir="$(mktemp -d)"
mkdir -p "${tmp_dir}/home" "${tmp_dir}/rclone/${BUCKET}"
cp -R "${FIXTURE_DIR}/." "${tmp_dir}/rclone/${BUCKET}/"
mkdir -p "${tmp_dir}/rclone/${BUCKET}/${DATASET}/mapped-assets/${ITEM_ID}"
cp -R "${FIXTURE_DIR}/${DATASET}/${ITEM_ID}/." \
  "${tmp_dir}/rclone/${BUCKET}/${DATASET}/mapped-assets/${ITEM_ID}/"
python3 - "${FIXTURE_DIR}/${DATASET}" "${tmp_dir}/rclone/${BUCKET}" <<'PY'
import shutil
import sys
from pathlib import Path

import pyarrow.parquet as pq
import stac_geoparquet.arrow

sys.path.insert(0, str(Path.cwd() / "scripts"))
from fixture_metadata import normalize_item

source_root, storage_root = map(Path, sys.argv[1:])
source_catalog = source_root / (source_root.name + ".parquet")
catalog = pq.read_table(source_catalog)
public_root = storage_root / "public"
composite_root = storage_root / "composite"
shutil.copytree(
    source_root, public_root,
    ignore=shutil.ignore_patterns("rgb.tif", source_catalog.name),
)
for row in catalog.select(["assets"]).to_pylist():
    relative_path = row["assets"]["rgb"]["href"]
    destination = composite_root / relative_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source_root / relative_path, destination)

for export_root, include_rgb in ((public_root, False), (composite_root, True)):
    items = list(stac_geoparquet.arrow.stac_table_to_items(catalog))
    for item in items:
        item["assets"] = {key: value for key, value in item["assets"].items()
                          if (key == "rgb") == include_rgb}
        normalize_item(item, export_root)
    export_catalog = stac_geoparquet.arrow.parse_stac_items_to_arrow(items)
    stac_geoparquet.arrow.to_parquet(export_catalog, export_root / "catalog.parquet")
PY

start_rclone

package_r_port="$(free_port)"
while [[ "${package_r_port}" == "${rclone_port}" ]]; do
  package_r_port="$(free_port)"
done
package_r_url="http://127.0.0.1:${package_r_port}"

log "Building the Go backend"
(
  cd "${REPO_ROOT}"
  CGO_ENABLED=1 go build -tags dev -o "${tmp_dir}/package-r" .
)

common_env=(
  "HOME=${tmp_dir}/home"
  "PATH=${PATH}"
  "RCLONE_CONFIG=/dev/null"
  "PACKAGE_R_DATABASE=${tmp_dir}/package-r.db"
  "PACKAGE_R_ROOT=/"
  "PACKAGE_R_BUCKETS="
  "PACKAGE_R_PORT=${package_r_port}"
  "AWS_ACCESS_KEY_ID=${ACCESS_KEY_ID}"
  "AWS_SECRET_ACCESS_KEY=${SECRET_ACCESS_KEY}"
  "AWS_ENDPOINT_URL=${rclone_url}"
  "AWS_REGION=eu-central-1"
)

log "Preparing the packageR database"
: >"${tmp_dir}/init.log"
env -i "${common_env[@]}" "${tmp_dir}/package-r" config init \
  --address=127.0.0.1 \
  --port="${package_r_port}" \
  --root=/ \
  --auth.method=proxy \
  --auth.header=X-Username \
  --auth.mapper= \
  --signup=true \
  --create-user-dir=false \
  --perm.create=true \
  --perm.delete=true \
  --perm.modify=true \
  --perm.rename=true \
  >>"${tmp_dir}/init.log" 2>&1
env -i "${common_env[@]}" "${tmp_dir}/package-r" users add admin my-password \
  --perm.create=true \
  --perm.delete=true \
  --perm.modify=true \
  --perm.rename=true \
  >>"${tmp_dir}/init.log" 2>&1
env -i "${common_env[@]}" "${tmp_dir}/package-r" shares add \
  admin "${SHARE_NAME}" "/${BUCKET}/${DATASET}" \
  --password="${SHARE_PASSWORD}" \
  --catalog-name="${DATASET}.parquet" \
  --asset-mappings="${ASSET_MAPPINGS}" \
  >>"${tmp_dir}/init.log" 2>&1
public_stac_metadata="$(python3 -c '
import json, sys
print(json.dumps({"title": "Vienna Sentinel-2 scenes", "s3": {"endpointUrl": sys.argv[1], "bucket": "public", "region": "eu-central-1"}}))
' "${STAC_S3_ENDPOINT}")"
composite_stac_metadata="$(python3 -c '
import json, sys
policy = {"issuerUrl": "https://identity.acme.com/realms/acme", "audience": "example"}
print(json.dumps({"title": "Vienna RGB composites", "httpAuth": {**policy, "identityRefs": ["platform-identity"]},
                  "identities": {"platform-identity": {
                      "discoveryUrl": policy["issuerUrl"] + "/.well-known/openid-configuration",
                      "tokenRequest": {"client_id": "eoapi", "scope": "openid s3_exports"}}},
                  "s3": {"endpointUrl": sys.argv[1], "bucket": "composite", "region": "eu-central-1",
                         "auth": policy,
                         "credentialProvider": {"type": "jwtSessionToken", "signingKeyId": "example.s3.composite",
                                                "signingValue": "example.s3.composite"},
                         "identityRefs": ["platform-identity"]}}))
' "${STAC_S3_ENDPOINT}")"
env -i "${common_env[@]}" "${tmp_dir}/package-r" shares add \
  admin public "/${BUCKET}/public" \
  --description="Vienna Sentinel-2 scenes" \
  --catalog-name=catalog.parquet \
  --stac-metadata="${public_stac_metadata}" \
  >>"${tmp_dir}/init.log" 2>&1
env -i "${common_env[@]}" "${tmp_dir}/package-r" shares add \
  admin composite "/${BUCKET}/composite" \
  --password="${SHARE_PASSWORD}" \
  --description="Vienna RGB composites" \
  --catalog-name=catalog.parquet \
  --stac-metadata="${composite_stac_metadata}" \
  >>"${tmp_dir}/init.log" 2>&1
env -i "${common_env[@]}" "${tmp_dir}/package-r" shares add \
  admin oidc "/${BUCKET}/composite" \
  --password="${SHARE_PASSWORD}" \
  --catalog-name=catalog.parquet \
  --stac-metadata='{"httpAuth":{"issuerUrl":"https://identity.acme.com/realms/acme","audience":"example","discoveryUrl":"https://identity.acme.com/realms/acme/.well-known/openid-configuration","requiredScopes":["exports:read"],"loginScopes":["openid","profile"],"requiredRoles":["example"]}}' \
  >>"${tmp_dir}/init.log" 2>&1

log "Starting packageR on ${package_r_url}"
env -i "${common_env[@]}" \
  "${tmp_dir}/package-r" \
  >"${tmp_dir}/package-r.log" 2>&1 &
package_r_pid=$!
wait_for_http "${package_r_url}/health" "packageR" "${tmp_dir}/package-r.log" "${package_r_pid}" 200

token="$(curl_test -fsS -X POST -H 'X-Username: admin' "${package_r_url}/api/login")"
auth_header="X-Auth: ${token}"
share_password_header="X-SHARE-PASSWORD: ${SHARE_PASSWORD}"
overview="${FIXTURE_DIR}/${DATASET}/${ITEM_ID}/overview.tif"
resource_path="/${BUCKET}/${DATASET}/${ITEM_ID}/overview.tif"
public_path="${ITEM_ID}/overview.tif"

log "Checking that user and settings management APIs are unavailable"
for api_path in users settings; do
  status="$(curl_test -sS -o /dev/null -w '%{http_code}' \
    -H "${auth_header}" "${package_r_url}/api/${api_path}")"
  if [[ "${status}" != "404" ]]; then
    printf 'Expected /api/%s to return 404, got %s\n' "${api_path}" "${status}" >&2
    exit 1
  fi
done
curl_test -fsS -H "${auth_header}" "${package_r_url}/api/shares" |
  python3 -c '
import json, sys
shares = {share["hash"]: share for share in json.load(sys.stdin)}
assert set(shares) == {sys.argv[1], "public", "composite", "oidc"}
share = shares[sys.argv[1]]
assert share["url"] == "/share/" + sys.argv[1] + "/"
assert share["source"] == "/"
assert share["path"] == "/my-bucket/vienna-s2l2a-26"
assert share["catalog"] == "/my-bucket/vienna-s2l2a-26/vienna-s2l2a-26.parquet"
assert share["passwordProtected"] is True
assert "passwordHash" not in share and "token" not in share
assert shares["public"]["passwordProtected"] is False
assert all(shares[name]["passwordProtected"] for name in ("composite", "oidc"))
assert shares["composite"]["path"] == "/my-bucket/composite"
' "${SHARE_NAME}"
share_management_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -X POST \
  -H "${auth_header}" "${package_r_url}/api/shares")"
if [[ "${share_management_status}" != "404" ]]; then
  printf 'Expected POST /api/shares to return 404, got %s\n' "${share_management_status}" >&2
  exit 1
fi
signup_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -X POST \
  -H 'Content-Type: application/json' \
  --data '{"username":"test-user","password":"my-password"}' \
  "${package_r_url}/api/signup")"
if [[ "${signup_status}" != "404" ]]; then
  printf 'Expected /api/signup to return 404, got %s\n' "${signup_status}" >&2
  exit 1
fi
log "Checking VFS service-root browsing"
curl_test -fsS -H "${auth_header}" "${package_r_url}/api/resources/" |
  python3 -c 'import json, sys; names = {item["name"] for item in json.load(sys.stdin)["items"]}; assert "my-bucket" in names'
curl_test -fsS -H "${auth_header}" "${package_r_url}/api/resources/${BUCKET}/" |
  python3 -c 'import json, sys; names = {item["name"] for item in json.load(sys.stdin)["items"]}; assert {"vienna-s2l2a-26", "sample-files"} <= names'
log "Checking VFS create, copy, rename, read, and delete"
printf 'packageR rclone integration\n' >"${tmp_dir}/payload.txt"
curl_test -fsS -X POST -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/" >/dev/null
curl_test -fsS -X POST -H "${auth_header}" \
  --data-binary "@${tmp_dir}/payload.txt" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/created.txt" >/dev/null
curl_test -fsS -X PATCH -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/created.txt?action=copy&destination=%2F${BUCKET}%2Ftest-objects%2Fcopied.txt" >/dev/null
curl_test -fsS -X PATCH -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/copied.txt?action=rename&destination=%2F${BUCKET}%2Ftest-objects%2Frenamed.txt" >/dev/null
renamed_url="$(
	curl_test -fsS -H "${auth_header}" \
    "${package_r_url}/api/resources/${BUCKET}/test-objects/renamed.txt?presign=true" |
    json_field presignedURL
)"
fetch_and_compare "${renamed_url}" "${tmp_dir}/payload.txt" "${tmp_dir}/renamed.txt"
backing_dir="${tmp_dir}/rclone/${BUCKET}/test-objects"
cmp "${tmp_dir}/payload.txt" "${backing_dir}/created.txt"
cmp "${tmp_dir}/payload.txt" "${backing_dir}/renamed.txt"
[[ ! -e "${backing_dir}/copied.txt" ]]

curl_test -fsS -X DELETE -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/created.txt" >/dev/null
curl_test -fsS -X DELETE -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/renamed.txt" >/dev/null
curl_test -fsS -X DELETE -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/" >/dev/null
missing_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/renamed.txt")"
[[ "${missing_status}" == "404" ]]
[[ ! -e "${backing_dir}/created.txt" ]]
[[ ! -e "${backing_dir}/renamed.txt" ]]

log "Checking resumed TUS upload through the VFS write cache"
tus_path="/${BUCKET}/test-objects/chunked.txt"
printf 'first chunk\n' >"${tmp_dir}/chunk-one.txt"
printf 'second chunk\n' >"${tmp_dir}/chunk-two.txt"
first_chunk_size="$(wc -c <"${tmp_dir}/chunk-one.txt" | tr -d ' ')"
second_chunk_size="$(wc -c <"${tmp_dir}/chunk-two.txt" | tr -d ' ')"
upload_size="$((first_chunk_size + second_chunk_size))"
curl_test -fsS -X POST -H "${auth_header}" \
  -H "Upload-Length: ${upload_size}" \
  "${package_r_url}/api/tus${tus_path}" >/dev/null
head_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -I -H "${auth_header}" \
  "${package_r_url}/api/tus${tus_path}")"
[[ "${head_status}" == "200" ]]
get_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -H "${auth_header}" \
  "${package_r_url}/api/tus${tus_path}")"
[[ "${get_status}" == "404" || "${get_status}" == "405" ]]
curl_test -fsS -X PATCH -H "${auth_header}" \
  -H 'Content-Type: application/offset+octet-stream' \
  -H 'Upload-Offset: 0' \
  -H "Upload-Length: ${upload_size}" \
  --data-binary "@${tmp_dir}/chunk-one.txt" \
  "${package_r_url}/api/tus${tus_path}" >/dev/null
curl_test -fsS -I -H "${auth_header}" \
  "${package_r_url}/api/tus${tus_path}" >"${tmp_dir}/tus-resume-headers.txt"
resume_offset="$(python3 - "${tmp_dir}/tus-resume-headers.txt" <<'PY'
import sys
from email.parser import Parser
with open(sys.argv[1], encoding="utf-8") as response:
    response.readline()
    headers = Parser().parse(response)
print(int(headers["Upload-Offset"]))
PY
)"
[[ "${resume_offset}" == "${first_chunk_size}" ]]
curl_test -fsS -X PATCH -H "${auth_header}" \
  -H 'Content-Type: application/offset+octet-stream' \
  -H "Upload-Offset: ${resume_offset}" \
  -H "Upload-Length: ${upload_size}" \
  --data-binary "@${tmp_dir}/chunk-two.txt" \
  "${package_r_url}/api/tus${tus_path}" >/dev/null
cat "${tmp_dir}/chunk-one.txt" "${tmp_dir}/chunk-two.txt" >"${tmp_dir}/chunked-expected.txt"
curl_test -fsS -H "${auth_header}" \
  "${package_r_url}/api/resources${tus_path}" |
  python3 -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["content"])' \
  >"${tmp_dir}/chunked-actual.txt"
cmp "${tmp_dir}/chunked-expected.txt" "${tmp_dir}/chunked-actual.txt"
curl_test -fsS -X DELETE -H "${auth_header}" \
  "${package_r_url}/api/resources${tus_path}" >/dev/null

log "Checking that TUS abort removes a partial upload"
aborted_tus_path="/${BUCKET}/test-objects/aborted.txt"
curl_test -fsS -X POST -H "${auth_header}" \
  -H "Upload-Length: ${upload_size}" \
  "${package_r_url}/api/tus${aborted_tus_path}" >/dev/null
curl_test -fsS -X PATCH -H "${auth_header}" \
  -H 'Content-Type: application/offset+octet-stream' \
  -H 'Upload-Offset: 0' \
  -H "Upload-Length: ${upload_size}" \
  --data-binary "@${tmp_dir}/chunk-one.txt" \
  "${package_r_url}/api/tus${aborted_tus_path}" >/dev/null
curl_test -fsS -X DELETE -H "${auth_header}" \
  "${package_r_url}/api/tus${aborted_tus_path}" >/dev/null
aborted_head_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -I \
  -H "${auth_header}" "${package_r_url}/api/tus${aborted_tus_path}")"
[[ "${aborted_head_status}" == "404" ]]
[[ ! -e "${backing_dir}/aborted.txt" ]]

curl_test -fsS -X DELETE -H "${auth_header}" \
  "${package_r_url}/api/resources/${BUCKET}/test-objects/" >/dev/null

log "Checking authenticated and public rclone presigned URLs"
authenticated_url="$(
	curl_test -fsS -H "${auth_header}" \
    "${package_r_url}/api/resources${resource_path}?presign=true" |
    json_field presignedURL
)"
fetch_and_compare "${authenticated_url}" "${overview}" "${tmp_dir}/authenticated-overview.tif"
if grep -F "[DOWNLOAD]" "${tmp_dir}/package-r.log" >/dev/null; then
  printf 'Presigned object-storage access produced a proxy download audit record.\n' >&2
  exit 1
fi

pin_required_status="$(curl_test -sS -o /dev/null -w '%{http_code}' \
  "${package_r_url}/api/public/share/${SHARE_NAME}/${public_path}")"
[[ "${pin_required_status}" == "401" ]]
public_url="$(
	curl_test -fsS -H "${share_password_header}" \
    "${package_r_url}/api/public/share/${SHARE_NAME}/${public_path}?presign=true" |
    json_field presignedURL
)"
fetch_and_compare "${public_url}" "${overview}" "${tmp_dir}/share-overview.tif"
share_token="$(
	curl_test -fsS -H "${share_password_header}" \
    "${package_r_url}/api/public/share/${SHARE_NAME}/${public_path}" |
    json_field token
)"

redirect_status="$(curl_test -sS -o /dev/null -w '%{http_code}' \
  "${package_r_url}/api/public/share/${SHARE_NAME}/${public_path}?presign=true&follow=true&token=${share_token}")"
[[ "${redirect_status}" == "307" ]]
fetch_and_compare \
  "${package_r_url}/api/public/share/${SHARE_NAME}/${public_path}?presign=true&follow=true&token=${share_token}" \
  "${overview}" \
  "${tmp_dir}/share-redirect-overview.tif"

log "Checking public catalog access"
catalog_url="${package_r_url}/api/public/catalog/${SHARE_NAME}"
catalog_content_type="$(curl_test -fsS -H "${share_password_header}" \
  --write-out '%{content_type}' \
  "${catalog_url}" \
  --output "${tmp_dir}/catalog.json")"
[[ "${catalog_content_type}" == application/json* ]]
stac-check "${catalog_url}" \
  --links \
  --no-assets-urls \
  --header X-SHARE-PASSWORD "${SHARE_PASSWORD}"
item_url="$(python3 -c '
import json, sys
from urllib.parse import parse_qs, urlsplit
value = json.load(open(sys.argv[1], encoding="utf-8"))
assert value["type"] == "Collection" and value["id"] == sys.argv[2]
assert value["stac_version"] == "1.1.0" and value["extent"]
assert not value.get("stac_extensions")
assert "auth:schemes" not in value and "storage:schemes" not in value
assert len(value["links"]) == 6
self_links = [link for link in value["links"] if link["rel"] == "self"]
assert len(self_links) == 1 and self_links[0]["href"] == sys.argv[4]
items = [link for link in value["links"] if link["rel"] == "item"]
assert len(items) == 3
print(next(link["href"] for link in items if parse_qs(urlsplit(link["href"]).query).get("item") == [sys.argv[3]]))
' "${tmp_dir}/catalog.json" "${SHARE_NAME}" "${ITEM_ID}" "${catalog_url}")"
item_content_type="$(curl_test -fsS -H "${share_password_header}" \
  --write-out '%{content_type}' \
  "${item_url}" \
  --output "${tmp_dir}/item.json")"
[[ "${item_content_type}" == application/geo+json* ]]
stac-check "${item_url}" \
  --links \
  --no-assets-urls \
  --header X-SHARE-PASSWORD "${SHARE_PASSWORD}"
catalog_asset_url="$(python3 -c '
import json, sys
value = json.load(open(sys.argv[1], encoding="utf-8"))
assert value["type"] == "Feature" and value["id"] == sys.argv[2]
properties = value["properties"]
assert properties["datetime"] and "collection" not in properties
access_extensions = {
    "https://stac-extensions.github.io/" + name + "/" + version + "/schema.json"
    for name, version in (("authentication", "v1.2.0"), ("storage", "v2.0.0"), ("alternate-assets", "v1.2.0"))
}
assert access_extensions.isdisjoint(value.get("stac_extensions", []))
assert "auth:schemes" not in properties and "storage:schemes" not in properties
assert all("auth:refs" not in link for link in value["links"])
assert all("auth:refs" not in asset and "alternate" not in asset for asset in value["assets"].values())
assert value["collection"] == sys.argv[5]
assert len(value["links"]) == 4 and value["links"][0]["href"] == sys.argv[3]
assert value["links"][1]["rel"] == "collection"
assert value["links"][1]["href"] == sys.argv[4] + "/api/public/catalog/" + sys.argv[5]
share_url = sys.argv[4] + "/api/public/share/" + sys.argv[5] + "/"
mapped_item = "mapped-assets/" + sys.argv[2] + "/"
assert value["assets"]["overview"]["href"] == share_url + mapped_item + "overview.tif?presign&followRedirect"
assert value["assets"]["rgb"]["href"] == share_url + mapped_item + "rgb.tif?presign&followRedirect"
assert value["assets"]["vienna_boundary"]["href"] == share_url + "vienna-boundary.geojson?presign&followRedirect"
print(value["assets"]["overview"]["href"])
' "${tmp_dir}/item.json" "${ITEM_ID}" "${item_url}" "${package_r_url}" "${SHARE_NAME}")"
fetch_and_compare "${catalog_asset_url}" "${overview}" "${tmp_dir}/catalog-overview.tif" \
  -H "${share_password_header}"
catalog_rgb_url="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["assets"]["rgb"]["href"])' \
  "${tmp_dir}/item.json")"
fetch_and_compare "${catalog_rgb_url}" "${FIXTURE_DIR}/${DATASET}/${ITEM_ID}/rgb.tif" \
  "${tmp_dir}/catalog-rgb.tif" -H "${share_password_header}"

mapped_item_url="${catalog_url}/mapped-assets/${ITEM_ID}/overview.tif"
curl_test -fsS -H "${share_password_header}" "${mapped_item_url}" |
  python3 -c 'import json, sys; value = json.load(sys.stdin); assert value["type"] == "Feature" and value["id"] == sys.argv[1]' "${ITEM_ID}"

log "Checking S3 and OIDC metadata on CLI-created shares"
for export_name in public composite oidc; do
  export_headers=()
  validator_headers=()
  if [[ "${export_name}" != "public" ]]; then
    for route in "catalog/${export_name}" "catalog/${export_name}/${ITEM_ID}/rgb.tif" \
      "share/${export_name}/" "share/${export_name}/${ITEM_ID}/rgb.tif?presign&followRedirect"; do
      status="$(curl_test -sS -o /dev/null -w '%{http_code}' "${package_r_url}/api/public/${route}")"
      [[ "${status}" == "401" ]]
    done
    export_headers=(-H "${share_password_header}")
    validator_headers=(--header X-SHARE-PASSWORD "${SHARE_PASSWORD}")
  fi
  export_catalog_url="${package_r_url}/api/public/catalog/${export_name}"
  curl_test -fsS "${export_headers[@]}" "${export_catalog_url}" >"${tmp_dir}/${export_name}-collection.json"
  stac-check "${export_catalog_url}" --links --no-assets-urls "${validator_headers[@]}"
  mapfile -t export_item_urls < <(python3 - "${tmp_dir}/${export_name}-collection.json" <<'PYTHON'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    collection = json.load(source)
for link in collection["links"]:
    if link["rel"] == "item":
        print(link["href"])
PYTHON
  )
  for index in "${!export_item_urls[@]}"; do
    export_item_url="${export_item_urls[${index}]}"
    curl_test -fsS "${export_headers[@]}" "${export_item_url}" >"${tmp_dir}/${export_name}-item-$((index + 1)).json"
    stac-check "${export_item_url}" --links --no-assets-urls "${validator_headers[@]}"
  done
done

log "Checking that the public share does not expose RGB composites"
for public_rgb_path in rgb.tif composite/rgb.tif \
  S2B_T33UXP_20260218T100524_L2A/rgb.tif \
  S2B_T33UXP_20260519T100022_L2A/rgb.tif \
  S2B_T33UWP_20260814T095452_L2A/rgb.tif; do
  status="$(curl_test -sS -o /dev/null -w '%{http_code}' \
    "${package_r_url}/api/public/share/public/${public_rgb_path}?presign&followRedirect")"
  [[ "${status}" == "404" ]]
done

python3 - "${tmp_dir}" <<'PY'
import json
import sys
from pathlib import Path

captured = Path(sys.argv[1])
scheme = {
    "type": "http", "scheme": "bearer",
    "description": "Issuer: https://identity.acme.com/realms/acme; Audience: example; "
                   "Discovery: https://identity.acme.com/realms/acme/.well-known/openid-configuration; "
                   "Required scopes: exports:read; Login scopes: openid, profile; Required roles: example.",
}
for source in [captured / "oidc-collection.json", *sorted(captured.glob("oidc-item-*.json"))]:
    filename = source.name
    document = json.loads(source.read_text(encoding="utf-8"))
    extensions = set(document["stac_extensions"])
    assert "https://stac-extensions.github.io/authentication/v1.2.0/schema.json" in extensions, filename
    assert extensions.isdisjoint({
        "https://stac-extensions.github.io/storage/v2.0.0/schema.json",
        "https://stac-extensions.github.io/alternate-assets/v1.2.0/schema.json",
    }), filename
    properties = document if document["type"] == "Collection" else document["properties"]
    assert properties["auth:schemes"] == {"oauth2-token": scheme}, filename
    assert "storage:schemes" not in properties, filename
    assert all(link["auth:refs"] == ["oauth2-token"] for link in document["links"]
               if link["rel"] != "license"), filename
    for asset in document.get("assets", {}).values():
        assert asset["auth:refs"] == ["oauth2-token"] and "alternate" not in asset, filename
PY

log "Checking that STAC presigned URLs use the backend bucket and object path"
for composite_item in "${tmp_dir}"/composite-item-*.json; do
  composite_id="$(json_field id <"${composite_item}")"
  composite_asset_url="$(python3 - "${composite_item}" "${rclone_url}" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as source:
    item = json.load(source)
assert item["properties"]["storage:schemes"]["s3-export"]["platform"] != sys.argv[2]
print(item["assets"]["rgb"]["href"])
PY
  )"
  presigned_url="$(curl_test -fsS -H "${share_password_header}" -o /dev/null \
    --write-out '%{redirect_url}' "${composite_asset_url}")"
  python3 - "${presigned_url}" "${rclone_url}/${BUCKET}/composite/${composite_id}/rgb.tif" <<'PY'
import sys
from urllib.parse import parse_qs, urlsplit

presigned_url, expected_object_url = sys.argv[1:]
assert presigned_url.startswith(expected_object_url + "?"), "Presigned URL must use the backend endpoint, bucket, and object key"
query = parse_qs(urlsplit(presigned_url).query)
assert query["X-Amz-Algorithm"] == ["AWS4-HMAC-SHA256"]
assert query["X-Amz-Signature"]
PY
  fetch_and_compare "${presigned_url}" "${FIXTURE_DIR}/${DATASET}/${composite_id}/rgb.tif" \
    "${tmp_dir}/stac-presigned-${composite_id}.tif"
done

log "Checking checked-in STAC examples"
python3 - "${tmp_dir}" "${REPO_ROOT}" "${package_r_url}" <<'PY'
from difflib import unified_diff
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

captured = Path(sys.argv[1])
examples = Path(sys.argv[2]) / "docs/examples/stac"
fixture = Path(sys.argv[2]) / "tests/data/vienna-s2l2a-26"
package_r_url = sys.argv[3]

for name in ("public", "composite"):
    expected = {path.name: json.loads(path.read_text(encoding="utf-8"))
                for path in (examples / name).glob("*.json")}
    collection = captured / f"{name}-collection.json"
    links = json.loads(collection.read_text(encoding="utf-8"))["links"]
    items = [link for link in links if link["rel"] == "item"]
    assert len(items) == 3, name
    sources = [(collection, "collection.json")]
    sources.extend((captured / f"{name}-item-{index}.json", parse_qs(urlsplit(link["href"]).query)["item"][0] + ".json")
                   for index, link in enumerate(items, start=1))
    assert {filename for _, filename in sources} == set(expected), name
    for source, filename in sources:
        content = source.read_text(encoding="utf-8")
        content = content.replace(package_r_url, "https://example.lab.platform.acme.com")
        actual = json.loads(content)
        if actual["type"] == "Feature":
            for key, asset in actual["assets"].items():
                path = fixture / ("vienna-boundary.geojson" if key == "vienna_boundary"
                                  else actual["id"] + "/" + Path(asset["href"].split("?", 1)[0]).name)
                with path.open("rb") as asset_file:
                    checksum = "1220" + hashlib.file_digest(asset_file, "sha256").hexdigest()
                assert asset.pop("file:size") == path.stat().st_size, (filename, key, "size")
                assert asset.pop("file:checksum") == checksum, (filename, key, "checksum")
            actual["stac_extensions"].remove("https://stac-extensions.github.io/file/v2.1.0/schema.json")
        if actual != expected[filename]:
            difference = unified_diff(
                json.dumps(expected[filename], indent=2, sort_keys=True).splitlines(keepends=True),
                json.dumps(actual, indent=2, sort_keys=True).splitlines(keepends=True),
                fromfile=str(examples / name / filename), tofile=str(source),
            )
            raise AssertionError("".join(difference))
PY

log "Checking Prometheus metrics"
curl_test -fsS "${package_r_url}/metrics" >"${tmp_dir}/metrics.txt"
for metric_name in \
  package_r_http_requests_total \
  package_r_http_request_duration_seconds \
  package_r_http_requests_in_flight \
  package_r_auth_logins_total \
  package_r_auth_token_renewals_total \
  package_r_tus_uploads_total \
  package_r_presign_requests_total \
  package_r_vfs_cache_bytes \
  package_r_vfs_uploads_queued \
  package_r_vfs_uploads_active \
  package_r_vfs_cache_errored_files \
  package_r_vfs_cache_out_of_space \
  rclone_bytes_transferred_total \
  rclone_errors_total; do
  grep -q "^# HELP ${metric_name} " "${tmp_dir}/metrics.txt"
done
grep -q '^package_r_auth_logins_total{method="proxy",result="success"} 1$' \
  "${tmp_dir}/metrics.txt"
grep -q '^package_r_tus_uploads_total{result="started"} 2$' "${tmp_dir}/metrics.txt"
grep -q '^package_r_tus_uploads_total{result="completed"} 1$' "${tmp_dir}/metrics.txt"
grep -q '^package_r_tus_uploads_total{result="aborted"} 1$' "${tmp_dir}/metrics.txt"
if grep -F "${BUCKET}" "${tmp_dir}/metrics.txt" >/dev/null; then
  printf 'Metrics expose an object-storage bucket or request path.\n' >&2
  exit 1
fi

log "Checking generated user home write isolation"
stop_process "${package_r_pid}"
package_r_pid=""

home_port="$(free_port)"
while [[ "${home_port}" == "${rclone_port}" ]]; do
  home_port="$(free_port)"
done
home_url="http://127.0.0.1:${home_port}"
home_env=(
  "HOME=${tmp_dir}/home"
  "PATH=${PATH}"
  "RCLONE_CONFIG=/dev/null"
  "PACKAGE_R_DATABASE=${tmp_dir}/home-mode.db"
  "PACKAGE_R_ROOT=${BUCKET}"
  "PACKAGE_R_PORT=${home_port}"
  "AWS_ACCESS_KEY_ID=${ACCESS_KEY_ID}"
  "AWS_SECRET_ACCESS_KEY=${SECRET_ACCESS_KEY}"
  "AWS_ENDPOINT_URL=${rclone_url}"
  "AWS_REGION=eu-central-1"
)

env -i "${home_env[@]}" "${tmp_dir}/package-r" config init \
  --address=127.0.0.1 \
  --port="${home_port}" \
  --root="${BUCKET}" \
  --auth.method=proxy \
  --auth.header=X-Username \
  --auth.mapper= \
  --signup=true \
  --create-user-dir=true \
  --perm.create=true \
  --perm.delete=true \
  --perm.modify=true \
  --perm.rename=true \
  >>"${tmp_dir}/init.log" 2>&1
env -i "${home_env[@]}" "${tmp_dir}/package-r" users add admin my-password \
  --perm.create=true \
  --perm.delete=true \
  --perm.modify=true \
  --perm.rename=true \
  >>"${tmp_dir}/init.log" 2>&1

env -i "${home_env[@]}" \
  "${tmp_dir}/package-r" \
  >"${tmp_dir}/home-mode.log" 2>&1 &
package_r_pid=$!
wait_for_http "${home_url}/health" "packageR user-directory mode" \
  "${tmp_dir}/home-mode.log" "${package_r_pid}" 200

alice_token="$(curl_test -fsS -X POST -H 'X-Username: alice' "${home_url}/api/login")"
bob_token="$(curl_test -fsS -X POST -H 'X-Username: bob' "${home_url}/api/login")"
alice_auth_header="X-Auth: ${alice_token}"
bob_auth_header="X-Auth: ${bob_token}"

printf 'written by alice\n' >"${tmp_dir}/alice-home.txt"
printf 'written by bob\n' >"${tmp_dir}/bob-home.txt"

curl_test -fsS -X POST -H "${alice_auth_header}" \
  --data-binary "@${tmp_dir}/alice-home.txt" \
  "${home_url}/api/resources/home/alice/alice.txt" >/dev/null
curl_test -fsS -X POST -H "${bob_auth_header}" \
  --data-binary "@${tmp_dir}/bob-home.txt" \
  "${home_url}/api/resources/home/bob/bob.txt" >/dev/null

curl_test -fsS -H "${alice_auth_header}" \
  "${home_url}/api/resources/home/alice/alice.txt" |
  python3 -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["content"])' \
  >"${tmp_dir}/alice-home-read.txt"
cmp "${tmp_dir}/alice-home.txt" "${tmp_dir}/alice-home-read.txt"
curl_test -fsS -H "${bob_auth_header}" \
  "${home_url}/api/resources/home/bob/bob.txt" |
  python3 -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["content"])' \
  >"${tmp_dir}/bob-home-read.txt"
cmp "${tmp_dir}/bob-home.txt" "${tmp_dir}/bob-home-read.txt"

alice_to_bob_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -X POST \
  -H "${alice_auth_header}" --data-binary "@${tmp_dir}/alice-home.txt" \
  "${home_url}/api/resources/home/bob/from-alice.txt")"
bob_to_alice_status="$(curl_test -sS -o /dev/null -w '%{http_code}' -X POST \
  -H "${bob_auth_header}" --data-binary "@${tmp_dir}/bob-home.txt" \
  "${home_url}/api/resources/home/alice/from-bob.txt")"
[[ "${alice_to_bob_status}" == "403" ]]
[[ "${bob_to_alice_status}" == "403" ]]

alice_reads_bob_status="$(curl_test -sS -o /dev/null -w '%{http_code}' \
  -H "${alice_auth_header}" "${home_url}/api/resources/home/bob/bob.txt")"
bob_reads_alice_status="$(curl_test -sS -o /dev/null -w '%{http_code}' \
  -H "${bob_auth_header}" "${home_url}/api/resources/home/alice/alice.txt")"
[[ "${alice_reads_bob_status}" == "403" ]]
[[ "${bob_reads_alice_status}" == "403" ]]

cmp "${tmp_dir}/alice-home.txt" "${tmp_dir}/rclone/${BUCKET}/home/alice/alice.txt"
cmp "${tmp_dir}/bob-home.txt" "${tmp_dir}/rclone/${BUCKET}/home/bob/bob.txt"
[[ ! -e "${tmp_dir}/rclone/${BUCKET}/home/bob/from-alice.txt" ]]
[[ ! -e "${tmp_dir}/rclone/${BUCKET}/home/alice/from-bob.txt" ]]

log "Integration tests passed"
