"""The two release buttons (.github/workflows/publish.yml): prepare the draft, then publish it.

    python scripts/release.py prepare              # tag main's version and start its build, which makes the draft
    python scripts/release.py publish ["title"]    # check the draft and publish it as latest

The version is the one in the code, so there is nothing to type. It runs in GitHub Actions: it needs `gh` with a token
that can write contents and actions, and GITHUB_REPOSITORY and GITHUB_SHA. Standard library only.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from release_notes import CHANGELOG, FOOTER, notes_for  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BUILD = "release.yml"
VERSION_FILES = {
    "elissa/__init__.py": r'^__version__ = "([^"]+)"',
    "pyproject.toml": r'^version = "([^"]+)"',
    "desktop/src-tauri/Cargo.toml": r'^version = "([^"]+)"',
    "desktop/src-tauri/tauri.conf.json": r'^  "version": "([^"]+)"',
}
PLATFORMS = ("windows-x86_64", "darwin-aarch64", "linux-x86_64", "linux-x86_64-deb")
FILES = ("-setup.exe", ".dmg", ".deb", ".AppImage", ".AppImage.zsync", "latest.json")


def current_version(root: Path = ROOT) -> str:
    found = {f: re.search(rx, (root / f).read_text("utf-8"), re.M).group(1) for f, rx in VERSION_FILES.items()}
    if len(set(found.values())) != 1:
        raise SystemExit(f"The version is not the same everywhere: {found}")
    version = found["pyproject.toml"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"Not a release version: {version}")
    return version


def draft_problems(version: str, assets: list[str], manifest: dict, runs: list[dict]) -> list[str]:
    """Why this draft can't go out yet; empty when it can. Publishing half a build would break the updater."""
    problems = []
    if not runs or runs[0]["status"] != "completed":
        problems.append("the build of the tag has not finished")
    elif runs[0]["conclusion"] != "success":
        problems.append(f"the build of the tag ended in {runs[0]['conclusion']}")
    problems += [f"no {end} file" for end in FILES if not any(a.endswith(end) for a in assets)]
    if manifest.get("version") != version:
        problems.append(f"latest.json says {manifest.get('version')}")
    for name in PLATFORMS:
        entry = manifest.get("platforms", {}).get(name, {})
        if not entry.get("signature"):
            problems.append(f"latest.json has no signed {name}")
        elif entry["url"].rsplit("/", 1)[-1] not in assets:
            problems.append(f"the {name} file of latest.json is not in the draft")
    return problems


def gh(*args: str, body: dict | None = None) -> str:
    cmd = ["gh", "api", *args] + (["--input", "-"] if body is not None else [])
    r = subprocess.run(cmd, input=json.dumps(body) if body is not None else None, capture_output=True, text=True,
                       encoding="utf-8")
    if r.returncode:
        raise SystemExit(f"GitHub refused {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def prepare(repo: str, sha: str) -> None:
    version = current_version()
    tag = f"v{version}"
    notes_for(version, CHANGELOG.read_text("utf-8"))  # stops here if CHANGELOG.md has no section for it
    refs = json.loads(gh(f"repos/{repo}/git/matching-refs/tags/{tag}"))
    if any(r["ref"] == f"refs/tags/{tag}" for r in refs):
        raise SystemExit(f"{tag} already exists, and a tag is never moved: bump the version first.")
    gh("-X", "POST", f"repos/{repo}/git/refs", body={"ref": f"refs/tags/{tag}", "sha": sha})
    # GitHub starts no workflow for a tag that a workflow created, except when it is asked to.
    gh("-X", "POST", f"repos/{repo}/actions/workflows/{BUILD}/dispatches", body={"ref": tag})
    gh("-X", "POST", f"repos/{repo}/actions/workflows/retry.yml/dispatches", body={"ref": "main"})  # see that file
    print(f"{tag} created on {sha[:7]}; its build is making the draft. Publish it when the three systems are green.")


def publish(repo: str, title: str) -> None:
    version = current_version()
    tag = f"v{version}"
    drafts = [r for r in json.loads(gh(f"repos/{repo}/releases?per_page=30")) if r["tag_name"] == tag]
    if len(drafts) != 1 or not drafts[0]["draft"]:
        raise SystemExit(f"Expected one draft for {tag}, found: {[(r['id'], r['draft']) for r in drafts]}")
    draft = drafts[0]
    assets = {a["name"]: a["id"] for a in draft["assets"]}
    manifest = json.loads(gh("-H", "Accept: application/octet-stream",
                             f"repos/{repo}/releases/assets/{assets['latest.json']}")) if "latest.json" in assets else {}
    runs = json.loads(gh(f"repos/{repo}/actions/workflows/{BUILD}/runs?branch={tag}&per_page=1"))["workflow_runs"]
    if problems := draft_problems(version, list(assets), manifest, runs):
        raise SystemExit(f"{tag} is not ready: " + "; ".join(problems))
    notes = notes_for(version, CHANGELOG.read_text("utf-8")) + FOOTER
    done = json.loads(gh("-X", "PATCH", f"repos/{repo}/releases/{draft['id']}", body={
        "name": f"Elissa {version}" + (f" — {title}" if title else ""), "body": notes,
        "draft": False, "prerelease": False, "make_latest": "true"}))
    print(f"{done['name']} is out: {done['html_url']}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["prepare"]:
        prepare(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"])
    elif sys.argv[1:2] == ["publish"]:
        publish(os.environ["GITHUB_REPOSITORY"], " ".join(sys.argv[2:]).strip())
    else:
        raise SystemExit(__doc__)
