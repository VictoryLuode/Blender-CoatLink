# SPDX-License-Identifier: GPL-3.0-or-later
"""Failures must not leave both hosts at different revisions."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import CoatLinkInstall as setup


def contents(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}


with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    scripts, addons = root / "coat" / "Scripts", root / "blender" / "addons"
    start = setup.startup_path(scripts)
    extension = setup.extension_dir(scripts)
    extension.mkdir(parents=True)
    (addons / "coatlink").mkdir(parents=True)
    start.write_bytes(b"\xef\xbb\xbfOther\r\n")
    (addons / "coatlink" / "bridge.py").write_bytes(b"old blender code")
    (extension / "CoatLinkLib.py").write_bytes(b"old coat code")
    (extension / "notes.txt").write_bytes(b"owned by user")
    before = contents(root)
    real_write = setup._atomic

    def fail_registration(path, data):
        if path == start and b"CoatLink" in data:
            raise PermissionError("startup read-only")
        real_write(path, data)

    with patch.object(setup, "_atomic", fail_registration):
        result = setup.apply(scripts, addons)
    assert not result.verified and result.skipped and not result.written
    assert before == contents(root)
    assert setup.apply(scripts, addons).verified
    assert start.read_bytes() == b"\xef\xbb\xbfOther\r\nCoatLink\r\n"
    installed = contents(root)
    assert setup.apply(scripts, addons).verified and installed == contents(root)

    def fail_uninstall(path, data):
        if path == start and b"CoatLink" not in data:
            raise PermissionError("cannot unregister")
        real_write(path, data)

    with patch.object(setup, "_atomic", fail_uninstall):
        result = setup.apply(scripts, addons, remove=True)
    assert not result.verified and installed == contents(root)
    assert setup.apply(scripts, addons, remove=True).verified
    assert start.read_bytes() == b"\xef\xbb\xbfOther\r\n"
    assert (extension / "notes.txt").read_bytes() == b"owned by user"
    start.unlink()
    start.mkdir()
    before = contents(root)
    assert not setup.apply(scripts, addons).verified
    assert before == contents(root)
    assert set(setup.BLENDER_FILES) == {p.name for p in (setup.HERE.parent / "coatlink").glob("*.py")}
print("TRANSACTIONAL INSTALL AND UNINSTALL PASSED")
