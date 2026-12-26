# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - a small, predictable Blender <-> 3D-Coat model bridge.

"""One menu in the top bar.  Everything the bridge does lives inside it.

The button is drawn the same way other top-bar extras are (see the bundled
auto_reload extension): a popover panel registered for the TOPBAR space, hooked
into TOPBAR_HT_upper_bar and drawn only in the right-hand group.
"""

import os
import subprocess
import textwrap

import bpy

from . import applink, bridge, geometry, receipts

POPOVER_ID = "COATLINK_PT_menu"


def status_lines(message):
    """Fixed-height readout; Copy details preserves the complete text."""
    lines = textwrap.wrap(str(message), width=44) or [""]
    if len(lines) > 4:
        lines = lines[:4]
        lines[-1] = lines[-1][:41] + "..."
    return lines + [""] * (4 - len(lines))


class COATLINK_OT_send(bpy.types.Operator):
    bl_idname = "coatlink.send"
    bl_label = "Export to 3D-Coat"
    bl_description = "Export the selection (or all visible meshes) to the exchange folder and ask 3D-Coat to load it"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Switch to Object Mode to send models")
            return False
        p = bridge.prefs(context)
        if p is None:
            return False
        candidates = context.visible_objects if p.scope == "scene" else context.selected_objects
        if not any(o.type == "MESH" for o in candidates):
            cls.poll_message_set("Select a mesh or choose Visible objects")
            return False
        return True

    def execute(self, context):
        try:
            path = bridge.send(context)
        except Exception as exc:
            bridge._set_message("Export failed: %s" % exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, bridge.status(context))
        return {"FINISHED"}


class COATLINK_OT_pull(bpy.types.Operator):
    bl_idname = "coatlink.pull"
    bl_label = "Import from 3D-Coat"
    bl_description = "Receive models from 3D-Coat and keep uncertain matches as separate copies"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Switch to Object Mode to receive models")
            return False
        return True

    force: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        try:
            if self.force:
                self.report({"INFO"}, bridge.replay(context))
                return {"FINISHED"}
            messages = bridge.pull(context)
        except Exception as exc:
            bridge._set_message("Import failed: %s" % exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if bridge.STATE.get("last_error"):
            self.report({"ERROR"}, bridge.STATE["last_error"])
            return {"CANCELLED"}
        if not messages:
            bridge._set_message("No new model. Send from 3D-Coat first.")
            self.report({"INFO"}, "No new model. Send from 3D-Coat first.")
        for message in messages:
            self.report({"INFO"}, message)
        return {"FINISHED"}


class COATLINK_OT_detect(bpy.types.Operator):
    bl_idname = "coatlink.detect"
    bl_label = "Use detected folder"
    bl_description = "Find the 3D-Coat exchange folder and prepare the AppLink folder inside it"
    bl_options = {"REGISTER"}

    def execute(self, context):
        p = bridge.prefs(context)
        if p is None:
            self.report({"ERROR"}, "add-on preferences unavailable")
            return {"CANCELLED"}
        # Detecting is the first thing anyone runs, so it must report rather than raise:
        # creating the folder can fail (a read-only Documents, a folder held by a sync
        # client, a path over the Windows limit) and an uncaught error there is a traceback
        # in the middle of the setup.
        try:
            exchange = applink.detect_exchange(p.exchange_folder)
            p.exchange_folder = exchange
            folder = applink.ensure_app_folder(exchange)
            diagnostics = bridge.refresh_diagnostics(context, full=True)
            bridge._set_message(" | ".join(diagnostics[1:4]))
        except Exception as exc:
            bridge._set_message("Detect failed: %s" % exc)
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Exchange: %s" % exchange)
        self.report({"INFO"}, "AppLink target ready: %s" % folder)
        return {"FINISHED"}


class COATLINK_OT_open_folder(bpy.types.Operator):
    bl_idname = "coatlink.open_folder"
    bl_label = "Open exchange folder"
    bl_description = "Show the exchange folder in the file browser"
    bl_options = {"REGISTER"}

    def execute(self, context):
        p = bridge.prefs(context)
        exchange = applink.resolve_exchange(p.exchange_folder if p else "")
        if not os.path.isdir(exchange):
            self.report({"ERROR"}, "not found: %s" % exchange)
            return {"CANCELLED"}
        bpy.ops.wm.path_open(filepath=exchange)
        return {"FINISHED"}


class COATLINK_OT_launch(bpy.types.Operator):
    bl_idname = "coatlink.launch"
    bl_label = "Launch 3D-Coat"
    bl_description = "Start 3D-Coat so it picks up the queued import"
    bl_options = {"REGISTER"}

    def execute(self, context):
        exe = applink.find_coat_executable()
        if not exe:
            self.report({"ERROR"}, "3D-Coat executable not found")
            return {"CANCELLED"}
        try:
            if exe.endswith(".app"):
                subprocess.Popen(["/usr/bin/open", "-a", exe])
            else:
                subprocess.Popen([exe], cwd=os.path.dirname(exe))
        except OSError as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"}, "Launched %s" % exe)
        return {"FINISHED"}


class COATLINK_OT_unlink(bpy.types.Operator):
    bl_idname = "coatlink.unlink"
    bl_label = "Unlink selected"
    bl_description = "Stop tracking the selected objects, so a pulled model becomes a new object instead of replacing them"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        count = 0
        for obj in context.selected_objects:
            if bridge.link_path(obj) or geometry.BINDING in obj:
                bridge.clear_link(obj)
                count += 1
        bridge.refresh_reviews()
        self.report({"INFO"}, "Unlinked %d object(s)" % count)
        return {"FINISHED"}


class COATLINK_OT_copy_details(bpy.types.Operator):
    bl_idname = "coatlink.copy_details"
    bl_label = "Copy details"
    bl_description = "Copy diagnostics, hiding local paths by default"

    full: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    def execute(self, context):
        lines = ["CoatLink", bridge.status(context)] + bridge.detail_lines(context)
        context.window_manager.clipboard = ("\n".join(lines) if self.full
                                            else receipts.safe_details(lines))
        self.report({"INFO"}, "Full details copied (includes paths)" if self.full else "Details copied")
        return {"FINISHED"}


class COATLINK_OT_visible(bpy.types.Operator):
    bl_idname = "coatlink.visible"
    bl_label = "Use visible objects"
    bl_description = "Change export range to visible meshes without sending anything"

    def execute(self, context):
        bridge.prefs(context).scope = "scene"
        return {"FINISHED"}


class COATLINK_OT_take_over(bpy.types.Operator):
    bl_idname = "coatlink.take_over"
    bl_label = "Pause current job and publish next?"
    bl_description = "Move the occupied AppLink job and script to a paused folder before publishing"

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=410)

    def draw(self, context):
        self.layout.label(text="This can interrupt another application.", icon="ERROR")
        self.layout.label(text="The existing job and script will be saved in a paused folder.")

    def execute(self, context):
        try:
            path = bridge.advance_queue(context, take_over=True)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if not path:
            self.report({"WARNING"}, "No pending model to publish")
            return {"CANCELLED"}
        self.report({"INFO"}, "Published " + os.path.basename(path))
        return {"FINISHED"}


