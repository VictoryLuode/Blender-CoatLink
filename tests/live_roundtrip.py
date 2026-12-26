# SPDX-License-Identifier: GPL-3.0-or-later
"""Live round trip against a real, running 3D-Coat.

    tests/live_roundtrip.sh [timeout-seconds] [path/to/blender.exe] [--origin]

Sends a 100 × 62.5 × 37.5 cm box named BridgeTestCube through the installed add-on, waits for the installed
3D-Coat extension to confirm it, then waits for the return (in 3D-Coat, press
CoatLink > Export with the test volume selected) and pulls only that return.

Exit status: 0 = every check passed, 1 = the trip failed or timed out, 2 = not started
(3D-Coat is closed, the installed build is not this checkout, or the exchange is in use).

The exchange is the real one, so nothing already waiting in it is removed or replaced:
the run refuses to start instead.  Turn Auto receive off in any other open Blender, or
that session takes the return first.

With --origin the box starts away from the origin and "Send to origin" is on.
"""

import importlib.util
import json
import math
import os
import sys
import time

import bpy
from mathutils import Vector

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: where the --origin run starts the cube: off the origin on all three axes, so a shift
#: that did nothing and a shift applied twice both show up in the report
HOME = (3.0, 2.0, 1.0)
SIZE = (1.0, 0.625, 0.375)  # distinct dimensions catch swapped axes
TOLERANCE = 0.05 * max(SIZE)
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


