# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare both installation archives to a single committed Git tree."""

from pathlib import Path
import subprocess
import sys
import zipfile


def git(*args):
    return subprocess.check_output(["git", *args], cwd=Path(__file__).resolve().parents[1])


def verify(commit, package, folder, prefix):
    files = git("ls-tree", "--name-only", commit + ":" + folder).decode().splitlines()
    expected = {prefix + name: folder + "/" + name for name in files
                if name.endswith(".py") and name != "CoatLinkInstall.py"}
    with zipfile.ZipFile(package) as archive:
        names = [member.filename for member in archive.infolist() if member.filename != prefix]
        if not expected or len(names) != len(set(names)) or set(names) != set(expected):
            raise SystemExit(f"{package}: missing, unexpected or duplicate entries: {set(names) ^ set(expected)}")
        for name, path in expected.items():
            if archive.read(name) != git("cat-file", "blob", commit + ":" + path):
                raise SystemExit(f"{package}: {name} differs from {commit}:{path}")
    print(f"Verified {len(expected)} scripts in {Path(package).name} against {commit[:12]}")


def main(ref, addon, pack):
    commit = git("rev-parse", "--verify", ref + "^{commit}").decode().strip()
    verify(commit, addon, "coatlink", "coatlink/")
    verify(commit, pack, "coat_side", "UserPrefs/Scripts/cExtensions/CoatLink/")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("usage: check_packages.py <ref> <Blender.zip> <CoatLink.3dcpack>")
    main(*sys.argv[1:])
