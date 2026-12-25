# SPDX-License-Identifier: GPL-3.0-or-later
"""Live round trip against a real, running 3D-Coat.

    tests/live_roundtrip.sh [timeout-seconds] [path/to/blender.exe] [--origin]

Sends a cube named BridgeTestCube through the installed add-on, waits for the installed
3D-Coat extension to confirm it, then waits for the return (in 3D-Coat, press
File > Export To > CoatLinkBridge) and pulls it.

Exit status: 0 = every check passed, 1 = the trip failed or timed out, 2 = not started
(3D-Coat is closed, the installed build is not this checkout, or the exchange is in use).

The exchange is the real one, so nothing already waiting in it is removed or replaced:
the run refuses to start instead.  Turn Auto receive off in any other open Blender, or
that session takes the return first.

With --origin the cube starts away from the origin and "Send to origin" is on.
"""

import importlib.util
import json
import os
import sys
import time

import bpy
from mathutils import Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: where the --origin run starts the cube: off the origin on all three axes, so a shift
#: that did nothing and a shift applied twice both show up in the report
HOME = (3.0, 2.0, 1.0)
SIZE = 2.0
#: voxelizing a cube moves its surface by a fraction of a voxel; a wrong unit is 100x
TOLERANCE = 0.05 * SIZE
PICKUP_SECONDS = 120


class NotStarted(Exception):
    """A precondition failed before anything was written."""


class Failed(Exception):
    """The trip itself did not work."""


def _arg(name, default=""):
    rest = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if name in rest and rest.index(name) + 1 < len(rest):
        return rest[rest.index(name) + 1]
    return default


def _box(points):
    """(centre, size) of a list of points, one value per axis."""
    low = [min(point[axis] for point in points) for axis in range(3)]
    high = [max(point[axis] for point in points) for axis in range(3)]
    return ([round((a + b) / 2.0, 4) for a, b in zip(low, high)],
            [round(b - a, 4) for a, b in zip(low, high)])


def _file_box(path):
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return _box([[float(part) for part in line.split()[1:4]]
                     for line in handle if line.startswith("v ")])


def _world_box(obj):
    bpy.context.view_layer.update()
    return _box([obj.matrix_world @ Vector(corner) for corner in obj.bound_box])


def _near(actual, wanted, tolerance):
    return all(abs(a - b) <= tolerance for a, b in zip(actual, wanted))


