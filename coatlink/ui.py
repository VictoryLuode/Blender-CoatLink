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
from .bridge import short_name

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
        if not bridge.export_meshes(context, p.scope == "scene"):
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

    force: bpy.props.BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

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
            # An automatic import may have completed just before this click.
            # Preserve its result and any earlier error in the menu.
            self.report({"INFO"}, "No new model. Send from 3D-Coat first.")
        for message in messages:
            self.report({"INFO"}, message)
        return {"FINISHED"}


class COATLINK_OT_detect(bpy.types.Operator):
    bl_idname = "coatlink.detect"
    bl_label = "Detect"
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
            if diagnostics[2] == "Exchange: unconfirmed":
                bridge.STATE["panel_message"] = "Folder ready. See Setup for the 3D-Coat panel script."
            else:
                bridge.STATE["panel_message"] = "Folder ready · " + diagnostics[2]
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
        bridge.refresh_diagnostics(context, full=True)
        return {"FINISHED"}


def _review_scope(context):
    visible = bridge.review_copies(context.visible_objects)
    selected = [obj for obj in visible if obj.select_get()]
    return visible, selected


class COATLINK_OT_review(bpy.types.Operator):
    bl_idname = "coatlink.review"
    bl_label = "Review returned copies"
    bl_description = "Select visible returns. For one copy, also select its verified original if editable"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        visible, selected = _review_scope(context)
        copies = selected if len(selected) == 1 else visible
        selectable = set(context.selectable_objects)
        copies = [obj for obj in copies if obj in selectable]
        if not copies:
            self.report({"WARNING"}, "No selectable review copies in this view")
            return {"CANCELLED"}
        target = geometry.review_target(context, copies[0]) if len(copies) == 1 else None
        for obj in context.selected_objects:
            obj.select_set(False)
        for obj in copies:
            obj.select_set(True)
        if target is not None:
            target.select_set(True)
            context.view_layer.objects.active = target
            self.report({"INFO"}, "Reviewing %s with %s" % (copies[0].name, target.name))
        else:
            context.view_layer.objects.active = copies[0]
            if len(copies) == 1:
                self.report({"INFO"}, "To apply, also select an editable target last")
        return {"FINISHED"}


def _review_ids(copies):
    return ",".join(str(geometry.session_id(obj)) for obj in copies)


