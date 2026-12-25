"""Real Blender OBJ import: cursor placement never overwrites linked objects."""
import os
import pathlib
import sys
import tempfile

import bpy
import addon_utils
from mathutils import Vector

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
addon_utils.enable('coatlink', default_set=True, persistent=False)
from coatlink import applink, bridge

with tempfile.TemporaryDirectory(prefix='coatlink_cursor_') as tmp:
    applink._documents_bases = lambda: [tmp]
    applink.exchange_roots = lambda *args: [tmp]
    prefs = bridge.prefs(bpy.context)
    assert getattr(prefs, 'import_at_cursor', None) is False, 'cursor option must default off'
    prefs.axis_mode = 'swap'
    prefs.coat_scale = 1.0
    prefs.replace_in_place = True
    prefs.import_at_cursor = True
    prefs.shader_materials = False
    bpy.context.scene.cursor.location = (10, 20, 30)
    mesh = bpy.data.meshes.new('Hull')
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    original = bpy.data.objects.new('Hull', mesh)
    bpy.context.collection.objects.link(original)
    original[bridge.SOURCE_KEY] = 'Hull'
    original['coatlink_file'] = os.path.join(tmp, 'sent.obj')
    original.location = (-10, -20, -30)
    bpy.context.view_layer.update()
    original_matrix = original.matrix_world.copy()
    model = pathlib.Path(tmp) / 'back.obj'
    model.write_text('o Hull\nv 2 0 0\nv 4 0 0\nv 2 2 0\nf 1 2 3\n'
                     'o Turret\nv 8 0 0\nv 10 0 0\nv 8 2 0\nf 4 5 6\n')
    before = set(bpy.data.objects.keys())
    messages = bridge._import_and_link(bpy.context, str(model))
    arrived = [obj for obj in bpy.data.objects if obj.name not in before and obj.type == 'MESH']
    bpy.context.view_layer.update()
    assert len(arrived) == 2, messages
    assert original.matrix_world == original_matrix and len(original.data.vertices) == 3
    points = [obj.matrix_world @ Vector(corner) for obj in arrived for corner in obj.bound_box]
    centre = Vector([(min(p[i] for p in points) + max(p[i] for p in points)) / 2 for i in range(3)])
    assert (centre - bpy.context.scene.cursor.location).length < 1e-5, centre
    hull = next(obj for obj in arrived if obj.name.startswith('Hull'))
    turret = next(obj for obj in arrived if obj.name.startswith('Turret'))
    assert abs((turret.matrix_world @ turret.data.vertices[0].co).x
               - (hull.matrix_world @ hull.data.vertices[0].co).x - 6) < 1e-5
    assert any('at cursor' in message for message in messages), messages
    for obj in arrived:
        bpy.data.objects.remove(obj, do_unlink=True)
    prefs.import_at_cursor = False
    messages = bridge._import_and_link(bpy.context, str(model))
    assert bpy.data.objects.get('Hull') is original
    assert "unverified source" in messages[0] and len(bpy.data.objects) == len(before) + 2, messages
    assert original.matrix_world == original_matrix, messages
addon_utils.disable('coatlink', default_set=True)
print('IMPORT CURSOR REGRESSION PASSED')
