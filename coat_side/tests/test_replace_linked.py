# SPDX-License-Identifier: GPL-3.0-or-later
"""Manual 3D-Coat imports. Names alone must never grant permission to delete."""
import tempfile
from pathlib import Path
from fake_coat import build_environment
from transfer_fixture import Node, send, receipts
import CoatLinkNodes as nodes


with tempfile.TemporaryDirectory() as tmp:
    coat, cmd = build_environment(tmp)
    import CoatLinkLib as lib

    root = Node("Root")
    coat.Scene.sculptRoot = lambda: root
    folder = Path(tmp) / lib.APP_FOLDER
    folder.mkdir()
    panel = lib.CoatLinkPanel()
    assert panel.ReplaceInPlace is False and "ReplaceInPlace" in panel.ui()
    panel.ReplaceInPlace = True
    panel.process()
    assert lib.CoatLinkPanel().ReplaceInPlace is True

    first, job = send(folder)
    parent = Node("User branch", root, 0)
    left = Node("left", parent)
    original = Node("Hull", parent)
    right = Node("right", parent)
    nodes.finish([original], [root, left, right, parent], job)
    original.setVisibility(False)
    foreign = Node("Hull", root)
    foreign.links = [nodes.PREFIX + '"Hull"']
    assert not nodes.registered(foreign)
    another, unrelated = send(folder, previous=job, project=receipts.identifier())
    previous = lib.sculpt_snapshot()
    incoming = Node("Hull", root)
    nodes.finish([incoming], previous, unrelated, replace=True)
    assert not original.deleted and not original.visible() and not foreign.deleted

    second, current = send(folder, previous=job)
    previous = lib.sculpt_snapshot()
    fresh = Node("Hull", root)
    # A stale exchange helper must never be executed on manual import.
    (Path(tmp) / "CoatLink_AfterImport.py").write_text("raise AssertionError('unexpected read')")
    moved, notes, names = lib.finish_linked_import(tmp, fresh, str(second), True, previous, current)
    assert original.deleted and not foreign.deleted and not incoming.deleted, notes
    assert parent.children == [left, fresh, right] and not fresh.visible()
    assert nodes.registered(fresh)["batch"] == current["id"]
    assert nodes.registered(fresh)["project"] == current["project"]

    previous = lib.sculpt_snapshot()
    failed = Node("Hull", root)
    failed.rename = lambda name: (_ for _ in ()).throw(RuntimeError("rename failed"))
    nodes.finish([failed], previous, current, replace=True)
    assert fresh.name() == "Hull" and not fresh.deleted and not fresh.visible()
    assert parent.children == [left, fresh, right]
    failed.remove()
    # Some host methods can return normally without changing anything.
    previous = lib.sculpt_snapshot()
    silent = Node("Hull", root)
    remove = fresh.remove
    fresh.remove = lambda: None
    notes = nodes.finish([silent], previous, current, replace=True)
    fresh.remove = remove
    assert any("not removed" in note for note in notes), notes
    assert parent.children == [left, fresh, right] and fresh.name() == "Hull"
    assert not fresh.visible() and silent.parent() == root and silent.visible()
    silent.remove()
    branch = Node("Artist child", fresh)
    previous = lib.sculpt_snapshot()
    duplicate = Node("Hull.001", root)
    nodes.finish([duplicate], previous, current, replace=True)
    assert not fresh.deleted and branch.parent() == fresh
    assert nodes.returned(lib.sculpt_snapshot(), [fresh.name(), duplicate.name()]) == ({}, {})
    prior = lib.sculpt_snapshot()
    separate = Node("Hull", root)
    notes = nodes.finish([separate], prior, current, replace=True)
    assert any("ambiguous" in note for note in notes)
    assert not duplicate.deleted and not fresh.deleted
    empty = Node("Hull", root, 0)
    nodes.finish([empty], prior, current, replace=True)
    assert not nodes.registered(empty)
    try:
        lib.finish_linked_import(tmp, fresh, str(second), True, prior, current)
        raise AssertionError("An existing node must be refused")
    except ValueError:
        pass
    _, multi = send(folder, ("Cube", "Cube.001", "Turret"))
    a, b, c = (Node(name, root) for name in ("Cube", "Cube.001", "Turret_copy000"))
    nodes.finish([a, b, c], prior, multi)
    assert [nodes.registered(n)["id"] for n in (a, b, c)] == [r["id"] for r in multi["objects"]]
    incoming = Node("old", root)
    nodes.finish([incoming], prior, {}, replace=True)
    assert not nodes.registered(incoming) and not fresh.deleted

print("LINKED REPLACEMENT REGRESSION PASSED")
