"""Install Trivy from archives with fixed checksums."""

import hashlib
import json
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

TOOLS = Path(__file__).with_name("tools.json")


def load_spec(system: str, machine: str, path: Path | None = None) -> dict:
    systems = {"Linux": "linux", "Darwin": "darwin"}
    architectures = {"x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64"}
    tools = json.loads((path or TOOLS).read_text())
    try:
        return tools["trivy"]["platforms"][systems[system] + "-" + architectures[machine]]
    except KeyError as error:
        raise ValueError(f"No fixed Trivy archive for {system}/{machine}") from error


def install(spec: dict, destination: Path) -> None:
    expected = spec.get("sha256")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Trivy archive needs a fixed SHA-256 checksum")
    with tempfile.TemporaryDirectory(prefix="package-r-trivy-") as directory:
        archive = Path(directory) / "archive.tar.gz"
        with urllib.request.urlopen(spec["url"], timeout=60) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        with archive.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                raise ValueError("Trivy archive checksum does not match")
        with tarfile.open(archive) as bundle:
            member = bundle.getmember(spec["member"])
            if not member.isfile():
                raise ValueError("Trivy archive member is not a regular file")
            binary = bundle.extractfile(member)
            if binary is None:
                raise ValueError("Trivy archive has no binary")
            with binary:
                data = binary.read()
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        destination.chmod(0o755)


def main(output: str) -> None:
    install(load_spec(platform.system(), platform.machine()), Path(output))


if __name__ == "__main__":
    main(*sys.argv[1:])
