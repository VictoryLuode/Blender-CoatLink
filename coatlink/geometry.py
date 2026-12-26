# SPDX-License-Identifier: GPL-3.0-or-later
"""Object identity, non-destructive export and reversible mesh updates."""

from array import array
from contextlib import contextmanager
import hashlib
import json
import math
import os
import re

import bpy
from mathutils import Matrix, Vector

from . import receipts

BINDING = "coatlink_binding"
SCENE = "coatlink_scene"
PROJECT = "coatlink_project"
BACKUP = "coatlink_previous"
RESULT = "coatlink_result"
EPOCH = receipts.identifier()
RESOLUTION = {"LOW": 32, "MEDIUM": 64, "HIGH": 128}
SCULPT_MODES = {"vox", "voxcombine", "prim"}


def read(obj, key=BINDING):
    try:
        data = json.loads(obj.get(key, ""))
        return data if isinstance(data, dict) else {}
    except (TypeError, ValueError):
        return {}


def session_id(item):
    return getattr(item, "session_uid", None) or item.as_pointer()


def document():
    path = bpy.data.filepath
    name = os.path.normcase(os.path.realpath(path)) if path else "unsaved:" + EPOCH
    return hashlib.sha256(os.fsencode(name)).hexdigest()


def bulk(items, attribute, size, kind="i"):
    values = array(kind, [0]) * (len(items) * size)
    if values:
        items.foreach_get(attribute, values)
    return values


def topology(mesh):
    digest = hashlib.blake2b(digest_size=16)
    digest.update(str((len(mesh.vertices), len(mesh.edges), len(mesh.polygons))).encode())
    digest.update(bulk(mesh.loops, "vertex_index", 1))
    digest.update(bulk(mesh.polygons, "loop_total", 1))
    if not mesh.polygons:
        digest.update(bulk(mesh.edges, "vertices", 2))
    return digest.hexdigest()


def baseline(obj):
    mesh = obj.data
    digest = hashlib.blake2b(digest_size=20)
    digest.update(topology(mesh).encode())
    digest.update(bulk(mesh.vertices, "co", 3, "f"))
    digest.update(bulk(mesh.polygons, "material_index", 1))
    for layer in mesh.uv_layers:
        digest.update(layer.name.encode())
        digest.update(bulk(layer.data, "uv", 2, "f"))
    digest.update(repr(tuple(tuple(row) for row in obj.matrix_world)).encode())
    digest.update(repr([(m.name, m.type, m.show_viewport) for m in obj.modifiers]).encode())
    digest.update(repr([m.name if m else None for m in mesh.materials]).encode())
    return digest.hexdigest()


def remeshing(p):
    return p.remesh and p.mode in SCULPT_MODES


def size_hint(obj, p):
    if not p.auto_voxel_size:
        return p.manual_voxel_size
    points = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    world_span = max(max(v[i] for v in points) - min(v[i] for v in points) for i in range(3))
    return world_span / RESOLUTION[p.voxel_resolution]


def _unique_alias(name, used):
    # OBJ turns whitespace into underscores. Do that once and remember the
    # exact wire name so "Arm A", "Arm_A" and "Arm.001" never share a target.
    base = re.sub(r"[\s#;]+", "_", name).strip() or "Mesh"
    alias = base
    number = 1
    while alias.casefold() in used:
        alias = "%s_CL%d" % (base, number)
        number += 1
    used.add(alias.casefold())
    return alias


def _new_id(obj, duplicates, scene, project):
    old = read(obj)
    value = old.get("id")
    if (receipts.valid_id(value) and value not in duplicates
            and old.get("document") == document() and old.get("scene") == scene
            and old.get("project") == project
            and (old.get("epoch") != EPOCH or old.get("runtime") == session_id(obj))):
        return value
    return receipts.identifier()


def index(context):
    """Called once per batch. Duplicate IDs (including copies in other scenes) are unsafe."""
    unique, duplicates = {}, set()
    for obj in bpy.data.objects:
        if obj.type != "MESH" or BINDING not in obj:
            continue
        item = read(obj)
        key = item.get("id")
        if not receipts.valid_id(key):
            continue
        if key in unique:
            duplicates.add(key)
        unique[key] = (obj, item)
    for key in duplicates:
        unique.pop(key, None)
    return unique, duplicates


