# SPDX-License-Identifier: GPL-3.0-or-later
"""A real Blender process with isolated Exchange, including save/reopen boundaries."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import bpy, ctx, bridge, geometry, p
from coatlink import ui, watcher


def world(obj):
    ctx.view_layer.update()
    return [obj.matrix_world @ v.co for v in obj.data.vertices]


def equal(actual, expected, tol=2e-5):
    return len(actual) == len(expected) and all((x - y).length < tol for x, y in zip(actual, expected))


def moved(text):
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("v "):
            _, x, y, z, *_ = line.split()
            lines[i] = "v %s %s %s" % (float(x) + 0.25, y, z)
            break
    return "\n".join(lines) + "\n"


def added(prior):
    return [o for o in ctx.scene.objects if geometry.session_id(o) not in prior]


def ids():
    return {geometry.session_id(o) for o in ctx.scene.objects}


for case in ("unlink-before", "unlink-after", "replace-off", "edited", "transform",
             "name-reused", "copied", "scene", "shared", "keys", "weights", "evaluated",
             "hidden", "constrained", "uv-edit"):
    f.reset()
    obj = f.cube("Part", (7, 1, -3))
    obj.data.uv_layers.new(name="Original")
    if case == "shared":
        copy = bpy.data.objects.new("Instanced", obj.data)
        ctx.scene.collection.objects.link(copy)
    if case == "keys":
        obj.shape_key_add(name="Basis")
        obj.shape_key_add(name="Detail").data[0].co.x += 0.1
    if case == "weights":
        obj.vertex_groups.new(name="Pin").add([1, 3, 5], 0.7, "REPLACE")
    if case == "constrained":
        anchor = f.cube("Anchor", (2, -1, 5))
        obj.constraints.new("COPY_LOCATION").target = anchor
        p.send_origin = True
    if case == "evaluated":
        obj.modifiers.new("Subdivision", "SUBSURF").levels = 1
        p.apply_modifiers = True
    f.select(obj)
    sent = f.send()
    if case == "unlink-after":
        f.give_back(sent)
        assert geometry.backup_available(obj)
        f.post(Path(bridge.link_path(obj)))
        assert bpy.ops.coatlink.unlink() == {"FINISHED"}
        assert not geometry.read(obj)
    elif case == "unlink-before":
        assert bpy.ops.coatlink.unlink() == {"FINISHED"}
        assert not geometry.read(obj)
    elif case == "replace-off":
        p.replace_in_place = False
    elif case == "edited":
        obj.data.vertices[3].co.y += 0.5
    elif case == "uv-edit":
        obj.data.uv_layers.active.data[0].uv.x = 0.35
    elif case == "transform":
        obj.location.y += 100
    elif case == "name-reused":
        bpy.data.objects.remove(obj, do_unlink=True)
        obj = f.cube("Part")
    elif case == "copied":
        clone = obj.copy()
        clone.data = obj.data.copy()
        ctx.scene.collection.objects.link(clone)
    elif case == "hidden":
        obj.hide_set(True)
    elif case == "scene":
        other = bpy.data.scenes.new("Other")
        ctx.window.scene = other
    previous = obj.data
    old = world(obj)
    prior = ids()
    if case == "unlink-after":
        bridge.pull(ctx, force=True)
    elif case == "replace-off":
        with patch.object(geometry, "index", side_effect=AssertionError("unneeded target lookup")):
            f.give_back(sent, change=moved)
    else:
        f.give_back(sent, change=None if case == "constrained" else moved)
    assert obj.data == previous and equal(world(obj), old), case
    copies = added(prior)
    assert len(copies) == 1 and geometry.read(copies[0], geometry.RESULT), (case, bridge.STATE["result"])
    expected = obj if case in ("edited", "transform", "uv-edit") else None
    assert geometry.review_target(ctx, copies[0]) == expected, case
    if case == "constrained":
        assert equal(world(copies[0]), old), (world(copies[0]), old)
    if case == "evaluated":
        assert len(obj.data.vertices) == 8 and len(copies[0].data.vertices) == 26
        assert len(obj.modifiers) == 1 and not copies[0].modifiers
    if case == "weights":
        assert abs(obj.vertex_groups[0].weight(1) - 0.7) < 1e-6
    if case == "keys":
        assert len(obj.data.shape_keys.key_blocks) == 2
    if case == "unlink-after":
        assert not bridge.link_path(obj)
    print("PASS protected", case)

for origin in (False, True):
    f.reset()
    p.send_origin = origin
    parent = f.cube("Cube", (7, -3, 2))
    parent.rotation_euler = (0.15, 0.7, -0.3)
    parent.scale = (1.5, 2.0, 0.8)
    child = f.cube("Cube.001", (2.5, -1, 0.2))
    child.parent = parent
    child.rotation_euler.z = 0.28
    left, right = f.cube("左 手"), f.cube("左_手")
    right.scale = (-2, 1.75, 0.6)
    right.location = (4, 0, 0)
    models = [parent, left, right, child]
    for obj in models:
        for tag in ("One", "Two"):
            obj.data.uv_layers.new(name=tag)
        obj.data.uv_layers[1].data[0].uv = (0.1, 0.9)
    f.select(*models)
    before = [(o, world(o), o.matrix_world.copy(), o.name) for o in models]
    saved = geometry.selected(ctx)
    sent = f.send()
    assert geometry.selected(ctx) == saved
    spectator = f.cube("Spectator")
    saved = geometry.selected(ctx)
    f.give_back(sent)
    assert geometry.selected(ctx) == saved
    for obj, points, transform, name in before:
        assert obj.matrix_world == transform and obj.name == name and equal(world(obj), points), name
        assert geometry.backup_available(obj), (name, bridge.STATE["result"])
        assert list(obj.data.uv_layers.keys()) == ["One", "Two"]
        assert abs(obj.data.uv_layers[1].data[0].uv.y - 0.9) < 1e-5
    assert len(ctx.scene.objects) == 5 and child.parent == parent
    print("PASS batch with child, negative scale, numbered and Unicode names, origin", origin)

f.reset()
obj = f.cube(location=(4, 5, 6))
f.select(obj)
old = obj.data
prior = world(obj)
sent = f.send()
f.give_back(sent, change=moved)
updated = obj.data
assert updated != old and not equal(world(obj), prior)
assert bpy.ops.coatlink.restore() == {"FINISHED"}
assert obj.data == old and equal(world(obj), prior) and not bridge.link_path(obj)
assert bpy.ops.coatlink.restore() == {"FINISHED"} and obj.data == updated
f.give_back(f.send(), change=lambda _: f.tri("Part"))
assert obj.data == updated and bridge.STATE["review"]
copy = bpy.data.objects[bridge.STATE["review"][0]]
obj.name = "Renamed after return"
fake = f.cube("Part")
f.select(fake)
assert bpy.ops.coatlink.review() == {"FINISHED"}
assert geometry.review_pair(ctx) == (obj, copy) and fake not in ctx.selected_objects
assert obj.data == updated and bridge.STATE["review"]
# The suggested pair is only a selection. Reusing an ID revokes the suggestion.
duplicate = obj.copy()
duplicate.data = obj.data.copy()
ctx.scene.collection.objects.link(duplicate)
ctx.view_layer.update()
assert geometry.review_target(ctx, copy) is None
bpy.data.objects.remove(duplicate, do_unlink=True)
f.select(copy, obj)
assert geometry.review_pair(ctx) == (obj, copy)
# A target that changed between opening the confirmation and clicking Replace
# must not be substituted silently.
dialog = SimpleNamespace(_confirmed_pair=ui._pair_key((obj, copy)), report=lambda *_: None)
f.select(copy, fake)
assert ui.COATLINK_OT_apply_review.execute(dialog, ctx) == {"CANCELLED"}
assert not geometry.backup_available(fake) and bridge.STATE["review"]
f.select(copy, obj)
assert bpy.ops.coatlink.apply_review() == {"FINISHED"}
assert len(obj.data.vertices) == 3 and equal(world(obj), world(copy))
assert list(ctx.selected_objects) == [obj] and geometry.review_pair(ctx) is None
assert not bridge.STATE["review"]
assert bpy.ops.coatlink.restore() == {"FINISHED"} and obj.data == updated
print("PASS verified review selection, explicit apply, reversible backup and restore")

f.reset()
first, second = f.cube("Left"), f.cube("Right")
f.select(first, second)
sent = f.send()
first.location.x += 2
second.location.x -= 2
f.give_back(sent)
copies = bridge.review_copies(ctx.visible_objects)
assert len(copies) == 2 and bridge.STATE["summary"] == "2 to review"
f.select(*copies)
assert bpy.ops.coatlink.keep(expected=ui._review_ids(copies[:1])) == {"CANCELLED"}
assert len(bridge.review_copies(ctx.visible_objects)) == 2, "stale Keep must not dismiss new arrivals"
assert geometry.review_pair(ctx) is None, "a pending copy must not overwrite another pending copy"
f.select(copies[0])
assert bpy.ops.coatlink.review() == {"FINISHED"}
assert geometry.review_pair(ctx)[1] == copies[0]
assert bpy.ops.coatlink.keep() == {"FINISHED"}
assert bridge.review_copies(ctx.visible_objects) == [copies[1]]
assert list(ctx.selected_objects) == [copies[0]] and ctx.active_object == copies[0]
assert not geometry.review_target(ctx, copies[0])
target = geometry.review_target(ctx, copies[1])
assert target in (first, second)
f.select(target)
f.send()
assert geometry.review_target(ctx, copies[1]) is None, "a later batch must cancel the suggestion"
copies[1].hide_set(True)
ctx.view_layer.update()
assert bpy.ops.coatlink.keep() == {"CANCELLED"}
assert geometry.read(copies[1], geometry.RESULT)["review"]
print("PASS selected review, batch changes and hidden copies")

# Fail the second update after the first has been exchanged.
f.reset()
a, b = f.cube("A"), f.cube("B")
f.select(a, b)
old = a.data, b.data
f.give_back(f.send(), change=moved, receive=False)
prior = geometry.selected(ctx)
real = geometry.baseline


def fail_second(obj):
    if obj == b and b.data != old[1]:
        raise RuntimeError("simulated commit failure")
    return real(obj)


with patch.object(geometry, "baseline", fail_second):
    bridge.pull(ctx)
assert "simulated commit failure" in bridge.STATE.get("last_error", "")
assert (a.data, b.data) == old and not any(geometry.backup_available(o) for o in (a, b))
assert f.signal.exists() and len(ctx.scene.objects) == 2 and geometry.selected(ctx) == prior
f.pull()
assert not f.signal.exists() and a.data != old[0] and b.data != old[1]
print("PASS multi-object rollback and successful retry")

# Save before and after the send, reopen, then change the document path.
f.reset()
obj = f.cube()
file_a = str(f.home / "a.blend")
file_b = str(f.home / "b.blend")
bpy.ops.wm.save_as_mainfile(filepath=file_a)
sent = f.send()
bpy.ops.wm.save_as_mainfile(filepath=file_a)
bpy.ops.wm.open_mainfile(filepath=file_a)
ctx = bpy.context
obj = ctx.scene.objects["Part"]
f.give_back(sent, change=moved)
assert geometry.backup_available(obj) and len(ctx.scene.objects) == 1, bridge.STATE["result"]
f.select(obj)
sent = f.send()
bpy.ops.wm.save_as_mainfile(filepath=file_b)
before = world(obj)
f.give_back(sent, change=moved)
assert len(ctx.scene.objects) == 2 and equal(world(obj), before), bridge.STATE["result"]
print("PASS persistent links survive reopen, Save As requires review")
prior_review = bridge.STATE["review"][:]
assert len(prior_review) == 1
f.select(obj)
f.give_back(f.send(), change=moved)
assert bridge.STATE["review"] == prior_review, "a later success dropped an earlier conflict"
bpy.ops.wm.save_as_mainfile(filepath=file_b)
bpy.ops.wm.open_mainfile(filepath=file_b)
assert bridge.STATE["review"] == prior_review
copy = bpy.data.objects[prior_review[0]]
copy.name = "Renamed review"
watcher.stop()
watcher.start()
with patch.object(bridge, "advance_queue"), patch.object(bridge, "pull"), \
        patch.object(bridge, "refresh_reviews", wraps=bridge.refresh_reviews) as refresh:
    watcher.poll(force=True)
    watcher.poll(force=True)
    assert refresh.call_count == 1
    assert bridge.STATE["review"] == [copy.name]
assert bpy.ops.coatlink.review() == {"FINISHED"} and bpy.context.active_object == copy
assert bpy.ops.coatlink.keep() == {"FINISHED"} and not bridge.STATE["review"]
assert copy.name in bpy.context.scene.objects
print("PASS new review survives later success, reload and rename until explicitly dismissed")
f.finish()
print("GEOMETRY AND IDENTITY GUARDS PASSED")
