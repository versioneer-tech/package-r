"""Check style violations and permitted source differences."""

import copy
import importlib.util
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("check_style", ROOT / "scripts/check_style.py")
STYLE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STYLE)


class StyleTests(unittest.TestCase):
    def test_mkdocs_semantics_allow_wording_and_map_order_changes(self):
        config = yaml.safe_load((ROOT / "mkdocs.yml").read_text())
        config["site_name"] = "A different display name"
        config["theme"]["features"].reverse()
        config["nav"][1]["How-to guides"][0] = {"Start here": "how-to-guides/get-started.md"}
        errors = []
        STYLE.mkdocs_checks(config, errors)
        self.assertEqual(errors, [])
        for change in ("site_url", "markdown_extensions", "validation"):
            invalid = copy.deepcopy(config)
            invalid.pop(change)
            errors = []
            STYLE.mkdocs_checks(invalid, errors)
            self.assertTrue(errors, change)

    def test_owned_documentation_urls_and_missing_local_links_fail(self):
        with tempfile.TemporaryDirectory(prefix="test-style-") as directory:
            root = Path(directory)
            path = root / "README.md"
            path.write_text("[upstream](https://other.github.io/project/)\n")
            errors = []
            STYLE.content_checks(root, ["README.md"], errors)
            self.assertEqual(errors, [])
            path.write_text("[old](https://versioneer-tech." + "github.io/package-r/)\n"
                            "[missing](missing.md)\n")
            STYLE.content_checks(root, ["README.md"], errors)
            self.assertEqual(len(errors), 2)

    def test_pin_discovery_covers_nested_workflows_and_composites(self):
        with tempfile.TemporaryDirectory(prefix="test-style-") as directory:
            root = Path(directory)
            (root / ".pre-commit-config.yaml").write_text(
                (ROOT / ".pre-commit-config.yaml").read_text())
            for name in ("workflows/nested/check.yml", "actions/nested/action.yaml"):
                path = root / ".github" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("steps:\n  - uses: owner/action@v1\n")
            errors = []
            STYLE.pin_checks(root, errors)
            self.assertEqual(len(errors), 2)
            for path in (root / ".github").rglob("*"):
                if path.is_file():
                    path.write_text("steps:\n  - uses: owner/action@" + "a" * 40 + "\n")
            errors = []
            STYLE.pin_checks(root, errors)
            self.assertEqual(errors, [])
