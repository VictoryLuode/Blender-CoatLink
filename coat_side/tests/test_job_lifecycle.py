# SPDX-License-Identifier: GPL-3.0-or-later
"""Use the same object in multiple transfers and recover from a lost acknowledgement."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

from fake_coat import build_environment, make_exchange_tree
from transfer_fixture import Node, send, receipts
import CoatLinkNodes as nodes

with tempfile.TemporaryDirectory() as tmp:
    make_exchange_tree(tmp)
    coat, cmd = build_environment(tmp)
    import CoatLinkLib as lib
    root = Path(lib.primary_root())
    folder = Path(lib.ensure_folder(str(root)))
    tree = Node("Root", faces=0)
    coat.Scene.sculptRoot = lambda: tree
    panel = lib.CoatLinkPanel()
    assert lib._live_scene_status() == "unknown"
    coat.io = SimpleNamespace(currentSceneFilepath=lambda: "")
    coat.Scene.PaintObjectsCount = lambda: 0
    coat.Scene.curvesRoot = lambda: Node("Curves", faces=0)
    coat.Model = SimpleNamespace(fromRetopo=lambda: SimpleNamespace(vertsCount=lambda: 0, facesCount=lambda: 0))
    panel.Detect()
    assert lib.load_state()["coat"]["scene_check"] == "empty"
    coat.io.currentSceneFilepath = lambda: "artist.3b"
    assert lib._live_scene_status() == "open project"
    coat.io.currentSceneFilepath = lambda: ""
    coat.Scene.PaintObjectsCount = lambda: 1
    assert lib._live_scene_status() == "paint objects"
    coat.Scene.PaintObjectsCount = lambda: 0
    assert "scene_check" not in lib.coat_settings_info()
    path, before = send(folder)
    first = Node("Hull", tree)
    assert lib._live_scene_status() == "sculpt objects"
    nodes.finish([first], [tree], before)
    latest, current = send(folder, previous=before)
    second = Node("Hull", tree)
    nodes.finish([second], [tree, first], current)
    assert first.name() != second.name() and not first.deleted
    owners, settings = nodes.returned([first, second], [second.name()])
    assert owners.get(second.name(), {}).get("batch") == current["id"], owners
    clone = Node("Cloned", tree)
    clone.links[:] = second.links
    assert not nodes.returned([first, second, clone], [second.name()])[0]
    clone.remove()
    print("PASS a separate prior batch does not invalidate an unambiguous current source")

    trigger = root / "import.txt"
    trigger.write_text(str(latest) + "\n", encoding="utf8")
    called = []

    def import_model(path):
        called.append(path)
        return Node("Hull", tree)

    coat.Scene.importMesh = import_model
    with patch.object(receipts, "acknowledge", side_effect=PermissionError("in use")):
        panel.PullFromBlender()
        assert trigger.is_file() and "receipt" in panel.status
        panel.PullFromBlender()
        assert len(called) == 1 and "Imported, receipt" in panel.status, panel.status
    panel = lib.CoatLinkPanel()
    panel.PullFromBlender()
    assert len(called) == 1, "a receipt retry imported a duplicate"
    assert not trigger.exists() and receipts.received(latest, "3dcoat")
    print("PASS manual receipt retry confirms the same import without creating a second volume")

    another, third = send(folder)
    trigger.write_text(str(another) + "\n", encoding="utf8")
    coat.Scene.importMesh = lambda path: None
    panel.PullFromBlender()
    assert trigger.exists() and "failed" in panel.status and not receipts.received(another, "3dcoat")

    coat.Scene.importMesh = lambda path: Node("Detached")
    panel.PullFromBlender()
    assert "failed" in panel.status and trigger.exists() and not receipts.received(another, "3dcoat")

    def change_record(path):
        receipts.write(receipts.manifest(path), dict(third, project=receipts.identifier()))
        return Node("Hull", tree)

    coat.Scene.importMesh = change_record
    panel.PullFromBlender()
    assert "changed" in panel.status and trigger.exists() and not receipts.received(another, "3dcoat")
    assert not nodes.registered(tree.children[-1])
    receipts.write(receipts.manifest(another), third)

    def requeue(path):
        trigger.write_text(str(another) + "\n[new task]\n", encoding="utf8")
        return Node("Hull", tree)

    coat.Scene.importMesh = requeue
    panel.PullFromBlender()
    assert trigger.exists() and "[new task]" in trigger.read_text()
    print("PASS failed import and simultaneous new queue entry remain recoverable")

    multiple, job = send(folder, ("Wing", "Flap"))
    trigger.write_text(str(multiple) + "\n", encoding="utf8")
    volumes = []

    def multipart(path):
        group = Node("Imported", tree, faces=0)
        volumes.extend(Node(item["alias"], group) for item in job["objects"])
        return group

    coat.Scene.importMesh = multipart
    with patch.object(receipts, "acknowledge", side_effect=PermissionError("busy")):
        panel.PullFromBlender()
    assert len(volumes) == 2 and trigger.exists()
    flap = volumes[1]
    flap.remove()
    panel.PullFromBlender()
    assert "incomplete" in panel.status and not receipts.received(multiple, "3dcoat")
    assert trigger.exists() and len(volumes) == 2
    flap.up.children.append(flap)
    flap.deleted = False
    panel.PullFromBlender()
    assert len(volumes) == 2 and not trigger.exists()
    assert receipts.received(multiple, "3dcoat")["objects"] == ["Wing", "Flap"]
    print("PASS all volumes must still be present before a multi-part receipt can be restored")
print("3D-COAT JOB LIFECYCLE TESTS PASSED")
