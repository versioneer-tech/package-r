"""Permit stable aliases only when no published version is newer."""

import argparse
import json
import re
from pathlib import Path

RELEASE = re.compile(r"vnext\.(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?")


def stable_version(tag):
    match = RELEASE.fullmatch(tag)
    if not match or match[4] is not None:
        raise ValueError(f"Expected a stable release version: {tag}")
    return tuple(int(part) for part in match.groups()[:3])


def may_advance(tag, releases, docs, image_version):
    match = RELEASE.fullmatch(tag)
    if not match:
        raise ValueError(f"Invalid release tag: {tag}")
    if match[4] is not None:
        return False
    current = [stable_version(image_version)]
    for release in releases:
        if release["draft"] or release["prerelease"]:
            continue
        name = release["tag_name"]
        if name.startswith("vnext."):
            current.append(stable_version(name))
    for entry in docs:
        name = entry["version"]
        if "latest" in entry.get("aliases", []):
            current.append(stable_version(name))
        elif RELEASE.fullmatch(name) and RELEASE.fullmatch(name)[4] is None:
            current.append(stable_version(name))
    # Equality permits a retry after only some destinations were updated.
    return stable_version(tag) >= max(current)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--releases", type=Path, required=True)
    parser.add_argument("--docs", type=Path, required=True)
    parser.add_argument("--image-version", required=True)
    args = parser.parse_args()
    allowed = may_advance(args.tag, json.loads(args.releases.read_text()),
                          json.loads(args.docs.read_text()), args.image_version)
    print("promote_latest=" + str(allowed).lower())


if __name__ == "__main__":
    main()
