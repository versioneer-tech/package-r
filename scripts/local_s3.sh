#!/usr/bin/env bash

set -euo pipefail

script_dir="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(CDPATH= cd -- "$script_dir/.." && pwd)"
state_dir="$repo_root/.vscode"
log_file="$state_dir/local-s3.log"
rclone_bin="${RCLONE_BIN:-rclone}"
serve_root="${PACKAGE_R_LOCAL_S3_ROOT:-$repo_root/tests}"
address="${PACKAGE_R_LOCAL_S3_ADDRESS:-127.0.0.1:19100}"
endpoint="http://$address"
control_address="${PACKAGE_R_LOCAL_S3_CONTROL_ADDRESS-127.0.0.1:19101}"
control_endpoint="http://$control_address"
access_key_id="${AWS_ACCESS_KEY_ID:-my-access-key}"
secret_access_key="${AWS_SECRET_ACCESS_KEY:-my-secret-key}"
server_owned=false

usage() {
  printf 'Usage: %s setup|dev|serve|stop\n' "$0" >&2
}

control_ready() {
  [ -n "$control_address" ] || return 1
  curl --max-time 1 -fsS -X POST "$control_endpoint/rc/noop" >/dev/null 2>&1
}

s3_ready() {
  curl --max-time 1 -sS -o /dev/null "$endpoint" 2>/dev/null
}

stop_server() {
  local attempt

  if control_ready; then
    curl --max-time 2 -fsS -X POST "$control_endpoint/core/quit" >/dev/null
    attempt=1
    while [ "$attempt" -le 40 ]; do
      if ! control_ready && ! s3_ready; then
        break
      fi
      sleep 0.1
      attempt=$((attempt + 1))
    done
    printf '[local-s3] stopped\n'
  elif s3_ready; then
    printf '[local-s3] cannot stop the server at %s because its control endpoint is unavailable\n' "$endpoint" >&2
    return 1
  else
    printf '[local-s3] not running\n'
  fi
}

serve_s3() {
  local -a args

  "$script_dir/check-rclone.sh" "$rclone_bin"
  args=(
    serve s3 ":local:$serve_root"
    --addr "$address"
    --auth-key "$access_key_id,$secret_access_key"
    --config /dev/null
  )
  if [ -n "$control_address" ]; then
    args+=(--rc --rc-addr "$control_address" --rc-no-auth)
  fi
  exec "$rclone_bin" "${args[@]}"
}

cleanup() {
  local status=$?

  trap - EXIT INT TERM
  if [ "$server_owned" = "true" ]; then
    stop_server >/dev/null 2>&1 || true
  fi
  exit "$status"
}

prepare_development_database() {
  local database="${PACKAGE_R_DATABASE:-$state_dir/package-r.db}"
  local package_r_bin="$repo_root/package-r"
  local root="${PACKAGE_R_ROOT:-data}"
  local stac_browser_url

  stac_browser_url="${PACKAGE_R_STAC_BROWSER_URL:-}"

  make -C "$repo_root" build-frontend build-backend-dev

  if [ ! -s "$database" ]; then
    PACKAGE_R_DATABASE="$database" "$package_r_bin" config init \
      --address=127.0.0.1 \
      --port=8888 \
      --root="$root" \
      --stac-browser-url="$stac_browser_url" \
      --auth.method=json \
      --signup=false \
      --create-user-dir=false \
      --perm.create=true \
      --perm.delete=true \
      --perm.modify=true \
      --perm.rename=true \
      >/dev/null
  else
    PACKAGE_R_DATABASE="$database" "$package_r_bin" config set \
      --address=127.0.0.1 \
      --port=8888 \
      --root="$root" \
      --stac-browser-url="$stac_browser_url" \
      --auth.method=json \
      --signup=false \
      --create-user-dir=false \
      --perm.create=true \
      --perm.delete=true \
      --perm.modify=true \
      --perm.rename=true \
      >/dev/null
  fi

  PACKAGE_R_DATABASE="$database" "$package_r_bin" users add admin my-password \
    --perm.create=true \
    --perm.delete=true \
    --perm.modify=true \
    --perm.rename=true \
    >/dev/null
  PACKAGE_R_DATABASE="$database" "$package_r_bin" shares add \
    admin vienna-s2l2a-26 /vienna-s2l2a-26 \
    --catalog-name=vienna-s2l2a-26.parquet \
    >/dev/null
}

