# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - the Qt front end.  Copyright (C) 2026 VictoryLuode
#
# 3D-Coat's own UI is not Qt: its panel widgets are the host's SimpleWidgets, which is
# where the crash on a native-panel redraw comes from (ClassEditorUI.cpp:1443).  This
# front end draws the same controls with PySide6 instead, so nothing in it goes through
# that path.  It is a *front end* and nothing else: every action it offers is a method
# of the panel class, and every value it shows comes from the same state helpers, so the
# two cannot drift apart on what an export means.
#
# Why a menu and not a floating panel: a top-level window would have to be parented to a
# window that is not Qt, so it would float over the host, take focus from it, and stop
# looking like part of it.  A menu opened at the cursor is the shape the Blender half
# already has - one entry, everything under it - and it never takes focus at all.
#
# Nothing in here may raise: a broken UI must not be able to take 3D-Coat down with it.
# Every failure ends up in CoatLink.log and leaves the host exactly as it was.
import os

try:
    # QAction and QActionGroup live in QtGui, not QtWidgets - asking QtWidgets for them
    # fails the whole import and leaves every name None, which is a menu that silently
    # does nothing.  Hence QT_IMPORT_ERROR: a Qt-less build gets a reason in the log.
    from PySide6.QtGui import QAction, QActionGroup, QCursor
    from PySide6.QtWidgets import QApplication, QInputDialog, QMenu

    QT_IMPORT_ERROR = ""
except Exception as exc:                              # pragma: no cover - no Qt here
    QAction = QActionGroup = QCursor = QApplication = QInputDialog = QMenu = None
    QT_IMPORT_ERROR = "%s: %s" % (type(exc).__name__, exc)

from CoatLinkLib import (KIND_LABELS, KINDS, SEND_SCOPE_LABELS, SEND_SCOPES,
                         CoatLinkPanel, app_folder, export_kind, log, primary_root,
                         reduction_percent, send_scope, set_export_kind,
                         set_reduction_percent, set_send_scope)

#: The row 3D-Coat shows for us in its menus: one word, like the Blender half's button.
MENU_LABEL = "CoatLink"

#: Light, because that is how the artist asked for it: a light menu with dark text, a
#: thin border and no gradient.  Qt does not follow 3D-Coat's own skin - it is not the
#: host's toolkit - so it has to be told what to look like.
STYLESHEET = """
QMenu { background-color: #f4f4f4; color: #1e1e1e; border: 1px solid #b8b8b8; padding: 4px; }
QMenu::item { padding: 4px 22px 4px 22px; }
QMenu::item:selected { background-color: #cfe4f7; color: #101010; }
QMenu::item:disabled { color: #8a8a8a; }
QMenu::separator { height: 1px; background: #d0d0d0; margin: 4px 8px; }
QMenu::indicator { width: 12px; height: 12px; }
"""


def _labels(text):
    """Split a panel-DSL choice list into menu labels.

    The DSL marks every label it wants translated with a '#' of its own - the kinds are
    written "#sculpt object|#paint object" - so splitting on the bar leaves the second
    '#' in place unless each part is cleaned.  A stray '#' in a menu is a typo the user
    sees; the test caught exactly that.
    """
    return [part.lstrip("#").strip() for part in text.split("|")]


def _readonly(menu, text):
    """A line of the readout: visible, greyed, and never clickable."""
    action = QAction(text, menu)
    action.setEnabled(False)
    menu.addAction(action)
    return action


def _status_lines(panel):
    """The same readout the native panel shows, in the same order (docs/menus.md)."""
    lines = [panel.SizeLabel,
             getattr(panel, "StatsLabel", "Snapshot unavailable"),
             getattr(panel, "ModeLabel", "")]
    return [line for line in lines if line]


def _choice_menu(parent, title, values, labels, current, on_pick):
    """A submenu of exclusive choices: the droplist, as a menu."""
    submenu = parent.addMenu(title)
    group = QActionGroup(submenu)
    group.setExclusive(True)
    for value, label in zip(values, labels):
        action = submenu.addAction(label)
        action.setCheckable(True)
        action.setChecked(value == current)
        group.addAction(action)
        action.triggered.connect(lambda _checked=False, picked=value: on_pick(picked))
    return submenu


