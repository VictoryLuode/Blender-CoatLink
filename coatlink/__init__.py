# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - a small, predictable Blender <-> 3D-Coat model bridge.
# Copyright (C) 2026  VictoryLuode

bl_info = {
    "name": "CoatLink",
    "author": "VictoryLuode",
    "version": (0, 2, 3),
    "blender": (4, 2, 0),
    "location": "Top Bar > CoatLink",
    "description": "Minimal two-way model bridge between Blender and 3D-Coat (AppLink protocol)",
    "category": "Import-Export",
    "doc_url": "https://3dcoat.com/documentation/manual/getting-started/app-links/blender-applink/",
}

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from . import transfer, ui, watcher

MODE_ITEMS = [
    ("vox", "Sculpt Object", "Request sculpt import. Check the actual surface or voxel state in 3D-Coat"),
    ("autopo", "Auto-Retopology", "Drop the mesh into 3D-Coat for auto-retopology"),
    ("curv", "Curve Profile", "Use the mesh as a curve profile"),
    ("mv", "Microvertex Painting", "Paint the mesh in 3D-Coat (microvertex)"),
    ("alpha", "Pen Alpha", "Use the mesh as a pen alpha"),
    ("ppp", "Per-Pixel Painting", "Paint the mesh in 3D-Coat (per-pixel)"),
    ("ptex", "Ptex Painting", "Paint the mesh in 3D-Coat (Ptex)"),
    ("ref", "Reference Mesh", "Drop the mesh as a reference"),
    ("retopo", "Retopo Mesh", "Drop the mesh as a new retopo layer"),
    ("uv", "UV Mapping", "Unwrap the mesh in 3D-Coat"),
    ("voxcombine", "Voxel Merge", "Merge everything into one voxel volume"),
    ("prim", "Voxel Primitive", "Use the mesh as a merging primitive"),
]


# These controls are views of the saved flags. Older files and scripts can
# still set the flags directly, including both overrides at once.
DESTINATIONS = [
    ("UPDATE", "Replace in place", "Update safe matches and keep uncertain returns as review copies", 0),
    ("NEW", "New objects", "Add separate objects without changing existing meshes", 1),
    ("CURSOR", "Import at cursor", "Centre new objects together at the 3D cursor", 2),
]
MATERIAL_MODES = [
    ("SHADERS", "Shaders as materials", "Use 3D-Coat shader assignments when available", 0),
    ("FILE", "File materials", "Keep imported materials without converting shaders", 1),
    ("NONE", "Without materials", "Ignore incoming materials and shaders. Keep existing materials", 2),
]


def destination_index(p):
    return 2 if p.import_at_cursor else 0 if p.replace_in_place else 1


def set_destination(p, index):
    p.import_at_cursor = index == 2
    if index != 2:
        p.replace_in_place = index == 0


def material_index(p):
    return 2 if p.strip_materials else 0 if p.shader_materials else 1


def set_material_mode(p, index):
    p.strip_materials = index == 2
    if index != 2:
        p.shader_materials = index == 0


class CoatLinkPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    exchange_folder: StringProperty(
        name="Exchange folder",
        description="Folder 3D-Coat watches for incoming models (Documents/AppLinks/3D-Coat/Exchange)",
        subtype="DIR_PATH",
    )
    mode: EnumProperty(
        name="Import as",
        description="How 3D-Coat should open the model",
        items=MODE_ITEMS,
        default="vox",
    )
    remesh: BoolProperty(
        name="Remesh on send",
        description="Remesh only the exported sculpt copy. UV, retopo and reference keep topology",
        default=False,
    )
    voxel_resolution: EnumProperty(
        name="Resolution",
        description="Approximate voxel count across the longest world dimension",
        items=[("LOW", "Low (32)", "32 voxels across"), ("MEDIUM", "Medium (64)", "64 voxels across"),
               ("HIGH", "High (128)", "128 voxels across")],
        default="MEDIUM",
    )
    # Older preferences encode automatic sizing as zero. Keep the RNA field
    # readable so both defaults can follow the user's original setting.
    remesh_voxel: FloatProperty(
        name="Voxel size",
        description="Voxel size for that remesh; 0 picks one from the object's size",
        default=0.0,
        min=0.0,
        subtype="DISTANCE",
    )
    auto_voxel_size: BoolProperty(
        name="Auto voxel size",
        description="Calculate the voxel size separately for each exported object",
        default=True,
    )
    manual_voxel_size: FloatProperty(
        name="Voxel size",
        description="Voxel size used when automatic sizing is off",
        default=0.1, min=0.000001, precision=4, subtype="DISTANCE",
    )
    remesh_adaptivity: FloatProperty(
        name="Adaptivity",
        description="Let the remesh drop polygons where the surface is flat (0 = off)",
        default=0.0,
        min=0.0,
        max=1.0,
        subtype="FACTOR",
    )
    scope: EnumProperty(
        name="Export range",
        description="What Export covers: the selected objects, or every visible object",
        items=[("selected", "Selected objects", "Export the selected objects"),
               ("scene", "Visible objects", "Export every visible object in the scene")],
        default="selected",
    )
    send_origin: BoolProperty(
        name="Send to origin",
        description="Land the model on 3D-Coat's world origin instead of where it sits here: "
                    "the active object's own origin becomes 0,0,0, and the rest of the "
                    "selection keeps its offset from it.  A model that comes back still "
                    "lands where it was sent from",
        default=False,
    )
    auto_pull: BoolProperty(
        name="Auto receive",
        description="Watch the exchange folder and take a returned model automatically",
        default=True,
    )
    skip_dialogs: BoolProperty(
        name="Skip dialogs",
        description="Let 3D-Coat import and export with its current settings instead of asking every time",
        default=True,
    )
    apply_modifiers: BoolProperty(
        name="Apply modifiers",
        description="Export evaluated meshes (modifiers applied)",
        default=False,
    )
    coat_scale: FloatProperty(
        name="3D-Coat scale",
        description="Multiply the model on the way to 3D-Coat.  0 = use the scene scale 3D-Coat reports",
        default=0.0,
        min=0.0,
    )
    axis_mode: EnumProperty(
        name="Axis",
        description="Axis convention for the model going out and coming back (OBJ carries no axis of its own, so this one rule covers both directions)",
        items=[
            ("auto", "Auto (match 3D-Coat)", "Follow 3D-Coat's own swap Y/Z setting"),
            ("normal", "Normal (Y up)", "Blender's own convention"),
            ("swap", "Swap Y/Z", "Z-up convention"),
        ],
        default="auto",
    )
    strip_materials: BoolProperty(
        name="Import without materials",
        description="Ignore incoming materials and shaders. Existing object materials are preserved",
        default=False,
    )
    replace_in_place: BoolProperty(
        name="Replace in place",
        description="A returned model takes the place of the object the send came from - "
                    "same name, same materials, same place in the outliner, new geometry.  "
                    "Off, it arrives as an object of its own and nothing already in the "
                    "scene is touched",
        default=True,
    )
    import_at_cursor: BoolProperty(
        name="Import at cursor",
        description="Import as new objects and move their combined bounding-box centre "
                    "to the 3D cursor, preserving their relative positions. Overrides "
                    "Replace in place without moving existing objects",
        default=False,
    )
    match_scale: BoolProperty(
        name="Match scale on pull",
        description="Use the unit conversion recorded for this transfer, preserving deliberate resizing",
        default=True,
    )
    shader_materials: BoolProperty(
        name="Shaders as materials",
        description="Give every returned object a material named after the 3D-Coat shader it "
                    "was sent with - one material per shader, so the shader-to-object "
                    "assignment does not have to be rebuilt by hand.  The values come from the "
                    "shader preset itself; the look cannot be copied, a sculpt shader is "
                    "3D-Coat's own display shading",
        default=True,
    )

    destination: EnumProperty(
        name="Destination", items=DESTINATIONS, get=destination_index, set=set_destination,
        options={"SKIP_SAVE"},
    )
    material_mode: EnumProperty(
        name="Materials", items=MATERIAL_MODES, get=material_index, set=set_material_mode,
        options={"SKIP_SAVE"},
    )

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "exchange_folder")
        layout.label(text="Other settings are in the top-bar CoatLink menu.", icon="INFO")


def migrate_voxel_preferences():
    addon = bpy.context.preferences.addons.get(__package__)
    if addon:
        p = addon.preferences
        if p.remesh_voxel > 0:
            if not p.is_property_set("auto_voxel_size"):
                p.auto_voxel_size = False
            if not p.is_property_set("manual_voxel_size"):
                p.manual_voxel_size = p.remesh_voxel
            p.property_unset("remesh_voxel")


def register():
    bpy.utils.register_class(CoatLinkPreferences)
    migrate_voxel_preferences()
    ui.register()
    bpy.types.Object.coatlink_file = StringProperty(
        name="CoatLink file",
        description="Model file this object is linked to, used to update it in place",
        default="",
    )
    bpy.types.Scene.coatlink_status = StringProperty(
        name="CoatLink status",
        default="Ready",
    )
    watcher.start()


def unregister():
    watcher.stop()
    del bpy.types.Object.coatlink_file
    del bpy.types.Scene.coatlink_status
    ui.unregister()
    bpy.utils.unregister_class(CoatLinkPreferences)
