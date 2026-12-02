"""Check release ordering across all stable publication destinations."""

import importlib.util
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "release_alias", Path(__file__).resolve().parents[1] / "release_alias.py")
ALIASES = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ALIASES)


class ReleaseAliasTests(unittest.TestCase):
    def test_numeric_order_rcs_drafts_and_retry(self):
        releases = [
            {"tag_name": "vnext.1.9.9", "draft": False, "prerelease": False},
            {"tag_name": "vnext.2.0.0", "draft": True, "prerelease": False},
            {"tag_name": "vnext.2.0.0-rc.1", "draft": False, "prerelease": True},
        ]
        self.assertTrue(ALIASES.may_advance("vnext.1.10.0", releases, [], "vnext.1.9.9"))
        self.assertTrue(ALIASES.may_advance("vnext.1.9.9", releases, [], "vnext.1.9.9"))
        self.assertFalse(ALIASES.may_advance("vnext.2.0.0-rc.2", releases, [], "vnext.1.9.9"))

    def test_each_destination_blocks_older_aliases(self):
        for releases, docs, image in (
            ([{"tag_name": "vnext.1.10.0", "draft": False, "prerelease": False}], [], "vnext.1.0.0"),
            ([], [{"version": "vnext.1.10.0", "aliases": ["latest"]}], "vnext.1.0.0"),
            ([], [{"version": "vnext.1.10.0", "aliases": []}], "vnext.1.0.0"),
            ([], [], "vnext.1.10.0"),
        ):
            with self.subTest(releases=releases, docs=docs, image=image):
                self.assertFalse(ALIASES.may_advance("vnext.1.9.9", releases, docs, image))

    def test_invalid_watermarks_fail_closed(self):
        with self.assertRaises(ValueError):
            ALIASES.may_advance("vnext.1.2.3", [], [], "")
        with self.assertRaises(ValueError):
            ALIASES.may_advance("vnext.1.2.3", [], [{"version": "bad", "aliases": ["latest"]}], "vnext.1.0.0")
