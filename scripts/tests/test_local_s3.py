"""Check that debug startup leaves setup work and existing services alone."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class LocalDevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="test-local-development-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "scripts").mkdir()
        for name in ("local_s3.sh", "check-rclone.sh"):
            shutil.copy(ROOT / "scripts" / name, self.root / "scripts" / name)
        for name in (
            ".vscode/package-r.db", "frontend/dist/public/index.html",
            "tests/data/vienna-s2l2a-26/vienna-s2l2a-26.parquet",
            "tests/data/vienna-s2l2a-26/S2B_T33UXP_20260218T100524_L2A/overview.tif",
            "tests/data/vienna-s2l2a-26/vienna-boundary.geojson",
        ):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("test data\n")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        mock = self.bin / "mock"
        mock.write_text(f"#!{sys.executable}\n" + '''
import json, os, sys, time
from pathlib import Path
root = Path(os.environ["TEST_ROOT"])
name = Path(sys.argv[0]).name
args = sys.argv[1:]
ready = root / "s3-ready"
if name == "rclone":
    if "version" in args:
        print("rclone v1.76.0")
    else:
        ready.touch()
        while ready.exists():
            time.sleep(0.01)
    sys.exit(0)
with (root / "commands.jsonl").open("a") as output:
    output.write(json.dumps([name, *args]) + "\\n")
if name == "make":
    if (root / "fail-build").exists():
        sys.exit(1)
    (root / "frontend/dist/public/index.html").write_text("built frontend")
    if not (root / "package-r").exists():
        (root / "package-r").symlink_to(root / "bin/mock")
elif name == "package-r" and args[:2] == ["config", "init"]:
    Path(os.environ["PACKAGE_R_DATABASE"]).write_text("prepared database")
''')
        mock.chmod(0o755)
        for name in ("rclone", "make", "node", "pnpm"):
            (self.bin / name).symlink_to(mock)
        # Readiness probes should not pay Python startup cost on every call.
        curl = self.bin / "curl"
        curl.write_text('''#!/bin/bash
if [[ "${!#}" == */core/quit ]]; then
    rm -f "$TEST_ROOT/s3-ready"
    : > "$TEST_ROOT/s3-stopped"
    exit 0
fi
[[ -f "$TEST_ROOT/s3-ready" ]]
''')
        curl.chmod(0o755)
        self.env = {
            "PATH": str(self.bin) + os.pathsep + os.defpath,
            # CI relocates Python, but LIBDIR retains the original install path.
            "LD_LIBRARY_PATH": str(Path(sys.base_prefix) / sys.platlibdir),
            "TEST_ROOT": str(self.root),
            "PACKAGE_R_DATABASE": str(self.root / ".vscode/package-r.db"),
            "AWS_ACCESS_KEY_ID": "test-access",
            "AWS_SECRET_ACCESS_KEY": "test-secret",
        }

    def run_script(self, mode):
        return subprocess.run(
            ["bash", str(self.root / "scripts/local_s3.sh"), mode],
            env=self.env, capture_output=True, text=True, timeout=20, check=False,
        )

    def test_debug_start_preserves_database_and_reuses_s3_without_setup(self):
        (self.root / "s3-ready").touch()
        ready = threading.Event()
        output = []
        process = subprocess.Popen(
            ["bash", str(self.root / "scripts/local_s3.sh"), "dev"],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )

        def read_output():
            for line in process.stdout:
                output.append(line)
                if line.strip() == "[local-dev] ready":
                    ready.set()

        reader = threading.Thread(target=read_output)
        reader.start()
        try:
            self.assertTrue(ready.wait(5), "".join(output))
        finally:
            process.terminate()
            process.wait(timeout=5)
            reader.join(timeout=5)
            process.stdout.close()
        self.assertEqual((self.root / ".vscode/package-r.db").read_text(), "test data\n")
        self.assertFalse((self.root / "commands.jsonl").exists())
        self.assertTrue((self.root / "s3-ready").exists())
        self.assertFalse((self.root / "s3-stopped").exists())

    def test_debug_start_requires_setup_before_starting_s3(self):
        for name in (".vscode/package-r.db", "frontend/dist/public/index.html"):
            with self.subTest(missing=name):
                path = self.root / name
                path.unlink()
                result = self.run_script("dev")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('run the "setup local development" task first', result.stderr)
                self.assertFalse((self.root / "s3-ready").exists())
                path.write_text("test data\n")

    def test_setup_prepares_database_and_stops_started_s3(self):
        database = self.root / ".vscode/package-r.db"
        database.unlink()
        self.env["PACKAGE_R_STAC_BROWSER_URL"] = "http://localhost:8080/external/"
        result = self.run_script("setup")
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = [json.loads(line) for line in (self.root / "commands.jsonl").read_text().splitlines()]
        self.assertEqual(commands[0][0], "make")
        self.assertIn("build-frontend", commands[0])
        self.assertIn("build-backend-dev", commands[0])
        self.assertEqual(commands[1][1:3], ["config", "init"])
        self.assertIn("--stac-browser-url=http://localhost:8080/external/", commands[1])
        self.assertEqual(commands[2][1:3], ["users", "add"])
        self.assertEqual(commands[3][1:3], ["shares", "add"])
        self.assertEqual(database.read_text(), "prepared database")
        self.assertTrue((self.root / "s3-stopped").exists())
        self.assertFalse((self.root / "s3-ready").exists())

    def test_setup_reuses_database_and_leaves_existing_s3_running(self):
        database = self.root / ".vscode/package-r.db"
        (self.root / "s3-ready").touch()
        result = self.run_script("setup")
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = [json.loads(line) for line in (self.root / "commands.jsonl").read_text().splitlines()]
        self.assertEqual(commands[1][1:3], ["config", "set"])
        self.assertEqual(database.read_text(), "test data\n")
        self.assertTrue((self.root / "s3-ready").exists())
        self.assertFalse((self.root / "s3-stopped").exists())

    def test_failed_build_stops_only_s3_started_by_setup(self):
        (self.root / "fail-build").touch()
        ready = self.root / "s3-ready"
        stopped = self.root / "s3-stopped"
        for existing in (True, False):
            with self.subTest(existing=existing):
                if existing:
                    ready.touch()
                else:
                    ready.unlink(missing_ok=True)
                result = self.run_script("setup")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(ready.exists(), existing)
                self.assertEqual(stopped.exists(), not existing)
