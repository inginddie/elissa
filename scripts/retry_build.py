"""Runs again the builds that GitHub never started for lack of a machine (retry.yml). It happens with macOS: the job
waits 15 minutes in the queue and is cancelled without running a step, which says nothing about the code.

Only those: a job that did start and failed is a real failure, and a run someone cancelled stays cancelled. Only the
newest build of each branch or tag, and only from the last MAX_AGE_DAYS. It watches each new attempt until it gets a machine, up to MAX_ATTEMPTS.

    python scripts/retry_build.py     # needs GITHUB_REPOSITORY and a GH_TOKEN with actions: write
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

BUILD = "release.yml"
MAX_ATTEMPTS = 16  # of 15 minutes in the queue each: about 4 hours
MAX_AGE_DAYS = 2  # an old version that is already out must never get new files
DEADLINE_S = 5 * 3600  # a job on GitHub lasts 6 hours at most
EVERY_S = 60


class Refused(Exception):
    pass


def gh(*args: str) -> dict:
    r = subprocess.run(["gh", "api", *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise Refused(f"GitHub refused {' '.join(args)}: {r.stderr.strip()}")
    return json.loads(r.stdout or "{}")


def newest(runs: list[dict]) -> list[dict]:
    """The newest run of each branch or tag (the list comes newest first): older code isn't worth a machine."""
    seen: dict[tuple, dict] = {}
    for run in runs:
        seen.setdefault((run["event"] == "pull_request", run["head_branch"]), run)
    return list(seen.values())


def never_started(run: dict, jobs: list[dict]) -> bool:
    """True when all that went wrong is that some jobs got no machine."""
    if run["status"] != "completed" or run["conclusion"] != "failure":
        return False
    bad = [j for j in jobs if j["conclusion"] not in ("success", "skipped")]
    return bool(bad) and all(j["conclusion"] == "cancelled" and not j["runner_id"] and not j["steps"] for j in bad)


def recent(run: dict) -> bool:
    created = datetime.fromisoformat(run["created_at"].replace("Z", "+00:00"))  # the runner's Python 3.10 needs it
    return created > datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)


def step(repo: str, gave_up: set[str]) -> bool:
    """One look at the builds: runs again the stuck ones. True while there is something to wait for."""
    waiting = False
    runs = gh(f"repos/{repo}/actions/workflows/{BUILD}/runs?per_page=50")["workflow_runs"]
    for run in filter(recent, newest(runs)):
        name = f"{run['head_branch']} ({run['html_url']})"
        if run["status"] != "completed":
            # GitHub announces the end of a first attempt (workflow_run), but maybe not of what a workflow started.
            waiting |= run["run_attempt"] > 1 or run["event"] == "workflow_dispatch"
        elif run["conclusion"] == "failure":
            jobs = gh(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
            if not never_started(run, jobs):
                continue
            if run["run_attempt"] >= MAX_ATTEMPTS:
                gave_up.add(name)
                continue
            gh("-X", "POST", f"repos/{repo}/actions/runs/{run['id']}/rerun-failed-jobs")
            print(f"{name}: no machine on attempt {run['run_attempt']}, trying again", flush=True)
            waiting = True
    return waiting


def watch(repo: str, clock=time.monotonic, sleep=time.sleep) -> int:
    end, gave_up, errors = clock() + DEADLINE_S, set(), 0
    while True:
        try:
            waiting, errors = step(repo, gave_up), 0
        except Refused as e:  # a hiccup of the API doesn't end the watch; a real refusal does
            print(e, flush=True)
            waiting, errors = True, errors + 1
            if errors >= 5:
                return 1
        if not waiting:
            break
        if clock() > end:
            print("Still waiting for a machine after 5 hours. Run this workflow again to go on.")
            return 1
        sleep(EVERY_S)
    for name in sorted(gave_up):
        print(f"{name}: no machine in {MAX_ATTEMPTS} attempts. Try later: Re-run jobs → Re-run failed jobs.")
    return 1 if gave_up else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(watch(os.environ["GITHUB_REPOSITORY"]))