def job(context, objects, active, p, scale, swap, units):
    scene = context.scene
    scene_id = scene.get(SCENE)
    if (not receipts.valid_id(scene_id)
            or sum(other.get(SCENE) == scene_id for other in bpy.data.scenes) != 1):
        scene_id = receipts.identifier()
    project = scene.get(PROJECT)
    if not receipts.valid_id(project):
        project = receipts.identifier()
    key = receipts.identifier()
    shift = active.matrix_world.translation.copy() if p.send_origin else Vector()
    _, duplicates = index(context)
    records, used = [], set()
    for obj in objects:
        if obj.library or obj.data.library or obj.override_library:
            raise RuntimeError("Make %s local before sending a linked mesh" % obj.name)
        points = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        diagonal = math.sqrt(sum((max(v[i] for v in points) - min(v[i] for v in points)) ** 2
                                 for i in range(3)))
        records.append({
            "name": obj.name, "alias": _unique_alias(obj.name, used),
            "id": _new_id(obj, duplicates, scene_id, project),
            "offset": list(shift), "diagonal": diagonal, "baseline": baseline(obj),
            "evaluated": bool(p.apply_modifiers and obj.modifiers),
            "remeshed": remeshing(p), "runtime": session_id(obj),
        })
    return {"direction": "to_coat", "id": key, "project": project, "scene": scene_id,
            "document": document(), "epoch": EPOCH, "objects": records,
            "scale": scale, "swap": swap, "units": units, "mode": p.mode,
            "skip": p.skip_dialogs, "at_origin": bool(p.send_origin)}


def bind(context, objects, job, path):
    scene = context.scene
    scene[SCENE], scene[PROJECT] = job["scene"], job["project"]
    for obj, row in zip(objects, job["objects"]):
        item = dict(row, batch=job["id"])
        for key in ("project", "scene", "document", "epoch", "scale", "swap", "units"):
            item[key] = job[key]
        obj[BINDING] = json.dumps(item)
        obj["coatlink_source_name"] = row["name"]
        obj["coatlink_file"] = path
        if job["at_origin"]:
            obj["coatlink_sent_offset"] = row["offset"]
        elif "coatlink_sent_offset" in obj:
            del obj["coatlink_sent_offset"]


def selected(context):
    active = context.view_layer.objects.active
    return (active.name if active else "", [o.name for o in context.selected_objects])


def restore_selection(context, saved):
    active, names = saved
    layer = context.view_layer
    for obj in list(context.selected_objects):
        obj.select_set(False)
    for name in names:
        obj = layer.objects.get(name)
        if obj is not None:
            obj.select_set(True)
    layer.objects.active = layer.objects.get(active) if active else None


@contextmanager
def export_copies(context, objects, job, p):
    """All UV, origin, transform and modifier changes happen on disposable copies."""
    saved = selected(context)
    meshes, copies = [], []
    try:
        for obj, row in zip(objects, job["objects"]):
            if p.apply_modifiers:
                deps = context.evaluated_depsgraph_get()
                mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(deps), depsgraph=deps,
                                                      preserve_all_data_layers=True)
            else:
                mesh = obj.data.copy()
            meshes.append(mesh)
            if not mesh.vertices:
                raise RuntimeError("Empty mesh: " + obj.name)
            copy = bpy.data.objects.new("CL_" + row["id"], mesh)
            copies.append(copy)
            context.scene.collection.objects.link(copy)
            matrix = Matrix.Translation(-Vector(row["offset"])) @ obj.matrix_world
            mesh.transform(matrix)
            if matrix.to_3x3().determinant() < 0:
                mesh.flip_normals()
            mesh.update()
            if row["remeshed"]:
                modifier = copy.modifiers.new("CoatLink Remesh", "REMESH")
                modifier.mode = "VOXEL"
                if p.auto_voxel_size:
                    coordinates = bulk(mesh.vertices, "co", 3, "f")
                    span = max(max(coordinates[i::3]) - min(coordinates[i::3]) for i in range(3))
                    voxel = span / RESOLUTION[p.voxel_resolution]
                else:
                    voxel = p.manual_voxel_size
                if not math.isfinite(voxel) or voxel <= 0:
                    raise RuntimeError("No usable remesh size for " + obj.name)
                modifier.voxel_size = voxel
                modifier.adaptivity = p.remesh_adaptivity
                row["voxel"] = voxel
            elif not mesh.uv_layers and job["mode"] in {"mv", "ppp", "ptex"}:
                mesh.uv_layers.new(name="UVMap", do_init=False)
        context.view_layer.update()
        yield copies
    finally:
        for obj in copies:
            bpy.data.objects.remove(obj, do_unlink=True)
        for mesh in meshes:
            if mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        restore_selection(context, saved)


