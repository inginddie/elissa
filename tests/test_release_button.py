"""The release buttons (scripts/release.py) against a scripted GitHub: what they send, and when they refuse."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("release", ROOT / "scripts" / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

V = release.current_version()
NAMES = [f"Elissa_{V}_x64-setup.exe", f"Elissa_{V}_aarch64.dmg", "Elissa_aarch64.app.tar.gz", f"Elissa_{V}_amd64.deb",
         f"Elissa_{V}_amd64.AppImage", f"Elissa_{V}_amd64.AppImage.zsync", "latest.json"]
FILE_OF = dict(zip(release.PLATFORMS, (NAMES[0], NAMES[2], NAMES[4], NAMES[3])))
GREEN = [{"status": "completed", "conclusion": "success"}]


def manifest(**changes) -> dict:
    return {"version": V, "platforms": {p: {"url": f"https://x/{f}", "signature": "s"} for p, f in FILE_OF.items()}} | changes


@pytest.fixture
def github(monkeypatch):
    state = {"tags": [], "runs": GREEN, "manifest": manifest(), "sent": [],
             "releases": [{"id": 7, "tag_name": f"v{V}", "draft": True,
                           "assets": [{"name": n, "id": i} for i, n in enumerate(NAMES)]}]}

    def gh(*args, body=None):
        path = args[-1]
        if body is not None:
            state["sent"].append((args[1], path, body))
            return json.dumps({"name": body.get("name"), "html_url": "u"})
        if "matching-refs" in path:
            return json.dumps([{"ref": f"refs/tags/{t}"} for t in state["tags"]])
        if "/releases/assets/" in path:
            return json.dumps(state["manifest"])
        return json.dumps({"workflow_runs": state["runs"]} if "/runs?" in path else state["releases"])
    monkeypatch.setattr(release, "gh", gh)
    return state


def test_prepare_tags_the_commit_and_starts_its_build(github):
    github["tags"] = [f"v{V}0"]  # a longer version with the same start is another tag
    release.prepare("o/r", "abc1234")
    assert github["sent"] == [("POST", "repos/o/r/git/refs", {"ref": f"refs/tags/v{V}", "sha": "abc1234"}),
                              ("POST", "repos/o/r/actions/workflows/release.yml/dispatches", {"ref": f"v{V}"}),
                              ("POST", "repos/o/r/actions/workflows/retry.yml/dispatches", {"ref": "main"})]


def test_prepare_never_reuses_a_tag(github):
    github["tags"] = [f"v{V}"]
    with pytest.raises(SystemExit, match="already exists"):
        release.prepare("o/r", "abc1234")
    assert not github["sent"]


def test_publish_sends_the_notes_with_the_policies_as_latest(github):
    release.publish("o/r", "Gemini can use tools again")
    [(method, path, body)] = github["sent"]
    assert (method, path) == ("PATCH", "repos/o/r/releases/7")
    assert body["name"] == f"Elissa {V} — Gemini can use tools again"
    assert (body["draft"], body["prerelease"], body["make_latest"]) == (False, False, "true")
    assert "Code signing policy" in body["body"] and "Privacy policy" in body["body"]


@pytest.mark.parametrize("change, why", [
    ({"runs": []}, "not finished"),
    ({"runs": [{"status": "in_progress", "conclusion": None}]}, "not finished"),
    ({"runs": [{"status": "completed", "conclusion": "cancelled"}]}, "cancelled"),
    ({"manifest": manifest(version="0.0.1")}, "latest.json says 0.0.1"),
    ({"manifest": manifest(platforms={})}, "no signed windows"),
    ({"releases": [{"id": 7, "tag_name": f"v{V}", "draft": True, "assets": []}]}, "no .dmg file"),
    ({"releases": [{"id": 7, "tag_name": f"v{V}", "draft": False, "assets": []}]}, "Expected one draft"),
    ({"releases": []}, "Expected one draft"),
])
def test_publish_refuses_what_is_not_ready(github, change, why):
    github.update(change)
    with pytest.raises(SystemExit, match=why):
        release.publish("o/r", "")
    assert not github["sent"]


def test_versions_must_agree(tmp_path):
    for name in release.VERSION_FILES:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text((ROOT / name).read_text("utf-8"), "utf-8")
    assert release.current_version(tmp_path) == V
    init = tmp_path / "elissa/__init__.py"
    init.write_text(init.read_text("utf-8").replace(V, "9.9.9"), "utf-8")
    with pytest.raises(SystemExit, match="not the same"):
        release.current_version(tmp_path)