class COATLINK_OT_refresh_status(bpy.types.Operator):
    bl_idname = "coatlink.refresh_status"
    bl_label = "Refresh status"
    bl_description = "Refresh this open menu after automatic receipt, without importing again"

    def execute(self, context):
        bridge.refresh_reviews()
        bridge.refresh_diagnostics(context)
        return {"FINISHED"}


class COATLINK_OT_review(bpy.types.Operator):
    bl_idname = "coatlink.review"
    bl_label = "Review returned copies"
    bl_description = "Select the returned copies that were kept separate"
    bl_options = {"UNDO"}

    def execute(self, context):
        copies = bridge.review_copies(context.visible_objects)
        if not copies:
            self.report({"WARNING"}, "No review copies visible in this view layer")
            return {"CANCELLED"}
        for obj in context.selected_objects:
            obj.select_set(False)
        for obj in copies:
            obj.select_set(True)
        context.view_layer.objects.active = copies[0]
        return {"FINISHED"}


class COATLINK_OT_keep(bpy.types.Operator):
    bl_idname = "coatlink.keep"
    bl_label = "Keep as copies"
    bl_description = "Keep the visible return copies and dismiss their review"
    bl_options = {"UNDO"}

    def execute(self, context):
        copies = bridge.review_copies(context.visible_objects)
        for obj in copies:
            geometry.dismiss_review(obj)
        bridge.refresh_reviews()
        bridge.STATE["summary"] = ""
        bridge._set_message("%d returned copies kept" % len(copies))
        return {"FINISHED"}


class COATLINK_OT_apply_review(bpy.types.Operator):
    bl_idname = "coatlink.apply_review"
    bl_label = "Apply return to active mesh?"
    bl_description = "Select one return and an editable active target without modifiers, weights or shape keys"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return geometry.review_pair(context) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=430)

    def draw(self, context):
        pair = geometry.review_pair(context)
        if pair:
            target, source = pair
            self.layout.label(text="%s → %s" % (source.name, target.name), icon="ERROR")
            self.layout.label(text="%d → %d vertices. UVs and attributes may change." % (
                len(target.data.vertices), len(source.data.vertices)))
            self.layout.label(text="Keeps the return and the previous target mesh. Unlinks target.")

    def execute(self, context):
        try:
            target = geometry.apply_review(context)
            bridge.clear_link(target)
            bridge.refresh_reviews()
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        bridge.STATE["summary"] = ""
        bridge._set_message("Applied return to %s. Previous mesh available." % target.name)
        return {"FINISHED"}


