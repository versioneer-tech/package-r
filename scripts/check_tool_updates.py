"""Report current releases for fixed tools outside dependency manifests."""

import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def get_json(url):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


def main():
    make = (ROOT / "tools.mk").read_text()
    tools = json.loads((ROOT / "scripts/tools.json").read_text())
    versions = dict(re.findall(r"^(\w+_VERSION) := v?([^\s]+)$", make, re.MULTILINE))
    sources = (
        ("goimports", versions["GOIMPORTS_VERSION"],
         "https://proxy.golang.org/golang.org/x/tools/@latest", "Version"),
        ("golangci-lint", versions["GOLANGCI_LINT_VERSION"],
         "https://proxy.golang.org/github.com/golangci/golangci-lint/v2/@latest", "Version"),
        ("govulncheck", versions["GOVULNCHECK_VERSION"],
         "https://proxy.golang.org/golang.org/x/vuln/@latest", "Version"),
        ("Trivy", tools["trivy"]["version"],
         "https://api.github.com/repos/aquasecurity/trivy/releases/latest", "tag_name"),
    )
    rclone = (ROOT / ".github/actions/setup-rclone/action.yml").read_text()
    pinned = re.search(r'RCLONE_RELEASE_VERSION: "([^"]+)"', rclone)[1]
    sources += (("rclone", pinned, "https://api.github.com/repos/rclone/rclone/releases/latest", "tag_name"),)
    print("# Fixed tool updates\n\n| Tool | Pinned | Current | Result |\n| --- | --- | --- | --- |")
    for name, pinned, url, key in sources:
        current = get_json(url)[key].removeprefix("v")
        status = "Current" if pinned == current else "Review update"
        print(f"| {name} | {pinned} | [{current}]({url}) | {status} |")
    print("\nReview installer changes and checksums, then run the repository-selected checks.")


if __name__ == "__main__":
    main()
