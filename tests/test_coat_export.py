# SPDX-License-Identifier: GPL-3.0-or-later
"""Import a real 3D-Coat export through the bridge.

    tests/test_coat_export.sh <model-file> [path/to/blender]

Copies a model freshly exported by 3D-Coat into a throwaway exchange root,
writes the matching export.txt the way 3D-Coat does, and checks that the bridge
pulls it, enables the right I/O add-on on demand and preserves existing meshes.

Use it to re-verify the return leg after a 3D-Coat update:

    tests/test_coat_export.sh "/path/to/model.fbx"
"""

import json
import os
import shutil
import sys

import bpy


def _arg(name, default=""):
    argv = sys.argv
    if "--" in argv:
        rest = argv[argv.index("--") + 1:]
        if name in rest and rest.index(name) + 1 < len(rest):
            return rest[rest.index(name) + 1]
    return default


MODEL = _arg("--model")
EXCHANGE = _arg("--exchange")
REPORT = _arg("--report")
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append({"name": name, "ok": bool(condition), "detail": str(detail)})
    print("%-4s %s%s" % ("PASS" if condition else "FAIL", name, "" if condition else "   <- %s" % detail))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def main():
    if not bpy.app.background or "--factory-startup" not in sys.argv or bpy.data.filepath:
        raise RuntimeError("Run using tests/test_coat_export.sh")
    os.makedirs(EXCHANGE, exist_ok=True)
    check("model file exists", os.path.isfile(MODEL), MODEL)

    bpy.ops.preferences.addon_enable(module="coatlink")
    from coatlink import applink, bridge, transfer, geometry, receipts

    applink.exchange_roots = lambda *args: [os.path.normpath(EXCHANGE)]
    prefs = bpy.context.preferences.addons["coatlink"].preferences
    prefs.exchange_folder = EXCHANGE
    prefs.auto_pull = False

    # Only loose geometry is supplied, so it must never be eligible for replacement.
    folder = applink.app_folder(EXCHANGE)
    os.makedirs(folder, exist_ok=True)
    landed = os.path.join(folder, "sample" + os.path.splitext(MODEL)[1])
    shutil.copy(MODEL, landed)
    write(os.path.join(folder, "export.txt"), landed + "\n")

    fmt = transfer.format_from_path(landed)
    check("3D-Coat's format is recognised", os.path.splitext(landed)[1].lower() == "." + fmt, fmt)
    check("its I/O add-on is enabled on demand", transfer.ensure_module(fmt), transfer.missing_reason(fmt))

    # A name match alone must not be a link.
    bpy.ops.mesh.primitive_cube_add(size=2)
    cube = bpy.context.active_object
    cube.name = "RoundTripTarget"
    before = geometry.baseline(cube)
    existing = {geometry.session_id(obj) for obj in bpy.data.objects}
    messages = bridge.pull(bpy.context)
    check("returns a model from 3D-Coat", any(m.startswith("Pulled") for m in messages), messages)
    check("signal consumed", not os.path.isfile(os.path.join(folder, "export.txt")))
    check("received the exact file", bool(receipts.received(landed, "blender")))
    check("unverified input leaves the existing mesh untouched",
          geometry.baseline(cube) == before and not bridge.link_path(cube))
    meshes = [obj for obj in bpy.data.objects if obj.type == "MESH"
              and geometry.session_id(obj) not in existing]
    check("every imported part is linked to this file for review",
          bool(meshes) and all(obj.get("coatlink_file") == os.path.normpath(landed)
                               and len(obj.data.vertices) and geometry.read(obj, geometry.RESULT)
                               for obj in meshes), [(obj.name, obj.get("coatlink_file")) for obj in meshes])
    print("     %d imported part(s), %d vertices" % (
        len(meshes), sum(len(obj.data.vertices) for obj in meshes)))
    bridge.reset_session()


try:
    main()
except Exception:
    import traceback
    traceback.print_exc()
    RESULTS.append({"name": "suite ran", "ok": False, "detail": str(sys.exc_info()[1])})

failed = [item for item in RESULTS if not item["ok"]]
print("\nRESULT: %d/%d checks passed" % (len(RESULTS) - len(failed), len(RESULTS)))
if REPORT:
    with open(REPORT, "w", encoding="utf-8") as handle:
        json.dump({"checks": RESULTS}, handle, indent=2)
sys.stdout.flush()
os._exit(1 if failed else 0)
