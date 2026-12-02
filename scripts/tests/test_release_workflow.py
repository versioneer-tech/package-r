"""Check release approval against synthetic workflow and job results."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMMIT = "a" * 40


class RequiredChecksTests(unittest.TestCase):
    def test_only_the_selected_job_states_pass(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/pr.yaml").read_text())
        gate = workflow["jobs"]["required_checks"]
        script = gate["steps"][0]["run"]
        runtime = {"lint_backend", "lint_frontend", "build", "security", "tests", "go_vulnerabilities"}
        for docs_only in ("true", "false"):
            results = {
                job: {"result": "skipped" if docs_only == "true" and job in runtime else "success"}
                for job in gate["needs"]
            }
            results["changes"]["outputs"] = {"docs_only": docs_only}
            cases = [("selected states", results, True)]
            for job in results:
                for state in ("success", "skipped", "failure", "cancelled", None):
                    if state == results[job]["result"]:
                        continue
                    changed = json.loads(json.dumps(results))
                    changed[job]["result"] = state
                    cases.append((f"{job}={state}", changed, False))
            for selection in (None, "", "unexpected"):
                changed = json.loads(json.dumps(results))
                changed["changes"]["outputs"] = {"docs_only": selection}
                cases.append((f"selection={selection}", changed, False))
            for name, value, allowed in cases:
                with self.subTest(docs_only=docs_only, case=name):
                    result = subprocess.run(
                        ["bash", "-c", script],
                        env={"PATH": os.defpath, "CHECK_RESULTS": json.dumps(value)},
                        capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(result.returncode == 0, allowed, result.stderr)


@unittest.skipUnless(shutil.which("jq"), "jq is required for the release gate")
class ReleaseWorkflowTests(unittest.TestCase):
    def test_release_requires_full_tests_on_the_same_main_commit(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())
        script = next(
            step["run"] for step in workflow["jobs"]["verify_release_commit"]["steps"]
            if "run" in step
        )
        ci_cases = (
            ("full push", {}, "success", True),
            ("full manual run", {"event": "workflow_dispatch"}, "success", True),
            ("failed tests", {}, "failure", False),
            ("docs only", {}, "skipped", False),
            ("missing tests", {}, None, False),
            ("other commit", {"head_sha": "b" * 40}, "success", False),
            ("other branch", {"head_branch": "feature"}, "success", False),
            ("PR run", {"event": "pull_request"}, "success", False),
        )
        cases = [(*case, '{"protected": true}') for case in ci_cases]
        cases.extend(
            (name, {}, "success", False, response)
            for name, response in (
                ("unprotected default branch", '{"protected": false}'),
                ("missing protection status", '{}'),
                ("invalid protection status", '{"protected": "true"}'),
                ("invalid branch response", 'invalid JSON'),
                ("branch API failure", None),
            )
        )
        with tempfile.TemporaryDirectory(prefix="test-release-gate-") as directory:
            root = Path(directory)
            for name, body in {
                "git": f"printf '%s\\n' {COMMIT}",
                "curl": 'for url do :; done\ncase "$url" in\n'
                        '  */repos/test/project) cat "$TEST_RELEASE_DIR/repository.json" ;;\n'
                        '  */branches/release%2Fmain) cat "$TEST_RELEASE_DIR/branch.json" ;;\n'
                        '  */jobs?*) cat "$TEST_RELEASE_DIR/jobs.json" ;;\n'
                        '  */actions/workflows/pr.yaml/runs) cat "$TEST_RELEASE_DIR/runs.json" ;;\n'
                        '  *) exit 22 ;;\nesac',
            }.items():
                executable = root / name
                executable.write_text("#!/bin/sh\n" + body + "\n")
                executable.chmod(0o755)
            environment = {
                "TEST_RELEASE_DIR": str(root), "PATH": str(root) + os.pathsep + os.defpath,
                "GH_TOKEN": "test-token", "GITHUB_API_URL": "https://api.invalid",
                "GITHUB_REPOSITORY": "test/project",
            }
            (root / "repository.json").write_text(json.dumps({"default_branch": "release/main"}))
            for name, changes, test_result, allowed, branch_response in cases:
                with self.subTest(case=name):
                    branch_file = root / "branch.json"
                    if branch_response is None:
                        branch_file.unlink(missing_ok=True)
                    else:
                        branch_file.write_text(branch_response)
                    run = {
                        "id": 1, "head_sha": COMMIT, "head_branch": "main",
                        "conclusion": "success", "event": "push", **changes,
                    }
                    (root / "runs.json").write_text(json.dumps({"workflow_runs": [run]}))
                    jobs = [
                        {"name": job, "conclusion": "success"}
                        for job in ("lint_backend", "lint_frontend", "build", "required_checks")
                    ]
                    if test_result is not None:
                        jobs.append({"name": "tests", "conclusion": test_result})
                    (root / "jobs.json").write_text(json.dumps({"jobs": jobs}))
                    result = subprocess.run(
                        ["bash", "-c", script], env=environment,
                        capture_output=True, text=True, check=False,
                    )
                    self.assertEqual(result.returncode == 0, allowed, result.stdout + result.stderr)
