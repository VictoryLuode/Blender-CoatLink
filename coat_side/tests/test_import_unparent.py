# SPDX-License-Identifier: GPL-3.0-or-later
"""Execute the real AppLink shim twice with a stand-in host and an isolated job."""
import importlib.util
import tempfile
from pathlib import Path
from fake_coat import build_environment
from transfer_fixture import Node, send, receipts


class Volume:
    def __init__(self, voxel=False, effective=True):
        self.voxel, self.effective, self.calls = voxel, effective, 0

    def getPolycount(self):
        return 3

    def isVoxelized(self):
        return self.voxel

    def toVoxels(self):
        self.calls += 1
        self.voxel = self.effective


with tempfile.TemporaryDirectory() as tmp:
    coat, _ = build_environment(tmp)
    import CoatLinkLib as lib
    root = Node("Root")
    coat.Scene.sculptRoot = lambda: root
    shared = Path(tmp) / "Documents" / "AppLinks" / "3D-Coat" / "Exchange"
    folder = shared / lib.APP_FOLDER
    folder.mkdir(parents=True)
    model, job = send(folder, ("Hull", "Turret"))
    original = Node("bridge", root, 0)
    child = Node("User", original)
    untouched = Volume()
    child.Volume = lambda: untouched
    group = Node(model.stem, root, 0)
    a, b = Node("Hull", group), Node("Turret", group)
    surface, voxel = Volume(), Volume(True)
    a.Volume, b.Volume = lambda: surface, lambda: voxel
    helper = shared / "CoatLink_AfterImport.py"
    source = (Path(__file__).resolve().parents[2] / "coatlink" / "after_import.py").read_text("utf8")
    assert source.count("VOXELIZE = False") == 1
    helper.write_text(source.replace("VOXELIZE = False", "VOXELIZE = True").replace(
        'MODEL_STEM = "bridge"', "MODEL_STEM = " + repr(model.stem)), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("test_helper", helper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    marker = shared / "import.py.ran"
    shim = module.import_shim_source(str(helper), str(marker))
    assert repr(str(helper)) in shim
    code = compile(shim, "import.py", "exec")
    # Two plausible targets must prevent all automatic edits.
    duplicate = Node(model.stem, root, 0)
    exec(code, {})
    assert "no nodes moved" in Path(lib.log_path()).read_text("utf8")
    assert not surface.calls and not group.deleted and not duplicate.deleted
    assert not receipts.received(model, "3dcoat")
    duplicate.remove()
    exec(code, {})
    assert "after-import ran: 2 moved" in Path(lib.log_path()).read_text("utf8")
    assert marker.is_file() and Path(str(helper) + ".ran").is_file()
    assert group.deleted and a.parent() == b.parent() == root
    assert surface.voxel and surface.calls == 1 and not voxel.calls
    assert not original.deleted and child.parent() == original and not untouched.calls
    assert receipts.received(model, "3dcoat")["objects"] == ["Hull", "Turret"]
    assert lib.nodes.registered(a)["id"] == job["objects"][0]["id"]
    # Re-running must not target another branch, even if it now has the same stem.
    after = Node(model.stem, root, 0)
    y = Node("Hull", after)
    z = Node("Turret", after)
    exec(code, {})
    assert not after.deleted and y.parent() == after and z.parent() == after
    assert surface.calls == 1 and not untouched.calls
    module.MODEL_STEM = "bridge"
    assert module.main() == 0 and not original.deleted and not untouched.calls

    # Manual imports are identified from the host's returned handle.
    previous = lib.sculpt_snapshot()
    manual = Node("bridge", root, 0)
    volume = Node("Volume1", manual)
    moved, notes, names = lib.finish_linked_import(shared, volume, "bridge.obj", previous=previous)
    assert moved == ["Volume1"] and names == ["Volume1"] and manual.deleted
    assert not original.deleted and child.parent() == original
    flat = Node("Flat", original)
    assert not lib.finish_linked_import(shared, flat, "bridge.obj", previous=previous)[0]
    assert flat.parent() == original
    heavy = Node("bridge", root, 8)
    assert lib.flatten_imported_group(heavy) == [] and not heavy.deleted

    # A host unable to report the wrapper's face count cannot prove it is disposable.
    unknown_path, _ = send(folder)
    unknown = Node(unknown_path.stem, root, 0)
    unknown.Volume = lambda: None
    protected = Node("Hull", unknown)
    assert lib.finish_automatic(str(unknown_path)) == 0
    assert lib.flatten_imported_group(unknown) == []
    assert protected.parent() == unknown and not unknown.deleted
    assert not receipts.received(unknown_path, "3dcoat")

print("APPLink IMPORT CALLBACK, DUPLICATE AND VOXEL CHECKS PASSED")