class COATLINK_OT_restore(bpy.types.Operator):
    bl_idname = "coatlink.restore"
    bl_label = "Restore previous mesh"
    bl_description = "Swap the active object's mesh with its previous CoatLink version and unlink it"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and geometry.backup_available(context.active_object)

    def execute(self, context):
        try:
            name = geometry.restore_previous(context.active_object)
            bridge.clear_link(context.active_object)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        bridge.STATE["summary"] = ""
        bridge._set_message("Restored and unlinked " + name)
        return {"FINISHED"}


class COATLINK_PT_menu(bpy.types.Panel):
    """The whole bridge UI, opened from the top-bar button."""

    bl_idname = POPOVER_ID
    bl_label = "CoatLink"
    bl_space_type = "TOPBAR"
    bl_region_type = "HEADER"
    bl_ui_units_x = 22

    def draw(self, context):
        layout = self.layout
        p = bridge.prefs(context)
        if p is None:
            layout.label(text="Preferences unavailable", icon="ERROR")
            return

        # The two actions lead, so the panel opens on the thing the add-on is for.  The
        # four sections that follow are the same sections, in the same order, with the
        # same words as the 3D-Coat panel (which opens on its two buttons too) - drawn
        # as fold-out sections the way Blender's own popovers group things: a small
        # header carrying the title, and a body only drawn while the section is open.
        # All but Setup start open: folding is for putting a long tail away, never for
        # hiding something a first run needs.  Inside a section, same-kind switches
        # share a line and anything with longer text keeps a line to itself.
        candidates = context.visible_objects if p.scope == "scene" else context.selected_objects
        objects = [obj for obj in candidates if obj.type == "MESH"]
        row = layout.row(align=True)
        row.scale_y = 1.6
        send = row.row(align=True)
        send.enabled = bool(objects)
        send.operator("coatlink.send", text="Export", icon="EXPORT")
        row.operator("coatlink.pull", text="Import", icon="IMPORT")

        header, body = layout.panel("coatlink_send_options", default_closed=False)
        header.label(text="Export options")
        if body:
            column = body.column(align=True)
            column.prop(p, "scope", text="Export range")
            if not objects and p.scope == "selected":
                column.operator("coatlink.visible", text="Use visible objects", icon="HIDE_OFF")
            column.prop(p, "mode", text="Import as")
            column.prop(p, "send_origin", text="Send to origin")
            remesh = column.row(align=True)
            remesh.enabled = p.mode in geometry.SCULPT_MODES
            remesh.prop(p, "remesh", text="Remesh on send")
            settings = column.row(align=True)
            settings.enabled = geometry.remeshing(p)
            auto = settings.row(align=True)
            auto.ui_units_x = 3
            auto.prop(p, "auto_voxel_size", text="Auto")
            size = settings.row(align=True)
            size.active = not p.auto_voxel_size
            size.prop(p, "manual_voxel_size", text="Voxel size")
            settings.prop(p, "remesh_adaptivity", text="Adaptivity")
            if geometry.remeshing(p) and p.auto_voxel_size:
                column.prop(p, "voxel_resolution", text="Resolution")
            for line in bridge.preview(context, p, objects):
                column.label(text=line)

        header, body = layout.panel("coatlink_return", default_closed=False)
        header.label(text="Import options")
        if body:
            column = body.column(align=True)
            row = column.row(align=True)
            row.prop(p, "auto_pull", text="Auto receive")
            row.prop(p, "strip_materials", text="Without materials")
            # Two switches to a line: these two are what a return does to the scene, and
            # "Replace in place" is the one of them that can write over a model by name.
            row = column.row(align=True)
            replace = row.row(align=True)
            replace.active = not p.import_at_cursor
            replace.prop(p, "replace_in_place", text="Replace in place")
            shaders = row.row(align=True)
            shaders.enabled = not p.strip_materials
            shaders.prop(p, "shader_materials", text="Shaders as materials")
            column.prop(p, "import_at_cursor", text="Import at cursor")

        header, body = layout.panel("coatlink_setup", default_closed=True)
        header.label(text="Setup")
        if body:
            column = body.column(align=True)
            column.prop(p, "axis_mode", text="Axis")
            row = column.row(align=True)
            row.prop(p, "coat_scale", text="Export scale (0 = auto)")
            column.prop(p, "match_scale", text="Match scale on import")
            row = column.row(align=True)
            row.prop(p, "apply_modifiers", text="Modifiers")
            row.prop(p, "skip_dialogs", text="Skip dialogs")
            row = column.row(align=True)
            row.operator("coatlink.detect", text="Detect", icon="VIEWZOOM")
            row.operator("coatlink.open_folder", text="Open folder", icon="FILE_FOLDER")
            row = column.row(align=True)
            row.operator("coatlink.launch", text="Start 3D-Coat", icon="PLAY")
            replay = row.row(align=True)
            replay.enabled = bool(bridge.INBOX.last)
            replay.operator("coatlink.pull", text="Force re-read", icon="FILE_REFRESH").force = True
            if bridge.INBOX.last:
                last = bridge.INBOX.last
                column.label(text="Snapshot %s | %s" % (bridge._stamp(last.created), os.path.basename(last.original)[:22]))
            if bridge.STATE.get("queued"):
                column.operator("coatlink.take_over", text="Take over queue…", icon="ERROR")
            column.operator("coatlink.unlink", text="Unlink selected", icon="UNLINKED")

        # The readout stays open: this is where an error stays visible after the toast
        # has gone, so folding it away would fold away the failures too.
        header, body = layout.panel("coatlink_status", default_closed=False)
        header.label(text="Status")
        if body:
            column = body.column(align=True)
            message = bridge.STATE.get("panel_message")
            for line in status_lines(bridge.status(context) if message is None else message):
                if line:
                    column.label(text=line)
            last_scale = bridge.STATE.get("last_export_scale")
            if last_scale and message is None:
                for line in textwrap.wrap(last_scale, width=44):
                    column.label(text=line)
            if bridge.STATE.get("summary") and bridge.STATE["last_pull"] >= bridge.STATE["last_send"]:
                column.label(text=bridge.STATE["summary"])
                details = bridge.STATE.get("result", [])
                scales = list(dict.fromkeys(line for line in details if line.startswith(
                    ("Import scale ", "Applied units "))))
                for line in [s for s in details if s not in scales][:2]:
                    for part in textwrap.wrap(line, width=55)[:2]:
                        column.label(text=part)
                if scales:
                    column.label(text=scales[0] if len(scales) == 1 else "Multiple import scales")
            if bridge.STATE.get("review"):
                row = column.row(align=True)
                row.operator("coatlink.review", text="Review copies (%d)" % len(bridge.STATE["review"]))
                row.operator("coatlink.keep", text="Keep as copies")
            if geometry.review_pair(context):
                column.operator("coatlink.apply_review", text="Apply return to active…")
            if geometry.backup_available(context.active_object):
                column.operator("coatlink.restore", text="Restore previous mesh", icon="LOOP_BACK")
            for line in bridge.STATE.get("diagnostics", []):
                column.label(text=line)
            row = column.row(align=True)
            row.operator("coatlink.refresh_status", text="", icon="FILE_REFRESH")
            row.operator("coatlink.copy_details", text="Copy details", icon="COPYDOWN")
            row.operator("coatlink.copy_details", text="Copy full details").full = True