def _coat_build(receipts, installed=None):
    """The ID the 3D-Coat half of this checkout reports once it is installed and loaded."""
    folder = os.path.join(REPO, "coat_side")
    spec = importlib.util.spec_from_file_location(
        "coatlink_install", os.path.join(folder, "CoatLinkInstall.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return receipts.build_id(installed or folder, module.SCRIPT_FILES)


def _wait(seconds, check, pause=1.0):
    deadline = time.monotonic() + seconds
    while True:
        value = check()
        left = deadline - time.monotonic()
        if value or left <= 0:
            return value
        time.sleep(min(pause, left))


def _check_host(applink, receipts, exchange, step):
    processes = applink.coat_processes()
    if not processes:
        raise NotStarted("no running 3D-Coat process could be confirmed")
    state = applink.coat_state()
    if len(processes) != 1 or state.get("pid") not in processes:
        raise NotStarted("use one 3D-Coat instance and press Detect in its panel")
    source = state.get("source")
    if not source or not os.path.isfile(source) or os.path.basename(source) != "CoatLinkLib.py":
        raise NotStarted("cannot verify the installed 3D-Coat script location")
    expected = _coat_build(receipts)
    try:
        installed = _coat_build(receipts, os.path.dirname(source))
    except OSError as exc:
        raise NotStarted("cannot read the installed 3D-Coat scripts") from exc
    if state.get("build") != expected or installed != expected:
        raise NotStarted("restart 3D-Coat with this checkout installed, then press Detect")
    step("3D-Coat build", "%s, PID %d, menu %s" % (expected, state["pid"], state.get("menu")))
    try:
        age = time.time() - float(state["reported_at"])
    except (KeyError, TypeError, ValueError):
        age = math.inf
    if not -1 <= age <= 120 or state.get("scene_check") != "empty":
        raise NotStarted("press Detect in a new empty 3D-Coat scene immediately before running "
                         "(scene check: %s)" % state.get("scene_check", "unavailable"))
    if not state.get("exchange") or (os.path.normcase(os.path.realpath(state["exchange"]))
                                    != os.path.normcase(os.path.realpath(exchange))):
        raise NotStarted("Blender and 3D-Coat have different exchange folders")
    from coatlink import bridge
    if (not bridge.units_factor(state)[0] or not isinstance(state.get("swap_yz"), bool)
            or not isinstance(state.get("scene_scale"), (float, int))
            or not math.isfinite(state["scene_scale"]) or state["scene_scale"] <= 0):
        raise NotStarted("3D-Coat did not confirm units and axes")
    step("3D-Coat units", "%s x%s, swap Y/Z %s" % (
        state["scene_units"], state["scene_scale"], state["swap_yz"]))


def _check_idle(applink, receipts, roots):
    busy = [path for path in applink.signal_files(roots) if os.path.lexists(path)]
    for root in roots:
        busy += [path for path in (applink.import_txt(root), applink.import_shim_path(root))
                 if os.path.lexists(path)]
        busy += receipts.pending(applink.app_folder(root))
    if busy:
        raise NotStarted("the exchange is in use, finish this first: " + ", ".join(busy))


def preflight(step, exchange):
    if (not bpy.app.background or "--factory-startup" not in sys.argv
            or bpy.data.filepath or bpy.data.is_dirty):
        raise NotStarted("run from live_roundtrip.sh with a clean background Blender")
    try:
        bpy.ops.preferences.addon_enable(module="coatlink")
        import coatlink
    except (ImportError, RuntimeError) as exc:
        raise NotStarted("the CoatLink add-on could not be enabled") from exc
    from coatlink import applink, receipts

    step("add-on version", ".".join(str(part) for part in coatlink.bl_info["version"]))
    loaded = receipts.build_id(os.path.dirname(coatlink.__file__))
    if loaded != receipts.build_id(os.path.join(REPO, "coatlink")):
        raise NotStarted("the installed Blender add-on (%s) is not this checkout" % loaded)
    step("Blender build", loaded)
    exchange = exchange or applink.detect_exchange()
    if not os.path.isdir(exchange):
        raise NotStarted("no exchange folder: %s" % exchange)
    roots = applink.exchange_roots(exchange)
    _check_host(applink, receipts, exchange, step)
    _check_idle(applink, receipts, roots)
    return exchange, roots


def trip(step, exchange, roots, timeout, origin):
    from coatlink import applink, bridge, receipts, geometry

    context = bpy.context
    prefs = context.preferences.addons["coatlink"].preferences
    prefs.exchange_folder = exchange
    prefs.mode = "vox"
    prefs.remesh = False
    prefs.auto_pull = False  # this script drives the pulls itself
    prefs.skip_dialogs = True
    prefs.apply_modifiers = False
    prefs.send_origin = origin

    prefs.scope = "selected"
    prefs.import_at_cursor = False
    prefs.match_scale = prefs.replace_in_place = True
    prefs.coat_scale, prefs.axis_mode = 0, "auto"
    bpy.ops.object.select_all(action="DESELECT")
    bpy.ops.mesh.primitive_cube_add(size=1, calc_uvs=True, location=HOME if origin else (0, 0, 0))
    cube = context.active_object
    cube.name = "BridgeTestCube"
    cube.scale = SIZE
    original = geometry.session_id(cube)
    home, size = _world_box(cube)
    step("test box ready", "centre %s, size %s" % (home, size))

    _check_idle(applink, receipts, roots)
    sent_at = time.time()
    model = bridge.send(context)
    record = receipts.read_job(model)
    if not record or len(record["objects"]) != 1:
        raise Failed("no unique outbound source")
    step("batch", record["id"])
    version = bridge.STATE["target"]["version"]
    step("sent", bridge.status(context))
    centre, sent_size = _file_box(model)
    step("in the sent file", "centre %s, size %s" % (centre, sent_size))
    if not _near(centre, (0, 0, 0), 1e-3):
        raise Failed("the exported box was not at the file origin")
    axes = (0, 1, 2) if record["swap"] else (0, 2, 1)
    expected_size = [size[i] * record["scale"] for i in axes]
    if not _near(sent_size, expected_size, max(record["scale"] * 1e-5, 1e-6)):
        raise Failed("the exported box has the wrong scale or axes")
    job = applink.import_txt(exchange)
    if bridge.STATE["queued"]:
        raise Failed("the job was not published")
    try:
        with open(job, "r", encoding="utf-8", errors="replace") as handle:
            step("import.txt content", " | ".join(handle.read().splitlines()))
    except FileNotFoundError:
        step("job", "already picked up")
    if not _wait(PICKUP_SECONDS, lambda: not os.path.isfile(job)):
        raise Failed("3D-Coat did not pick the job up within %d s" % PICKUP_SECONDS)
    receipt = _wait(PICKUP_SECONDS, lambda: receipts.received(model, "3dcoat", version))
    if not receipt:
        raise Failed("the job file is gone, but 3D-Coat left no receipt for it")
    step("3D-Coat confirmed", ", ".join(receipt["objects"]))

    step("waiting for the return",
         "up to %d s - select only the test volume and press CoatLink > Export" % timeout)

    before = set(bpy.data.objects.keys())
    backup = cube.data.as_pointer()

    def pulled():
        for message in bridge.pull(context, expected_job=record):
            step("pull", message)
        if bridge.STATE.get("last_error"):
            raise Failed(bridge.STATE["last_error"])
        snapshot = bridge.INBOX.last
        return (bridge.STATE["last_pull"] >= sent_at and snapshot and snapshot.matches_job(record)
                and receipts.received(snapshot.original, "blender", snapshot.version))
    if not _wait(timeout, pulled, pause=1.0):
        raise Failed("no confirmed return of the test batch within %d s" % timeout)
    step("return confirmed", os.path.basename(bridge.INBOX.last.original))
    cube = bpy.data.objects.get("BridgeTestCube")
    if cube is None or geometry.session_id(cube) != original:
        raise Failed("the original object is gone")
    arrived = [bpy.data.objects[name] for name in bpy.data.objects.keys() if name not in before]
    if cube.data.as_pointer() != backup:
        arrived.append(cube)
    for note in bridge.STATE["result"]:
        step("result", note)
    if len(arrived) != 1:
        raise Failed("expected one returned object, got %d" % len(arrived))
    incoming = arrived[0]
    if incoming != cube:
        info = geometry.read(incoming, geometry.RESULT)
        if info.get("owner") != record["objects"][0]["id"] or info.get("batch") != record["id"]:
            raise Failed("return does not belong to the test object and batch")
    elif not geometry.backup_available(cube) or geometry.read(cube).get("batch") != record["id"]:
        raise Failed("missing verified in-place update")
    landed, landed_size = _world_box(incoming)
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
        try:
            timeout = float(_arg("--timeout", "900"))
        except ValueError:
            timeout = 0
        if not math.isfinite(timeout) or timeout <= 0:
            raise NotStarted("timeout must be positive and finite")
        exchange, roots = preflight(step, _arg("--exchange"))
        report["exchange"] = exchange
        trip(step, exchange, roots, timeout, origin)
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


if __name__ == "__main__":
    sys.exit(main())