def _coat_build(receipts):
    """The ID the 3D-Coat half of this checkout reports once it is installed and loaded."""
    folder = os.path.join(REPO, "coat_side")
    spec = importlib.util.spec_from_file_location(
        "coatlink_install", os.path.join(folder, "CoatLinkInstall.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return receipts.build_id(folder, module.SCRIPT_FILES)


def _wait(seconds, check, pause=1.0):
    deadline = time.time() + seconds
    while True:
        value = check()
        if value or time.time() >= deadline:
            return value
        time.sleep(pause)


def preflight(step, exchange):
    bpy.ops.preferences.addon_enable(module="coatlink")
    import coatlink
    from coatlink import applink, receipts

    step("add-on version", ".".join(str(part) for part in coatlink.bl_info["version"]))
    loaded = receipts.build_id(os.path.dirname(coatlink.__file__))
    if loaded != receipts.build_id(os.path.join(REPO, "coatlink")):
        raise NotStarted("the installed Blender add-on (%s) is not this checkout" % loaded)
    if applink.is_coat_running() is False:
        raise NotStarted("3D-Coat is not running - start it, then run this again")
    state = applink.coat_state()
    if state.get("build") != _coat_build(receipts):
        raise NotStarted("the running 3D-Coat extension (%s) is not this checkout - install it, "
                         "restart 3D-Coat and press Detect in its panel" % state.get("build"))
    step("3D-Coat units", "%s x%s, swap Y/Z %s" % (
        state.get("scene_units"), state.get("scene_scale"), state.get("swap_yz")))

    exchange = exchange or applink.detect_exchange()
    if not os.path.isdir(exchange):
        raise NotStarted("no exchange folder: %s" % exchange)
    roots = applink.exchange_roots(exchange)
    busy = [applink.import_txt(exchange)] + applink.signal_files(roots)
    busy = [path for path in busy if os.path.isfile(path)]
    busy += receipts.pending(applink.app_folder(exchange))
    if busy:
        raise NotStarted("the exchange is in use, finish or move this first: " + ", ".join(busy))
    return exchange, roots


def trip(step, exchange, roots, timeout, origin):
    from coatlink import applink, bridge, receipts

    context = bpy.context
    prefs = context.preferences.addons["coatlink"].preferences
    prefs.exchange_folder = exchange
    prefs.mode = "vox"
    prefs.remesh = False
    prefs.auto_pull = False  # this script drives the pulls itself
    prefs.skip_dialogs = True
    prefs.apply_modifiers = False
    prefs.send_origin = origin

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    bpy.ops.mesh.primitive_cube_add(size=SIZE, calc_uvs=True, location=HOME if origin else (0, 0, 0))
    cube = context.active_object
    cube.name = "BridgeTestCube"
    home, size = _world_box(cube)
    step("cube ready", "centre %s, size %s" % (home, size))

    model = bridge.send(context)
    sent_at = time.time()
    version = bridge.STATE["target"]["version"]
    step("sent", bridge.status(context))
    centre, sent_size = _file_box(model)
    step("in the sent file", "centre %s, size %s" % (centre, sent_size))
    if origin and not _near(centre, (0, 0, 0), 1e-3):
        raise Failed("Send to origin did not put the model on the file's origin")
    job = applink.import_txt(exchange)
    if bridge.STATE["queued"]:
        raise Failed("the job was not published")
    with open(job, "r", encoding="utf-8", errors="replace") as handle:
        # the exact job file 3D-Coat is about to read: a failed trip needs it afterwards
        step("import.txt content", " ; ".join(handle.read().splitlines()))

    if not _wait(PICKUP_SECONDS, lambda: not os.path.isfile(job)):
        raise Failed("3D-Coat did not pick the job up within %d s" % PICKUP_SECONDS)
    receipt = _wait(PICKUP_SECONDS, lambda: receipts.received(model, "3dcoat", version))
    if not receipt:
        raise Failed("the job file is gone, but 3D-Coat left no receipt for it")
    step("3D-Coat confirmed", ", ".join(receipt["objects"]))

    step("waiting for the return",
         "up to %d s - in 3D-Coat press File > Export To > %s" % (timeout, applink.APP_FOLDER))

    def returned():
        for signal in applink.signal_files(roots):
            try:
                if os.path.getmtime(signal) >= sent_at - 1.0:
                    return signal
            except OSError:
                continue
        return ""

    signal = _wait(timeout, returned)
    if not signal:
        raise Failed("nothing came back within %d s" % timeout)
    step("return announced", ", ".join(map(os.path.basename, applink.read_export_paths(signal))))

    before = set(bpy.data.objects.keys())
    backup = cube.data.as_pointer()

    def pulled():
        for message in bridge.pull(context):
            step("pull", message)
        return bridge.STATE["last_pull"] >= sent_at

    if not _wait(60, pulled, pause=2.0):
        raise Failed("the return was announced but never imported")
    cube = bpy.data.objects.get("BridgeTestCube")
    if cube is None:
        raise Failed("the original object is gone")
    arrived = [bpy.data.objects[name] for name in bpy.data.objects.keys() if name not in before]
    if cube.data.as_pointer() != backup:
        arrived.append(cube)
    for note in bridge.STATE["result"]:
        step("result", note)
    if len(arrived) != 1:
        raise Failed("expected one returned object, got %d" % len(arrived))
    landed, landed_size = _world_box(arrived[0])
    step("returned object", "%s, centre %s, size %s" % (arrived[0].name, landed, landed_size))
    if not _near(landed_size, size, TOLERANCE):
        raise Failed("the size changed: %s -> %s" % (size, landed_size))
    if not _near(landed, home, TOLERANCE):
        raise Failed("the position changed: %s -> %s" % (home, landed))


def main():
    origin = "--origin" in sys.argv
    report = {"origin": origin, "steps": []}

    def step(name, value):
        report["steps"].append({"step": name, "value": str(value)})
        print("[live] %-24s %s" % (name + ":", value), flush=True)

    code = 1
    try:
        exchange, roots = preflight(step, _arg("--exchange"))
        report["exchange"] = exchange
        trip(step, exchange, roots, float(_arg("--timeout", "900")), origin)
        code = 0
        step("RESULT", "PASSED")
    except NotStarted as exc:
        code = 2
        step("RESULT", "NOT STARTED: %s" % exc)
    except Exception as exc:
        step("RESULT", "FAILED: %s" % (exc if isinstance(exc, Failed) else repr(exc)))
    report["exit"] = code
    path = _arg("--report")
    if path:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2)
    return code


sys.exit(main())
