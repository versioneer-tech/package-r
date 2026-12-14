"""Check that cleanup preserves local data and installed dependencies."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("make"), "make is required")
class TrivyTargetTests(unittest.TestCase):
    def test_manifest_and_installer_changes_reinstall_the_cached_tool(self):
        with tempfile.TemporaryDirectory(prefix="test-trivy-target-") as directory:
            root = Path(directory)
            (root / "Makefile").write_text("include tools.mk\n")
            (root / "common.mk").write_text(f"BASE_PATH := {root}\nQ := @\n")
            shutil.copy(ROOT / "tools.mk", root / "tools.mk")
            (root / "scripts").mkdir()
            sources = [root / "scripts/tools.json", root / "scripts/install_trivy.py"]
            for path in sources:
                path.write_text("test input\n")
                os.utime(path, (1, 1))
            (root / "bin").mkdir()
            executable = root / "bin/uv"
            executable.write_text(
                '#!/bin/sh\nfor target do :; done\n'
                'printf "test binary\\n" > "$target"\n'
                'printf "installed\\n" >> "$TEST_INSTALL_LOG"\n'
            )
            executable.chmod(0o755)
            log = root / "installs.log"
            target = root / "tools/bin/trivy"

            def make():
                result = subprocess.run(
                    ["make", str(target)], cwd=root,
                    env={"PATH": str(root / "bin") + os.pathsep + os.defpath, "TEST_INSTALL_LOG": str(log)},
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

            make()
            make()
            self.assertEqual(log.read_text().splitlines(), ["installed"])
            for count, path in enumerate(sources, start=2):
                with self.subTest(path=path.name):
                    os.utime(target, (1, 1))
                    os.utime(path, (2, 2))
                    make()
                    self.assertEqual(len(log.read_text().splitlines()), count)
                    os.utime(path, (1, 1))


@unittest.skipUnless(shutil.which("make"), "make is required")
class CleanupTests(unittest.TestCase):
    def test_clean_removes_outputs_and_preserves_data_and_dependencies(self):
        with tempfile.TemporaryDirectory(prefix="test-clean-") as directory:
            root = Path(directory)
            for filename in ("Makefile", "common.mk", "tools.mk"):
                shutil.copy(ROOT / filename, root / filename)
            outputs = (
                "package-r", "build/security/report.json", "frontend/dist/assets/app.js",
            )
            retained = (
                "frontend/dist/.gitkeep", "frontend/node_modules/package/index.js",
                ".venv/bin/python", "local.db", "local-state/package-r.db",
                "tests/data/vienna-s2l2a-26/vienna-s2l2a-26.parquet",
            )
            for filename in (*outputs, *retained):
                path = root / filename
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("test content\n")
            result = subprocess.run(
                ["make", "clean"], cwd=root, env={"PATH": os.defpath},
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for filename in outputs:
                self.assertFalse((root / filename).exists(), filename)
            for filename in retained:
                self.assertEqual((root / filename).read_text(), "test content\n", filename)