def label_export(path, copies, job):
    names = {obj.name.encode(): row["alias"].encode() for obj, row in zip(copies, job["objects"])}
    seen = set()
    temporary = path + ".labels"
    try:
        with open(path, "rb") as src, open(temporary, "wb") as dst:
            for line in src:
                if line.startswith(b"o "):
                    raw = line[2:].strip()
                    if raw not in names or raw in seen:
                        raise ValueError("Unexpected object name in OBJ")
                    seen.add(raw)
                    line = b"o " + names[raw] + b"\n"
                dst.write(line)
        if len(seen) != len(names):
            raise ValueError("One or more objects were lost during export")
        os.replace(temporary, path)
    finally:
        receipts.discard(temporary)


def _current_target(context, obj, record):
    scene = context.scene
    return (record.get("project") == scene.get(PROJECT) and record.get("scene") == scene.get(SCENE)
            and record.get("document") == document() and context.view_layer.objects.get(obj.name) == obj
            and not any(other != scene and other.get(SCENE) == record.get("scene")
                        for other in bpy.data.scenes)
            and (record.get("epoch") != EPOCH or record.get("runtime") == session_id(obj)))


def candidate(context, target_index, owner):
    if not owner:
        return None, {}, "unverified source"
    pair = target_index.get(owner.get("id"))
    if not pair:
        return None, {}, "unlinked, missing or duplicate target"
    obj, record = pair
    if (not _current_target(context, obj, record)
            or any(owner.get(k) != record.get(k) for k in ("project", "scene", "batch", "scale", "swap"))):
        return None, {}, "another scene, file or transfer"
    if (obj.library or obj.override_library or obj.data.library or len(obj.users_scene) != 1
            or obj.data.users > 1 or not obj.visible_get()):
        return obj, record, "shared, hidden or read-only"
    if obj.data.shape_keys or obj.vertex_groups or obj.constraints or obj.animation_data:
        return obj, record, "shape keys, weights, constraints or animation"
    if record.get("evaluated") or record.get("remeshed"):
        return obj, record, "evaluated or remeshed export"
    try:
        obj.matrix_world.inverted()
    except ValueError:
        return obj, record, "non-invertible transform"
    if baseline(obj) != record.get("baseline"):
        return obj, record, "edited since export"
    return obj, record, ""


def in_local_space(target, source, record):
    # OBJ bakes world positions. Restore the exact shift before changing frames.
    offset = Vector(record.get("offset", (0, 0, 0)))
    return target.matrix_world.inverted() @ Matrix.Translation(offset) @ source.matrix_world


def prepare(target, source, record):
    """Only copy positions onto verified topology. Keep all other editable mesh data."""
    matrix = in_local_space(target, source, record)
    old, incoming = target.data, source.data
    flipped = matrix.to_3x3().determinant() < 0
    if flipped:
        incoming.flip_normals()
    if topology(old) != topology(incoming):
        if flipped:
            incoming.flip_normals()
        return None
    incoming.transform(matrix)
    coords = bulk(incoming.vertices, "co", 3, "f")
    if not all(map(math.isfinite, coords)):
        raise ValueError("invalid vertex coordinates")
    result = old.copy()
    result.vertices.foreach_set("co", coords)
    result.update()
    return result


def backup_available(obj):
    return obj is not None and isinstance(obj.get(BACKUP), bpy.types.Mesh)


def restore_previous(obj):
    if not backup_available(obj):
        raise RuntimeError("Select an object with a previous CoatLink mesh")
    current, previous = obj.data, obj[BACKUP]
    if obj.library or obj.override_library or obj.mode != "OBJECT":
        raise RuntimeError("Select an editable object in Object Mode")
    obj.data = previous
    # Make restore reversible, even when a user edited the current result.
    obj[BACKUP] = current
    if BINDING in obj:
        del obj[BINDING]  # restoring locally revokes automatic replacement
    return obj.name


