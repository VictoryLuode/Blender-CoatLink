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
    assert setup.apply(scripts, addons, remove=True).verified
    assert setup.apply(scripts, addons, remove=True).verified and not list(root.iterdir())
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

    # A concurrent edit after planning must not become the baseline for an older plan.
    real_plan = setup._startup_changes

    def edit_startup(*args):
        plan = real_plan(*args)
        start.write_bytes(b"ExternalExtension\n")
        return plan

    with patch.object(setup, "_startup_changes", edit_startup):
        result = setup.apply(scripts, addons)
    assert not result.verified and "changed" in result.skipped[0][1]
    assert contents(root) == {**before, start.relative_to(root): b"ExternalExtension\n"}
    start.write_bytes(before[start.relative_to(root)])

    def edit_after_write(path, data):
        real_write(path, data)
        if path == start:
            path.write_bytes(b"Edited after registration\n")

    with patch.object(setup, "_atomic", edit_after_write):
        result = setup.apply(scripts, addons)
    assert not result.verified and any("external edit" in why for _, why in result.skipped)
    assert contents(root) == {**before, start.relative_to(root): b"Edited after registration\n"}
    start.write_bytes(before[start.relative_to(root)])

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
    tools = scripts / "ExtraMenuItems" / "CoatLinkTools.xml"
    tools.parent.mkdir()
    tools.write_bytes(b"<UserRoomLayout/>")
    previous_backup = Path(str(tools) + ".bak")
    previous_backup.write_bytes(b"old")
    installed = contents(root)
    assert setup.apply(scripts, addons).verified and installed == contents(root)

    another_backup = Path(str(tools) + ".bak-2")
    real_menu_plan = setup._plan_menu_removal

    def create_competing_backup(*args):
        real_menu_plan(*args)
        another_backup.write_bytes(b"Unrelated file")

    with patch.object(setup, "_plan_menu_removal", create_competing_backup):
        result = setup.apply(scripts, addons, remove=True)
    assert not result.verified and "changed" in result.skipped[0][1]
    assert contents(root) == {**installed, another_backup.relative_to(root): b"Unrelated file"}
    another_backup.unlink()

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
    assert not tools.exists() and previous_backup.read_bytes() == b"old"
    assert Path(str(tools) + ".bak-2").read_bytes() == b"<UserRoomLayout/>"
    removed = contents(root)
    assert setup.apply(scripts, addons, remove=True).verified and contents(root) == removed
    start.unlink()
    start.mkdir()
    before = contents(root)
    assert not setup.apply(scripts, addons).verified
    assert before == contents(root)
    assert set(setup.BLENDER_FILES) == {p.name for p in (setup.HERE.parent / "coatlink").glob("*.py")}
print("TRANSACTIONAL INSTALL AND UNINSTALL PASSED")
