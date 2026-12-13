"""Prepare the fixed DuckDB httpfs archive for Go embedding."""

import gzip
import hashlib
import json
import os
import platform
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "catalog/httpfs.json"


def load_spec(system: str, machine: str, root: Path = ROOT) -> dict:
    manifest = json.loads((root / "catalog/httpfs.json").read_text())
    module = re.search(r"github\.com/duckdb/duckdb-go/v2 v2\.(\d{5,})\.\d+", (root / "go.mod").read_text())
    if module is None:
        raise ValueError("Cannot determine the DuckDB release from go.mod")
    release = int(module[1])
    version = f"v{release // 10000}.{release // 100 % 100}.{release % 100}"
    if manifest["version"] != version:
        raise ValueError("DuckDB httpfs manifest does not match go.mod; update its archives and checksums")
    systems = {"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}
    architectures = {"x86_64": "amd64", "AMD64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
    try:
        return manifest["platforms"][systems[system] + "-" + architectures[machine]]
    except KeyError as error:
        raise ValueError(f"No fixed DuckDB httpfs archive for {system}/{machine}") from error


def matches(path: Path, expected: str) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def prepare(spec: dict, destination: Path) -> None:
    for key in ("sha256", "extension_sha256"):
        if not isinstance(spec.get(key), str) or not re.fullmatch(r"[0-9a-f]{64}", spec[key]):
            raise ValueError("DuckDB httpfs needs fixed SHA-256 checksums")
    if matches(destination, spec["sha256"]):
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".httpfs-", dir=destination.parent) as directory:
        archive = Path(directory) / "httpfs.gz"
        request = urllib.request.Request(spec["url"], headers={"User-Agent": "packageR-build"})
        with urllib.request.urlopen(request, timeout=60) as response, archive.open("wb") as output:
            while data := response.read(1024 * 1024):
                output.write(data)
        if not matches(archive, spec["sha256"]):
            raise ValueError("DuckDB httpfs archive checksum does not match")
        with gzip.open(archive, "rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != spec["extension_sha256"]:
                raise ValueError("DuckDB httpfs extension checksum does not match")
        os.replace(archive, destination)


if __name__ == "__main__":
    try:
        prepare(load_spec(platform.system(), platform.machine()), ROOT / "catalog/httpfs.duckdb_extension.gz")
    except (OSError, ValueError) as error:
        sys.exit(str(error))
