"""Brings the AUR package (packaging/aur) and the winget manifests (packaging/winget) up to a published release.

    python scripts/packages.py v1.10.0

It downloads the release's .deb, Windows installer and LICENSE from GitHub, computes their SHA-256, rewrites
PKGBUILD and .SRCINFO, and copies the latest winget manifests to a folder for the new version. Publishing them is a
separate, manual step (packaging/README.md). Standard library only.
"""
import datetime as dt
import hashlib
import re
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUR = ROOT / "packaging" / "aur"
WINGET = ROOT / "packaging" / "winget" / "manifests" / "i" / "inginddie" / "Elissa"
RELEASES = "https://github.com/inginddie/elissa/releases/download"
RAW = "https://raw.githubusercontent.com/inginddie/elissa"


def sha256_of(url: str) -> str:
    digest = hashlib.sha256()
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "elissa-packages"}),
                                timeout=120) as r:
        for chunk in iter(lambda: r.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def version_key(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def update_aur(folder: Path, version: str, deb_sha: str, license_sha: str) -> None:
    pkgbuild = folder / "PKGBUILD"
    text = pkgbuild.read_text("utf-8")
    old = re.search(r"^pkgver=(\S+)$", text, re.M).group(1)
    text = re.sub(r"^pkgver=\S+$", f"pkgver={version}", text, flags=re.M)
    text = re.sub(r"^pkgrel=\S+$", "pkgrel=1", text, flags=re.M)
    text = re.sub(r"^sha256sums=\('[0-9a-f]{64}'\n(\s+)'[0-9a-f]{64}'\)$",
                  lambda m: f"sha256sums=('{deb_sha}'\n{m.group(1)}'{license_sha}')", text, flags=re.M)
    pkgbuild.write_text(text, "utf-8")

    srcinfo = folder / ".SRCINFO"
    text = srcinfo.read_text("utf-8").replace(f"_{old}_", f"_{version}_").replace(f"/v{old}/", f"/v{version}/")
    text = text.replace(f"LICENSE-{old}::", f"LICENSE-{version}::")
    text = re.sub(r"^\tpkgver = \S+$", f"\tpkgver = {version}", text, flags=re.M)
    text = re.sub(r"^\tpkgrel = \S+$", "\tpkgrel = 1", text, flags=re.M)
    sums = iter([deb_sha, license_sha])
    text = re.sub(r"^\tsha256sums = [0-9a-f]{64}$", lambda m: f"\tsha256sums = {next(sums)}", text, flags=re.M)
    srcinfo.write_text(text, "utf-8")


def update_winget(folder: Path, version: str, exe_sha: str, date: str) -> Path:
    versions = sorted((p.name for p in folder.iterdir() if p.is_dir()), key=version_key)
    old = versions[-1]
    if old == version:
        raise SystemExit(f"winget manifests for {version} already exist")
    target = folder / version
    shutil.copytree(folder / old, target)
    for f in target.glob("*.yaml"):
        text = f.read_text("utf-8")
        text = text.replace(f"PackageVersion: {old}", f"PackageVersion: {version}")
        text = text.replace(f"/v{old}/", f"/v{version}/").replace(f"Elissa_{old}_", f"Elissa_{version}_")
        text = text.replace(f"/tag/v{old}", f"/tag/v{version}")
        text = re.sub(r"InstallerSha256: [0-9A-F]{64}", f"InstallerSha256: {exe_sha.upper()}", text)
        text = re.sub(r"ReleaseDate: \S+", f"ReleaseDate: {date}", text)
        f.write_text(text, "utf-8")
    return target


def main(tag: str) -> None:
    version = tag.removeprefix("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit("usage: python scripts/packages.py vX.Y.Z")
    deb = sha256_of(f"{RELEASES}/v{version}/Elissa_{version}_amd64.deb")
    exe = sha256_of(f"{RELEASES}/v{version}/Elissa_{version}_x64-setup.exe")
    lic = sha256_of(f"{RAW}/v{version}/LICENSE")
    update_aur(AUR, version, deb, lic)
    target = update_winget(WINGET, version, exe, dt.date.today().isoformat())
    print(f"AUR: {AUR / 'PKGBUILD'} -> {version}\nwinget: {target}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
