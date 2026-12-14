# Packages for other installers

Elissa's installers live on GitHub Releases. These folders publish the same files through package managers:

| Folder | Where it goes | Who can install it |
|---|---|---|
| `aur/` | AUR, as `elissa-bin` (repackages the `.deb`) | Arch, Manjaro, EndeavourOS… |
| `winget/` | `microsoft/winget-pkgs` (points to the setup `.exe`) | Windows 10 and 11: `winget install inginddie.Elissa` |

After each release, bring them up to date (downloads the release and computes the hashes):

```bash
uv run python scripts/packages.py vX.Y.Z
```

## AUR

The `PKGBUILD` leaves `/usr/lib/Elissa/updates-by-package-manager`: with it, Elissa doesn't update herself (pacman
updates her). Only versions whose desktop shell checks that marker (1.10.0 and later) may be published there; 1.9.0
would offer its own update and run `dpkg`.

1. Test on Arch: `cd packaging/aur && makepkg -si`, open Elissa, then `namcap PKGBUILD *.pkg.tar.zst`.
2. First time only: an account at https://aur.archlinux.org with an SSH key.
3. Publish (from a folder outside this repo):
   ```bash
   git clone ssh://aur@aur.archlinux.org/elissa-bin.git && cd elissa-bin
   cp /path/to/elissa/packaging/aur/{PKGBUILD,.SRCINFO} .
   git add PKGBUILD .SRCINFO && git commit -m "Update to X.Y.Z" && git push
   ```

See the [AUR submission guidelines](https://wiki.archlinux.org/title/AUR_submission_guidelines).

## winget

The manifests use schema 1.28.0, the version the winget-pkgs tools use; they validate against the official schemas.

- On Windows: `winget validate --manifest packaging\winget\manifests\i\inginddie\Elissa\X.Y.Z`, then
  `winget install --manifest` the same folder to test it.
- Publish: fork https://github.com/microsoft/winget-pkgs, copy the `X.Y.Z` folder to
  `manifests/i/inginddie/Elissa/X.Y.Z`, and open a pull request. Microsoft's bots validate it (schema, download, hash,
  install in a sandbox, malware and SmartScreen checks) and a moderator may review it. Or, on Windows,
  `wingetcreate submit packaging\winget\manifests\i\inginddie\Elissa\X.Y.Z`.

See [Submit your manifest](https://learn.microsoft.com/windows/package-manager/package/repository).