def dismiss_review(obj):
    info = read(obj, RESULT)
    if info.get("review"):
        info["review"] = False
        obj[RESULT] = json.dumps(info)


def _reviewable(target, source):
    return (target != source and target.type == source.type == "MESH"
            and not read(target, RESULT).get("review") and bool(read(source, RESULT))
            and source.data != target.data and not target.library and not target.override_library
            and not target.data.library and not target.data.shape_keys and not target.vertex_groups
            and not target.modifiers and target.data.users == 1 and len(target.users_scene) == 1
            and not target.constraints and not target.animation_data and target.visible_get())


def review_target(context, source):
    """Suggest a selection only. Never infer an original from a name or a path."""
    info = read(source, RESULT)
    if (not info.get("review") or not info.get("matched") or context.mode != "OBJECT"
            or not receipts.valid_id(info.get("owner")) or not receipts.valid_id(info.get("batch"))):
        return None
    pair = index(context)[0].get(info["owner"])
    if not pair:
        return None
    target, record = pair
    if (record.get("batch") == info["batch"] and _current_target(context, target, record)
            and target in context.selectable_objects and _reviewable(target, source)):
        return target
    return None


def review_pair(context):
    """Require a user-selected return and a separate active target."""
    target = context.active_object
    selected = list(context.selected_objects)
    if target is None or len(selected) != 2 or target not in selected or context.mode != "OBJECT":
        return None
    source = next(obj for obj in selected if obj != target)
    if _reviewable(target, source):
        return target, source
    return None


def apply_review(context):
    pair = review_pair(context)
    if not pair:
        raise RuntimeError("Select a return and an editable target without rigging or modifiers")
    target, source = pair
    transform = target.matrix_world.inverted() @ source.matrix_world
    result = source.data.copy()
    old, previous = target.data, target.get(BACKUP)
    try:
        result.transform(transform)
        if transform.to_3x3().determinant() < 0:
            result.flip_normals()
        if not all(map(math.isfinite, bulk(result.vertices, "co", 3, "f"))):
            raise ValueError("Invalid vertex coordinates")
        if not result.materials:
            for material in old.materials:
                result.materials.append(material)
        result.update()
        target[BACKUP] = old
        target.data = result
    except Exception:
        target.data = old
        if previous is not None:
            target[BACKUP] = previous
        elif BACKUP in target:
            del target[BACKUP]
        discard_mesh(result)
        raise
    if isinstance(previous, bpy.types.Mesh):
        discard_mesh(previous)
    dismiss_review(source)
    return target


def discard_mesh(mesh):
    if mesh and not mesh.users and not mesh.library:
        bpy.data.meshes.remove(mesh)


class Changes:
    """Stage mesh swaps, then commit the batch or undo only our own edits."""

    def __init__(self):
        self.pending = []
        self.applied = []

    def stage(self, target, source, new_mesh, path):
        self.pending.append((target, source, new_mesh, path))

    def commit(self):
        for target, source, mesh, path in self.pending:
            previous = target.get(BACKUP)
            self.applied.append((target, target.data, previous, target.get(BINDING),
                                 target.get("coatlink_file")))
            target[BACKUP] = target.data
            target.data = mesh
            target["coatlink_file"] = path
            record = read(target)
            record["baseline"] = baseline(target)
            target[BINDING] = json.dumps(record)
        for _, source, _, _ in self.pending:
            unused = source.data
            bpy.data.objects.remove(source, do_unlink=True)
            discard_mesh(unused)
        for _, _, previous, _, _ in self.applied:
            if isinstance(previous, bpy.types.Mesh):
                discard_mesh(previous)

    def rollback(self):
        for target, old, previous, binding, path in reversed(self.applied):
            target.data = old
            for key, value in ((BACKUP, previous), (BINDING, binding), ("coatlink_file", path)):
                if value is not None:
                    target[key] = value
                elif key in target:
                    del target[key]
        for _, _, mesh, _ in self.pending:
            discard_mesh(mesh)
