# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless end-to-end test for CoatLink.

Run it with tests/run_tests.sh - it prepares a throwaway Blender script folder,
enables the add-on there and drives a full send/pull round trip against two
temporary exchange roots (3D-Coat registers more than one).  The real exchange
folders are never touched.
"""

import json
import math
import os
import re
import shutil
import sys
import tempfile
import time

import bpy
import base64


def _arg(name, default=""):
    argv = sys.argv
    if "--" in argv:
        rest = argv[argv.index("--") + 1:]
        if name in rest and rest.index(name) + 1 < len(rest):
            return rest[rest.index(name) + 1]
    return default


EXCHANGE = _arg("--exchange")
OTHER_ROOT = EXCHANGE + "_other"
#: a real 1x1 PNG, so a texture test loads an image Blender accepts
TINY_PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==")


REPORT = _arg("--report")
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append({"name": name, "ok": bool(condition), "detail": str(detail)})
    if condition:
        print("PASS  %s" % name)
    else:
        print("FAIL  %s   <- %s" % (name, detail))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def mesh_count():
    return len([obj for obj in bpy.data.objects if obj.type == "MESH"])


def norm(path):
    return os.path.normcase(os.path.normpath(path))


def main():
    os.makedirs(EXCHANGE, exist_ok=True)
    os.makedirs(OTHER_ROOT, exist_ok=True)

    enabled = bpy.ops.preferences.addon_enable(module="coatlink")
    check("add-on enables", "FINISHED" in enabled, enabled)
    from coatlink import applink, bridge, transfer, watcher

    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as mac_home:
        shared = os.path.join(mac_home, "AppLinks", "3D-Coat", "Exchange")
        os.makedirs(os.path.join(mac_home, "3DCoat2026", "Exchange"))
        with (patch.object(applink.platform, "system", return_value="Darwin"),
              patch.object(os.path, "expanduser", return_value=mac_home)):
            check("macOS uses the home AppLink even before its first send",
                  applink.detect_exchange() == shared)
            legacy = os.path.join(mac_home, "Documents", "AppLinks", "3D-Coat", "Exchange")
            os.makedirs(legacy)
            check("macOS finds an existing Documents AppLink", applink.resolve_exchange() == legacy)
            os.makedirs(shared)
            check("macOS prefers the home AppLink when both exist", applink.resolve_exchange() == shared)


    # The version lives in two places: the CHANGELOG heading (what package.sh names the
    # download after) and bl_info (what Blender shows).  Bumping one and not the other
    # ships a file whose name is a lie, so they are compared here.  The 3D-Coat half
    # carries no version of its own on purpose.
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    changelog = read(os.path.join(repo_root, "CHANGELOG.md"))
    match = re.search(r"^## +v?(\d+\.\d+\.\d+)\b", changelog, re.MULTILINE)
    heading = match[1] if match else ""
    import coatlink
    stamped = ".".join(str(part) for part in coatlink.bl_info["version"])
    check("the CHANGELOG heading and the add-on version agree", heading == stamped,
          (heading, stamped))

    # Every download is named after the product *and* the version - the add-on archive
    # (CoatLink-<version>.zip) and the 3D-Coat package (CoatLink-<version>.3dcpack) - because
    # a second name for the same thing is how a download link goes stale.  There is no
    # archive of the whole project: GitHub attaches its own source archives to a release.
    # The folder inside the add-on archive stays `coatlink`: it is the add-on's module name,
    # which existing installs and their preferences are keyed on.
    packaging = read(os.path.join(repo_root, "package.sh"))
    check("every download is named after CoatLink and its version",
          "dist/CoatLink-$VERSION.zip" in packaging
          and "dist/CoatLink-$VERSION.3dcpack" in packaging
          and "-full.zip" not in packaging,
          [line.strip() for line in packaging.splitlines() if ".zip" in line][:3])

    # Keep the suite hermetic: 3D-Coat's real roots are replaced by two temp ones.
    applink._candidate_exchange_folders = lambda: [os.path.normpath(EXCHANGE), os.path.normpath(OTHER_ROOT)]

    prefs = bpy.context.preferences.addons["coatlink"].preferences
    check("preferences reachable", prefs is not None)
    check("a send preserves topology by default", prefs.remesh is False, prefs.remesh)
    check("with the voxel size left to the add-on", prefs.auto_voxel_size and prefs.manual_voxel_size > 0,
          prefs.manual_voxel_size)
    check("and adaptivity off", prefs.remesh_adaptivity == 0.0, prefs.remesh_adaptivity)
    prefs.remesh = False        # its own section turns it back on when it gets there
    check("menu panel registered", hasattr(bpy.types, "COATLINK_PT_menu"))
    check("menu lives in the top bar",
          bpy.types.COATLINK_PT_menu.bl_space_type == "TOPBAR"
          and bpy.types.COATLINK_PT_menu.bl_region_type == "HEADER")
    hook = getattr(bpy.types, "TOPBAR_HT_upper_bar", None)
    if hook is None:
        print("note  top bar hook not available in this session - skipped")
    else:
        from coatlink import ui as coat_ui
        check("button hooked into the top bar",
              coat_ui.HOOK_INSTALLED and callable(coat_ui.topbar_drawer))

        entries = []

        class _Row(object):
            def popover(self, **kwargs):
                entries.append(("popover", kwargs.get("panel"), kwargs.get("text"), kwargs.get("icon")))

        class _Layout(object):
            def row(self, align=False):
                return _Row()

        class _Self(object):
            layout = _Layout()

        def _context(alignment):
            return type("Ctx", (), {"region": type("Region", (), {"alignment": alignment})(),
                                    "preferences": bpy.context.preferences})()

        coat_ui.topbar_drawer(_Self(), _context("RIGHT"))
        check("the settings drop down from the top-bar button",
              entries == [("popover", coat_ui.POPOVER_ID, "CoatLink", None)], entries)
        check("the bar holds nothing else: everything is inside that menu",
              len(entries) == 1, entries)
        check("the bar adds nothing on the left side", (coat_ui.topbar_drawer(_Self(), _context("LEFT")),
                                                        len(entries))[1] == 1, entries)

    # ---- the menu itself: the two actions, then the sections and their settings ----
    drawn = []
    expanded = []
    boxed_labels = []
    sections = []          # (id, default_closed) in the order the panel draws them
    section_items = {}     # id -> every item drawn inside that section, header first
    unfolded = [False]     # what the recorder pretends the user has opened

    def open_section(idname, default_closed):
        """What layout.panel() does: a header always, a body only while it is open."""
        drawn.append(("panel", idname, default_closed))
        sections.append((idname, default_closed))
        section_items.setdefault(idname, [])
        body = None if (default_closed and not unfolded[0]) else _MenuColumn(section=idname)
        return _MenuColumn(section=idname), body

    class _MenuLayout(object):
        def row(self, align=False):
            return _MenuColumn()

        def column(self, align=False):
            return _MenuColumn()

        def label(self, **kwargs):
            drawn.append(("label", kwargs.get("text")))

        def panel(self, idname=None, default_closed=False):
            return open_section(idname, default_closed)

    class _Result(object):
        """What an operator call returns: the menu sets properties on it."""

    class _MenuColumn(object):
        def __init__(self, in_box=False, section=None):
            self.in_box = in_box
            self.section = section

        def _record(self, item):
            drawn.append(item)
            if self.section is not None:
                section_items[self.section].append(item)

        def column(self, align=False):
            return _MenuColumn(self.in_box, self.section)

        def box(self):
            self._record(("box", None))
            return _MenuColumn(True, self.section)

        def panel(self, idname=None, default_closed=False):
            return open_section(idname, default_closed)

        def prop(self, owner, name, **kwargs):
            self._record(("prop", name, kwargs.get("text")))
            if kwargs.get("expand"):
                # An explicit empty text hides every item label in Blender.
                expanded.append((name, kwargs.get("text")))

        def operator(self, idname, **kwargs):
            self._record(("operator", idname, kwargs.get("text")))
            return _Result()

        def label(self, **kwargs):
            self._record(("label", kwargs.get("text")))
            if self.in_box:
                boxed_labels.append(kwargs.get("text"))

        def row(self, align=False):
            return _MenuColumn(self.in_box, self.section)

        def separator(self):
            self._record(("separator", None))

    class _MenuSelf(object):
        layout = _MenuLayout()

    def draw_menu():
        """Draw once, from a clean recorder."""
        del drawn[:], sections[:], expanded[:]
        section_items.clear()
        del boxed_labels[:]
        coat_ui.COATLINK_PT_menu.draw(_MenuSelf(), bpy.context)

    # first, exactly as it comes up the first time
    draw_menu()
    check("the status row refreshes an open popover without pulling twice",
          ("operator", "coatlink.refresh_status", "") in drawn)
    check("the menu opens on the two actions",
          drawn[:2] == [("operator", "coatlink.send", "Export"),
                        ("operator", "coatlink.pull", "Import")], drawn[:3])
    check("then the Send options section, so the options read as one block",
          drawn[2] == ("panel", "coatlink_send_options", False), drawn[:5])
    check("the sections are fold-outs, in the panel's order",
          [item[1] for item in drawn if item[0] == "panel"]
          == ["coatlink_send_options", "coatlink_return", "coatlink_setup", "coatlink_status"],
          sections)
    check("only the common export controls start open",
          [item[1] for item in drawn if item[0] == "panel" and not item[2]] == ["coatlink_send_options"],
          sections)
    check("a folded section keeps its summary and hides its advanced controls",
          ("prop", "axis_mode", "Axis") not in drawn
          and ("label", "Auto receive · Replace in place") in drawn
          and any(i[0] == "label" and i[1].strip() == "Ready" for i in drawn)
          and ("operator", "coatlink.copy_details", "Copy full details") not in drawn, drawn[-8:])
    check("the first run offers Detect without opening Setup",
          ("operator", "coatlink.detect", "Detect") in drawn, drawn)
    check("one click changes export range without sending",
          expanded == [("scope", None)] and ("operator", "coatlink.visible", "Use visible objects") not in drawn)
    check("the first screen only shows the four everyday export settings",
          [item[1] for item in drawn if item[0] == "prop"] == ["scope", "mode", "send_origin", "remesh"])
    check("the preview still includes the count, size, topology and missing units",
          ("label", "1 mesh") in drawn and any(i[0] == "label" and i[1].endswith(" cm") for i in drawn)
          and any(i[0] == "label" and "Keep topology" in i[1] and "Units unconfirmed" in i[1] for i in drawn))
    prefs.auto_pull = False
    prefs.import_at_cursor = True
    prefs.strip_materials = True
    draw_menu()
    check("old conflicting flags still give cursor and stripping precedence",
          prefs.destination == "CURSOR" and prefs.material_mode == "NONE"
          and ("label", "Manual · Import at cursor") in drawn)
    for mode, cursor, replace in (("NEW", False, False), ("CURSOR", True, False), ("UPDATE", False, True)):
        prefs.destination = mode
        check("destination roundtrips through saved flags: " + mode,
              prefs.destination == mode and prefs.import_at_cursor == cursor and prefs.replace_in_place == replace)
    for mode, strip, shaders in (("FILE", False, False), ("NONE", True, False), ("SHADERS", False, True)):
        prefs.material_mode = mode
        check("material policy roundtrips through saved flags: " + mode,
              prefs.material_mode == mode and prefs.strip_materials == strip and prefs.shader_materials == shaders)
    prefs.auto_pull = True
    prefs.remesh = True
    draw_menu()
    check("Auto only draws Resolution and Adaptivity",
          ("prop", "voxel_resolution", "Detail") in drawn
          and ("prop", "manual_voxel_size", "Voxel size") not in drawn
          and ("prop", "remesh_adaptivity", "Adaptivity") in drawn)
    prefs.auto_voxel_size = False
    draw_menu()
    check("manual remesh only draws Voxel size and Adaptivity",
          ("prop", "voxel_resolution", "Detail") not in drawn
          and ("prop", "manual_voxel_size", "Voxel size") in drawn
          and ("prop", "remesh_adaptivity", "Adaptivity") in drawn)
    prefs.mode = "uv"
    draw_menu()
    check("non-sculpt modes hide the remesh controls without changing the preference",
          prefs.remesh and [i[1] for i in drawn if i[0] == "prop"] == ["scope", "mode", "send_origin"])
    prefs.mode, prefs.auto_voxel_size, prefs.remesh = "vox", True, False
    bridge._set_message("Import failed: retry after checking the exchange folder")
    draw_menu()
    check("folded diagnostics cannot hide an error",
          any(i[0] == "label" and i[1].startswith("Import failed") for i in drawn))
    bridge._set_message("Ready")

    unfolded[0] = True
    draw_menu()
    check("unfolded, Setup holds its settings again",
          [item[1] for item in section_items["coatlink_setup"] if item[0] == "prop"]
          == ["axis_mode", "coat_scale", "match_scale", "apply_modifiers", "skip_dialogs"],
          section_items["coatlink_setup"])
    check("the send options sit inside their own section, scope first",
          [item[1] for item in section_items["coatlink_send_options"] if item[0] == "prop"]
          == ["scope", "mode", "send_origin", "remesh"], section_items["coatlink_send_options"])
    check("the import controls present one choice per decision",
          [item[1] for item in section_items["coatlink_return"] if item[0] == "prop"]
          == ["auto_pull", "destination", "material_mode"]
          and expanded == [("scope", None), ("destination", None)], section_items["coatlink_return"])
    check("Send to origin sits with the other send options",
          drawn.index(("prop", "mode", "Import as"))
          < drawn.index(("prop", "send_origin", "Send to origin"))
          < drawn.index(("label", "Import options")), drawn[:10])

    folded = [item[1] for item in drawn if item[0] == "prop" and item[1] == "show_advanced"]
    check("no checkbox hides content: folding is a section, never a switch",
          not folded, folded)
    labels = [item[1] for item in drawn if item[0] == "label"]
    for header in ("Export options", "Import options", "Setup"):
        check("the menu has a '%s' heading" % header, header in labels, labels)
    check("the headings come before what they head",
          drawn.index(("label", "Export options")) < drawn.index(("prop", "scope", None))
          < drawn.index(("prop", "mode", "Import as"))
          < drawn.index(("label", "Import options"))
          < drawn.index(("label", "Setup"))
          < drawn.index(("prop", "axis_mode", "Axis")), drawn[:8])
    # No dividers any more: a section header is its own separation, the way Blender's
    # own popovers do it, and every section is titled by the header it folds on.
    divider_positions = [index for index, item in enumerate(drawn) if item[0] == "separator"]
    check("no divider is drawn: the section headers separate the sections",
          not divider_positions, divider_positions)
    check("the four sections are all present in order",
          [drawn[index + 1][1] for index, item in enumerate(drawn) if item[0] == "panel"]
          == ["Export options", "Import options", "Setup", "Status"],
          [item for item in drawn if item[0] == "panel"])
    check("remesh parameters use native fields without an outer box",
          ("box", None) not in drawn)
    check("diagnostics include a privacy warning for full details",
          ("operator", "coatlink.copy_details", "Copy full details") in drawn
          and ("label", "Full details include local paths") in drawn)
    check("Status is a section like the others, with the readout under it",
          drawn.index(("label", "Status")) < drawn.index(("operator", "coatlink.copy_details", "Copy details")),
          drawn[-6:])
    props = [item[1] for item in drawn if item[0] == "prop"]
    for name in ("axis_mode", "coat_scale", "match_scale", "apply_modifiers", "skip_dialogs"):
        check("the setting '%s' lives in the Setup section" % name,
              name in [item[1] for item in section_items["coatlink_setup"] if item[0] == "prop"],
              props)
    ids = [item[1] for item in drawn if item[0] == "operator"]
    for name in ("coatlink.detect", "coatlink.open_folder", "coatlink.launch",
                 "coatlink.unlink"):
        check("the action '%s' lives in the Setup section" % name,
              name in [item[1] for item in section_items["coatlink_setup"] if item[0] == "operator"],
              ids)
    check("no sidebar panel left", not hasattr(bpy.types, "COATLINK_PT_main"))
    check("operators registered",
          hasattr(bpy.types, "COATLINK_OT_send") and hasattr(bpy.types, "COATLINK_OT_pull"))
    check("a copy-details action is available without opening another window",
          hasattr(bpy.types, "COATLINK_OT_copy_details"))
    formatter = getattr(coat_ui, "status_lines", None)
    check("status text has a bounded four-line readout",
          formatter is not None and len(formatter("Ready")) == 4)
    if formatter:
        lines = formatter("Long object name " * 80)
        check("long status lines fit the readout and mark truncation",
              len(lines) == 4 and all(len(line) <= 44 for line in lines)
              and lines[-1].endswith("..."), lines)
    class _FailedAction(object):
        def report(self, *args):
            pass
    saved_send = bridge.send
    saved_message = bridge.STATE["message"]
    def fail_send(context):
        raise RuntimeError("Missing exchange folder; press Detect")
    bridge.send = fail_send
    try:
        result = coat_ui.COATLINK_OT_send.execute(_FailedAction(), bpy.context)
        check("send errors remain visible after the toast disappears",
              result == {"CANCELLED"} and "Missing exchange folder" in bridge.STATE["message"],
              bridge.STATE["message"])
    finally:
        bridge.send = saved_send
        bridge.STATE["message"] = saved_message
    class _PollProbe(object):
        messages = []
        @classmethod
        def poll_message_set(cls, message):
            cls.messages.append(message)
    edit_context = type("Ctx", (), {"mode": "EDIT_MESH"})()
    for operator_class in (coat_ui.COATLINK_OT_send, coat_ui.COATLINK_OT_pull):
        enabled = operator_class.poll.__func__(_PollProbe, edit_context)
        check("disabled %s explains how to enable it" % operator_class.bl_idname,
              not enabled and "Object Mode" in _PollProbe.messages[-1])
    class _ClipboardContext(object):
        preferences = bpy.context.preferences
        window_manager = type("WindowManager", (), {"clipboard": ""})()
    copy_context = _ClipboardContext()
    action = _FailedAction()
    action.full = False
    result = coat_ui.COATLINK_OT_copy_details.execute(action, copy_context)
    check("copy hides local paths", result == {"FINISHED"} and EXCHANGE not in copy_context.window_manager.clipboard
          and "[local path hidden]" in copy_context.window_manager.clipboard)
    action.full = True
    coat_ui.COATLINK_OT_copy_details.execute(action, copy_context)
    check("full details explicitly includes paths", "Job file:" in copy_context.window_manager.clipboard)
    check("per-object link property registered", hasattr(bpy.types.Object, "coatlink_file"))
    check("timer registered", bpy.app.timers.is_registered(watcher.poll))
    check("defaults to a voxel sculpt object", prefs.mode == "vox")
    from coatlink import MODE_ITEMS
    check("and the voxel entry is the first one in the menu",
          MODE_ITEMS[0][0] == "vox", [item[0] for item in MODE_ITEMS][:3])
    check("there is no format option any more", not hasattr(prefs, "fmt"))
    check("the send format is fixed to OBJ", bridge.SEND_FORMAT == "obj")
    check("Send to origin is off out of the box", prefs.send_origin is False, prefs.send_origin)
    check("a return replaces the object it came from out of the box",
          prefs.replace_in_place is True, prefs.replace_in_place)
    check("shaders become materials out of the box",
          prefs.shader_materials is True, prefs.shader_materials)
    for gone in ("apply_textures", "preset", "interval", "skip_import", "skip_export"):
        check("no '%s' option left" % gone, not hasattr(prefs, gone))

    check("both exchange roots are used",
          [norm(root) for root in applink.exchange_roots(EXCHANGE)] == [norm(EXCHANGE), norm(OTHER_ROOT)],
          applink.exchange_roots(EXCHANGE))

    # ---- format availability ----
    if not transfer.operator("export", "fbx"):
        transfer.ensure_module("fbx")
    for fmt in ("obj", "ply", "stl", "fbx"):
        check("%s export/import available" % fmt,
              transfer.operator("export", fmt) is not None and transfer.operator("import", fmt) is not None,
              transfer.missing_reason(fmt))

    prefs.exchange_folder = EXCHANGE
    prefs.auto_pull = True
    prefs.skip_dialogs = True

    # ---- clean scene ----
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    for material in list(bpy.data.materials):
        bpy.data.materials.remove(material)

    bpy.ops.mesh.primitive_cube_add(size=2)
    cube = bpy.context.active_object
    cube.name = "BridgeCube"
    material = bpy.data.materials.new("BridgeMat")
    material.use_nodes = True
    cube.data.materials.append(material)

    # Each simple send below simulates 3D-Coat picking up the previous job.
    # Queue contention is covered separately in test_transfer_batches.py.
    from coatlink import receipts
    out_path = ""
    def send_cycle(context):
        nonlocal out_path
        for task in (applink.import_txt(EXCHANGE), applink.import_shim_path(EXCHANGE)):
            receipts.discard(task)
        out_path = bridge.send(context)
        return out_path

    def expected_helper(voxelize):
        stem = os.path.splitext(os.path.basename(out_path))[0]
        source = read(applink.AFTER_IMPORT_SOURCE).replace('MODEL_STEM = "bridge"', 'MODEL_STEM = ' + repr(stem))
        return source.replace("VOXELIZE = False", "VOXELIZE = True", 1) if voxelize else source
    out_path = send_cycle(bpy.context)
    check("send writes the model", os.path.isfile(out_path), out_path)
    check("model goes into the CoatLink folder",
          norm(os.path.dirname(out_path)) == norm(applink.app_folder(EXCHANGE)), out_path)
    kind, batch = receipts.parse_model(out_path)
    check("model has a unique send ID", kind == "send" and receipts.valid_id(batch), out_path)
    check("send writes the material library", os.path.isfile(os.path.splitext(out_path)[0] + ".mtl"))
    job = applink.import_txt(EXCHANGE)
    check("send writes import.txt at the root", os.path.isfile(job))
    lines = read(job).splitlines()
    check("import.txt: model path first", norm(lines[0]) == norm(out_path), lines)
    check("return path second, tied to this transfer", receipts.parse_model(lines[1]) == ("back", batch), lines)
    check("import.txt: the default mode line third", lines[2] == "[vox]", lines)
    check("import.txt: skip flags", lines[3:5] == ["[SkipImport]", "[SkipExport]"], lines)
    check("import.txt: nothing else", len(lines) == 6, lines)

    # ---- the job carries the script that unparents the imported objects ----
    helper = applink.after_import_path(EXCHANGE)
    check("import.txt: the after-import script rides along",
          lines[5] == "[pythonfile %s]" % applink._slash(helper), lines)
    check("the helper is written next to the job file", os.path.isfile(helper), helper)
    check("helper contains this batch's settings", read(helper) == expected_helper(True))
    check("a voxel import tells the helper to voxelize what arrives",
          "VOXELIZE = True" in read(helper))
    helper_text = read(helper)
    check("the helper names the model file it looks for",
          "MODEL_STEM = " + repr("bridge_send_" + batch) in helper_text, helper_text[:80])
    check("the helper holds no machine-specific path",
          "C:" not in helper_text and "Users" not in helper_text, helper_text[:200])
    check("the helper would compile inside 3D-Coat",
          bool(compile(helper_text, helper, "exec")))

    # ---- and the import.py 3D-Coat runs by itself -------------------------------
    # The job file names the helper with [pythonfile ...], but that line is read without
    # being executed on 2025.17.  What 3D-Coat does run is a file named import.py beside
    # the job, so the same work is handed over twice.  The unparenting cannot be checked
    # without a 3D-Coat tree, but this file has to exist, compile, name the helper
    # absolutely (its own __file__ is not guaranteed) and reach both notes when run.
    shim = applink.import_shim_path(EXCHANGE)
    check("send writes the import.py 3D-Coat runs itself", os.path.isfile(shim), shim)
    shim_text = read(shim)
    check("it compiles", bool(compile(shim_text, shim, "exec")))
    check("it names the helper and its own note by absolute path",
          repr(os.path.normpath(helper)) in shim_text and repr(os.path.normpath(applink.import_shim_marker(EXCHANGE))) in shim_text,
          shim_text.splitlines()[:4])
    check("it says it ran before it runs the helper",
          shim_text.index("import.py ran") < shim_text.index("exec(compile("), shim_text[:120])

    shim_note = applink.import_shim_marker(EXCHANGE)
    helper_note = applink.after_import_marker(EXCHANGE)
    for stale in (shim_note, helper_note):
        if os.path.isfile(stale):
            os.remove(stale)
    previous_docs = os.environ.get("COATLINK_DOCS")
    os.environ["COATLINK_DOCS"] = tempfile.mkdtemp(prefix="shim_docs.")
    try:
        exec(compile(shim_text, shim, "exec"), {"__name__": "__main__"})
    finally:
        if previous_docs is None:
            del os.environ["COATLINK_DOCS"]
        else:
            os.environ["COATLINK_DOCS"] = previous_docs
    check("running it leaves its own note", os.path.isfile(shim_note), shim_note)
    check("with a date in it", read(shim_note)[:4].isdigit(), read(shim_note))
    check("and it reaches the helper, which notes itself too",
          os.path.isfile(helper_note), helper_note)
    # leave the exchange root as it was found: a fresh note here would look like evidence
    # to the detail-line checks further down
    for written in (shim_note, helper_note):
        if os.path.isfile(written):
            os.remove(written)
    check("import.txt: posix paths only", "\\" not in "".join(lines), lines)

    # a mode that is not voxel must leave the helper exactly as the add-on ships it
    prefs.mode = "uv"
    send_cycle(bpy.context)
    check("another mode leaves the voxel flag off",
          "VOXELIZE = True" not in read(helper))
    check("so the helper is byte for byte the add-on's file",
          read(helper) == expected_helper(False))
    prefs.mode = "vox"
    send_cycle(bpy.context)

    # the preference, not just its default, is what reaches the job file
    prefs.mode = "uv"
    send_cycle(bpy.context)
    check("choosing another mode changes the job file",
          read(job).splitlines()[2] == "[uv]", read(job).splitlines())
    prefs.mode = "vox"
    send_cycle(bpy.context)
    check("no import.txt inside the folder",
          not os.path.isfile(os.path.join(applink.app_folder(EXCHANGE), "import.txt")))
    check("job file only in the primary root", not os.path.isfile(applink.import_txt(OTHER_ROOT)))
    for root in (EXCHANGE, OTHER_ROOT):
        folder = applink.app_folder(root)
        check("AppLink folder ready in %s" % os.path.basename(root),
              os.path.isfile(os.path.join(folder, "run.txt")),
              os.listdir(folder) if os.path.isdir(folder) else "missing")
        check("no extension.txt in %s" % os.path.basename(root),
              not os.path.isfile(os.path.join(folder, "extension.txt")))
    # ---- what a Send covers: the selection (default) or the whole scene ----
    check("the scope starts on the selection", prefs.scope == "selected", prefs.scope)
    check("the import mode is voxel out of the box", prefs.mode == "vox", prefs.mode)
    check("there is no fold flag left to get stuck in the old state",
          not hasattr(prefs, "show_advanced"))

    def exported_names():
        text = read(out_path)
        return sorted({line[2:].strip() for line in text.splitlines()
                       if line.startswith(("o ", "g "))})

    bpy.ops.mesh.primitive_cube_add(size=1)
    other = bpy.context.active_object
    other.name = "BridgeOther"
    cube.select_set(True)
    other.select_set(False)
    bpy.context.view_layer.objects.active = cube

    send_cycle(bpy.context)
    check("Send exports the selection", exported_names() == ["BridgeCube"], exported_names())
    check("and says which scope it used", "(selection)" in bridge.status(bpy.context),
          bridge.status(bpy.context))

    prefs.scope = "scene"
    send_cycle(bpy.context)
    check("choosing visible objects sends every visible object",
          set(exported_names()) == {"BridgeCube", "BridgeOther"}, exported_names())
    check("and the status says so", "visible objects" in bridge.status(bpy.context),
          bridge.status(bpy.context))

    other.hide_set(True)
    send_cycle(bpy.context)
    check("a hidden object stays out of the whole-scene send",
          exported_names() == ["BridgeCube"], exported_names())
    other.hide_set(False)
    prefs.scope = "selected"
    send_cycle(bpy.context)
    check("switching it back sends the selection again",
          exported_names() == ["BridgeCube"], exported_names())
    bpy.data.objects.remove(other, do_unlink=True)

    check("send remembers the target object", bridge.STATE["target"]["object"] == "BridgeCube",
          bridge.STATE["target"])
    sent_diagonal = bridge.STATE["target"].get("diagonal") or 0.0
    check("send records the size for the scale check", abs(sent_diagonal - math.sqrt(3) * 2) < 0.02, sent_diagonal)
    check("UV set created for painting", len(cube.data.uv_layers) == 1)
    check("cube starts with 8 vertices", len(cube.data.vertices) == 8, len(cube.data.vertices))

    # ---- is the after-import step being run at all?  the log answers it ----
    real_log = bridge.applink.shared_log_path
    fake_log = os.path.join(os.path.dirname(out_path), "fake-shared.log")
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(fake_log, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("%s | 3dcoat | after-import ran: 2 moved, 1 to voxels, 0 already "
                     "voxel, 0 failed\n" % stamp)
    bridge.applink.shared_log_path = lambda: fake_log
    bridge.STATE["last_send"] = time.time() - 30
    check("a run after our send is reported as such", bridge.after_import_seen() is True,
          bridge.after_import_seen())
    bridge.STATE["last_send"] = time.time() + 30      # send after the helper's line
    check("a line from before our send does not count",
          bridge.after_import_seen() is False, bridge.after_import_seen())
    with open(fake_log, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("%s | blender | sent something\n" % stamp)
    check("a log with no such line says it was not run",
          bridge.after_import_seen() is False, bridge.after_import_seen())
    bridge.STATE["last_send"] = 0.0
    check("nothing sent yet means nothing to say", bridge.after_import_seen() is None,
          bridge.after_import_seen())
    bridge.STATE["last_send"] = time.time() - 1

    # A fresh stamp, taken here: the log line has to be dated after that send, and
    # both only carry whole seconds - reusing the stamp from the block above made
    # this check depend on how long those lines happened to take (it flaked by a
    # second on a slower run).
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(fake_log, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("%s | 3dcoat | after-import ran: 0 moved, 0 to voxels, 0 already "
                     "voxel, 0 failed\n" % stamp)
    details = bridge.detail_lines(bpy.context)
    check("the menu's detail lines say the helper ran",
          any("ran it" in line for line in details), details)
    with open(fake_log, "w", encoding="utf-8") as handle:
        handle.write("%s | 3dcoat | after-import ran: old record\n" %
                     time.strftime("%H:%M:%S"))
    check("undated logs cannot prove which day the helper ran",
          bridge.after_import_seen() is not True)
    details = bridge.detail_lines(bpy.context)
    check("missing confirmation does not claim the helper never ran",
          any("not confirmed" in line for line in details), details)
    with open(fake_log, "w", encoding="utf-8") as handle:
        handle.write("2000-01-01 23:59:59 | 3dcoat | after-import ran: old record\n")
    check("a prior day's record is not a confirmation",
          bridge.after_import_seen() is False)
    bridge.applink.shared_log_path = real_log
    os.remove(fake_log)

    # The helper's own marker counts too: it is written before the helper touches
    # anything, so it survives a machine where the shared log cannot be reached from
    # inside 3D-Coat - and "never ran" vs "ran but could not write" used to look alike.
    marker = applink.after_import_marker(EXCHANGE)
    with open(marker, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("2026-01-01 00:00:00.000000 | the after-import helper started\n")
    bridge.applink.shared_log_path = lambda: os.path.join(os.path.dirname(out_path), "no-such.log")
    bridge.STATE["last_send"] = time.time() - 30
    check("the helper's own marker counts as evidence it ran",
          bridge.after_import_seen([EXCHANGE]) is True, bridge.after_import_seen([EXCHANGE]))
    bridge.STATE["last_send"] = time.time() + 30
    check("a marker older than our send does not count",
          bridge.after_import_seen([EXCHANGE]) is not True, bridge.after_import_seen([EXCHANGE]))
    bridge.applink.shared_log_path = real_log
    os.remove(marker)

    # A line the 3D-Coat panel wrote carries the same tag but a short clock stamp, and
    # it is not execution evidence: only the helper's own full-timestamp record is.
    # Without this the panel would claim "3D-Coat ran it" for a step that never ran.
    with open(fake_log, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("08:05:01 | 3dcoat | after-import ran: 0 moved, 0 to voxels\n")
    bridge.applink.shared_log_path = lambda: fake_log
    bridge.STATE["last_send"] = time.time() - 30
    check("a panel line is not mistaken for the helper's record",
          bridge.after_import_seen() is not True, bridge.after_import_seen())
    bridge.applink.shared_log_path = real_log
    os.remove(fake_log)

    # A user modifier with our preferred name is still owned by the user.
    owned = cube.modifiers.new(bridge.REMESH_MODIFIER, "BEVEL")
    owned_pointer = owned.as_pointer()
    bridge.add_remesh([cube], 0.1)
    bridge.remove_remesh([cube])
    check("remesh cleanup preserves a same-named user modifier",
          any(m.as_pointer() == owned_pointer for m in cube.modifiers))
    check("remesh cleanup removes the actual temporary modifier",
          not any(m.type == "REMESH" for m in cube.modifiers))
    for m in list(cube.modifiers):
        cube.modifiers.remove(m)

    # ---- remesh on send: a pass over what is exported, never over the scene ----
    def vertex_count(path):
        text = open(path, encoding="utf-8", errors="replace").read()
        return len([line for line in text.splitlines() if line.startswith("v ")])

    def modifier_names(obj):
        return [item.name for item in obj.modifiers]

    user_subsurf = cube.modifiers.new("User subdivision", "SUBSURF")
    user_subsurf.levels = 1
    transfer.export_model(out_path, "obj", [cube], apply_modifiers=False)
    check("disabled modifiers export the original eight vertices",
          vertex_count(out_path) == 8, vertex_count(out_path))
    transfer.export_model(out_path, "obj", [cube], apply_modifiers=True)
    check("enabled modifiers export the evaluated geometry",
          vertex_count(out_path) > 8, vertex_count(out_path))
    cube.modifiers.remove(user_subsurf)

    check("no remesh modifier is left behind from earlier sends",
          "CoatLink Remesh" not in modifier_names(cube), modifier_names(cube))
    prefs.remesh = True
    send_cycle(bpy.context)
    remeshed_vertices = vertex_count(out_path)
    check("a remeshed export really is remeshed, not the same box",
          remeshed_vertices > 100, remeshed_vertices)
    check("the mesh in the scene is not touched (a cube is still a cube)",
          len(cube.data.vertices) == 8, len(cube.data.vertices))
    check("and the temporary modifier is taken off again",
          "CoatLink Remesh" not in modifier_names(cube), modifier_names(cube))
    check("the status says it was remeshed", "remeshed" in bridge.status(bpy.context),
          bridge.status(bpy.context))

    # Remesh does not override the user's disabled Modifiers option.
    saved_apply = prefs.apply_modifiers
    prefs.apply_modifiers = False
    prefs.auto_voxel_size = False
    prefs.manual_voxel_size = 0.1
    send_cycle(bpy.context)
    remesh_only = vertex_count(out_path)
    user_subsurf = cube.modifiers.new("Disabled for export", "SUBSURF")
    user_subsurf.levels = 2
    send_cycle(bpy.context)
    check("remesh respects the disabled user-modifier setting",
          vertex_count(out_path) == remesh_only,
          (vertex_count(out_path), remesh_only))
    check("user modifier visibility is restored after export",
          user_subsurf.show_viewport and user_subsurf.show_render)
    real_export = transfer.export_model
    def failed_export(*args, **kwargs):
        raise RuntimeError("injected export failure")
    transfer.export_model = failed_export
    try:
        try:
            send_cycle(bpy.context)
        except RuntimeError as error:
            check("export failure is propagated", "injected export failure" in str(error))
        else:
            check("export failure is propagated", False)
    finally:
        transfer.export_model = real_export
    check("failed export restores user modifiers and removes temporary remesh",
          user_subsurf.show_viewport and user_subsurf.show_render
          and not any(m.type == "REMESH" for m in cube.modifiers))
    cube.modifiers.remove(user_subsurf)
    prefs.apply_modifiers = saved_apply
    prefs.auto_voxel_size = True

    # a modifier the user put there is theirs: it survives, and only ours is removed
    mine = cube.modifiers.new("Mine", "SUBSURF")
    send_cycle(bpy.context)
    check("a modifier the user made is still there", "Mine" in modifier_names(cube),
          modifier_names(cube))
    check("and ours is gone", "CoatLink Remesh" not in modifier_names(cube),
          modifier_names(cube))
    cube.modifiers.remove(mine)

    # what goes on the object is what the panel was set to
    probe = bpy.data.objects.new("RemeshProbe", bpy.data.meshes.new("RemeshProbeMesh"))
    bpy.context.scene.collection.objects.link(probe)
    added = bridge.add_remesh([probe], 0.02, 0.7)
    modifier = probe.modifiers[0]
    check("the remesh modifier gets the voxel size and the adaptivity",
          added == 1 and abs(modifier.voxel_size - 0.02) < 1e-6
          and abs(modifier.adaptivity - 0.7) < 1e-6,
          (modifier.voxel_size, modifier.adaptivity))
    bridge.add_remesh([probe], 0.02, 4.0)
    check("an out-of-range adaptivity is clamped, not passed on",
          probe.modifiers["CoatLink Remesh"].adaptivity <= 1.0,
          probe.modifiers["CoatLink Remesh"].adaptivity)
    bridge.remove_remesh([probe])
    bpy.data.objects.remove(probe)

    # and it reaches the export: adaptivity never adds vertices, it removes them
    prefs.auto_voxel_size = False
    prefs.manual_voxel_size = 0.02
    send_cycle(bpy.context)
    plain_remesh = vertex_count(out_path)
    prefs.remesh_adaptivity = 0.5
    send_cycle(bpy.context)
    adaptive = vertex_count(out_path)
    check("adaptivity does not add work to the remesh", adaptive <= plain_remesh,
          (adaptive, plain_remesh))
    prefs.remesh_adaptivity = 0.0

    # the voxel size is honoured: coarse is coarser than fine
    prefs.manual_voxel_size = 0.5
    send_cycle(bpy.context)
    coarse = vertex_count(out_path)
    prefs.auto_voxel_size = False
    prefs.manual_voxel_size = 0.02
    send_cycle(bpy.context)
    fine = vertex_count(out_path)
    check("a coarse voxel size exports fewer vertices than a fine one", coarse < fine,
          (coarse, fine))
    prefs.auto_voxel_size = True

    prefs.remesh = False
    send_cycle(bpy.context)
    check("with remesh off the export is the plain mesh", vertex_count(out_path) == 8,
          vertex_count(out_path))
    # left off on purpose: the axis and scale sections below compare exact vertex
    # coordinates, and a remeshed mesh has slightly different ones

    # Verified unmodified mesh. A legacy or denser model is covered separately below.
    import shutil
    back_path = applink.model_path(EXCHANGE, "obj", name="bridge_back")
    signal = applink.signal_files([EXCHANGE])[0]
    applink_bases = applink._documents_bases
    saved_log_path = applink.shared_log_path
    # The add-on reads 3D-Coat's state file out of "Documents"; point that at a
    # throwaway home from here on, so these checks never pick up the real
    # 3D-Coat settings (or its log) on this machine.
    coat_home = tempfile.mkdtemp(prefix="coat_state.")
    os.makedirs(os.path.join(coat_home, "3DCoat"), exist_ok=True)
    applink._documents_bases = lambda: [coat_home]

    def write_coat_state(info):
        write(os.path.join(coat_home, "3DCoat", "CoatLink.json"), json.dumps({"coat": info}))
    def send_return(obj):
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        sent = send_cycle(bpy.context)
        back = read(job).splitlines()[1]
        shutil.copyfile(sent, back)
        write(signal, back + "\n")
        return bridge.pull(bpy.context), back

    messages, verified_path = send_return(cube)
    check("pull reports the target object", any("BridgeCube" in message for message in messages), messages)
    check("export.txt consumed", not os.path.isfile(signal))
    check("identity, mesh and material kept", cube.name == "BridgeCube" and len(cube.data.vertices) == 8
          and cube.material_slots[0].material == material)
    check("link records the verified return", norm(bridge.link_path(cube)) == norm(verified_path))
    check("no stray imported object", mesh_count() == 1, mesh_count())
    check("verified file retained", os.path.isfile(verified_path))
    check("second pull has nothing to do", bridge.pull(bpy.context) == [])
    check("the model is exactly the size sent", abs(bridge._diagonal(cube) - sent_diagonal) < 0.02)

    # ---- settled(): does the file stop growing? --------------------------------
    # 3D-Coat's AppLink export writes the model and the signal itself, and the signal can
    # land while the model is still being written.  Importing that found no objects (or
    # half a mesh) and used to fill the log with one traceback per watcher tick.
    stable = os.path.join(os.path.dirname(back_path), "stable.obj")
    write(stable, "o cube\nv 0 0 0\n")
    check("a file nobody is writing has settled", bridge.settled(stable) is True, stable)
    growing = os.path.join(os.path.dirname(back_path), "growing.obj")
    write(growing, "o cube\n")
    real_sleep = bridge.time.sleep

    def still_arriving(_seconds):
        with open(growing, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("v 1 0 0\n")

    bridge.time.sleep = still_arriving
    try:
        check("a file that keeps growing has not settled", bridge.settled(growing) is False, growing)
    finally:
        bridge.time.sleep = real_sleep
    check("a file that is not there has not settled",
          bridge.settled(growing + ".missing") is False)

    breaking = os.path.join(os.path.dirname(back_path), "still-arriving.obj")
    write(breaking, "o Part\nv 0 0 0\n")
    write(signal, breaking + "\n")
    with patch.object(bridge, "settled", return_value=False), patch.object(transfer, "import_model") as imp:
        messages = bridge.pull(bpy.context)
        check("growing files stay queued", not imp.called and os.path.isfile(signal)
              and any("Waiting" in line for line in messages), messages)
    os.remove(signal)
    # ---- 3D-Coat's scale and axis: detected, then matched ----
    check("these compare coordinates exactly, so remesh stays off here",
          prefs.remesh is False, prefs.remesh)
    def obj_points(path):
        points = set()
        for line in read(path).splitlines():
            if line.startswith("v "):
                parts = line.split()
                points.add(tuple(round(float(value), 4) for value in parts[1:4]))
        return points

    applink_bases = applink._documents_bases
    prefs.coat_scale = 0.0
    prefs.axis_mode = "auto"

    check("without 3D-Coat's state the bridge stays neutral",
          bridge.transfer_scale(bpy.context)[0] == 1.0 and bridge.axis_swap(bpy.context) is None,
          (bridge.transfer_scale(bpy.context), bridge.axis_swap(bpy.context)))

    write_coat_state({"scene_scale": 100.0, "scene_units": "m", "swap_yz": True})
    scale, origin = bridge.transfer_scale(bpy.context)
    check("3D-Coat's reported numbers are used", scale == 100.0 and "3D-Coat" in origin, (scale, origin))
    check("its swap Y/Z option is picked up", bridge.axis_swap(bpy.context) is True,
          bridge.axis_swap(bpy.context))

    # the plain model, then the same model as 3D-Coat wants it
    prefs.coat_scale = 1.0
    prefs.axis_mode = "normal"
    plain_path = send_cycle(bpy.context)
    plain = obj_points(plain_path)
    prefs.coat_scale = 0.0
    prefs.axis_mode = "auto"
    scaled_path = send_cycle(bpy.context)
    scaled = obj_points(scaled_path)

    def biggest(points):
        return max(abs(value) for point in points for value in point)

    def normalised(points, factor):
        return {tuple(value / factor for value in point) for point in points}

    def same_points(left, right, tolerance=0.01):
        left, right = sorted(left), sorted(right)
        return len(left) == len(right) and all(
            all(abs(a - b) < tolerance for a, b in zip(one, other))
            for one, other in zip(left, right))

    check("the model is sent 100x bigger, as 3D-Coat's own scale demands",
          abs(biggest(scaled) / biggest(plain) - 100.0) < 0.5, (biggest(plain), biggest(scaled)))
    check("and the Y/Z axes really are swapped in the file",
          same_points(normalised(scaled, 100.0), {(x, z, y) for x, y, z in plain}),
          (sorted(plain)[:2], sorted(normalised(scaled, 100.0))[:2]))
    check("the send says what it did", "x100" in bridge.STATE["message"] and "swap Y/Z" in bridge.STATE["message"],
          bridge.STATE["message"])
    check("the log says where the scale came from",
          "units=" in read(applink.shared_log_path()), read(applink.shared_log_path()).splitlines()[-1:])



    # a manual scale still wins, and "normal" axis means untouched
    prefs.coat_scale = 2.5
    prefs.axis_mode = "normal"
    manual_path = send_cycle(bpy.context)
    manual = obj_points(manual_path)
    check("a manual scale overrides 3D-Coat's number",
          abs(biggest(manual) / biggest(plain) - 2.5) < 0.01, (biggest(plain), biggest(manual)))
    check("and no axis swap is applied then", same_points(normalised(manual, 2.5), plain),
          sorted(manual)[:2])

    prefs.coat_scale = 0.0
    prefs.axis_mode = "auto"

    # the units are what matters: centimetres need x100, millimetres x1000
    for units, expected in (("CENTIMETERS", 100.0), ("MILLIMETERS", 1000.0), ("METERS", 1.0)):
        write_coat_state({"scene_scale": 1.0, "scene_units": units, "swap_yz": False})
        check("3D-Coat units=%s means x%s" % (units, expected),
              abs(bridge.transfer_scale(bpy.context)[0] - expected) < 0.01,
              bridge.transfer_scale(bpy.context))
    write_coat_state({"scene_scale": 1.0, "scene_units": "FURLOGS", "swap_yz": False})
    check("an unknown unit name is not guessed at",
          bridge.transfer_scale(bpy.context)[0] == 1.0
          and "has not reported" in bridge.transfer_scale(bpy.context)[1],
          bridge.transfer_scale(bpy.context))
    # Units and axis are frozen for this send, including a manual scale override.
    write_coat_state({"scene_scale": 1.0, "scene_units": "CENTIMETERS", "swap_yz": False})
    send_cycle(bpy.context)
    back = read(job).splitlines()[1]
    shutil.copyfile(out_path, back)
    write_coat_state({"scene_scale": 1.0, "scene_units": "M", "swap_yz": True})
    write(signal, back + "\n")
    before = [v.co.copy() for v in cube.data.vertices]
    result = bridge.pull(bpy.context)
    check("a new unit report does not rotate or rescale an outstanding return",
          mesh_count() == 1 and all((v.co - pos).length < 1e-5 for v, pos in zip(cube.data.vertices, before)), result)
    check("the real exchange log records the batch",
          "bridge_send_" in read(applink.shared_log_path()) and "pull:" in read(applink.shared_log_path()))
    applink._documents_bases = applink_bases

    shutil.copyfile(out_path, back_path)
    back_path_fbx = applink.model_path(EXCHANGE, "fbx", name="bridge_back")
    # The other root is also watched. Unverified legacy returns are copies.
    own_app_signal = os.path.join(OTHER_ROOT, "CoatLink", "export.txt")
    write(own_app_signal, back_path + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("second root: app folder signal pulled",
          not os.path.isfile(own_app_signal) and any("BridgeCube" in m for m in messages), messages)

    own_root_signal = os.path.join(OTHER_ROOT, "export.txt")
    write(own_root_signal, back_path + "\n")
    bridge.pull(bpy.context, force=True)
    check("second root: plain export.txt pulled", not os.path.isfile(own_root_signal))

        # ---- self-describing formats keep their own units and axes ----
    recorded = []
    real_import = transfer.import_model

    def recording_import(path, fmt, overrides=None):
        recorded.append((fmt, dict(overrides or {})))
        return real_import(path, fmt, overrides)

    transfer.import_model = recording_import
    write_coat_state({"scene_scale": 1.0, "scene_units": "CENTIMETERS", "swap_yz": True})
    transfer.export_model(back_path, "obj", [cube], apply_modifiers=False)
    write(signal, back_path + "\n")
    bridge.pull(bpy.context, force=True)
    check("an OBJ return is converted out of 3D-Coat's units",
          abs(recorded[-1][1].get("global_scale", 1.0) - 0.01) < 1e-9, recorded[-1])
    check("and its axes are matched", recorded[-1][1].get("up_axis") == "Z", recorded[-1])

    fbx_path = applink.model_path(EXCHANGE, "fbx", name="bridge_back")
    write(fbx_path, "not a real fbx")
    write(signal, fbx_path + "\n")
    bridge.pull(bpy.context, force=True)
    check("an FBX return keeps its own units (no second conversion)",
          "global_scale" not in recorded[-1][1], recorded[-1])
    check("and its own axes",
          "up_axis" not in recorded[-1][1] and "forward_axis" not in recorded[-1][1], recorded[-1])
    transfer.import_model = real_import
    os.remove(fbx_path)
    write_coat_state({"scene_scale": 1.0, "scene_units": "CENTIMETERS", "swap_yz": False})

    # ---- an arriving object with no geometry at all is not left in the Outliner ----
    # 3D-Coat writes a group for every node it walked, and the node it wraps a Blender
    # import in carries no faces of its own.  Whatever the importer makes of that, an
    # object with nothing in it has no business in the artist's scene.
    real_import = transfer.import_model

    def import_with_an_empty_group(path, fmt, overrides=None):
        objects, dropped = real_import(path, fmt, overrides)
        wrapper = bpy.data.objects.new("bridge", bpy.data.meshes.new("bridge"))
        bpy.context.scene.collection.objects.link(wrapper)
        return objects + [wrapper], dropped

    transfer.import_model = import_with_an_empty_group
    transfer.export_model(back_path, "obj", [cube], apply_modifiers=False)
    write(signal, back_path + "\n")
    bridge.pull(bpy.context, force=True)
    transfer.import_model = real_import
    check("an arriving object with no geometry is not left in the Outliner",
          bpy.data.objects.get("bridge") is None,
          sorted(obj.name for obj in bpy.data.objects))
    try:
        with open(applink.shared_log_path(), encoding="utf-8") as handle:
            log_text = handle.read()
    except OSError:
        log_text = ""
    check("and the log says why it went", "dropped an empty group" in log_text, log_text[-160:])

# ---- a return 3D-Coat wrote into its own AppLink pool is still this trip's ----
    pool = os.path.join(OTHER_ROOT, "..", "3DC2Blender", "ApplinkObjects")
    os.makedirs(pool, exist_ok=True)
    pool_model = os.path.join(pool, "3DC015.fbx")
    shutil.copy(back_path, pool_model)
    pool_signal = os.path.join(OTHER_ROOT, "export.txt")
    write(pool_signal, pool_model + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("a return in another application's pool is ignored",
          any("outside our own folder" in m for m in messages), messages)
    check("its signal is left for the official AppLink", os.path.isfile(pool_signal), messages)
    os.remove(pool_signal)

    before_foreign = mesh_count()
    official = os.path.join(OTHER_ROOT, "Blender", "export.txt")
    write(official, os.path.join(OTHER_ROOT, "Blender", "001.fbx") + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("official AppLink signal left alone", os.path.isfile(official), messages)
    check("official signal did not import anything", mesh_count() == before_foreign, mesh_count())
    os.remove(official)

    foreign = os.path.join(EXCHANGE, "official_applink_model.obj")
    shutil.copy(back_path, foreign)
    write(signal, foreign + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("foreign path in the primary root kept", os.path.isfile(signal), messages)
    check("foreign model not imported", mesh_count() == before_foreign, mesh_count())
    os.remove(signal)

    # ---- one trip, one model: 3D-Coat leaves a signal in BOTH roots ----
    # (and the returned file matches no object, which is when a double import
    #  shows up as two copies in the scene rather than one replaced mesh)
    imported_paths = []
    real_import = transfer.import_model

    def counting_import(path, fmt, overrides=None):
        imported_paths.append(path)
        return real_import(path, fmt, overrides)

    transfer.import_model = counting_import
    lone_path = applink.model_path(EXCHANGE, "obj", name="lone_return")
    transfer.export_model(lone_path, "obj", [cube], apply_modifiers=False)
    both = [os.path.join(EXCHANGE, "CoatLink", "export.txt"),
            os.path.join(OTHER_ROOT, "CoatLink", "export.txt")]
    for target in both:
        write(target, lone_path + "\n")
    before = mesh_count()
    messages = bridge.pull(bpy.context, force=True)
    check("a signal in both roots imports the model exactly once", len(imported_paths) == 1,
          imported_paths)
    check("a legacy return creates one copy across both roots", mesh_count() == before + 1, (before, mesh_count()))
    check("both signals are consumed", not any(os.path.isfile(target) for target in both),
          [os.path.isfile(target) for target in both])
    check("and it is reported once", len([m for m in messages if "Pulled" in m]) <= 1, messages)
    transfer.import_model = real_import
    for obj in list(bpy.data.objects):          # drop what that test added
        if obj.type == "MESH" and obj.name != cube.name:
            bpy.data.objects.remove(obj, do_unlink=True)
    os.remove(lone_path)

    # A source can disappear while an importer is running. Keep a copy.
    doomed = bpy.data.objects.new("Vanishing", cube.data.copy())
    bpy.context.scene.collection.objects.link(doomed)
    bpy.ops.object.select_all(action="DESELECT")
    doomed.select_set(True)
    bpy.context.view_layer.objects.active = doomed
    send_cycle(bpy.context)
    back = read(job).splitlines()[1]
    shutil.copyfile(out_path, back)
    write(signal, back + "\n")
    def remove_source(*args, **kwargs):
        bpy.data.objects.remove(doomed, do_unlink=True)
        return real_import(*args, **kwargs)
    with patch.object(transfer, "import_model", remove_source):
        messages = bridge.pull(bpy.context)
    check("a source disappearing during import is not matched by name",
          any("missing" in item for item in messages), messages)
    bpy.ops.object.select_all(action="DESELECT")
    cube.select_set(True)
    bpy.context.view_layer.objects.active = cube
    # ---- a reference that goes stale during the import must not break the pull ----
    # (Blender invalidates Python references when an operator pushes an undo step,
    #  which is exactly what "StructRNA of type Object has been removed" means)
    real_import = transfer.import_model

    def stale_import(path, fmt, overrides=None):
        objects, dropped = real_import(path, fmt, overrides)
        for obj in objects:
            name, data = obj.name, obj.data
            bpy.data.objects.remove(obj, do_unlink=True)          # dead reference
            replacement = bpy.data.objects.new(name, data)         # same name, new struct
            bpy.context.scene.collection.objects.link(replacement)
        return objects, dropped        # ...and hand the dead ones back

    transfer.import_model = stale_import
    write(signal, back_path + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("a stale reference during the import is survived",
          any("Pulled" in message for message in messages), messages)
    check("and the pull is recorded in the shared log",
          "pull: Pulled" in read(applink.shared_log_path()),
          read(applink.shared_log_path()).splitlines()[-2:])
    transfer.import_model = real_import

    # ---- the watcher's timer and a click must not pull at the same time ----
    passes = []

    skipped_messages = []

    def reentrant_import(path, fmt, overrides=None):
        passes.append(path)
        # the watcher firing mid-flight: this one must come back empty-handed
        skipped_messages.extend(bridge.pull(bpy.context, force=True))
        return real_import(path, fmt, overrides)

    transfer.import_model = reentrant_import
    write(signal, back_path + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("a pull that arrives while one is running is skipped", len(passes) == 1, passes)
    check("and the skipped one says so",
          any("already running" in message for message in skipped_messages), skipped_messages)
    check("and the first one still finishes", any("Pulled" in message for message in messages), messages)
    transfer.import_model = real_import

    # ---- whatever 3D-Coat returns is read by its extension ----
    send_cycle(bpy.context)
    transfer.export_model(back_path_fbx, "fbx", [cube], apply_modifiers=False)
    write(signal, back_path_fbx + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("an FBX return is imported without any format setting",
          any("BridgeCube" in message for message in messages), messages)
    check("no extension.txt appears",
          not os.path.isfile(os.path.join(applink.app_folder(EXCHANGE), "extension.txt")))

    # ---- the watcher pulls on its own ----
    bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=6, radius=0.5)
    small = bpy.context.active_object
    transfer.export_model(back_path, "obj", [small], apply_modifiers=False)
    small_verts = len(small.data.vertices)
    bpy.data.objects.remove(small, do_unlink=True)
    write(signal, back_path + "\n")
    delay = watcher.poll(force=True)
    check("watcher returns the polling interval", abs(delay - watcher.INTERVAL) < 1e-6, delay)
    check("watcher imports an unverified return as a copy",
          len(cube.data.vertices) == 8 and any(obj.type == "MESH" and len(obj.data.vertices) == small_verts
                                                for obj in bpy.data.objects), bridge.status())

    prefs.auto_pull = False
    write(signal, back_path + "\n")
    watcher.poll(force=True)
    check("auto pull off leaves the signal alone", os.path.isfile(signal))
    os.remove(signal)
    prefs.auto_pull = True

    # ---- linking, unlinking, error paths, status ----
    check("unlink clears the link", _unlink_clears(cube))
    cube["coatlink_file"] = back_path

    prefs.exchange_folder = os.path.join(EXCHANGE, "does_not_exist")
    try:
        send_cycle(bpy.context)
        check("send fails loudly on a missing folder", False, "no exception")
    except RuntimeError as exc:
        check("send fails loudly on a missing folder", True, exc)
    prefs.exchange_folder = EXCHANGE

    check("status text set", bool(bridge.status(bpy.context)), bridge.status(bpy.context))
    check("details list the job file",
          any(line.startswith("Job file:") for line in bridge.detail_lines(bpy.context)),
          bridge.detail_lines(bpy.context))

    # ---- "Send to origin": the model lands on the other end's 0,0,0 (opt-in) ----
    # OBJ carries no transform of its own, so the only place the position can be
    # changed is the objects themselves, for the length of the export.  The shift is
    # recorded on them, which is what puts a returned model back where it came from.
    def file_bounds(path):
        """The file's own vertex coordinates: (low, high) per axis."""
        points = [[float(part) for part in line.split()[1:4]]
                  for line in read(path).splitlines() if line.startswith("v ")]
        if not points:
            return None
        return [(min(point[axis] for point in points), max(point[axis] for point in points))
                for axis in range(3)]

    def file_centre(path):
        bounds = file_bounds(path)
        return None if bounds is None else [(low + high) / 2.0 for low, high in bounds]

    def at(value, expected, tolerance=1e-4):
        return abs(value - expected) <= tolerance

    def placed_at(vector, where):
        return all(at(vector[index], where[index]) for index in range(3))

    def aim_at(obj):
        """Send exactly this object: the scope must not depend on what is selected."""
        prefs.scope = "selected"
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.context.view_layer.update()

    home = (4.0, -3.0, 1.5)
    home_length = math.sqrt(sum(part * part for part in home))
    # The file's own coordinates are what the checks below read, so pin the conversion
    # first: "swap" is the axis rule that leaves the file's numbers where the scene has
    # them, and a manual scale of 1 takes 3D-Coat's own number out of the picture.  The
    # last checks put a real conversion back on, because the shift has to survive that.
    prefs.axis_mode = "swap"
    prefs.coat_scale = 1.0
    probe = bpy.data.objects.new("OriginProbe", cube.data.copy())
    bpy.context.scene.collection.objects.link(probe)
    probe.location = home
    aim_at(probe)

    prefs.send_origin = False
    send_cycle(bpy.context)
    away = file_centre(out_path)
    check("without the option the model is sent from where it sits",
          away is not None and placed_at(away, home), away)
    check("and the trip records nothing", probe.get(bridge.OFFSET_KEY) is None,
          dict(probe.items()))

    prefs.send_origin = True
    aim_at(probe)
    send_cycle(bpy.context)
    centred = file_centre(out_path)
    check("with the option on the model is sent to the origin",
          centred is not None and placed_at(centred, (0.0, 0.0, 0.0)), centred)
    check("the status says where it went",
          "to origin (4, -3, 1.5)" in bridge.status(bpy.context), bridge.status(bpy.context))
    check("the shift is recorded on the object",
          [round(float(part), 4) for part in probe.get(bridge.OFFSET_KEY) or []] == list(home),
          probe.get(bridge.OFFSET_KEY))
    check("and the object is left exactly where it was",
          placed_at(probe.matrix_world.translation, home), tuple(probe.matrix_world.translation))
    check("none of the selection is left behind by the shift",
          len(cube.data.vertices) == len(probe.data.vertices), len(cube.data.vertices))

    # the return: 3D-Coat hands the model back from where it now sits, on its origin
    back_path = read(job).splitlines()[1]
    shutil.copy(out_path, back_path)
    write(signal, back_path + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("a returned model is put back where it was sent from",
          placed_at(probe.matrix_world.translation, home), tuple(probe.matrix_world.translation))
    check("and the result records it", any("origin kept" in m for m in bridge.STATE["result"]), messages)

    # a later send without the option drops the record, so the next return is not moved
    prefs.send_origin = False
    aim_at(probe)
    send_cycle(bpy.context)
    check("turning the option off drops the record",
          probe.get(bridge.OFFSET_KEY) is None, dict(probe.items()))
    back_path = read(job).splitlines()[1]
    shutil.copy(out_path, back_path)
    write(signal, back_path + "\n")
    bridge.pull(bpy.context, force=True)
    check("the original pivot is also retained without a shift",
          placed_at(probe.matrix_world.translation, home), tuple(probe.matrix_world.translation))
    back_path = applink.model_path(EXCHANGE, "obj", name="bridge_back")

    # unlinking stops the tracking, record included
    probe[bridge.OFFSET_KEY] = [1.0, 2.0, 3.0]
    bridge.clear_link(probe)
    check("unlink drops the shift record too", probe.get(bridge.OFFSET_KEY) is None,
          dict(probe.items()))

    # an export that fails must leave both the scene and the record alone.  A fresh
    # cube for this and the checks after it: its mesh sits on its own origin, which is
    # what makes "moved by its own position" measurable.
    bpy.ops.mesh.primitive_cube_add(size=2)
    fresh = bpy.context.active_object
    fresh.name = "OriginProbe2"
    fresh.location = home
    prefs.send_origin = True
    aim_at(fresh)
    transfer.export_model = failed_export
    try:
        send_cycle(bpy.context)
        check("a failed export still raises", False, "no exception")
    except RuntimeError:
        pass
    finally:
        transfer.export_model = real_export
    check("a failed export leaves the object where it was",
          placed_at(fresh.matrix_world.translation, home), tuple(fresh.matrix_world.translation))
    check("and records no trip", fresh.get(bridge.OFFSET_KEY) is None, dict(fresh.items()))

    # 3D-Coat's real conversion - 100x units and a Y-up file - must not upset it: the
    # objects are moved before the exporter converts them, so the model lands on the
    # origin in that file too
    prefs.axis_mode = "normal"
    prefs.coat_scale = 100.0
    prefs.send_origin = False
    aim_at(fresh)
    send_cycle(bpy.context)
    converted = file_centre(out_path)
    prefs.send_origin = True
    aim_at(fresh)
    send_cycle(bpy.context)
    converted_shifted = file_centre(out_path)
    check("the model still lands on the origin when the export is scaled and converted",
          converted_shifted is not None and placed_at(converted_shifted, (0.0, 0.0, 0.0)),
          converted_shifted)
    check("and the conversion really is in the plain file (100x out, other axis rule)",
          converted is not None
          and abs(math.sqrt(sum(part * part for part in converted)) - 100.0 * home_length) < 1.0,
          (converted, home_length))

    prefs.send_origin = False
    prefs.axis_mode = "auto"
    prefs.coat_scale = 0.0
    bpy.data.objects.remove(fresh, do_unlink=True)
    bpy.data.objects.remove(probe, do_unlink=True)

    # ---- "Replace in place": a return that must not touch the scene (opt-out) ----
    # The switch that keeps a pull from overwriting a model by name.  Off, the returned
    # model arrives as an object of its own and the object it came from keeps the
    # geometry it had - "the pull did nothing" would be the wrong conclusion, so the
    # pull says what it spared.
    was_remesh, was_replace = prefs.remesh, prefs.replace_in_place
    prefs.remesh = False                 # these checks count vertices, not sizes
    prefs.replace_in_place = False
    spare_mesh = bpy.data.meshes.new("ReplaceMe")
    spare_mesh.from_pydata([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [], [(0, 1, 2)])
    spare = bpy.data.objects.new("ReplaceMe", spare_mesh)
    bpy.context.scene.collection.objects.link(spare)
    aim_at(spare)
    spare_path = send_cycle(bpy.context)
    check("the send wrote the model it queued", os.path.isfile(spare_path), spare_path)
    check("the object a send went out with keeps its export alias",
          bridge.source_alias(spare) == "ReplaceMe", bridge.source_alias(spare))

    # 3D-Coat hands the same node back, denser, under the name it was sent as: Blender
    # turns that into "ReplaceMe.001", which is the name collision the matching exists
    # for - and the case a replacement would otherwise take by name
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=1.6)
    denser = bpy.context.active_object
    denser.name = spare.name
    denser_scale = bridge._diagonal(spare) / max(bridge._diagonal(denser), 1e-9)
    transfer.export_model(back_path, "obj", [denser], apply_modifiers=False,
                          overrides={"global_scale": denser_scale})
    dense_vertices = len(denser.data.vertices)
    bpy.data.objects.remove(denser, do_unlink=True)
    before_names = {obj.name for obj in bpy.data.objects}
    write(signal, back_path + "\n")
    messages = bridge.pull(bpy.context, force=True)
    arrived = [obj.name for obj in bpy.data.objects if obj.name not in before_names]
    check("with Replace in place off the return arrives as an object of its own",
          len(arrived) == 1 and arrived[0] != spare.name, arrived)
    check("and the object it came from keeps the geometry it had",
          len(spare.data.vertices) == 3, len(spare.data.vertices))
    check("the pull says why nothing took its place",
          any("replace is off" in message for message in messages), messages)
    check("and the log says the same",
          "replace is off" in read(applink.shared_log_path()),
          read(applink.shared_log_path()).splitlines()[-2:])

    for name in arrived:                 # drop what the opt-out left behind
        leftover = bpy.data.objects.get(name)
        if leftover is not None:
            bpy.data.objects.remove(leftover, do_unlink=True)

    # With the switch back on, that same return replaces it again: the switch has to be
    # the only difference between the two pulls.
    prefs.replace_in_place = True
    write(signal, back_path + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("a legacy dense return requires review even with replacement on",
          len(spare.data.vertices) == 3 and any("unverified source" in m for m in messages), messages)
    copies = [o for o in bpy.data.objects if o.name not in before_names]
    check("the dense return is retained for review",
          len(copies) == 1 and len(copies[0].data.vertices) == dense_vertices)
    for obj in copies:
        bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.objects.remove(spare, do_unlink=True)
    prefs.replace_in_place = was_replace
    prefs.remesh = was_remesh

    # ---- "Shaders as materials": every node keeps the shader it was sent with ----
    # A sculpt shader is display shading, and 3D-Coat's exporter writes no material
    # names at all ("usemtl " with nothing after it) - so the mapping arrives as a file
    # the 3D-Coat half leaves beside the model.  The file's own nameless material must
    # not block the assignment: without that allowance nothing would ever land, because
    # that is what every volume comes back carrying.
    was_shaders, was_strip, was_remesh_return = (prefs.shader_materials, prefs.strip_materials,
                                                 prefs.remesh)
    prefs.shader_materials, prefs.strip_materials, prefs.remesh = True, False, False
    returned = (("ClayNode", "JamaClay1", "FFE1AE75", "0.000000"),
                ("MetalNode", "Aluminum", "FF030304", "1.000000"),
                # what 3D-Coat really hands back, measured: the shader's place in its own
                # library - "PbrShaders/Gold2/mcubes" - with the preset it names
                ("GoldNode", "PbrShaders/Gold2/mcubes", "", ""),
                # and the shipped library holds this name twice, so the second one comes
                # with its place in the library as its name
                ("GoldNode2", "PbrShaders/#Metal/Gold2/mcubes", "", ""))
    presets = {"GoldNode": "Gold2", "GoldNode2": "Metal/Gold2"}
    sources = []
    for index, (node, _shader, _colour, _metalness) in enumerate(returned):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=6, radius=0.4 + 0.2 * index)
        sources.append(bpy.context.active_object)
        sources[-1].name = node
        # what 3D-Coat's exporter leaves on every sculpt volume: a material with no name
        sources[-1].data.materials.append(bpy.data.materials.new("Material"))
    transfer.export_model(back_path, "obj", sources, apply_modifiers=False)
    for obj in sources:
        bpy.data.objects.remove(obj, do_unlink=True)
    nameless = bpy.data.materials.get("Material")
    if nameless is not None and nameless.users == 0:
        bpy.data.materials.remove(nameless)      # the import brings its own copy along
    before_materials = {material.name for material in bpy.data.materials}
    write(applink.shader_map_path(back_path), json.dumps({
        "generated": "2026-09-24 12:00:00",
        "model": os.path.basename(back_path),
        "nodes": {returned[0][0]: {"shader": returned[0][1], "Color": returned[0][2],
                                   "Metalness": returned[0][3]},
                  returned[1][0]: {"shader": returned[1][1], "Color": returned[1][2],
                                   "Metallness": returned[1][3],      # 7 presets spell it so
                                   "Opacity": "0.5",
                                   "color_from_texture": True},
                  returned[2][0]: {"shader": returned[2][1], "preset": presets["GoldNode"]},
                  returned[3][0]: {"shader": returned[3][1], "preset": presets["GoldNode2"]}}},
        sort_keys=True))
    write(signal, back_path + "\n")
    bridge.pull(bpy.context, force=True)

    def slot_of(name):
        obj = bpy.data.objects.get(name)
        if obj is None or not obj.material_slots or not obj.material_slots[0].material:
            return ""
        return obj.material_slots[0].material.name

    clay, metal = bpy.data.materials.get(returned[0][1]), bpy.data.materials.get(returned[1][1])
    check("a material is named after each shader the nodes came with",
          clay is not None and metal is not None,
          [material.name for material in bpy.data.materials])
    check("and each node carries its own shader's material",
          slot_of(returned[0][0]) == returned[0][1] and slot_of(returned[1][0]) == returned[1][1],
          (slot_of(returned[0][0]), slot_of(returned[1][0])))
    check("the material records which shader it stands for",
          clay.get(bridge.SHADER_KEY) == returned[0][1], clay.get(bridge.SHADER_KEY))
    shaded = next(node for node in clay.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    linear = bridge._shader_colour(returned[0][2])
    check("the preset's colour lands on the Principled node, converted for Blender",
          abs(shaded.inputs["Base Color"].default_value[0] - linear[0]) < 1e-5,
          (list(shaded.inputs["Base Color"].default_value), linear))
    metallic = next(node for node in metal.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    check("metallic comes from the preset, under either spelling of the id",
          abs(metallic.inputs["Metallic"].default_value - 1.0) < 1e-5,
          metallic.inputs["Metallic"].default_value)
    check("and so does the opacity, as alpha",
          abs(metallic.inputs["Alpha"].default_value - 0.5) < 1e-5,
          metallic.inputs["Alpha"].default_value)
    check("a texture-driven shader still carries the preset's own stored colour",
          all(abs(a - b) < 1e-5 for a, b in zip(metallic.inputs["Base Color"].default_value,
                                                 bridge._shader_colour(returned[1][2]))),
          (list(metallic.inputs["Base Color"].default_value),
           bridge._shader_colour(returned[1][2])))
    left_behind = ({material.name for material in bpy.data.materials}
                   - before_materials
                   - {entry[1] for entry in returned[:2]} - set(presets.values()))
    check("the file's own nameless material is dropped, not left as an orphan",
          not left_behind, sorted(left_behind))

    # The measured shape of what 3D-Coat hands back is a library path.  The name to use is
    # the preset it points at - not the path, and not the shader *file* inside the preset,
    # which every preset of that family shares.
    library = returned[2][1]
    check("a library path names the material after the preset it points at",
          slot_of(returned[2][0]) == presets["GoldNode"]
          and bpy.data.materials.get(presets["GoldNode"]) is not None,
          (slot_of(returned[2][0]), [material.name for material in bpy.data.materials]))
    check("neither the path nor the shader file inside it becomes a material name",
          bpy.data.materials.get(library) is None and bpy.data.materials.get("mcubes") is None,
          [material.name for material in bpy.data.materials])
    check("without the preset, the name comes from the path's own preset part",
          bridge._shader_material_name({}, library) == presets["GoldNode"]
          and bridge._shader_material_name({}, "Aluminum") == "Aluminum",
          (bridge._shader_material_name({}, library),
           bridge._shader_material_name({}, "Aluminum")))
    # Two presets can share a name - the shipped library holds "Gold2" twice - so the name
    # that arrives is used as it is, and the two never end up sharing one material.
    check("the name the map gives is the name the material gets, qualifier and all",
          slot_of(returned[3][0]) == presets["GoldNode2"]
          and bpy.data.materials.get(presets["GoldNode2"]) is not None,
          (slot_of(returned[3][0]), [material.name for material in bpy.data.materials]))
    check("two presets of one name end up as two materials, not one",
          bpy.data.materials.get(presets["GoldNode"]) is not
          bpy.data.materials.get(presets["GoldNode2"])
          and slot_of(returned[2][0]) == presets["GoldNode"],
          (presets["GoldNode"], presets["GoldNode2"], slot_of(returned[2][0])))

    # someone's own material on a node the bridge already touched stays theirs
    own = bpy.data.materials.new("MyOwn")
    clay_node = bpy.data.objects.get(returned[0][0])
    clay_node.data.materials.clear()
    clay_node.data.materials.append(own)
    pending_before = set(bridge.STATE["review"])
    write(applink.shader_map_path(back_path), json.dumps({"nodes": {
        returned[0][0]: {"shader": "Copper"},
        returned[1][0]: {"shader": returned[1][1]}}}, sort_keys=True))
    write(signal, back_path + "\n")
    bridge.pull(bpy.context, force=True)
    check("a material someone made themselves is never written over",
          slot_of(returned[0][0]) == "MyOwn", slot_of(returned[0][0]))
    pending_now = set(bridge.STATE["review"])
    check("an unverified later return remains a separate copy",
          any(name.startswith(clay_node.name + ".") and bpy.data.objects[name].data != clay_node.data
              for name in pending_now - pending_before), sorted(pending_now - pending_before))
    check("previous unreviewed copies remain in the review list",
          clay_node.name in pending_before and pending_before < pending_now)
    check("the same shader pulled twice reuses one material, no .001 copies",
          bpy.data.materials.get("%s.001" % returned[1][1]) is None,
          [material.name for material in bpy.data.materials])

    prefs.shader_materials = False
    write(applink.shader_map_path(back_path), json.dumps({"nodes": {
        returned[1][0]: {"shader": "Chrome"}}}, sort_keys=True))
    write(signal, back_path + "\n")
    bridge.pull(bpy.context, force=True)
    check("with the switch off nothing is added or replaced",
          bpy.data.materials.get("Chrome") is None and slot_of(returned[1][0]) == returned[1][1],
          [material.name for material in bpy.data.materials])

    write(applink.shader_map_path(out_path), json.dumps({"nodes": {}}))
    bpy.ops.mesh.primitive_cube_add()
    aim_at(bpy.context.active_object)
    send_cycle(bpy.context)
    check("an independent send preserves legacy return metadata",
          os.path.isfile(applink.shader_map_path(out_path)),
          applink.shader_map_path(out_path))

    for _node, _shader, _colour, _metalness in returned:
        gone = bpy.data.objects.get(_node)
        if gone is not None:
            bpy.data.objects.remove(gone, do_unlink=True)
    bpy.data.materials.remove(own)
    prefs.shader_materials = was_shaders
    prefs.strip_materials = was_strip
    prefs.remesh = was_remesh_return

    # ---- links written by an earlier build keep working ----
    # Until the module was renamed to `coatlink`, these keys were `coat_bridge_*`.  A
    # scene saved back then must still look linked: otherwise the next returned model is
    # imported as a *new* object instead of replacing the one it came from.  Reads accept
    # both keys, writes use the new ones, unlink clears both.
    legacy = bpy.data.objects.new("legacy", None)
    bpy.context.scene.collection.objects.link(legacy)
    legacy["coat_bridge_file"] = back_path
    legacy["coat_bridge_source_name"] = "Cube"
    check("a link written by an earlier build is still readable",
          bridge.link_path(legacy) == back_path, bridge.link_path(legacy))
    check("and so is its export alias",
          bridge.source_alias(legacy) == "Cube", bridge.source_alias(legacy))
    check("the details count it as linked",
          any("legacy" in line for line in bridge.detail_lines(bpy.context)),
          bridge.detail_lines(bpy.context))
    bridge.adopt_link(legacy)
    check("touching it moves the link onto the new keys",
          legacy.get("coatlink_file") == back_path
          and legacy.get("coatlink_source_name") == "Cube", dict(legacy.items()))
    check("unlink clears an old-build link too", _unlink_clears(legacy))
    bpy.data.objects.remove(legacy)


    # ---- Export leaves the user's selection and active object alone ---------------
    # Selecting what it writes is what an exporter does, and the send itself has already
    # picked a possibly different active object.  Neither is ours to keep.
    room_a = bpy.data.objects.new("SelectA", bpy.data.meshes.new("SelectAMesh"))
    room_b = bpy.data.objects.new("SelectB", bpy.data.meshes.new("SelectBMesh"))
    for item in (room_a, room_b):
        item.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
        bpy.context.scene.collection.objects.link(item)
    was_scope = prefs.scope
    prefs.scope = "scene"
    bpy.ops.object.select_all(action="DESELECT")
    room_b.select_set(True)
    bpy.context.view_layer.objects.active = room_b
    before_selection = {item.name for item in bpy.context.view_layer.objects if item.select_get()}
    send_cycle(bpy.context)
    after_selection = {item.name for item in bpy.context.view_layer.objects if item.select_get()}
    check("Export puts the user's selection back",
          after_selection == before_selection, (before_selection, after_selection))
    check("and the active object with it",
          bpy.context.view_layer.objects.active is room_b,
          bpy.context.view_layer.objects.active)
    prefs.scope = was_scope
    # With nothing reported about the other end's units, no conversion is applied - and a
    # silent 1:1 is how a model arrives 100x out.  The status line has to say so.
    was_dirs = applink.coat_data_dirs
    applink.coat_data_dirs = lambda: []
    try:
        send_cycle(bpy.context)
        said = bridge.STATE.get("message", "")
    finally:
        applink.coat_data_dirs = was_dirs
    check("a send that cannot know the units says so", "units unknown" in said, said)
    for item in (room_a, room_b):
        bpy.data.objects.remove(item, do_unlink=True)

    # ---- an export.txt written in another encoding -----------------------------------
    # 3D-Coat writes the path itself, and on Windows that can be UTF-16 or the machine's
    # own code page.  Reading every one of them as UTF-8 does not raise - it produces
    # mojibake that then looks like a file that is not there.
    wanted = os.path.normpath(os.path.join(EXCHANGE, "bridge.obj"))
    utf16_file = os.path.join(EXCHANGE, "export_utf16.txt")
    with open(utf16_file, "wb") as handle:
        handle.write((wanted + "\n").encode("utf-16"))
    check("a UTF-16 export.txt is read for what it is",
          applink.read_export_paths(utf16_file) == [wanted],
          applink.read_export_paths(utf16_file))
    bom_file = os.path.join(EXCHANGE, "export_bom.txt")
    with open(bom_file, "wb") as handle:
        handle.write(b"\xef\xbb\xbf" + (wanted + "\n").encode("utf-8"))
    check("a byte-order mark does not become part of the path",
          applink.read_export_paths(bom_file) == [wanted],
          applink.read_export_paths(bom_file))
    accented = os.path.join(EXCHANGE, "export_cp1252.txt")
    with open(accented, "wb") as handle:
        handle.write("C:\\Users\\Ren\u00e9\\bridge.obj\n".encode("cp1252"))
    check("a path in the machine's own code page survives",
          applink.read_export_paths(accented)
          == [os.path.normpath("C:\\Users\\Ren\u00e9\\bridge.obj")],
          applink.read_export_paths(accented))

    # ---- two 3D-Coat data folders: the newest state file is the truth ---------------
    # An older install can leave its own data folder beside the current one, each with a
    # state file.  Reading the first one found reported units and scene scale the running
    # 3D-Coat had long replaced - how a model arrives 100x out with nothing to explain it.
    state_home = tempfile.mkdtemp(prefix="coat_state.")
    stale_dir = os.path.join(state_home, "old")
    fresh_dir = os.path.join(state_home, "new")
    for folder in (stale_dir, fresh_dir):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "CoatLink.json"), "w", encoding="utf-8") as handle:
            handle.write("{}")
    write(os.path.join(stale_dir, "CoatLink.json"),
          json.dumps({"coat": {"scene_units": "MILLIMETERS", "scene_scale": 1.0}}))
    write(os.path.join(fresh_dir, "CoatLink.json"),
          json.dumps({"coat": {"scene_units": "CENTIMETERS", "scene_scale": 1.0}}))
    os.utime(os.path.join(fresh_dir, "CoatLink.json"),
             (os.path.getmtime(os.path.join(stale_dir, "CoatLink.json")) + 60,) * 2)
    was_dirs = applink.coat_data_dirs
    applink.coat_data_dirs = lambda: [stale_dir, fresh_dir]
    try:
        chosen = applink.coat_state()
    finally:
        applink.coat_data_dirs = was_dirs
    check("the newest 3D-Coat state file is the one believed",
          chosen.get("scene_units") == "CENTIMETERS",
          (chosen.get("scene_units"), [stale_dir, fresh_dir]))

    # ---- a shader whose name the user already used --------------------------------
    # The material standing for a shader is reused by name, but only when it is one this
    # bridge made: handing the user's own "Copper" to an arriving object would both
    # misrepresent the shader and write no parameters into it.
    theirs = bpy.data.materials.new("Copper")
    theirs.use_nodes = True
    theirs_surface = next(node for node in theirs.node_tree.nodes
                          if node.type == "BSDF_PRINCIPLED")
    theirs_surface.inputs["Base Color"].default_value = (0.0, 0.5, 0.0, 1.0)
    ours = bridge._shader_material("Copper", {"Color": 0xFF8E4E, "Metalness": 1.0})
    check("a shader whose name is taken gets a material of its own",
          ours is not theirs and ours is not None
          and ours.get(bridge.SHADER_KEY) is not None
          and ours.get(bridge.SHADER_KEY) != theirs.get(bridge.SHADER_KEY),
          (ours.name, theirs.name, ours is theirs,
           sorted(m.name for m in bpy.data.materials if "Copper" in m.name)))
    check("and the user's material is left exactly as it was",
          theirs.get(bridge.SHADER_KEY) is None
          and theirs.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value[1] == 0.5,
          theirs.get(bridge.SHADER_KEY))
    again = bridge._shader_material("Copper", {"Color": 0xFF8E4E, "Metalness": 1.0})
    check("a second pull finds the same material instead of making another",
          again is ours, (ours.name, again.name))

    # A legacy paint.json must not clear an artist's node tree or bypass Without materials.
    user_node = theirs.node_tree.nodes.new("ShaderNodeTexNoise")
    user_node.name = "UserNoise"
    original_nodes = set(theirs.node_tree.nodes.keys())
    prefs.strip_materials = True
    write(os.path.join(os.path.dirname(back_path), "paint.json"),
          json.dumps({"materials": [{"name": theirs.name}]}))
    write(applink.shader_map_path(back_path), json.dumps({"nodes": {"Part": {"shader": "Gold"}}}))
    write(back_path, "o Part\nv 0 0 0\nv 0 1 0\nv 1 0 0\nf 1 2 3\n")
    write(signal, back_path + "\n")
    existing = set(bpy.data.objects.keys())
    messages = bridge.pull(bpy.context)
    additions = [o for o in bpy.data.objects if o.name not in existing]
    check("a legacy paint manifest cannot modify existing materials",
          set(theirs.node_tree.nodes.keys()) == original_nodes, messages)
    check("Without materials disables both paint and shader paths",
          len(additions) == 1 and not additions[0].material_slots, messages)
    check("retry never duplicates a committed return", not bridge.pull(bpy.context))
    prefs.strip_materials = False
    before = mesh_count()
    write(signal, out_path + "\n")
    messages = bridge.pull(bpy.context, force=True)
    check("stale outbound models are never read back", mesh_count() == before
          and any("Ignored outbound" in m for m in messages), messages)

def _unlink_clears(cube):
    from coatlink import bridge  # main()'s import is local to main()
    cube["coatlink_file"] = "something"
    cube["coat_bridge_file"] = "something from the older build"
    for obj in bpy.context.selected_objects:
        obj.select_set(False)
    cube.select_set(True)
    bpy.context.view_layer.objects.active = cube
    bpy.ops.coatlink.unlink()
    left = [key for key in (bridge.LINK_KEY, bridge.LEGACY_LINK_KEY,
                            bridge.SOURCE_KEY, bridge.LEGACY_SOURCE_KEY)
            if key in cube.keys()]
    return not bridge.link_path(cube) and not left


try:
    main()
except Exception:
    import traceback
    traceback.print_exc()
    RESULTS.append({"name": "suite ran", "ok": False, "detail": traceback.format_exc().splitlines()[-1]})

failed = [item for item in RESULTS if not item["ok"]]
print("\nRESULT: %d/%d checks passed" % (len(RESULTS) - len(failed), len(RESULTS)))
if REPORT:
    with open(REPORT, "w", encoding="utf-8") as handle:
        json.dump({"passed": len(RESULTS) - len(failed), "total": len(RESULTS), "checks": RESULTS},
                  handle, indent=2)
for item in failed:
    print("FAILED: %s -- %s" % (item["name"], item["detail"]))
sys.stdout.flush()
os._exit(1 if failed else 0)
