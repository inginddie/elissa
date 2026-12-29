"""retry_build.py against a scripted GitHub: it insists only when a job never got a machine, and it knows when to stop."""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("retry_build", Path(__file__).parent.parent / "scripts" / "retry_build.py")
retry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(retry)

OK = {"conclusion": "success", "runner_id": 7, "steps": [{}]}
SKIPPED = {"conclusion": "skipped", "runner_id": 0, "steps": []}
NO_MACHINE = {"conclusion": "cancelled", "runner_id": 0, "steps": []}  # what GitHub left on the 1.10.1 build
BROKEN = {"conclusion": "failure", "runner_id": 7, "steps": [{}]}


def run(jobs, id=1, branch="v1", event="workflow_dispatch", attempt=1, status="completed", conclusion="failure", days=0):
    created = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")  # as GitHub writes it
    return {"created_at": created, "id": id, "head_branch": branch, "event": event, "run_attempt": attempt, "status": status,
            "conclusion": conclusion, "html_url": f"https://x/{id}", "jobs": jobs}


class GitHub:
    """Each re-run waits a couple of looks, then takes the next outcome: False = no machine again, True = green."""

    def __init__(self, runs, outcomes=()):
        self.runs, self.outcomes, self.reruns, self.looks, self.fail = runs, list(outcomes), [], 0, 0

    def __call__(self, *args):
        if self.fail:
            self.fail -= 1
            raise retry.Refused("502")
        path = args[-1]
        if path.endswith("rerun-failed-jobs"):
            r = next(r for r in self.runs if f"/{r['id']}/" in path)
            self.reruns.append(r["id"])
            r.update(status="queued", conclusion=None, run_attempt=r["run_attempt"] + 1)
            self.looks = 2
            return {}
        if "/jobs" in path:
            return {"jobs": next(r for r in self.runs if f"/{r['id']}/" in path)["jobs"]}
        self.looks -= 1
        for r in self.runs:
            if r["status"] == "queued" and r["run_attempt"] > 1 and self.looks <= 0:
                green = self.outcomes.pop(0) if self.outcomes else False
                r.update(status="completed", conclusion="success" if green else "failure")
        return {"workflow_runs": self.runs}


def watch(monkeypatch, github):
    now = [0]
    monkeypatch.setattr(retry, "gh", github)
    return retry.watch("o/r", clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s))


def test_insists_until_there_is_a_machine(monkeypatch):
    github = GitHub([run([OK, OK, NO_MACHINE])], outcomes=[False, False, True])
    assert watch(monkeypatch, github) == 0
    assert github.reruns == [1, 1, 1] and github.runs[0]["conclusion"] == "success"


@pytest.mark.parametrize("jobs, conclusion", [
    ([OK, BROKEN], "failure"),               # the code is broken: retrying would hide it
    ([BROKEN, NO_MACHINE], "failure"),       # both: first the code
    ([OK, NO_MACHINE], "cancelled"),         # someone cancelled it
    ([OK, SKIPPED], "success"),
    ([SKIPPED], "failure"),                  # nothing to run again
])
def test_leaves_everything_else_alone(monkeypatch, jobs, conclusion):
    github = GitHub([run(jobs, conclusion=conclusion)])
    assert watch(monkeypatch, github) == 0 and github.reruns == []


def test_only_the_newest_build_of_each_branch(monkeypatch):
    stuck = [OK, NO_MACHINE]
    github = GitHub([run([OK], 4, "main", "push", conclusion="success"), run(stuck, 3, "main", "push"),
                     run(stuck, 2, "v1"), run(stuck, 1, "v0")], outcomes=[True, True])
    assert watch(monkeypatch, github) == 0
    assert sorted(github.reruns) == [1, 2]


def test_never_touches_an_old_version(monkeypatch):
    github = GitHub([run([OK, NO_MACHINE], days=3)])
    assert watch(monkeypatch, github) == 0 and github.reruns == []


def test_a_new_failure_of_the_code_ends_the_insisting(monkeypatch):
    github = GitHub([run([OK, NO_MACHINE])], outcomes=[False])
    first = github.__call__

    def then_broken(*args):
        out = first(*args)
        if args[-1].endswith("rerun-failed-jobs"):
            github.runs[0]["jobs"] = [OK, BROKEN]
        return out
    assert watch(monkeypatch, then_broken) == 0 and github.reruns == [1]


def test_gives_up_and_says_so(monkeypatch, capsys):
    github = GitHub([run([OK, NO_MACHINE])])
    assert watch(monkeypatch, github) == 1  # red, so GitHub tells the owner
    assert len(github.reruns) == retry.MAX_ATTEMPTS - 1 and "no machine in" in capsys.readouterr().out


def test_waits_for_a_tags_build_that_just_began(monkeypatch):
    building = run([], attempt=1, status="queued", conclusion=None)
    github, looks = GitHub([building], outcomes=[True]), []

    def finishes_later(*args):
        looks.append(args)
        if len(looks) == 5:
            building.update(status="completed", conclusion="failure", jobs=[OK, NO_MACHINE])
        return github(*args)
    assert watch(monkeypatch, finishes_later) == 0 and github.reruns == [1]


def test_a_hiccup_is_not_the_end_but_a_refusal_is(monkeypatch):
    github = GitHub([run([OK, NO_MACHINE])], outcomes=[True])
    github.fail = 3
    assert watch(monkeypatch, github) == 0 and github.reruns == [1]
    github = GitHub([run([OK, NO_MACHINE])])
    github.fail = 99
    assert watch(monkeypatch, github) == 1