def _reduction_menu(parent, on_pick):
    """The number field, as a menu: the usual steps, and whatever else you type."""
    submenu = parent.addMenu("Reduction percent")
    current = reduction_percent()
    group = QActionGroup(submenu)
    group.setExclusive(True)
    steps = [0, 25, 50, 75]
    if current not in steps:
        steps.append(current)
    steps.sort()
    for percent in steps:
        action = submenu.addAction("%d%%" % percent)
        action.setCheckable(True)
        action.setChecked(percent == current)
        group.addAction(action)
        action.triggered.connect(lambda _checked=False, value=percent: on_pick(value))
    submenu.addSeparator()

    def ask():
        value, accepted = QInputDialog.getInt(
            None, "CoatLink - reduction percent",
            "Removed on the way out, 0 = 3D-Coat's own dialog decides:", current, 0, 100, 1)
        if accepted:
            on_pick(int(value))

    submenu.addAction("Custom...").triggered.connect(ask)
    return submenu


def build_menu(state, actions):
    """The whole menu, as data-in / data-out so it can be built without a host.

    ``state`` carries what the menu says, ``actions`` what it does; both are filled in
    by :func:`show`.  Tests build the same menu against a fake state and a recording
    action table, which is why nothing in here reads 3D-Coat or the disk itself.
    """
    menu = QMenu()
    menu.setStyleSheet(STYLESHEET)

    for line in state.get("status", []):
        _readonly(menu, line)
    menu.addSeparator()

    menu.addAction("Export").triggered.connect(actions["export"])
    menu.addAction("Import").triggered.connect(actions["import"])
    menu.addSeparator()

    export_menu = menu.addMenu("Export options")
    _choice_menu(export_menu, "Export type", KINDS, _labels(KIND_LABELS),
                 state["kind"], actions["set_kind"])
    if state["kind"] != "paint":
        # No range in paint mode: 3D-Coat's own dialog decides which paint objects it
        # writes, so a control for it could not do anything (see CoatLinkPanel.ui()).
        _choice_menu(export_menu, "Export range", SEND_SCOPES, _labels(SEND_SCOPE_LABELS),
                     state["scope"], actions["set_scope"])
    _reduction_menu(export_menu, actions["set_reduction"])

    import_menu = menu.addMenu("Import options")
    import_menu.addAction("Selected To Voxel").triggered.connect(actions["voxelize"])

    setup_menu = menu.addMenu("Setup")
    setup_menu.addAction("Detect").triggered.connect(actions["detect"])
    setup_menu.addAction("Open folder").triggered.connect(actions["open_folder"])
    setup_menu.addAction("Start Blender").triggered.connect(actions["start_blender"])
    setup_menu.addAction("Remove tool buttons").triggered.connect(actions["remove_launcher"])
    menu.addSeparator()

    menu.addAction("Copy details").triggered.connect(actions["copy_details"])
    return menu


def _actions(panel):
    return {
        "export": panel.SendToBlender,
        "import": panel.PullFromBlender,
        "voxelize": panel.SelectedToVoxel,
        "detect": panel.Detect,
        "open_folder": panel.OpenFolder,
        "start_blender": panel.StartBlender,
        "remove_launcher": panel.RemoveLauncher,
        "copy_details": panel.CopyDetails,
        "set_kind": lambda value: set_export_kind(value),
        "set_scope": lambda value: set_send_scope(value),
        "set_reduction": lambda value: set_reduction_percent(value),
    }


def show():
    """Open the menu at the cursor.  Returns True when it was shown."""
    if QApplication is None:
        log("qt menu: PySide6 is not importable in this build (%s)" % (QT_IMPORT_ERROR or "no reason recorded"))
        return False
    app = QApplication.instance()
    if app is None:
        log("qt menu: no Qt application in this process - is 3D-Coat's Qt loaded?")
        return False
    try:
        panel = CoatLinkPanel()          # the same readout the native panel shows
        state = {"status": _status_lines(panel),
                 "kind": export_kind(),
                 "scope": send_scope()}
        menu = build_menu(state, _actions(panel))
    except Exception as exc:
        log("qt menu: not built (%s: %s)" % (type(exc).__name__, exc))
        return False
    try:
        menu.exec(QCursor.pos())
        return True
    except Exception as exc:
        log("qt menu: %s: %s" % (type(exc).__name__, exc))
        return False
