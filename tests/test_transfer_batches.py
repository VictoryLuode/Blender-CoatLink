# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for contention, atomic publication, slow disks and recovery."""
from pathlib import Path
import os
import shutil
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import bridge, receipts, applink, transfer, ctx, p, bpy

f.reset()
source = f.cube()
external = f.root / "import.py"
external.write_bytes(b"# another application")
f.queue.write_bytes(b"another application\n")
a, b = f.send(), f.send()
assert a != b and f.queue.read_bytes() == b"another application\n"
assert external.read_bytes() == b"# another application"
assert bridge.STATE["queued"] and len(receipts.pending(f.folder)) == 2
assert Path(bridge.advance_queue(ctx, take_over=True)) == a
backup, = f.folder.glob("paused-*")
assert (backup / "import.py").read_bytes() == b"# another application"
assert (backup / "import.txt").read_bytes() == b"another application\n"
f.post(b)
assert "Ignored outbound" in bridge.pull(ctx)[0] and not f.signal.exists()
assert len(ctx.scene.objects) == 1
src, first = f.pickup()
assert src == a and Path(bridge.advance_queue(ctx)) == b
shutil.copyfile(a, first)
f.post(first)
f.pull()
assert len(ctx.scene.objects) == 2 and not f.geometry.backup_available(source)
f.give_back(b)
assert f.geometry.backup_available(source) and len(ctx.scene.objects) == 2
print("PASS contention, explicit takeover, two sends and delayed first return")

f.reset()
source = f.cube()
model = f.folder / "legacy.obj"
model.write_text(f.tri())
f.post(model)
foreign = f.root / "outside.obj"
foreign.write_text(f.tri("Foreign"))
notification = f.other / "export.txt"
f.post(foreign, notification)
f.pull()
assert notification.exists() and not Path(str(foreign) + ".receipt.json").exists()
assert len(ctx.scene.objects) == 2 and len(source.data.vertices) == 8
notification.unlink()
old = model.stat()
model.write_text(f.tri(value=4))
os.utime(model, ns=(old.st_atime_ns, old.st_mtime_ns))
f.post(model)
f.pull()
assert len(ctx.scene.objects) == 3
assert max(v.co.x for o in ctx.scene.objects for v in o.data.vertices) == 4
mirror = f.other / "CoatLink" / model.name
mirror.parent.mkdir()
shutil.copy2(model, mirror)
f.post(mirror, notification)
bridge.pull(ctx)
assert len(ctx.scene.objects) == 3 and not notification.exists()
f.post(model)
second = f.folder / "second.obj"
second.write_text(f.tri("Other"))
f.post(second, notification)
f.pull()
assert len(ctx.scene.objects) == 4 and not f.signal.exists() and not notification.exists()
# Two distinct return batches with identical bytes remain distinct.
a, b = f.folder / "one.obj", f.folder / "two.obj"
for path, signal in ((a, f.signal), (b, notification)):
    path.write_text(f.tri())
    f.post(path, signal)
f.pull()
assert len(ctx.scene.objects) == 6
assert bridge.STATE["counts"] == (0, 2, 2), bridge.STATE["summary"]
assert bridge.STATE["panel_message"] == ""
with patch.object(bridge, "pull", side_effect=AssertionError("Refresh must be read-only")):
    assert bpy.ops.coatlink.refresh_status() == {"FINISHED"}
assert bridge.STATE["review"] and len(ctx.scene.objects) == 6
assert not f.signal.exists() and not notification.exists()
print("PASS foreign path, same-stat rewrite, duplicate mirror and two independent roots")

unavailable = f.folder / "incomplete.obj"
f.post(unavailable)
c = f.folder / "ready.obj"
c.write_text(f.tri("Available"))
f.post(c, notification)
f.pull()
assert "incomplete.obj" in bridge.status() and bridge.STATE["panel_message"] is None
assert f.signal.exists() and not notification.exists() and "Available" in ctx.scene.objects
print("PASS a later successful return does not hide a warning in the same poll")

f.reset()
a, b = f.folder / "a.obj", f.folder / "b.obj"
a.write_text(f.tri("First"))
b.write_text(f.tri("Second"))
f.post(a)
real = receipts.acknowledge


def racing_write(*args, **kwargs):
    f.post(b)
    return real(*args, **kwargs)


with patch.object(receipts, "acknowledge", racing_write):
    f.pull()
assert f.signal.read_text().strip() == str(b)
f.pull()
assert set(ctx.scene.objects.keys()) == {"First", "Second"}
b.unlink()
assert bpy.ops.coatlink.pull(force=True) == {"FINISHED"}
assert len(ctx.scene.objects) == 3 and "Second.001" in ctx.scene.objects
assert "Re-read" in bridge.status()
print("PASS replacement notification survived consumption, replay works after file removal")

f.reset()
a = f.folder / "a.obj"
a.write_text(f.tri())
f.post(a)
with patch.object(receipts, "acknowledge", side_effect=PermissionError("read-only")):
    messages = f.pull()
    assert "receipt pending" in messages[0] and f.signal.exists()
    bridge.pull(ctx)
assert len(ctx.scene.objects) == 1
bridge.reset_session()
messages = bridge.pull(ctx)
assert not f.signal.exists() and len(ctx.scene.objects) == 1, messages
assert receipts.received(a, "blender") and "confirmed" in messages[0]
print("PASS receipt failure is retried after a restart without duplicating a model")

f.reset()
a = f.folder / "slow.obj"
a.write_text(f.tri())
f.post(a)
# Simulate the first chunk being a valid, incomplete mesh for several timer ticks.
with patch.object(transfer, "import_model", wraps=transfer.import_model) as importer:
    for i in range(7):
        bridge.pull(ctx, background=True)
        assert f.signal.exists() and importer.call_count == 0
        with a.open("a") as stream:
            stream.write("# writing %d\n" % i)
    with a.open("a") as stream:
        stream.write("v 1 1 0\nf 2 4 3\n")
    end = time.monotonic() + 10
    while f.signal.exists() and time.monotonic() < end:
        bridge.pull(ctx, background=True)
        time.sleep(0.015)
    assert not f.signal.exists() and importer.call_count == 1
assert len(ctx.scene.objects) == 1 and len(ctx.scene.objects[0].data.vertices) == 4
print("PASS slow write spanning multiple poll cycles")

f.reset()
a = f.folder / "change.obj"
a.write_text(f.tri())
f.post(a)
real_import = transfer.import_model


def changed_during_import(*args, **kwargs):
    result = real_import(*args, **kwargs)
    a.write_text(f.tri(value=42))
    return result


with patch.object(transfer, "import_model", changed_during_import):
    messages = bridge.pull(ctx)
assert not ctx.scene.objects and f.signal.exists(), messages
f.pull()
assert len(ctx.scene.objects) == 1 and max(v.co.x for v in ctx.scene.objects[0].data.vertices) == 42
print("PASS changed source aborts staged import without leaving partial geometry")

f.reset()
a = f.folder / "broken.obj"
a.write_text(f.tri())
f.post(a)
with patch.object(transfer, "import_model", side_effect=ValueError("Simulated format error")) as imp:
    try:
        status = bpy.ops.coatlink.pull()
    except RuntimeError as exc:
        assert "Simulated format error" in str(exc)
    else:
        assert status == {"CANCELLED"}
    assert f.signal.exists() and not ctx.scene.objects
    for i in range(4):
        bridge.pull(ctx, background=True)
    assert imp.call_count == 1
f.pull()
assert len(ctx.scene.objects) == 1
f.finish()
print("TRANSFER BATCH AND RECOVERY TESTS PASSED")
