# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - run inside 3D-Coat after an AppLink import (as <root>/import.py).
#
"""AppLink callback. Only the installed bridge can identify this batch's nodes.

A missing extension or a legacy name leaves the tree as the host imported it.
This script is also safe to run twice if both AppLink hooks are executed.
"""

import os
import re
import sys
import time
from datetime import datetime

#: the parent 3D-Coat creates is named after the model file
MODEL_STEM = "bridge"

#: Set to True by the Blender side when the job asks for a voxel import (`[vox]`).
#: 3D-Coat has been landing multi-object imports in *surface* mode whatever the mode
#: line says, so when voxel was asked for, this makes sure it is what arrives.  The
#: flag is baked into the copy that goes into the exchange folder; the file itself
#: stays neutral so it can be read and tested.
VOXELIZE = False

#: same file the 3D-Coat side writes, so both halves of a trip land in one log
LOG_NAME = "CoatLink.log"

#: 3D-Coat runs a file with this name when it finds one beside the job file, and deletes
#: it - with the job file - once the import is through.  It is the documented way to run
#: a script after an AppLink import, and the only one that works: the `[pythonfile ...]`
#: line the job file also carries is read but not executed on 2025.17.
IMPORT_SHIM_NAME = "import.py"

#: The generated import.py.  @HELPER@ / @MARKER@ are replaced with absolute paths: it is
#: not known whether 3D-Coat gives this file a `__file__`, and baking the paths in cannot
#: be wrong.  It says it ran before it does anything, because "3D-Coat did not run it"
#: and "it ran and stopped at once" have to be told apart.  The helper is run by hand
#: rather than by its `__name__` guard, so a job file that starts this either as a script
#: or as a module still runs it exactly once.
IMPORT_SHIM = '''\
# Written by CoatLink for one job: 3D-Coat runs a file of this name when it finds it
# beside import.txt, then deletes it together with the job file.
HELPER = @HELPER@
MARKER = @MARKER@
BATCH = @BATCH@

import time

try:
    with open(MARKER, "w", encoding="utf-8", newline="\\n") as handle:
        handle.write("%s | import.py ran\\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
except Exception:
    pass

try:
    with open(HELPER, "r", encoding="utf-8") as handle:
        source = handle.read()
    namespace = {"__name__": "coatlink_after_import", "__file__": HELPER}
    exec(compile(source, HELPER, "exec"), namespace)
    if not BATCH or namespace["MODEL_STEM"] == "bridge_send_" + BATCH:
        namespace["main"]()
except Exception as exc:
    try:
        with open(MARKER, "a", encoding="utf-8", newline="\\n") as handle:
            handle.write("import.py could not run the helper: %r\\n" % (exc,))
    except Exception:
        pass
'''


def import_shim_source(helper_path, marker_path, batch=""):
    """The text of the import.py job's own script, with both paths baked in."""
    return (IMPORT_SHIM
            .replace("@HELPER@", repr(helper_path))
            .replace("@MARKER@", repr(marker_path))
            .replace("@BATCH@", repr(batch)))


def documents_folder():
    """Windows' own answer for the Documents folder, then the plain guess.

    Documents can be redirected (OneDrive, another drive), and 3D-Coat follows the
    real one - so this does too, instead of assuming ``~/Documents``.
    """
    override = os.environ.get("COATLINK_DOCS")
    if override:
        return override
    if sys.platform == "darwin":
        return os.path.expanduser("~")
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(1024)
        # CSIDL_PERSONAL = 5
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer) == 0 and buffer.value:
            return buffer.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def custom_data_folder():
    """A process-wide 3D-Coat data override need not be named 3DCoat."""
    folder = os.environ.get("COAT_FILES_PATH", "")
    return os.path.normpath(folder) if os.path.isabs(folder) else ""


def shared_log_path():
    """The log the 3D-Coat side and the Blender side both write to.

    The folder is the one 3D-Coat is actually using.  It is named after the version
    on recent builds (``3DCoat2025``, ``3DCoat2026``) and carried a hyphen in the
    4.x line, so it is looked up rather than assumed; the folder 3D-Coat has
    already written to wins, because that is the one in use.
    """
    # The running extension knows its actual data root, including a versioned
    # folder under Documents on macOS. Never import it just to write a log.
    installed = sys.modules.get("CoatLinkLib")
    if installed is not None:
        try:
            return installed.log_path()
        except Exception:
            pass
    custom = custom_data_folder()
    if custom:
        return os.path.join(custom, LOG_NAME)
    base = documents_folder()
    try:
        names = os.listdir(base)
    except OSError:
        names = []
    candidates = []
    for name in names:
        low = name.lower()
        if not (low.startswith("3dcoat") or low.startswith("3d-coat")):
            continue
        folder = os.path.join(base, name)
        if os.path.isdir(folder):
            candidates.append(folder)
    candidates.sort(key=lambda folder: (
        os.path.isfile(os.path.join(folder, "CoatLink.json")),
        os.path.basename(folder).lower()), reverse=True)
    folder = candidates[0] if candidates else os.path.join(base, "3DCoat")
    return os.path.join(folder, LOG_NAME)


def note(message):
    """Append one line to the shared log.  Never raises."""
    try:
        path = shared_log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("%s | 3dcoat | %s\n" % (
                datetime.now().isoformat(sep=" ", timespec="microseconds"), message))
    except Exception:
        pass


def helper_path():
    """This script's own path, or "" when 3D-Coat does not say what it ran."""
    for candidate in (globals().get("__file__"), sys.argv[0] if sys.argv else ""):
        if not candidate:
            continue
        try:
            return os.path.abspath(candidate)
        except Exception:
            pass
    return ""


def marker_path():
    """The note beside this script that says the helper ran at all."""
    path = helper_path()
    return (path + ".ran") if path else ""


def mark_started():
    '''Leave a trace before touching anything else.

    A build that ignores ``[pythonfile ...]`` leaves nothing behind, and so does a
    run whose log cannot be reached - from the outside the two look identical, which
    is why "did the step run at all?" stayed unproven for so long.  This writes a
    dated file next to the helper (a folder we know is writable: the Blender side
    just put the helper there) and, best effort, the same note in the shared log.

    It is evidence that the helper ran, and nothing more: it says nothing about
    whether the unparenting or the voxel step then succeeded.
    '''
    stamp = datetime.now().isoformat(sep=" ", timespec="microseconds")
    path = marker_path()
    if path:
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("%s | the after-import helper started\n" % stamp)
        except Exception:
            pass
    note("after-import helper started")



def main():
    mark_started()
    if not re.fullmatch(r"bridge_send_[0-9a-f]{32}", MODEL_STEM):
        note("automatic import left untouched: no transfer ID")
        return 0
    try:
        import CoatLinkLib
        path = os.path.join(os.path.dirname(helper_path()), "CoatLinkBridge", MODEL_STEM + ".obj")
        moved = CoatLinkLib.finish_automatic(path, voxelize=VOXELIZE)
        outcome = "%d moved" % moved if moved else "no nodes moved, import not verified by this step"
        note("after-import ran: %s, batch %s" % (outcome, MODEL_STEM))
        return moved
    except Exception as exc:
        note("automatic import not confirmed, check the installed extension: %s" % exc)
        return 0


if __name__ == "__main__":
    main()
