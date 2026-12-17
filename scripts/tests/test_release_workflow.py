"""Check release approval against synthetic workflow and job results."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import release_checks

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
            mutations = [(job, "failure") for job in results]
            mutations += [
                ("lint_files", "skipped"), ("tests", "cancelled"), ("tests", None),
                ("tests", "success" if docs_only == "true" else "skipped"),
            ]
            for job, state in mutations:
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


class ReleaseWorkflowTests(unittest.TestCase):
    def test_only_complete_publication_passes(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/tag.yaml").read_text())
        gate = workflow["jobs"]["required_publication"]
        cases = (
            ("reused CI", "false", "skipped", {}, True),
            ("full CI", "true", "success", {}, True),
            ("missing selection", None, "skipped", {}, False),
            ("skipped full CI", "true", "skipped", {}, False),
            ("failed full CI", "true", "failure", {}, False),
            ("skipped scan", "false", "skipped", {"security": "skipped"}, False),
            ("cancelled scan", "false", "skipped", {"security": "cancelled"}, False),
            ("missing scan", "false", "skipped", {"security": None}, False),
            ("failed publication", "false", "skipped", {"release": "failure"}, False),
            ("skipped publication", "false", "skipped", {"release": "skipped"}, False),
            ("skipped docs", "false", "skipped", {"docs": "skipped"}, False),
        )
        for name, selection, full_tests, changes, allowed in cases:
            with self.subTest(case=name):
                results = {job: {"result": "success"} for job in gate["needs"]}
                results["select_release_checks"]["outputs"] = {"run_full_ci": selection}
                results["full_tests"]["result"] = full_tests
                for job, state in changes.items():
                    if state is None:
                        results.pop(job)
                    else:
                        results[job]["result"] = state
                result = subprocess.run(
                    ["bash", "-c", gate["steps"][0]["run"]],
                    env={"PATH": os.defpath, "CHECK_RESULTS": json.dumps(results)},
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode == 0, allowed, result.stderr)

    def test_reuse_or_run_full_tests_for_the_exact_commit(self):
        cases = (
            ("full push", {}, "success", False),
            ("full manual run", {"event": "workflow_dispatch"}, "success", False),
            ("failed tests", {}, "failure", ValueError),
            ("docs only", {}, "skipped", True),
            ("missing tests", {}, None, ValueError),
            ("other commit", {"head_sha": "b" * 40}, "success", True),
            ("other branch", {"head_branch": "feature"}, "success", True),
            ("PR run", {"event": "pull_request"}, "success", True),
        )
        for name, changes, test_result, expected in cases:
            with self.subTest(case=name):
                run = {
                    "id": 1, "run_attempt": 1, "head_sha": COMMIT, "head_branch": "release/main",
                    "status": "completed", "conclusion": "success", "event": "push",
                    "html_url": "https://example.com/test-run", **changes,
                }
                always = {"changes", "lint_files", "docs", "required_checks"}
                names = always | {"lint_backend", "lint_frontend", "build", "tests"}
                names |= ({"security", "go_vulnerabilities"} if test_result == "skipped"
                          else {"security / security", "go_vulnerabilities / scan"})
                jobs = [{"name": job, "conclusion": "skipped" if test_result == "skipped"
                         and job not in always else "success"} for job in names]
                jobs = [job for job in jobs if job["name"] != "tests"]
                if test_result is not None:
                    jobs.append({"name": "tests", "conclusion": test_result})
                responses = {
                    "repos/test/project": {"default_branch": "release/main"},
                    "repos/test/project/branches/release%2Fmain": {"protected": True},
                    f"repos/test/project/compare/{COMMIT}...release%2Fmain": {"merge_base_commit": {"sha": COMMIT}},
                    f"repos/test/project/actions/workflows/tag.yaml/runs?head_sha={COMMIT}&per_page=100&page=1": {"workflow_runs": []},
                    f"repos/test/project/actions/workflows/pr.yaml/runs?head_sha={COMMIT}&per_page=100&page=1": {"workflow_runs": [run]},
                    "repos/test/project/actions/runs/1/attempts/1/jobs?per_page=100&page=1": {"jobs": jobs},
                }
                with patch.object(release_checks, "api", side_effect=responses.__getitem__):
                    if expected is ValueError:
                        with self.assertRaises(ValueError):
                            release_checks.select("test/project", COMMIT, 2, 0, lambda message: None)
                    else:
                        self.assertEqual(release_checks.select("test/project", COMMIT, 2, 0,
                                                              lambda message: None), expected)

    def test_active_default_branch_ci_must_finish_before_publication(self):
        run = {"id": 1, "run_attempt": 1, "head_sha": COMMIT, "head_branch": "main", "event": "push",
               "status": "in_progress", "conclusion": None, "html_url": "https://example.com/test-run"}
        for timed_out in (False, True):
            def pages(path, key):
                if "tag.yaml" in path:
                    return iter(())
                status = {"status": "completed", "conclusion": "success"} if sleep.called else {}
                return iter([{**run, **status}])

            with self.subTest(timed_out=timed_out), \
                    patch.object(release_checks, "require_protected_branch", return_value="main"), \
                    patch.object(release_checks, "pages", side_effect=pages), \
                    patch.object(release_checks, "jobs_for", return_value=dict.fromkeys(release_checks.FULL, "success")), \
                    patch.object(release_checks.time, "sleep") as sleep:
                if timed_out:
                    with self.assertRaisesRegex(ValueError, "Timed out waiting for Tests"):
                        release_checks.select("test/project", COMMIT, 2, 0, lambda message: None)
                    sleep.assert_not_called()
                else:
                    self.assertFalse(release_checks.select("test/project", COMMIT, 2, 30, lambda message: None))
                    sleep.assert_called_once()

    def test_incomplete_release_attempts_block_fallback_but_skipped_cycles_do_not(self):
        run = {"id": 2, "run_attempt": 2, "head_sha": COMMIT, "event": "push",
               "status": "in_progress", "html_url": "https://example.com/release"}
        full = {"full_tests / " + name: "success" for name in release_checks.FULL}
        for jobs, expected in (
            (full, False),
            ({**full, "full_tests / tests": "skipped"}, ValueError),
            ({"full_tests / changes": "success"}, ValueError),
            ({"full_tests": "cancelled"}, ValueError),
            ({"full_tests": None}, ValueError),
            ({"full_tests": "skipped"}, True),
        ):
            def pages(path, key):
                return iter([run] if "tag.yaml" in path else [])

            with self.subTest(jobs=jobs), patch.object(release_checks, "require_protected_branch", return_value="main"), \
                    patch.object(release_checks, "pages", side_effect=pages), \
                    patch.object(release_checks, "jobs_for", return_value=jobs):
                if expected is ValueError:
                    with self.assertRaisesRegex(ValueError, "full Tests failed or incomplete"):
                        release_checks.select("test/project", COMMIT, 2, 0, lambda message: None)
                else:
                    self.assertEqual(release_checks.select("test/project", COMMIT, 2, 0, lambda message: None), expected)

    def test_release_commit_must_be_an_ancestor_of_the_protected_branch(self):
        for merge_base in (COMMIT, "b" * 40):
            with self.subTest(merge_base=merge_base), patch.object(release_checks, "api", side_effect=[
                {"default_branch": "main"}, {"protected": True}, {"merge_base_commit": {"sha": merge_base}},
            ]):
                if merge_base == COMMIT:
                    self.assertEqual(release_checks.require_protected_branch("test/project", COMMIT), "main")
                else:
                    with self.assertRaisesRegex(ValueError, "must belong"):
                        release_checks.require_protected_branch("test/project", COMMIT)

    def test_unprotected_or_unavailable_branch_status_blocks_release(self):
        for status in (False, None, "true"):
            with self.subTest(status=status), patch.object(release_checks, "api", side_effect=[
                {"default_branch": "main"}, {"protected": status},
            ]), self.assertRaises(ValueError):
                release_checks.require_protected_branch("test/project")
        with patch.object(release_checks, "api", side_effect=OSError("test API failure")):
            with self.assertRaises(OSError):
                release_checks.require_protected_branch("test/project")
