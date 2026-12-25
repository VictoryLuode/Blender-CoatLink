# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated Blender host fixture. Every case gets its own exchange and history."""
import os
from pathlib import Path
import shutil
import sys
import tempfile

import addon_utils
import bpy

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
temp = tempfile.TemporaryDirectory(prefix="coatlink-fixture-")
home = Path(temp.name)
os.environ["COATLINK_DOCS"] = str(home)
addon_utils.enable("coatlink", default_set=True, persistent=False)
from coatlink import applink, bridge, geometry, receipts, transfer, watcher

ctx = bpy.context
p = bridge.prefs()
assert p is not None
assert Path(bridge.__file__).resolve().parent.parent == REPO
applink._documents_bases = lambda: [str(home)]
applink.is_coat_running = lambda: False


def reset():
    global root, other, folder, signal, queue
    bridge.reset_session()
    root = home / receipts.identifier()
    other = root / "other"
    folder = root / applink.APP_FOLDER
    signal = folder / "export.txt"
    queue = root / "import.txt"
    folder.mkdir(parents=True)
    other.mkdir()
    applink.exchange_roots = lambda *args: [str(root), str(other)]
    applink.coat_state = lambda: {}
    p.exchange_folder = str(root)
    p.scope = "selected"
    p.mode = "vox"
    p.remesh = p.apply_modifiers = p.send_origin = p.import_at_cursor = False
    p.auto_voxel_size = p.replace_in_place = p.auto_pull = p.match_scale = True
    p.coat_scale, p.axis_mode, p.voxel_resolution = 1, "swap", "MEDIUM"
    p.strip_materials, p.shader_materials = False, True
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for scene in list(bpy.data.scenes):
        if scene != ctx.scene:
            bpy.data.scenes.remove(scene)
    ctx.view_layer.update()


def select(*objects):
    for obj in ctx.selected_objects:
        obj.select_set(False)
    for obj in objects:
        obj.select_set(True)
    ctx.view_layer.objects.active = objects[-1] if objects else None
    ctx.view_layer.update()


def cube(name="Part", location=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(location=location, calc_uvs=False)
    obj = ctx.object
    obj.name = name
    return obj


def send():
    path = Path(bridge.send(ctx))
    assert receipts.read_job(path)["version"] == receipts.fingerprint(path)
    return path


def pickup():
    lines = queue.read_text(encoding="utf-8").splitlines()
    src, dst = map(Path, lines[:2])
    assert receipts.parse_model(src)[0] == "send"
    assert receipts.parse_model(dst) == ("back", receipts.parse_model(src)[1])
    queue.unlink()
    (root / "import.py").unlink()
    return src, dst


def post(path, signal_file=None):
    receipts.write(signal_file or signal, str(path) + "\n")


def give_back(sent=None, change=None, receive=True):
    src, dst = pickup()
    if sent:
        assert sent == src
    if change:
        dst.write_text(change(src.read_text("utf-8")), encoding="utf-8")
    else:
        shutil.copyfile(src, dst)
    post(dst)
    if receive:
        pull()
    return dst


def pull():
    messages = bridge.pull(ctx)
    assert not bridge.STATE.get("last_error"), messages
    assert any(m.startswith("Pulled") for m in messages), messages
    return messages


def tri(name="Return", value=1):
    return "o %s\nv 0 0 0\nv %s 0 0\nv 0 1 0\nf 1 2 3\n" % (name, value)


def finish():
    bridge.reset_session()
    addon_utils.disable("coatlink", default_set=True)
    temp.cleanup()