class COATLINK_OT_keep(bpy.types.Operator):
    bl_idname = "coatlink.keep"
    bl_label = "Keep as copies"
    bl_description = "Keep selected review copies, or all visible review copies if none are selected"
    bl_options = {"UNDO"}

    # A new automatic import can arrive while the menu is already open.
    expected: bpy.props.StringProperty(options={"HIDDEN", "SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        visible, selected = _review_scope(context)
        copies = selected or visible
        if not copies:
            self.report({"WARNING"}, "No review copies visible in this view layer")
            return {"CANCELLED"}
        if self.expected and self.expected != _review_ids(copies):
            self.report({"WARNING"}, "Review copies changed. Check the selection and try again.")
            return {"CANCELLED"}
        pair = geometry.review_pair(context)
        for obj in copies:
            geometry.dismiss_review(obj)
        if pair and pair[1] in copies:
            pair[0].select_set(False)
            context.view_layer.objects.active = pair[1]
        bridge.refresh_reviews()
        bridge.STATE["summary"] = ""
        bridge._set_message("Kept %s" % (copies[0].name if len(copies) == 1 else "%d copies" % len(copies)))
        return {"FINISHED"}


def _pair_key(pair):
    if pair:
        return tuple((geometry.session_id(obj), geometry.session_id(obj.data),
                      obj.name, len(obj.data.vertices)) for obj in pair)
    return None


class COATLINK_OT_apply_review(bpy.types.Operator):
    bl_idname = "coatlink.apply_review"
    bl_label = "Apply return to active mesh?"
    bl_description = "Select one return and an editable active target without modifiers, weights or shape keys"
    bl_options = {"UNDO"}

    @classmethod
    def poll(cls, context):
        return geometry.review_pair(context) is not None

    def invoke(self, context, event):
        self._confirmed_pair = _pair_key(geometry.review_pair(context))
        return context.window_manager.invoke_props_dialog(self, width=430, confirm_text="Replace mesh")

    def draw(self, context):
        pair = geometry.review_pair(context)
        if pair:
            target, source = pair
            self.layout.label(text="Replace: " + target.name, icon="ERROR")
            self.layout.label(text="With: " + source.name)
            reason = geometry.read(source, geometry.RESULT).get("reason")
            if reason:
                self.layout.label(text="Separate copy: " + reason)
            self.layout.label(text="%d → %d vertices. UVs and attributes may change." % (
                len(target.data.vertices), len(source.data.vertices)))
            self.layout.label(text="Keeps the return and the previous target mesh. Unlinks target.")

    def execute(self, context):
        try:
            pair = geometry.review_pair(context)
            if not pair or (hasattr(self, "_confirmed_pair") and self._confirmed_pair != _pair_key(pair)):
                raise RuntimeError("The selection or mesh changed. Review the pair again.")
            target = geometry.apply_review(context)
            # Finish on the chosen mesh. A subsequent Export should not include
            # the overlapping return, and the previous backup stays one click away.
            pair[1].select_set(False)
            bridge.clear_link(target)
            bridge.refresh_reviews()
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        bridge.STATE["summary"] = ""
        bridge._set_message("Applied return to %s. Previous mesh available." % target.name)
        bridge.STATE["panel_message"] = "Applied to " + short_name(target.name)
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


def _heading_note(header, text):
    note = header.row(align=True)
    note.alignment = "RIGHT"
    note.label(text=text)


def _draw_export(layout, context, p, objects):
    header, body = layout.panel("coatlink_send_options", default_closed=False)
    header.label(text="Export options")
    count = "1 mesh" if len(objects) == 1 else "%d meshes" % len(objects)
    if not body:
        count += " · " + ("Visible objects" if p.scope == "scene" else "Selected objects")
    _heading_note(header, count)
    if not body:
        return
    column = body.column(align=True)
    column.row(align=True).prop(p, "scope", expand=True)
    column.prop(p, "mode", text="Import as")
    row = column.row(align=True)
    row.prop(p, "send_origin", text="Send to origin")
    if p.mode in geometry.SCULPT_MODES:
        row.prop(p, "remesh", text="Remesh on send")
    if geometry.remeshing(p):
        row = column.row(align=True)
        auto = row.row(align=True)
        auto.ui_units_x = 3
        auto.prop(p, "auto_voxel_size", text="Auto")
        if p.auto_voxel_size:
            row.prop(p, "voxel_resolution", text="Detail")
        else:
            row.prop(p, "manual_voxel_size", text="Voxel size")
        row.prop(p, "remesh_adaptivity", text="Adaptivity")
    if context.mode == "OBJECT":
        for line in bridge.preview(context, p, objects):
            column.label(text=line)


def _draw_import(layout, p):
    header, body = layout.panel("coatlink_return", default_closed=True)
    header.label(text="Import options")
    if not body:
        destination = p.bl_rna.properties["destination"].enum_items[p.destination].name
        _heading_note(header, ("Auto receive" if p.auto_pull else "Manual") + " · " + destination)
        return
    column = body.column(align=True)
    column.prop(p, "auto_pull", text="Auto receive")
    column.row(align=True).prop(p, "destination", expand=True)
    column.prop(p, "material_mode", text="Materials")


def _draw_setup(layout, p):
    header, body = layout.panel("coatlink_setup", default_closed=True)
    header.label(text="Setup")
    if not body:
        info = bridge.STATE.get("coat") or {}
        if ((not p.coat_scale and bridge.units_factor(info)[0] is None)
                or "detect" in bridge.status().lower()):
            row = header.row(align=True)
            row.alignment = "RIGHT"
            row.operator("coatlink.detect", text="Detect", icon="VIEWZOOM")
        return
    column = body.column(align=True)
    row = column.row(align=True)
    row.operator("coatlink.detect", text="Detect", icon="VIEWZOOM")
    row.operator("coatlink.open_folder", text="Open folder", icon="FILE_FOLDER")
    row.operator("coatlink.launch", text="Start 3D-Coat", icon="PLAY")
    column.label(text="Missing 3D-Coat menu? Scripts > Run Script")
    column.label(text="CoatLink_Setup.py (see Copy full details)")
    column.prop(p, "axis_mode", text="Axis")
    column.prop(p, "coat_scale", text="Export scale (0 = auto)")
    column.prop(p, "match_scale", text="Match scale on import")
    row = column.row(align=True)
    row.prop(p, "apply_modifiers", text="Modifiers")
    row.prop(p, "skip_dialogs", text="Skip dialogs")
    row = column.row(align=True)
    row.operator("coatlink.unlink", text="Unlink selected", icon="UNLINKED")
    if bridge.INBOX.last:
        replay = "Force re-read · " + bridge._stamp(bridge.INBOX.last.created)
        row.operator("coatlink.pull", text=replay, icon="FILE_REFRESH").force = True
    if bridge.STATE.get("queued"):
        column.operator("coatlink.take_over", text="Take over queue…", icon="ERROR")


def _draw_review(column, context):
    if context.mode != "OBJECT":
        return
    pair = geometry.review_pair(context)
    if bridge.STATE.get("review"):
        visible, selected = _review_scope(context)
        if not visible:
            column.label(text="Review copies are outside this view", icon="HIDE_ON")
        else:
            copies = selected or visible
            if len(copies) == 1:
                obj = copies[0]
                reason = geometry.read(obj, geometry.RESULT).get("reason", "")
                column.label(text="%s · %s" % (short_name(obj.name, 18), reason), icon="INFO")
            row = column.row(align=True)
            if not pair or pair[1] not in copies:
                text = "Review copy" if len(selected) == 1 or len(visible) == 1 else "Review copies (%d)" % len(visible)
                row.operator("coatlink.review", text=text, icon="RESTRICT_SELECT_OFF")
            if selected:
                keep = "Keep selected (%d)" % len(selected)
            else:
                keep = "Keep copy" if len(visible) == 1 else "Keep all visible (%d)" % len(visible)
            row.operator("coatlink.keep", text=keep, icon="CHECKMARK").expected = _review_ids(copies)
    if pair:
        column.operator("coatlink.apply_review", text="Apply to %s…" % short_name(pair[0].name), icon="IMPORT")
    if geometry.backup_available(context.active_object):
        column.operator("coatlink.restore", text="Restore previous mesh · " + short_name(context.active_object.name),
                        icon="LOOP_BACK")


def _draw_status(layout, context):
    state = bridge.STATE
    header, body = layout.panel("coatlink_status", default_closed=True)
    header.label(text="Status")
    message = state.get("panel_message")
    if message is None:
        message = bridge.status(context)
    if not message and state["last_pull"] >= state["last_send"]:
        message = state.get("summary", "")
    # Folding hides diagnostics only. Warnings and pending actions stay visible.
    row = header.row(align=True)
    row.alignment = "RIGHT"
    if len(message) <= 35:
        row.label(text=message + "  ")
    row.operator("coatlink.refresh_status", text="", icon="FILE_REFRESH")
    column = (body or layout).column(align=True)
    if len(message) > 35:
        for line in status_lines(message):
            if line:
                column.label(text=line)
    _draw_review(column, context)
    if not body:
        return
    if state.get("last_export_scale"):
        column.label(text=state["last_export_scale"])
    details = state.get("result") or []
    for line in details[:3]:
        for part in textwrap.wrap(line, width=50)[:2]:
            column.label(text=part)
    if len(details) > 3:
        column.label(text="Copy details for the full list")
    for line in state.get("diagnostics", []):
        column.label(text=line)
    row = column.row(align=True)
    row.operator("coatlink.copy_details", text="Copy details", icon="COPYDOWN")
    row.operator("coatlink.copy_details", text="Copy full details").full = True
    column.label(text="Full details include local paths", icon="INFO")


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
        objects = bridge.export_meshes(context, p.scope == "scene")
        row = layout.row(align=True)
        row.scale_y = 1.5
        send = row.row(align=True)
        send.enabled = bool(objects)
        send.operator("coatlink.send", text="Export", icon="EXPORT")
        row.operator("coatlink.pull", text="Import", icon="IMPORT")
        if context.mode != "OBJECT":
            layout.label(text="Switch to Object Mode to export or import", icon="INFO")
        _draw_export(layout, context, p, objects)
        _draw_import(layout, p)
        _draw_setup(layout, p)
        _draw_status(layout, context)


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
