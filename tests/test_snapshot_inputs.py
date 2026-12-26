# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate the staged OBJ and all inputs used to decide whether to replace."""
from pathlib import Path
import os
import shutil
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import bridge, geometry, receipts, transfer, ctx, bpy

f.reset()
model = f.folder / "legacy.obj"
library = f.folder / "Local values.mtl"
library.write_bytes(b"newmtl Local\nKd\t1 0 0\nmap_Kd unrelated.png\n")
model.write_bytes(b"\xef\xbb\xbf  mtllib\t../foreign.mtl\n\tmtllib\tLocal values.mtl\n"
                  b" o\tReturn object\nv 0 0 0\nv 1 0 0\nv 0 1 0\n usemtl\tLocal\nf 1 2 3\n")
staged = bridge.Snapshot(str(model), False)
geometry_only = Path(staged.path).read_bytes()
assert b"mtllib" not in geometry_only and b"usemtl" not in geometry_only, geometry_only
assert set(staged.labels.values()) == {"Return object"}
staged.close()
staged = bridge.Snapshot(str(model), True)
body = Path(staged.path).read_bytes()
assert b"foreign" not in body and body.count(b"mtllib") == 1, body
material = next(Path(staged.path).parent.glob("*.mtl")).read_bytes()
assert b"map_Kd" not in material and b"Kd 1 0 0" in material, material
assert staged.unchanged()
library.write_bytes(b"newmtl Local\nKd 0 0 1\n")
assert not staged.unchanged()
staged.close()
print("PASS new BOM, indented and tabbed OBJ directives obey material isolation")

f.reset()
obj = f.cube()
sent = f.send()
model = f.give_back(sent, receive=False)
record = Path(receipts.manifest(sent))
before = obj.data
real_import = transfer.import_model


def concurrent_edit(*args):
    value = real_import(*args)
    record.write_bytes(record.read_bytes() + b"\n")
    return value


with patch.object(transfer, "import_model", concurrent_edit):
    message = bridge.pull(ctx)
assert obj.data == before and len(ctx.scene.objects) == 1 and f.signal.exists(), message
assert not receipts.received(model, "blender")
f.pull()
assert geometry.backup_available(obj) and not f.signal.exists()
print("PASS new source record changed mid-import rolls back and retries cleanly")

# A return with a matching ID but inconsistent units must never update its target.
job = receipts.read_job(sent)
row = job["objects"][0]
owner = dict(id=row["id"], scene=job["scene"], project=job["project"],
             batch=job["id"], scale=10, swap=job["swap"])
key = receipts.identifier()
model = Path(receipts.model(str(f.folder), "return", key))
shutil.copyfile(sent, model)
info = dict(direction="to_blender", id=key, owners={row["alias"]: owner},
            settings={}, version=receipts.fingerprint(model))
receipts.write(receipts.manifest(model), info)
f.post(model)
before = obj.data
f.pull()
assert obj.data == before and len(ctx.scene.objects) == 2
assert geometry.read(bpy.data.objects[bridge.STATE["review"][0]], geometry.RESULT)["batch"] == job["id"]

# A mirror that got a fresh local timestamp still represents the same immutable return.
mirror = f.other / f.folder.name / model.name
mirror.parent.mkdir(exist_ok=True)
shutil.copyfile(model, mirror)
stamp = model.stat().st_mtime_ns + 5_000_000_000
os.utime(mirror, ns=(stamp, stamp))
receipts.write(receipts.manifest(mirror), info)
f.post(mirror)
bridge.pull(ctx)
assert not f.signal.exists() and len(ctx.scene.objects) == 2
print("PASS new incompatible units protect the source, re-timestamped mirror stays idempotent")
f.finish()
print("SNAPSHOT INPUT TESTS PASSED")