run_development_environment() {
  local mode="$1"
  local attempt
  local database="${PACKAGE_R_DATABASE:-$state_dir/package-r.db}"
  local pid=""
  local sentinel_fixture
  local status
  local command_name
  local -a required_commands=("$rclone_bin" curl)

  if [ "$mode" = "setup" ]; then
    required_commands+=(make node pnpm)
  elif [ ! -s "$database" ] || [ ! -s "$repo_root/frontend/dist/public/index.html" ]; then
    printf '[local-dev] run the "setup local development" task first\n' >&2
    return 1
  fi

  for command_name in "${required_commands[@]}"; do
    if ! command -v "$command_name" >/dev/null 2>&1; then
      printf '[local-dev] %s is required\n' "$command_name" >&2
      return 1
    fi
  done

  "$script_dir/check-rclone.sh" "$rclone_bin"
  sentinel_fixture="$repo_root/tests/data/vienna-s2l2a-26"
  if [ ! -f "$sentinel_fixture/vienna-s2l2a-26.parquet" ] || \
    [ ! -f "$sentinel_fixture/S2B_T33UXP_20260218T100524_L2A/overview.tif" ] || \
    [ ! -f "$sentinel_fixture/vienna-boundary.geojson" ]; then
    printf '%s\n' \
      'Sentinel-2 test data is not materialized.' \
      'Run scripts/download_sentinel2.py before starting the development setup.' \
      'It downloads about 150 MB of Vienna data from February, May, and August 2026 from the' \
      'Earth Search Sentinel-2 Collection 1 Level-2A:' \
      'https://earth-search.aws.element84.com/v1/collections/sentinel-2-c1-l2a' >&2
    return 1
  fi

  mkdir -p "$state_dir"
  printf '[local-dev] preparing\n'
  if control_ready && s3_ready; then
    printf '[local-s3] already serving %s at %s\n' "$serve_root" "$endpoint"
  elif s3_ready; then
    printf '[local-s3] port %s is used by a server without the expected rclone control endpoint\n' "$address" >&2
    return 1
  else
    "$script_dir/local_s3.sh" serve \
      >"$log_file" 2>&1 &
    pid=$!
    server_owned=true

    attempt=1
    while [ "$attempt" -le 120 ]; do
      if ! kill -0 "$pid" >/dev/null 2>&1; then
        printf '[local-s3] rclone exited before it was ready\n' >&2
        sed -n '1,160p' "$log_file" >&2 || true
        return 1
      fi
      if control_ready && s3_ready; then
        break
      fi
      sleep 0.25
      attempt=$((attempt + 1))
    done
    if ! control_ready || ! s3_ready; then
      printf '[local-s3] timed out while starting rclone\n' >&2
      sed -n '1,160p' "$log_file" >&2 || true
      return 1
    fi
    printf '[local-s3] serving %s at %s\n' "$serve_root" "$endpoint"
  fi

  if [ "$mode" = "setup" ]; then
    prepare_development_database
    printf '[local-dev] setup complete\n'
    return 0
  fi

  printf '[local-dev] ready\n'
  if [ -n "$pid" ]; then
    if wait "$pid"; then
      status=0
    else
      status=$?
    fi
    if [ "$status" -eq 130 ] || [ "$status" -eq 143 ]; then
      return 0
    fi
    return "$status"
  fi

  while control_ready && s3_ready; do
    sleep 1
  done
  return 0
}

if [ "${1:-}" = "dev" ] || [ "${1:-}" = "setup" ]; then
  trap cleanup EXIT INT TERM
  run_development_environment "$1"
else
  case "${1:-}" in
    serve) serve_s3 ;;
    stop) stop_server ;;
    *)
      usage
      exit 2
      ;;
  esac
fi
