# SPDX-License-Identifier: GPL-3.0-or-later
"""Two extension implementations, a real Blender importer and a simulated Sculpt Tree.

Only the native 3D-Coat mesh import/export is substituted. For native host
acceptance, run live_roundtrip.sh on an idle installation.
"""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import ctx, bridge, geometry, p, receipts

sys.path.insert(0, str(f.REPO / "coat_side" / "tests"))
from fake_coat import build_environment, make_exchange_tree
from transfer_fixture import Node

make_exchange_tree(str(f.home))
coat, cmd = build_environment(str(f.home))
import CoatLinkLib as peer

peer.primary_root = lambda: str(f.root)
peer.exchange_roots = lambda: [str(f.root)]
tree = Node("Root", faces=0)
coat.Scene.sculptRoot = lambda: tree


def load_obj(path):
    wrapper = Node(Path(path).stem, tree, faces=0)
    for row in receipts.read_job(path)["objects"]:
        Node(row["alias"], wrapper)
    return wrapper.child(0)


def joined_obj(*paths):
    """Apply a small sculpt change to vertex 0 of each object, in model units."""
    rows, count = [], 0
    for path in paths:
        first = count
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("o "):
                rows.append(line)
            elif line.startswith("v "):
                _, x, y, z, *_ = line.split()
                dx = 0.125 * receipts.read_job(path)["scale"] if count == first else 0
                rows.append("v %s %s %s" % (float(x) + dx, y, z))
                count += 1
            elif line.startswith("f "):
                rows.append("f " + " ".join(str(first + int(i.split("/")[0]))
                                              for i in line.split()[1:]))
    return "\n".join(rows) + "\n"


def send_back(*sent):
    coat.direct_export = lambda path: Path(path).write_text(joined_obj(*sent), encoding="utf-8")
    # Match an actual user choice in the already open panel.
    panel.SendScope = peer.SEND_SCOPES.index("scene")
    panel.SendToBlender()
    assert peer.send_scope() == "scene" and "visible objects" in panel.status
    assert f.signal.exists(), panel.status
    return Path(f.signal.read_text("utf-8").strip())


def expected(obj):
    ctx.view_layer.update()
    result = [obj.matrix_world @ v.co for v in obj.data.vertices]
    result[0].x += 0.125
    return result


def verify(obj, points):
    ctx.view_layer.update()
    assert geometry.backup_available(obj), (obj.name, bridge.STATE["result"])
    actual = [obj.matrix_world @ v.co for v in obj.data.vertices]
    assert len(points) == len(actual)
    assert all((a - b).length < 0.0001 for a, b in zip(actual, points)), (obj.name, actual, points)


f.reset()
coat.Scene.importMesh = load_obj
panel = peer.CoatLinkPanel()
left = f.cube("左 手", (2, -1, 1))
left.scale = (0.5, 0.75, 1.5)
left_points = expected(left)
one = f.send()
panel.PullFromBlender()
assert not f.queue.exists() and not (f.root / "import.py").exists(), panel.status
assert receipts.received(one, "3dcoat")
assert tree.childCount() == 1 and peer.nodes.registered(tree.child(0))
model = send_back(one)
f.pull()
assert receipts.received(model, "blender")
verify(left, left_points)
print("PASS new manual import and panel return share source, receipt and vertex changes")

right = f.cube("Hand.001", (-2, 4, 3))
right.scale = (0.375, 0.625, 1.25)
right_points = expected(right)
p.coat_scale, p.axis_mode = 100, "normal"
two = f.send()
load_obj(two)
shim = (f.root / "import.py").read_text(encoding="utf-8")
exec(shim, {})
exec(shim, {})
assert receipts.received(two, "3dcoat")
assert tree.childCount() == 2
f.pickup()
print("PASS new generated AppLink callback is batch-specific and idempotent")

p.coat_scale, p.axis_mode = 4, "swap"
combined = send_back(one, two)
data = receipts.load(receipts.manifest(combined))
assert len(data["owners"]) == 2, data["owners"]
assert "scale" not in data["settings"] and "swap" not in data["settings"]
f.pull()
verify(left, left_points)
verify(right, right_points)
assert len(ctx.scene.objects) == 2 and receipts.received(combined, "blender")
print("PASS new scene return preserves independent scale and axes from both transfers")
f.finish()
print("CROSS-EXTENSION RECORD TESTS PASSED")
