# SPDX-License-Identifier: GPL-3.0-or-later
"""Real OBJ export resolution, mesh retention and the large-scene additive path."""
from pathlib import Path
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import bridge, bpy, ctx, geometry, p, receipts


def vertices(path):
    groups = {}
    for line in path.read_bytes().splitlines():
        if line.startswith(b"o "):
            points = groups[line[2:].strip().decode()] = []
        if line.startswith(b"v "):
            points.append(tuple(float(x) for x in line.split()[1:4]))
    return groups


f.reset()
parts = []
for scale in (1, 4, 10, 100):
    obj = f.cube("Scale_%d" % scale)
    for vertex in obj.data.vertices:
        vertex.co /= scale
    obj.scale = (scale,) * 3
    parts.append(obj)
f.select(*parts)
p.remesh = True
sent = f.send()
f.pickup()
groups = vertices(sent)
assert set(groups) == {obj.name for obj in parts}
counts = [len(group) for group in groups.values()]
assert min(counts) > 1000 and max(counts) <= 1.01 * min(counts), counts
for group in groups.values():
    assert all(abs(max(values) - min(values) - 2.0) < 0.07 for values in zip(*group))
assert all(len(obj.data.vertices) == 8 and not obj.modifiers for obj in parts)
assert all(abs(row["voxel"] - 2 / 64) < 1e-7 for row in receipts.read_job(sent)["objects"])
print("STATS auto-remesh at unapplied scales 1/4/10/100, vertex counts", counts)

small = parts[0]
small.scale = (0.01,) * 3
f.select(small, parts[-1])
mixed = f.send()
f.pickup()
sizes = sorted(row["voxel"] for row in receipts.read_job(mixed)["objects"])
assert abs(sizes[1] / sizes[0] - 100) < 1e-4
counts = [len(group) for group in vertices(mixed).values()]
assert max(counts) <= 1.01 * min(counts), counts
print("STATS independent auto-remesh at 100:1 world size, vertex counts", counts)

f.select(small)
small.data.uv_layers.new(name="Base")
small.data.uv_layers.new(name="Detail")
for p.mode in ("uv", "retopo", "ref"):
    sent = f.send()
    f.pickup()
    row, = receipts.read_job(sent)["objects"]
    assert not row["remeshed"] and len(vertices(sent)[small.name]) == 8
    assert b"\nvt " in sent.read_bytes() and len(small.data.uv_layers) == 2
print("PASS new UV, retopo and reference keep topology despite the sculpt toggle")

f.reset()
target = f.cube()
start = len(bpy.data.meshes)
# Inputs here are final, synchronous fixtures. Slow/changing files are tested separately.
with patch.object(bridge, "settled", return_value=True):
    for i in range(30):
        f.give_back(f.send())
        assert len(bpy.data.meshes) == start + 1, (i, len(bpy.data.meshes), start)
        assert geometry.backup_available(target) and target[geometry.BACKUP] != target.data
print("STATS 30 updates retained one previous mesh and no new orphan meshes")

f.reset()
source = bpy.data.meshes.new("Background")
source.from_pydata([(0, 0, 0), (0, 1, 0), (1, 0, 0)], [], [(0, 1, 2)])
for n in range(3000):
    other = bpy.data.objects.new("Background %04d" % n, source)
    ctx.scene.collection.objects.link(other)
ctx.view_layer.update()
p.replace_in_place = False
path = f.folder / "bulk.obj"
path.write_text("".join(f.tri("Object_%03d" % i).replace("f 1 2 3", "f -3 -2 -1")
                        for i in range(100)), encoding="utf-8")
f.post(path)
with patch.object(geometry, "index", side_effect=AssertionError("additive import indexed sources")):
    started = time.perf_counter()
    f.pull()
    elapsed = time.perf_counter() - started
assert len(ctx.scene.objects) == 3100
print("STATS 100 additive meshes into 3000 objects in %.3f s (including settle)" % elapsed)
f.finish()
print("SCALE AND RETENTION TESTS PASSED")
