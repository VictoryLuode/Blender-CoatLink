# SPDX-License-Identifier: GPL-3.0-or-later
"""The Qt front end: the same commands, drawn by PySide6 instead of the host's widgets.

The native panel is built out of 3D-Coat's own widget engine, and that engine is where
the crash on a redraw comes from (ClassEditorUI.cpp:1443).  This front end is Qt, so it
does not go through that path at all.

What this test can prove without 3D-Coat open: the menu says what the state says, hides
what cannot be done (the range in paint mode), and that every action it offers is the
panel's own method - the front end must not have a second opinion about what an export
means.  PySide6 runs offscreen here (run_tests.sh sets QT_QPA_PLATFORM=offscreen), which
is also why show() is never called: opening a real menu would block until it is closed.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "coat_side"))
sys.path.insert(0, HERE)

import tempfile  # noqa: E402

import fake_coat  # noqa: E402

# the fake has to be installed before the library is imported: it is what stands in
# for `coat` and `CMD`, and the fake home keeps the state file out of the real one
TMP = tempfile.mkdtemp(prefix="coatlink-qt-menu-")
COAT, CMD = fake_coat.build_environment(TMP)  # noqa: E402

import CoatLinkLib as lib  # noqa: E402
import CoatLinkQtMenu as qt  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

FAILURES = []


def check(name, ok, detail=None):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else "  -> %r" % (detail,)))
    if not ok:
        FAILURES.append(name)


def shown(menu):
    """The labels the user sees, separators dropped."""
    return [action.text() for action in menu.actions() if action.text()]


def find(menu, text):
    for action in menu.actions():
        if action.text() == text:
            return action
    return None


def make_actions(record):
    """An action table that writes down what it was asked to do - and with what."""
    def plain(name):
        return lambda *_args, name=name: record.append(name)

    def valued(name):
        return lambda value, name=name: record.append((name, value))

    return {"export": plain("export"), "import": plain("import"),
            "voxelize": plain("voxelize"), "detect": plain("detect"),
            "open_folder": plain("open_folder"), "start_blender": plain("start_blender"),
            "remove_launcher": plain("remove_launcher"), "copy_details": plain("copy_details"),
            "set_kind": valued("set_kind"), "set_scope": valued("set_scope"),
            "set_reduction": valued("set_reduction")}


# --------------------------------------------------------------------------
# what the menu says
# --------------------------------------------------------------------------

record = []
state = {"status": ["Size: 1.00 m", "Snapshot: 3 object(s)", "Mode: Surface"],
         "kind": "sculpt", "scope": "selected"}
menu = qt.build_menu(state, make_actions(record))

check("the readout comes first", shown(menu)[:3] == state["status"], shown(menu))
check("and it is not clickable", not menu.actions()[0].isEnabled(), menu.actions()[0].isEnabled())
check("Export and Import are the first two things you can click",
      shown(menu)[3:5] == ["Export", "Import"], shown(menu))
check("the four blocks are named like the panel and the Blender half",
      [name for name in shown(menu) if name.endswith(("options", "Setup"))]
      == ["Export options", "Import options", "Setup"], shown(menu))
check("Copy details is there", "Copy details" in shown(menu), shown(menu))

# the droplists, as menus: the same values the panel offers
export_menu = find(menu, "Export options").menu()
kind_menu = find(export_menu, "Export type").menu()
check("Export type offers both kinds, by name",
      [action.text() for action in kind_menu.actions()] == ["sculpt object", "paint object"],
      [action.text() for action in kind_menu.actions()])
check("with the current one ticked",
      [action.isChecked() for action in kind_menu.actions()] == [True, False],
      [action.isChecked() for action in kind_menu.actions()])
scope_menu = find(export_menu, "Export range").menu()
check("Export range offers both scopes, by name",
      [action.text() for action in scope_menu.actions()] == ["Selected objects", "Visible objects"],
      [action.text() for action in scope_menu.actions()])
check("Reduction is a menu of steps, plus typing your own",
      [action.text() for action in find(export_menu, "Reduction percent").menu().actions()
       if action.text()] == ["0%", "25%", "50%", "75%", "Custom..."],
      [action.text() for action in find(export_menu, "Reduction percent").menu().actions()])

# picking a value must reach the state helper, not set something privately
record[:] = []
kind_menu.actions()[1].trigger()
scope_menu.actions()[1].trigger()
check("picking paint / visible hands the stored value to the state, not a label",
      record == [("set_kind", "paint"), ("set_scope", "scene")], record)

record[:] = []
find(menu, "Export").trigger()
find(menu, "Import").trigger()
check("Export and Import are wired to something", record == ["export", "import"], record)

# --------------------------------------------------------------------------
# what it does (and does not) offer in each mode
# --------------------------------------------------------------------------

paint = dict(state, kind="paint")
paint_menu = qt.build_menu(paint, make_actions([]))
paint_export = find(paint_menu, "Export options").menu()
check("no Export range in paint mode - 3D-Coat's own dialog decides which paint objects go",
      find(paint_export, "Export range") is None, shown(paint_export))
check("Export type is still there", find(paint_export, "Export type") is not None,
      shown(paint_export))
check("and the kind that was asked for is the ticked one",
      [action.isChecked() for action in find(paint_export, "Export type").menu().actions()]
      == [False, True],
      [action.isChecked() for action in find(paint_export, "Export type").menu().actions()])

# --------------------------------------------------------------------------
# the front end has no opinions of its own
# --------------------------------------------------------------------------

panel = lib.CoatLinkPanel()
mapped = qt._actions(panel)
check("Export runs the panel's own SendToBlender", mapped["export"] == panel.SendToBlender,
      mapped["export"])
check("Import runs the panel's own PullFromBlender", mapped["import"] == panel.PullFromBlender,
      mapped["import"])
check("Selected To Voxel runs the panel's own SelectedToVoxel",
      mapped["voxelize"] == panel.SelectedToVoxel, mapped["voxelize"])
check("Copy details runs the panel's own CopyDetails",
      mapped["copy_details"] == panel.CopyDetails, mapped["copy_details"])
check("and the readout is the panel's own lines",
      qt._status_lines(panel) == [line for line in
                                  [panel.SizeLabel, panel.StatsLabel, panel.ModeLabel] if line],
      qt._status_lines(panel))
check("the menu is light, as asked for", "#f4f4f4" in menu.styleSheet(), menu.styleSheet()[:60])

# the entry point 3D-Coat runs must exist and be honest about a Qt-less build
check("the panel can open the menu", hasattr(lib.CoatLinkPanel, "OpenQtMenu"),
      [name for name in dir(lib.CoatLinkPanel) if "Qt" in name])
check("its action is registered, so Scripts > CoatLink lists it",
      lib.ACTION_LABELS.get("CoatLink_Menu") == ("OpenQtMenu", "CoatLink menu"),
      lib.ACTION_LABELS.get("CoatLink_Menu"))
check("and it is not a second tool-strip button",
      "CoatLink_Menu" not in lib.TOOL_ACTIONS, lib.TOOL_ACTIONS)

# --------------------------------------------------------------------------
# the entry is declared to the *running* host, not only to the XML file
# --------------------------------------------------------------------------

inserted = []
COAT.ui.insertInMenu = lambda menu, item, script: inserted.append((menu, item, script))
COAT.ui.checkIfMenuItemInserted = lambda item: False
first = lib.register_menu_entry()
check("the Qt entry is inserted into the Scripts menu",
      inserted == [("Scripts", "CoatLink_Menu", lib.menu_entry_script())], inserted)
check("and the script it names is the entry file that shipped next to the library",
      inserted[0][2].endswith("CoatLink_Menu.py") and os.path.isfile(inserted[0][2]),
      inserted[0][2])
check("the call reports itself for the log", "inserted" in first, first)

inserted[:] = []
COAT.ui.checkIfMenuItemInserted = lambda item: True
again = lib.register_menu_entry()
check("nothing is inserted twice - a listed id shows up twice in the Scripts menu",
      inserted == [] and "already" in again, (inserted, again))

COAT.ui.checkIfMenuItemInserted = lambda item: (_ for _ in ()).throw(RuntimeError("no ui"))
broken = lib.register_menu_entry()
check("a host that cannot be asked is reported, never raised",
      "could not ask" in broken and inserted == [], broken)

inserted[:] = []
del COAT.ui.insertInMenu
COAT.ui.checkIfMenuItemInserted = lambda item: False
missing = lib.register_menu_entry()
check("and a host that cannot insert is reported too", "insert failed" in missing, missing)

# the XML file and the runtime insertion must not both carry the item
import CoatLinkMenu as _menu
check("the XML declares the panel entry only",
      [entry for entry, _script in _menu.MENU_IDS] == [lib.MENU_ID], _menu.MENU_IDS)

print()
if FAILURES:
    print("%d FAILED: %s" % (len(FAILURES), FAILURES))
    sys.exit(1)
print("ALL QT MENU TESTS PASSED")
