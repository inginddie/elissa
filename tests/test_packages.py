"""scripts/packages.py: bumping the AUR package and the winget manifests to a new release (no network)."""
import importlib.util
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("packages", ROOT / "scripts" / "packages.py")
packages = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packages)

DEB, LIC, EXE = "a" * 64, "b" * 64, "c" * 64


def test_aur_bump(tmp_path):
    shutil.copytree(packages.AUR, tmp_path / "aur")
    packages.update_aur(tmp_path / "aur", "9.8.7", DEB, LIC)
    pkgbuild = (tmp_path / "aur" / "PKGBUILD").read_text()
    assert "pkgver=9.8.7\npkgrel=1\n" in pkgbuild
    assert f"sha256sums=('{DEB}'\n            '{LIC}')" in pkgbuild
    srcinfo = (tmp_path / "aur" / ".SRCINFO").read_text()
    assert "\tpkgver = 9.8.7\n" in srcinfo
    assert "Elissa_9.8.7_amd64.deb::https://github.com/inginddie/elissa/releases/download/v9.8.7/Elissa_9.8.7" in srcinfo
    assert "LICENSE-9.8.7::https://raw.githubusercontent.com/inginddie/elissa/v9.8.7/LICENSE" in srcinfo
    assert srcinfo.count(f"sha256sums = {DEB}") == 1 and srcinfo.count(f"sha256sums = {LIC}") == 1


def test_aur_files_agree():
    """The PKGBUILD and .SRCINFO in the repo describe the same version and files."""
    pkgbuild = (packages.AUR / "PKGBUILD").read_text()
    srcinfo = (packages.AUR / ".SRCINFO").read_text()
    version = next(line.split("=")[1] for line in pkgbuild.splitlines() if line.startswith("pkgver="))
    assert f"\tpkgver = {version}" in srcinfo
    for digest in [w.strip("'()") for w in pkgbuild.split("sha256sums=")[1].split(")")[0].split()]:
        assert f"sha256sums = {digest}" in srcinfo
    assert "updates-by-package-manager" in pkgbuild  # Elissa must not update over pacman's files


def test_winget_bump(tmp_path):
    shutil.copytree(packages.WINGET, tmp_path / "Elissa")
    old = sorted((p.name for p in (tmp_path / "Elissa").iterdir()), key=packages.version_key)[-1]
    target = packages.update_winget(tmp_path / "Elissa", "9.8.7", EXE, "2030-01-02")
    installer = (target / "inginddie.Elissa.installer.yaml").read_text()
    assert "PackageVersion: 9.8.7" in installer and f"PackageVersion: {old}" not in installer
    assert "/download/v9.8.7/Elissa_9.8.7_x64-setup.exe" in installer
    assert f"InstallerSha256: {EXE.upper()}" in installer and "ReleaseDate: 2030-01-02" in installer
    for f in target.glob("*.yaml"):
        assert old not in f.read_text(), f.name
    assert (tmp_path / "Elissa" / old).exists()  # the previous version stays
