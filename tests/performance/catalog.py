#!/usr/bin/env python3
"""Benchmark the public STAC endpoints against a real GeoParquet export."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import statistics
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import urlopen
import uuid

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/data/landsat-c2-l2-2023-06/catalog.parquet"
SOURCE = "https://data.source.coop/cholmes/stac-geoparquet-public/landsat_c2_l2_2023-06.parquet"
SHA256 = "2081b724b7c052e591c0ce790fab6fde38f9a93a4876a71a09ecb3b571c2243d"
IMAGE = "mcr.microsoft.com/playwright@sha256:1507cbfc550a63a6b7396791ca4f00df17beb56342d2447b3f106c306f525579"
ROW_COUNT = 300_000
ITEM_ID = "LC08_L2SP_233065_20230323_02_T2"
CATALOG = "/api/public/catalog/landsat-bench"
MEMORY_MAX = 4 << 30


def load_fixture():
    if FIXTURE.exists():
        verify_checksum(FIXTURE)
        return

    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=FIXTURE.parent) as download_dir:
        partial = Path(download_dir) / FIXTURE.name
        with urlopen(SOURCE, timeout=60) as response, partial.open("wb") as output:
            shutil.copyfileobj(response, output)
        verify_checksum(partial)
        partial.replace(FIXTURE)


def verify_checksum(path):
    with path.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
    if checksum != SHA256:
        raise ValueError(f"Checksum mismatch for {path.name}")


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def request(port, path, timeout, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        payload = response.read((64 << 20) + 1)
        if len(payload) > 64 << 20:
            raise ValueError("Benchmark response exceeds 64 MiB")
        return response.status, response.headers, payload
    finally:
        conn.close()


def wait_for_http(port, path, expected):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if request(port, path, 1)[0] in expected:
                return
        except OSError:
            pass
        time.sleep(0.1)
    raise TimeoutError(f"Test service on port {port} did not become ready")


def verify_range_request(package_port, storage_port):
    status, headers, _ = request(
        package_port, f"/api/public/share/landsat-bench/{FIXTURE.name}?presign&followRedirect", 3
    )
    if status != 307:
        raise RuntimeError(f"PackageR returned HTTP {status} when presigning the Parquet object")
    signed = urlsplit(headers["Location"])
    if signed.hostname != "127.0.0.1" or signed.port != storage_port:
        raise RuntimeError("The signed Parquet URL points outside the local S3 harness")
    status, headers, data = request(storage_port, signed.path + "?" + signed.query, 3, {"Range": "bytes=-8"})
    size = FIXTURE.stat().st_size
    if status != 206 or headers["Content-Range"] != f"bytes {size-8}-{size-1}/{size}" or data[4:] != b"PAR1":
        raise RuntimeError("rclone did not return the requested Parquet footer range")
    print("rclone returned HTTP 206 for the eight-byte Parquet footer", flush=True)


class Harness:
    def __init__(self, work):
        self.work = work
        self.names = []
        self.docker = ["docker", "--config", str(work / "docker-client")]
        (work / "docker-client").mkdir()

    def start(self, service, executable, mounts, environment, args):
        name = f"catalog-bench-{service}-{uuid.uuid4().hex[:8]}"
        command = self.docker + [
            "run", "--detach", "--name", name, "--network", "host",
            "--memory", "4g", "--memory-swap", "4g", "--user", f"{os.getuid()}:{os.getgid()}",
            "--entrypoint", executable,
        ]
        for host, guest, mode in mounts:
            command.extend(("--volume", f"{host}:{guest}:{mode}"))
        for key, value in environment.items():
            command.extend(("--env", f"{key}={value}"))
        subprocess.run(command + [IMAGE] + args, check=True, stdout=subprocess.DEVNULL)
        self.names.append(name)
        return name

    def memory(self, name):
        running, oom, exit_code = subprocess.check_output(
            self.docker + ["inspect", "--format", "{{.State.Running}} {{.State.OOMKilled}} {{.State.ExitCode}}", name],
            text=True,
        ).split()
        if running != "true":
            raise RuntimeError(f"{name} exited with code {exit_code}, OOM killed: {oom}")

        def read(file):
            return subprocess.check_output(
                self.docker + ["exec", name, "cat", f"/sys/fs/cgroup/{file}"], text=True,
            ).strip()

        limit, swap, peak = (int(read(file)) for file in ("memory.max", "memory.swap.max", "memory.peak"))
        events = dict(line.split() for line in read("memory.events").splitlines())
        print(f"{name} memory peak {peak / (1 << 20):.0f} MiB, limit {limit / (1 << 30):g} GiB, "
              f"OOM kills {events['oom_kill']}", flush=True)
        if limit != MEMORY_MAX or swap or int(events["oom_kill"]):
            raise RuntimeError(f"Unexpected memory limits or OOM kill for {name}")

    def stop(self):
        for name in reversed(self.names):
            subprocess.run(self.docker + ["rm", "-f", name], check=False, stdout=subprocess.DEVNULL)


def start_services(harness, binary, rclone):
    storage_port, package_port = free_port(), free_port()
    while package_port == storage_port:
        package_port = free_port()
    auth = {"AWS_ACCESS_KEY_ID": "my-access-key", "AWS_SECRET_ACCESS_KEY": "my-secret-key", "AWS_REGION": "eu-central-1"}
    common = {"GOMEMLIMIT": "2GiB", "GOMAXPROCS": "4"}
    harness_dir = ROOT / "scripts"
    storage = harness.start("rclone", "/harness/local_s3.sh", [
        (rclone, "/tools/rclone", "ro"),
        (FIXTURE, f"/data/bench-bucket/landsat/{FIXTURE.name}", "ro"),
        (harness_dir / "local_s3.sh", "/harness/local_s3.sh", "ro"),
        (harness_dir / "check-rclone.sh", "/harness/check-rclone.sh", "ro"),
    ], auth | common | {
        "RCLONE_BIN": "/tools/rclone", "PACKAGE_R_LOCAL_S3_ROOT": "/data",
        "PACKAGE_R_LOCAL_S3_ADDRESS": f"127.0.0.1:{storage_port}", "PACKAGE_R_LOCAL_S3_CONTROL_ADDRESS": "",
    }, ["serve"])
    wait_for_http(storage_port, "/", {200, 403})
    state = harness.work / "state"
    state.mkdir()
    package = harness.start("package-r", "/bin/bash", [(binary, "/package-r", "ro"), (state, "/state", "rw")], auth | common | {
        "RCLONE_CONFIG": "/dev/null", "AWS_ENDPOINT_URL": f"http://127.0.0.1:{storage_port}",
        "PACKAGE_R_DATABASE": "/state/package-r.db", "PACKAGE_R_ROOT": "bench-bucket", "XDG_CACHE_HOME": "/state/cache",
    }, ["-eu", "-c", '''
        config=/state/config.yaml
        /package-r --config "$config" config init --address=127.0.0.1 --port="$1" --root=bench-bucket --auth.method=json
        /package-r --config "$config" users add admin my-password
        /package-r --config "$config" shares add admin landsat-bench /landsat --catalog-name="$2"
        exec /package-r --config "$config"
    ''', "package-r", str(package_port), FIXTURE.name])
    wait_for_http(package_port, "/health", {200})
    verify_range_request(package_port, storage_port)
    return package_port, storage, package


def link(document, relation):
    return next(entry["href"] for entry in document["links"] if entry["rel"] == relation)


def local_path(href, port):
    parsed = urlsplit(href)
    if parsed.hostname != "127.0.0.1" or parsed.port != port:
        raise RuntimeError("An Item page link points outside the local server")
    return parsed.path + ("?" + parsed.query if parsed.query else "")


def measure(port, args):
    timings = {case: [] for case in ("item", "collection", "first_page", "next_page", "last_page")}
    for _ in range(args.samples):
        pages = {
            "item": f"{CATALOG}/items/{ITEM_ID}", "collection": CATALOG,
            "first_page": f"{CATALOG}/items?limit=100", "last_page": f"{CATALOG}/items?limit=100&offset=299900",
        }
        seen = set()
        for case in timings:
            started = time.perf_counter()
            status, _, raw = request(port, pages[case], args.timeout)
            elapsed = time.perf_counter() - started
            if status != 200:
                raise RuntimeError(f"{case} returned HTTP {status} in {elapsed:.3f}s")
            doc = json.loads(raw)
            decode = time.perf_counter() - started - elapsed
            print(f"{case:12} {elapsed:8.3f}s {len(raw):>10,} bytes  JSON decode {decode:.3f}s", flush=True)
            timings[case].append(elapsed)
            if case == "item":
                assert doc["id"] == ITEM_ID and doc["type"] == "Feature"
            elif case == "collection":
                assert doc["type"] == "Collection" and doc["id"] == "landsat-c2-l2"
                assert not any(entry["rel"] == "item" for entry in doc["links"])
                pages["first_page"] = local_path(link(doc, "items"), port) + "?limit=100"
            else:
                assert doc["type"] == "FeatureCollection" and doc["numberMatched"] == ROW_COUNT
                ids = [item["id"] for item in doc["features"]]
                assert len(ids) == 100 and ids == sorted(set(ids)) and not seen.intersection(ids)
                seen.update(ids)
                if case == "first_page":
                    pages["next_page"] = local_path(link(doc, "next"), port)
                if case == "last_page":
                    assert not any(entry["rel"] == "next" for entry in doc["links"])
    print("\nEndpoint latency medians", flush=True)
    for case, values in timings.items():
        print(f"{case:12} {statistics.median(values):8.3f}s", flush=True)
    if args.max_item_seconds is not None and max(timings["item"]) > args.max_item_seconds:
        raise RuntimeError(f"Item latency exceeded {args.max_item_seconds:g}s")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, help="Use an existing Linux packageR binary")
    parser.add_argument("--rclone", type=Path, default=ROOT / "tools/bin/rclone-v1.76.1")
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--max-item-seconds", type=float, help="Fail when any Item request exceeds this budget")
    args = parser.parse_args()
    if args.samples < 1 or args.timeout <= 0 or (args.max_item_seconds is not None and args.max_item_seconds <= 0):
        parser.error("Sample count and time limits must be positive")
    load_fixture()
    print(f"Landsat catalog: {ROW_COUNT:,} Items, {FIXTURE.stat().st_size:,} bytes", flush=True)
    with tempfile.TemporaryDirectory(prefix="package-r-catalog-perf-") as temporary:
        work = Path(temporary)
        binary = args.binary.resolve() if args.binary else work / "package-r"
        if not args.binary:
            subprocess.run(["go", "build", "-tags", "dev", "-o", str(binary), "."], cwd=ROOT, check=True)
        if not os.access(binary, os.X_OK) or not os.access(args.rclone, os.X_OK):
            parser.error("An executable Linux packageR binary and pinned rclone are required")
        harness = Harness(work)
        try:
            port, storage, package = start_services(harness, binary, args.rclone.resolve())
            try:
                measure(port, args)
            finally:
                for name in (storage, package):
                    harness.memory(name)
        finally:
            harness.stop()


if __name__ == "__main__":
    main()
