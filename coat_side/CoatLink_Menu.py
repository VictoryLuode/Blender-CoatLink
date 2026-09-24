# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - the Qt menu entry point.  Runs when the user picks
# ``Scripts > CoatLink > CoatLink menu``.  3D-Coat imports a script as a module and
# then runs it, so the call at the bottom is unconditional, exactly like every other
# entry file in this folder.
#
# The Qt menu itself lives in CoatLinkQtMenu; this file only makes sure the folder is
# importable and that a *second* click runs again (see _allow_rerun).

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else ""
if _HERE and _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import CoatLinkLib as lib

lib.log("entry CoatLink_Menu as %r" % __name__)
lib.run_action("CoatLink_Menu")


def _allow_rerun():
    """3D-Coat imports a script by module name and Python then caches it, so a
    second click on the same menu item / tool button would do nothing.

    Dropping ourselves from sys.modules makes the next click import and run this
    file again - but only from the NEXT FRAME, never during the import itself
    (popping mid-import makes the importer raise KeyError).
    """
    if __name__ in ("__main__", "<run_path>"):
        return  # runpy and direct execution cache nothing
    try:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, lambda: sys.modules.pop(__name__, None))
    except Exception:
        pass  # no Qt in this build: the entry simply runs once per session


_allow_rerun()
