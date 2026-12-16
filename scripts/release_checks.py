"""Reuse full Tests for the release commit or select the shared fallback."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

ALWAYS = {"changes", "lint_files", "docs", "required_checks"}
RUNTIME = {"lint_backend", "lint_frontend", "build", "tests"}
NESTED = {"security": "security / security", "go_vulnerabilities": "go_vulnerabilities / scan"}
FULL = ALWAYS | RUNTIME | set(NESTED.values())


def api(path):
    result = subprocess.run(
        ["gh", "api", path], check=True, capture_output=True, text=True, timeout=60,
    )
    return json.loads(result.stdout)


def pages(path, key):
    page = 1
    while True:
        separator = "" if path.endswith("?") else "&"
        batch = api(f"{path}{separator}per_page=100&page={page}")[key]
        yield from batch
        if len(batch) < 100:
            return
        page += 1


def jobs_for(repository, run, prefix=""):
    path = (f"repos/{repository}/actions/runs/{run['id']}"
            f"/attempts/{run['run_attempt']}/jobs?")
    return {
        job["name"][len(prefix):]: job["conclusion"] for job in pages(path, "jobs")
        if job["name"].startswith(prefix)
    }


def docs_only(jobs):
    return (
        all(jobs.get(name) == "success" for name in ALWAYS)
        and all(jobs.get(name) == "skipped" for name in RUNTIME)
        and all(jobs.get(name, jobs.get(nested)) == "skipped" for name, nested in NESTED.items())
    )


def require_protected_branch(repository, commit=None):
    default_branch = api(f"repos/{repository}")["default_branch"]
    branch = api(f"repos/{repository}/branches/{quote(default_branch, safe='')}")
    if branch.get("protected") is not True:
        raise ValueError("The default branch must be protected before publication")
    if commit:
        comparison = api(f"repos/{repository}/compare/{quote(commit, safe='')}...{quote(default_branch, safe='')}")
        if comparison["merge_base_commit"]["sha"] != commit:
            raise ValueError("Release commit must belong to the protected default branch")
    return default_branch


def select(repository, commit, current_run, wait_seconds, report):
    branch = require_protected_branch(repository, commit)
    # A publication retry can reuse full Tests from an earlier release attempt.
    release_failures = []
    for run in pages(
        f"repos/{repository}/actions/workflows/tag.yaml/runs?head_sha={quote(commit)}",
        "workflow_runs",
    ):
        if run["head_sha"] != commit or run["event"] != "push":
            continue
        if run["id"] != current_run and run["status"] != "completed":
            continue
        latest = run["run_attempt"] - (run["id"] == current_run)
        for attempt in range(latest, 0, -1):
            all_jobs = jobs_for(repository, {**run, "run_attempt": attempt})
            prefix = "full_tests / "
            jobs = {name[len(prefix):]: value for name, value in all_jobs.items() if name.startswith(prefix)}
            if all(jobs.get(name) == "success" for name in FULL):
                report(f"Reuse full release Tests for `{commit}`: {run['html_url']}/attempts/{attempt}")
                return False
            if jobs or ("full_tests" in all_jobs and all_jobs["full_tests"] != "skipped"):
                release_failures.append(f"{run['html_url']}/attempts/{attempt}: full Tests failed or incomplete")
    deadline = time.monotonic() + wait_seconds
    announced = set()
    while True:
        runs = [
            run for run in pages(
                f"repos/{repository}/actions/workflows/pr.yaml/runs?head_sha={quote(commit)}",
                "workflow_runs",
            )
            if run["head_sha"] == commit and run["head_branch"] == branch
            and run["event"] in {"push", "workflow_dispatch"}
        ]
        pending = []
        rejected = list(release_failures)
        for run in runs:
            link = run["html_url"]
            if run["status"] != "completed":
                pending.append(run)
                continue
            if run["conclusion"] != "success":
                rejected.append(f"{link}: {run['conclusion']}")
                continue
            jobs = jobs_for(repository, run)
            if all(jobs.get(name) == "success" for name in FULL):
                report(f"Reuse full Tests for `{commit}`: {link}")
                return False
            if not docs_only(jobs):
                missing = ", ".join(
                    f"{name}={jobs.get(name, 'missing')}" for name in sorted(FULL)
                    if jobs.get(name) != "success"
                )
                rejected.append(f"{link}: incomplete full Tests ({missing})")
            elif run["id"] not in announced:
                report(f"Documentation-only Tests do not qualify: {link}")
                announced.add(run["id"])
        if pending:
            for run in pending:
                if run["id"] not in announced:
                    report(f"Wait for Tests for `{commit}`: {run['html_url']}")
                    announced.add(run["id"])
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError("Timed out waiting for Tests; publication remains blocked")
            time.sleep(min(30, remaining))
            continue
        if rejected:
            raise ValueError("Tests did not qualify; no automatic retry:\n" + "\n".join(rejected))
        report(f"No full Tests run exists for `{commit}`. Run the shared full cycle in this release.")
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--commit")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--check-protection", action="store_true")
    parser.add_argument("--wait-seconds", type=int, default=5400)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    if not args.commit or (not args.check_protection and args.run_id is None):
        parser.error("--commit and --run-id are required to select Tests")

    def report(message):
        print(message, file=sys.stderr, flush=True)
        if args.summary:
            with args.summary.open("a") as output:
                output.write(message + "\n\n")

    try:
        if args.check_protection:
            require_protected_branch(args.repository, args.commit)
            return
        run_full_ci = select(args.repository, args.commit, args.run_id, args.wait_seconds, report)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        report(str(error))
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            report(error.stderr.strip())
        sys.exit(1)
    print("run_full_ci=" + str(run_full_ci).lower())


if __name__ == "__main__":
    main()
