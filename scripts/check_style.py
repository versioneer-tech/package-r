"""Check documentation inputs, locked dependencies, and immutable references."""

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


def mkdocs_checks(config, errors):
    require(config.get("site_url") == SITE, "MkDocs: keep the canonical domain", errors)
    require(config.get("repo_url") == REPO, "MkDocs: use the repository URL", errors)
    nav = config.get("nav", [])
    require(REPO + "/blob/main/SECURITY.md" in list(values(nav)),
            "MkDocs: link the repository security policy", errors)
    require("architecture/0001-use-rclone-vfs-for-object-storage.md" in list(values(nav)),
            "MkDocs: retain the rclone VFS decision", errors)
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