CLASSES = (
    COATLINK_OT_send,
    COATLINK_OT_pull,
    COATLINK_OT_detect,
    COATLINK_OT_open_folder,
    COATLINK_OT_launch,
    COATLINK_OT_unlink,
    COATLINK_OT_copy_details,
    COATLINK_OT_visible,
    COATLINK_OT_take_over,
    COATLINK_OT_refresh_status,
    COATLINK_OT_review,
    COATLINK_OT_keep,
    COATLINK_OT_apply_review,
    COATLINK_OT_restore,
    COATLINK_PT_menu,
)


def topbar_drawer(self, context):
    """Anchor the controls to the top-bar button."""
    if context.region.alignment == "RIGHT":
        pending = len(bridge.STATE.get("review", ()))
        title = "CoatLink (%d)" % pending if pending else "CoatLink"
        self.layout.row(align=True).popover(panel=POPOVER_ID, text=title)




def _header_hook():
    return getattr(bpy.types, "TOPBAR_HT_upper_bar", None)


#: True once the button is really hooked into the top bar (checked by the tests)
HOOK_INSTALLED = False


def register():
    global HOOK_INSTALLED
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    hook = _header_hook()
    if hook is not None:  # absent when Blender runs without UI scripts
        hook.prepend(topbar_drawer)
        HOOK_INSTALLED = True


def unregister():
    global HOOK_INSTALLED
    hook = _header_hook()
    if hook is not None:
        try:
            hook.remove(topbar_drawer)
        except Exception:
            pass  # a reloaded add-on leaves a stale handler behind; nothing to fix
    HOOK_INSTALLED = False
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
