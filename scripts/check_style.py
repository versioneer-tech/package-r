"""Check shared repository style without fixing prose or formatting."""

import re
import subprocess
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://package-r.versioneer.at/"
REPO = "https://github.com/versioneer-tech/package-r"
SHA = re.compile(r"[0-9a-f]{40}")


def require(condition, message, errors):
    if not condition:
        errors.append(message)


def values(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from values(item)
    elif isinstance(value, list):
        for item in value:
            yield from values(item)
    elif isinstance(value, str):
        yield value


def mappings(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from mappings(item)
    elif isinstance(value, list):
        for item in value:
            yield from mappings(item)


def readme_checks(root, errors):
    text = (root / "README.md").read_text()
    headings = re.findall(r"^## (.+)$", text, re.MULTILINE)
    expected = ["Documentation", "Development", "Security", "License"]
    require([h for h in headings if h in expected] == expected,
            "README: order Documentation, Development, Security, License", errors)
    titles = re.findall(r"^# (.+)$", text, re.MULTILINE)
    require(len(titles) == 1, "README: use one H1", errors)
    logo = re.search(r'<img\b[^>]*>', titles[0] if titles else "")
    attributes = dict(re.findall(r'(\w+)=[\"\']([^\"\']*)[\"\']', logo[0] if logo else ""))
    source = attributes.get("src", "")
    require(bool(source) and not urlsplit(source).scheme and (root / source).is_file()
            and attributes.get("height") == "48" and bool(attributes.get("alt", "").strip()),
            "README: H1 needs a local 48 px logo with alt text", errors)
    for link in (SITE, "SECURITY.md", "LICENSE", "CONTRIBUTING.md"):
        require(f"]({link})" in text, f"README: link to {link}", errors)
    badges = re.findall(r"\[!\[[^\]]*\]\([^)]*\)\]\(([^)]+)\)", text)
    expected_badges = [REPO + "/actions/workflows/pr.yaml", REPO + "/releases/latest", "LICENSE"]
    selected = [link for link in badges if any(link.startswith(item) for item in expected_badges)]
    require(len(selected) == 3 and all(link.startswith(item) for link, item in zip(selected, expected_badges)),
            "README: order CI, release, and license badges", errors)


def mkdocs_checks(config, errors):
    require(config.get("site_url") == SITE, "MkDocs: keep the canonical domain", errors)
    require(config.get("repo_url") == REPO, "MkDocs: use the repository URL", errors)
    nav = config.get("nav", [])
    require([next(iter(item)) for item in nav] ==
            ["Home", "How-to guides", "Reference guides", "Security"],
            "MkDocs: use Home, How-to guides, Reference guides, Security", errors)
    require(REPO + "/blob/main/SECURITY.md" in list(values(nav)),
            "MkDocs: link the repository security policy", errors)
    require(any("Architecture" in item for item in mappings(nav)),
            "MkDocs: retain Architecture in navigation", errors)
    require("architecture/0001-use-rclone-vfs-for-object-storage.md" in list(values(nav)),
            "MkDocs: retain the rclone VFS decision", errors)
    extensions = config.get("markdown_extensions", [])
    require(any(isinstance(item, dict) and item.get("toc", {}).get("permalink") is True
                for item in extensions), "MkDocs: configure toc.permalink in extensions", errors)
    theme = config.get("theme", {})
    require(theme.get("name") == "material" and theme.get("language") == "en",
            "MkDocs: use Material in English", errors)
    require({"content.code.copy", "search.suggest", "toc.follow"} <= set(theme.get("features", []))
            and "toc.permalink" not in theme.get("features", []),
            "MkDocs: keep code copy, search suggestions, and TOC following", errors)
    require(any(item.get("primary") == "white" for item in theme.get("palette", [])),
            "MkDocs: keep the white primary color", errors)
    require({"search", "mike"} <= set(values(config.get("plugins", []))),
            "MkDocs: keep search and mike", errors)
    require({"admonition", "pymdownx.superfences"} <= set(values(extensions)),
            "MkDocs: keep admonitions and fenced code", errors)
    for name in ("logo", "favicon"):
        require(bool(theme.get(name)), f"MkDocs: keep the {name}", errors)
    links = set(values(config.get("extra", {}).get("social", [])))
    require({REPO, "https://versioneer.at"} <= links, "MkDocs: keep footer links", errors)
    for name in ("not_found", "anchors", "unrecognized_links"):
        require(config.get("validation", {}).get("links", {}).get(name) == "warn",
                f"MkDocs: make {name} fail strict builds", errors)


def dependency_checks(root, errors):
    project = tomllib.loads((root / "pyproject.toml").read_text())
    groups = project.get("dependency-groups", {})
    require(set(groups) == {"docs", "tools", "test"}, "uv: use docs/tools/test groups", errors)
    uv = project.get("tool", {}).get("uv", {})
    require(uv.get("package") is False and set(uv.get("default-groups", [])) == set(groups),
            "uv: sync all tooling groups by default without packaging", errors)
    require(not project.get("project", {}).get("dependencies"),
            "uv: keep tool dependencies in their groups", errors)
    require((root / "uv.lock").is_file(), "uv: retain the root lock", errors)
    require(not (root / "tests/requirements.txt").exists(),
            "uv: test tools must use the root lock", errors)
    require(not (root / ".cz.toml").exists(), "hooks: remove Commitizen config", errors)
    for path in [root / "Makefile", root / "tools.mk", *(root / ".github").rglob("*.yml"),
                 *(root / ".github").rglob("*.yaml")]:
        text = path.read_text()
        require(not re.search(r"--(?:only-)?group[ =]+tooling\b|--no-project|--with-requirements", text),
                f"{path.relative_to(root)}: use the root docs/tools/test groups", errors)


def pin_checks(root, errors):
    hooks = yaml.safe_load((root / ".pre-commit-config.yaml").read_text())
    require(hooks.get("default_install_hook_types") == ["pre-commit"],
            "hooks: install only the active file stage", errors)
    require(set(hooks.get("default_stages", [])) == {"pre-commit", "manual"},
            "hooks: keep only file and manual stages", errors)
    for repo in hooks.get("repos", []):
        require("commitizen" not in repo["repo"].lower(), "hooks: remove Commitizen", errors)
        if repo["repo"] != "local":
            require(bool(SHA.fullmatch(repo.get("rev", ""))),
                    f"hooks: pin {repo['repo']} to a full SHA", errors)
        for hook in repo.get("hooks", []):
            require(set(hook.get("stages", [])) <= {"pre-commit", "manual"},
                    f"hooks: remove unused stages from {hook['id']}", errors)
    for path in sorted((root / ".github").rglob("*")):
        if path.suffix not in {".yml", ".yaml"}:
            continue
        for item in mappings(yaml.safe_load(path.read_text())):
            action = item.get("uses", "")
            if action and not action.startswith("./"):
                if action.startswith("docker://"):
                    pinned = bool(re.search(r"@sha256:[0-9a-f]{64}$", action))
                else:
                    pinned = bool(SHA.fullmatch(action.rpartition("@")[2]))
                require(pinned, f"{path.relative_to(root)}: pin {action}", errors)
            image = item.get("image")
            if isinstance(image, str):
                require(bool(re.search(r"@sha256:[0-9a-f]{64}$", image)),
                        f"{path.relative_to(root)}: pin image {image}", errors)


def content_checks(root, paths, errors):
    for relative in paths:
        path = root / relative
        if not path.is_file() or path.suffix not in {
            ".md", ".yml", ".yaml", ".toml", ".json", ".go", ".py", ".ts", ".vue",
            ".js", ".mjs", ".sh", ".bash", ".html", ".css",
        }:
            continue
        text = path.read_text()
        require(not re.search(r"(?:https?:)?//versioneer-tech\.github\.io\b", text, re.IGNORECASE),
                f"{relative}: use owned custom documentation domains", errors)
        if path.suffix != ".md":
            continue
        # Code examples can contain link syntax that is not a document link.
        text = re.sub(r"(?ms)^(`{3,}|~{3,}).*?^\1[^\n]*$", "", text)
        for target in re.findall(r"\]\(([^\s)]+)(?:\s+[^)]*)?\)", text):
            url = urlsplit(target.strip("<>"))
            if url.scheme or url.netloc or not url.path:
                continue
            destination = (path.parent / unquote(url.path)).resolve()
            require(destination.is_relative_to(root.resolve()) and destination.exists(),
                    f"{relative}: missing local link {target}", errors)


def export_docs(root):
    return subprocess.check_output([
        "uv", "export", "--locked", "--only-group", "docs", "--no-hashes",
        "--no-annotate", "--no-header",
    ], cwd=root)


def check(root=ROOT):
    errors = []
    readme_checks(root, errors)
    mkdocs_checks(yaml.safe_load((root / "mkdocs.yml").read_text()), errors)
    dependency_checks(root, errors)
    pin_checks(root, errors)
    paths = subprocess.check_output([
        "git", "ls-files", "--cached", "--others", "--exclude-standard", "-z",
    ], cwd=root).decode().split("\0")
    content_checks(root, filter(None, paths), errors)
    require((root / "docs/requirements.txt").read_bytes() == export_docs(root),
            "docs: refresh the locked export with make docs-export", errors)
    return errors


if __name__ == "__main__":
    try:
        failures = check()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        failures = [str(error)]
    for failure in failures:
        print(failure, file=sys.stderr)
    sys.exit(bool(failures))
