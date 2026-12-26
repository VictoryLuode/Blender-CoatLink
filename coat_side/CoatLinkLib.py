# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - 3D-Coat side of the model bridge.  Copyright (C) 2026 VictoryLuode
#
# A non-modal panel pinned to the top-right of the 3D-Coat viewport, with the
# same sections, in the same order and the same words, as the Blender add-on's
# menu:
#
#     Export / Import      hand this model to Blender, take what Blender sent
#     Export options       Export type, Export range, Reduction percent
#     Import options       Selected To Voxel - convert what is selected
#     Setup                Detect, Open folder, Start Blender, Remove launcher
#     Status               the object readouts, the last action, Copy details
#
# No descriptions under the controls: the labels say what they do, and a panel
# that explains itself in fine print stops reading like the Blender menu.  The
# words and the order of the sections are what make the two halves one product.
#
# The exchange layout is the one the Blender add-on uses:
#
#     <root>/import.txt                  Blender's job file (we consume it)
#     <root>/CoatLinkBridge/bridge.<ext>  the model Blender sent
#     <root>/CoatLinkBridge/export.txt    what we write to hand a model back
#
# 3D-Coat registers more than one exchange root, so both are handled.

import math
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import CoatLinkReceipts as receipts
import CoatLinkNodes as nodes
from CoatLinkMenu import TOOL_ACTIONS, TOOL_ROOMS

try:
    import CoatLinkScopedExport as scoped_export
except ImportError:  # older install without the helper
    scoped_export = None
import json
import re
import subprocess
import time
import textwrap

import coat

try:
    import CMD
except ImportError:  # the command module is optional at import time
    CMD = None

APP_FOLDER = "CoatLinkBridge"
#: what the export target was called before the rename.  3D-Coat lists a target
#: from the run.txt marker inside its folder, so the old name only leaves
#: File > Export To once that marker is gone - see retire_legacy_app_folders().
LEGACY_APP_FOLDERS = ("CoatLink",)
MODEL_NAME = "bridge"
PANEL_CAPTION = "CoatLink"
#: the format 3D-Coat hands back.  Its own AppLink export uses FBX anyway, so
#: there is nothing to choose - Blender reads the returned file by extension.
#: The model 3D-Coat hands back.  OBJ both ways on purpose: the axis rule then
#: applies to both directions identically.  (An FBX carries its own up-axis
#: declaration, an OBJ does not, so mixing the two formats meant the two
#: directions could never be made to agree.)
EXPORT_FORMAT = "obj"

#: What the Blender half reads to give every arriving object the material of the
#: shader it was sent with.  A sculpt shader is 3D-Coat's *display* shading and its
#: exporters write no material names at all (measured: "usemtl " with nothing after
#: it, "newmtl " likewise), so the assignment can only travel beside the model.
#: 3D-Coat writes its own side files as .txt/.xml, so the name is ours.  The Blender
#: half carries the same constant.
SHADER_MAP_NAME = "shaders.json"
#: Where the shaders live under a 3D-Coat folder.  A preset that cannot be found costs
#: the parameters, never the assignment.
SHADER_ROOT_PARTS = ("UserPrefs", "Shaders")
#: The family 3D-Coat's own PBR presets are filed under - what a shader path usually
#: starts with.  Other families sit beside it (measured: "NGPreview", "CurrentMcubes"),
#: so the whole shader folder is searched, not this one family.
SHADER_DEFAULT_FAMILY = "PbrShaders"
#: The copy that matters is the installation's: measured, GetCurVolumeShader answers
#: "PbrShaders/Gold2/mcubes", and Gold2 is one of the presets 3D-Coat ships, which live
#: in the program folder ("<install>/UserPrefs/Shaders/PbrShaders/#Metal/Gold2"), not in
#: the user data folder.  The user's own copy is searched first all the same - that is
#: where downloaded shaders land.  The install folder carries a year and can sit on any
#: drive, so it is looked for rather than assumed.
_DRIVE_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_INSTALL_DRIVES = []
_DRIVES_LOOKED_UP = []
_INSTALL_ROOT = []
_PRESET_FOLDERS = {}
_PRESET_NAMES = []

#: 3D-Coat's own decimation slider.  This is the id the shipped scripts use -
#: UserPrefs/Scripts/mm_export.as and CoreAPI/Templates/CoreAPI_Export/
#: auto_export.cpp both do SetSliderValue("$DecimationParams::ReductionPercent", n)
#: while the export dialog is up, then press "$DialogButton#1" (OK).
#: The value is the percentage of triangles to KEEP (0 = no reduction).
REDUCTION_SLIDER = "$DecimationParams::ReductionPercent"
REDUCTION_KEY = "reduction"

#: what a Send hands over: the nodes selected in the sculpt tree (and their children,
#: one node or several), or 3D-Coat's own export.  The two are not the same thing -
#: 3D-Coat decides for itself what its own export covers - but the panel states that
#: in words, not in a caption under the droplist (docs/menus.md, "Export range").
SEND_SCOPE_KEY = "send_scope"
SEND_SCOPES = ("selected", "scene")
SEND_SCOPE_LABELS = "#Selected objects|#Visible objects"

#: What an export carries.  Two exports behind one panel row: "sculpt" hands over the
#: volumes in the Sculpt Tree, "paint" the painting room's mesh with its textures.
#: Blender receives both through the same door - it is the same model format, and the
#: same pull imports it - but only the paint route has textures to put on anything, so
#: only that route writes a material map.
KIND_KEY = "export_type"
KINDS = ("sculpt", "paint")
KIND_LABELS = "#sculpt object|#paint object"

#: the export dialog's "export textures" checkbox (documented as an import.txt
#: option listed in applinks.rst, settable with the CMD module's SetBoolField)
TEXTURES_FIELD = "$ExportOpt::ExportTextures"

#: The S/V badge in a sculpt-tree row.  Its own tooltip reads "Press this button to
#: transform surface to voxel representation", so pressing it is 3D-Coat doing the
#: conversion itself - the same thing the user does by hand, and the one they report
#: as more accurate than the Volume.toVoxels() API.  The id carries the object name.
VOXEL_TOGGLE_ID = "$VoxTreeBranch.VoxSurf.%s"

#: how many times to look at the object after pressing the badge before concluding
#: the press did nothing (3D-Coat carries the conversion out over a few frames)
VOXEL_TOGGLE_POLLS = 3
STATE_FILE = "CoatLink.json"
RUN_MARKER = "run.txt"
MENU_ID = "CoatLink"


def xml_escape(text):
    """Escape text that is about to be written inside an XML element.

    The menu files carry absolute paths, and a single unescaped ``&`` makes the whole
    file unreadable to 3D-Coat - which then shows no menu at all, with nothing in the log
    to say why.  ``&`` is a legal character in a Windows user or folder name
    (``C:\\Users\\Tom & Jerry\\...``), so every path that goes into the XML goes through
    here first.
    """
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


MENU_PATHS = ("Scripts",)  # one entry point, as everywhere else in this project
REOPEN_HINT = "reopen: Scripts > CoatLink"

#: timestamp of the last time the panel was opened, so a double click cannot
#: stack two panels (and a stale value never blocks a later reopen)
_LAST_OPEN = [0.0]


# --------------------------------------------------------------------------
# exchange folders (same discovery rules as the Blender add-on)
# --------------------------------------------------------------------------

def data_folder_of(start):
    """The 3D-Coat data folder that holds ``start``, or "".

    ``…/Documents/3DCoat/UserPrefs/Scripts/CoatLink`` -> ``…/Documents/3DCoat``,
    and the 4.x layout (``…/3D-CoatV48/Scripts/…``) lands on ``…/3D-CoatV48`` the same
    way: the folder is the one carrying 3D-Coat's own name.
    """
    folder = os.path.abspath(start)
    for _ in range(8):
        name = os.path.basename(folder).lower()
        parent = os.path.dirname(folder)
        if name == "scripts" and os.path.basename(parent).lower() == "userprefs":
            return os.path.dirname(parent)
        if name.startswith("3dcoat") or name.startswith("3d-coat"):
            return folder
        if parent == folder:     # reached the drive root
            break
        folder = parent
    return ""


def script_user_data():
    """The 3D-Coat data folder this script itself lives in, or "".

    The installer puts these scripts in ``<user data>/UserPrefs/Scripts/CoatLink``,
    so the folder is *known* rather than guessed: walking up from ``__file__`` finds
    ``UserPrefs`` (2021 and later) or ``Scripts`` (the 4.x layout).  The folder it
    returns is 3D-Coat's *data* folder - ``…/Documents/3DCoat``, one level above
    ``UserPrefs`` - because that is where the Blender half, the installer and the
    after-import helper all put ``CoatLink.log`` and ``CoatLink.json``.  Returning
    ``UserPrefs`` instead split one trip's evidence into two files: the panel could never see
    the other half's lines, and the Blender side read a stale ``CoatLink.json`` for
    its axis and units.  That matters
    because ``~/Documents`` and 3D-Coat's own folders are not the same place once
    Documents is redirected (OneDrive) or ``COAT_FILES_PATH`` is set - and guessing
    wrong there is what makes the panel say "no exchange folder found" on a machine
    where everything is installed correctly.  The folder name also carries the
    version on some builds (``3DCoat2025``), which a hard-coded ``3DCoat`` misses.
    """
    folder = os.path.dirname(os.path.abspath(__file__))
    return data_folder_of(folder)


def windows_documents():
    """Windows' own answer for the Documents folder, or "" (non-Windows, failure).

    The same call the Blender half makes, so both halves agree on a redirected
    machine instead of one asking Windows and the other assuming ``~/Documents``.
    ``COATLINK_DOCS`` names the folder outright - the same override the installer's
    doors honour, and what the test suite uses to stand in for another machine.
    """
    override = os.environ.get("COATLINK_DOCS")
    if override:
        return override
    if os.name != "nt":
        return ""
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(1024)
        # CSIDL_PERSONAL = 5
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buffer) == 0:
            return buffer.value
    except Exception:
        return ""
    return ""


def documents_bases():
    """Candidate Documents folders, the one this script lives in first."""
    bases = []
    data = script_user_data()
    if data and not os.environ.get("COAT_FILES_PATH"):
        bases.append(os.path.dirname(data))
    shell = windows_documents()
    if shell:
        bases.append(shell)
    bases.append(os.path.join(os.path.expanduser("~"), "Documents"))
    if sys.platform == "darwin":
        bases.insert(0, os.path.expanduser("~"))
    seen = set()
    unique = []
    for base in bases:
        base = os.path.normpath(base)
        key = os.path.normcase(base)
        if base and key not in seen:
            seen.add(key)
            unique.append(base)
    return unique


def user_data_dir():
    """3D-Coat's user data folder (``…/Documents/3DCoat`` and friends).

    What the script found by looking at itself comes first; the folder under Documents
    is only the guess to fall back on when that failed (the script was started from
    somewhere else, or copied out of its folder).  Recent builds name that folder after
    the version (``3DCoat2025``, ``3DCoat2026``) and the 4.x line carried a hyphen
    (``3D-CoatV48``), so the name is matched, never assumed - and only folders that
    really hold 3D-Coat's data count.
    """
    data = script_user_data()
    if data:
        return data
    custom = os.environ.get("COAT_FILES_PATH", "")
    if os.path.isabs(custom):
        return os.path.normpath(custom)
    for base in documents_bases():
        for name in os.listdir(base) if os.path.isdir(base) else []:
            lowered = name.lower()
            if not (lowered.startswith("3dcoat") or lowered.startswith("3d-coat")):
                continue
            folder = os.path.join(base, name)
            if os.path.isdir(os.path.join(folder, "UserPrefs")) \
                    or os.path.isdir(os.path.join(folder, "Scripts")):
                return folder
    return os.path.join(documents_bases()[0], "3DCoat")


def candidate_roots():
    roots = []
    for base in documents_bases():
        # the shared root: 3D-Coat's engine polls its job file here, so both
        # sides read and write here and a return lands on the file the send
        # wrote.  Measured live: the engine never picks a job up from the
        # other root, so this one has to lead.
        roots.append(os.path.join(base, "AppLinks", "3D-Coat", "Exchange"))
    # 3D-Coat's own root: watched for anything an older session left behind
    roots.append(os.path.join(user_data_dir(), "Exchange"))
    return [os.path.normpath(root) for root in roots]


def exchange_roots():
    """Existing roots, the shared one first."""
    return [root for root in candidate_roots() if os.path.isdir(root)]


def primary_root():
    if sys.platform == "darwin":
        shared = [os.path.join(base, "AppLinks", "3D-Coat", "Exchange") for base in documents_bases()]
        return next((root for root in shared if os.path.isdir(root)), shared[0])
    roots = exchange_roots()
    return roots[0] if roots else ""


def app_folder(root):
    return os.path.join(root, APP_FOLDER)


def app_folder_names():
    """Every folder name of ours, the current one first."""
    return (APP_FOLDER,) + LEGACY_APP_FOLDERS


def retire_legacy_app_folders(root):
    """Take the old target name off 3D-Coat's File > Export To menu.

    The entry comes from the run.txt marker inside the folder, so deleting the
    marker is what retires a name; the folder and its files stay put, where the
    export.txt naming a returned model still points.
    """
    done = []
    for name in LEGACY_APP_FOLDERS:
        folder = os.path.join(root, name)
        marker = os.path.join(folder, RUN_MARKER)
        if not os.path.isfile(marker):
            continue
        try:
            os.remove(marker)
        except OSError as exc:
            log("could not retire the old export target %s (%s)" % (folder, exc))
            continue
        done.append(folder)
        log("retired the old export target %s: its %s marker is gone" % (folder, RUN_MARKER))
    return done


def import_txt(root):
    return os.path.join(root, "import.txt")


def signal_path(root):
    return os.path.join(app_folder(root), "export.txt")


def model_path(root, extension):
    return os.path.join(app_folder(root), "%s.%s" % (MODEL_NAME, extension.lower().lstrip(".")))


def ensure_folder(root):
    folder = app_folder(root)
    os.makedirs(folder, exist_ok=True)
    marker = os.path.join(folder, RUN_MARKER)
    if not os.path.isfile(marker):
        with open(marker, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("")  # empty on purpose: only makes the folder an AppLink target
    retire_legacy_app_folders(root)   # publishing the new name retires the old one
    return folder


def is_our_model(root, path):
    """Does this model sit inside one of our folders under ``root``?

    The job file is the one file both AppLinks share, so a job has to be claimed by
    what it points at rather than by the file it arrived in.  The pre-rename folder
    counts as ours: a job queued before the rename is still ours to import.
    """
    if os.path.islink(path):
        return False
    folder = os.path.normcase(os.path.realpath(os.path.dirname(os.path.abspath(path))))
    for name in app_folder_names():
        if (not os.path.islink(os.path.join(root, name))
                and folder == os.path.normcase(os.path.realpath(os.path.join(root, name)))):
            return True
    return False


def read_import_model(root):
    """The model Blender queued in <root>/import.txt, if it is ours and still there.

    Only a job naming a model inside our own ``CoatLink`` folder counts.  The
    official Blender AppLink writes its jobs into the very same ``import.txt``
    (measured in its own source: first line the model, third line ``[3B]``), so a
    path that is not ours belongs to that add-on - importing it here, and deleting
    the file afterwards the way ``consume_import`` does, would steal its job.
    """
    path = import_txt(root)
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            first = handle.readline().strip().strip('"')
    except OSError:
        return ""
    if not first or first.startswith("["):
        return ""
    model = os.path.normpath(first)
    if receipts.parse_model(model)[0] in ("back", "return"):
        return ""
    if not model.lower().endswith((".obj", ".fbx", ".ply", ".stl")):
        return ""
    if not is_our_model(root, model):
        log("import.txt names a model outside our own folder - left for its own AppLink: %s" % model)
        return ""
    return model


def queued_models():
    """Panel and manual Import must agree on which Blender job comes next."""
    for root in exchange_roots():
        model = read_import_model(root)
        if model:
            yield root, model


def consume_import(root, model, expected):
    """A newly arrived queue entry may reuse the very same model name."""
    if os.path.normcase(read_import_model(root)) != os.path.normcase(model):
        return False
    # Only our own script for this exact batch may be retired with a manual job.
    shim = os.path.join(root, "import.py")
    observed = None
    kind, batch = receipts.parse_model(model)
    if kind == "send" and os.path.isfile(shim) and not os.path.islink(shim):
        try:
            version = receipts.fingerprint(shim)
            with open(shim, encoding="utf-8") as stream:
                if (stream.readline().startswith("# Written by CoatLink for one job:")
                        and "BATCH = " + repr(batch) in stream.read(8192).splitlines()):
                    observed = version
        except (OSError, UnicodeError):
            pass
    if not receipts.consume(import_txt(root), expected):
        return False
    if observed:
        receipts.consume(shim, observed)
    return True


def file_stamp(path):
    try:
        return receipts.stamp(path)
    except OSError:
        return None


def write_signal(root, model, names=None, shaders=None, sculpt=True):
    """Publish metadata first. Never discard a previous unclaimed notification."""
    ensure_folder(root)
    kind, batch = receipts.parse_model(model)
    if kind == "return":
        owners, settings = {}, {}
        if sculpt:
            owners, settings = nodes.returned(sculpt_snapshot(), names or ())
        settings["coat"] = load_state().get("coat", {})
        data = {"direction": "to_blender", "id": batch, "owners": owners,
                "settings": settings, "shaders": shaders or {},
                "version": receipts.fingerprint(model)}
        receipts.write(receipts.manifest(model), data)
    elif kind:
        raise ValueError("Refusing to publish a Blender send as a return")
    signal = signal_path(root)
    text = os.path.abspath(model) + "\n"
    if not receipts.write(signal, text, exclusive=True):
        # The native exporter may have already posted this exact path.
        if signal_matches(signal, model):
            return signal
        signal = model + ".ready"
        if not receipts.write(signal, text, exclusive=True) and not signal_matches(signal, model):
            raise RuntimeError("Notification busy, model retained")
    return signal


def signal_matches(signal, path):
    try:
        with open(signal, encoding="utf-8-sig") as file:
            queued = file.readline().strip().strip('"')
        return os.path.normcase(os.path.abspath(queued)) == os.path.normcase(os.path.abspath(path))
    except (OSError, UnicodeError):
        return False


# --------------------------------------------------------------------------
# the shader map: which shader each exported node carries
# --------------------------------------------------------------------------

def shader_map_path(root):
    return os.path.join(app_folder(root), SHADER_MAP_NAME)


def model_nodes(path):
    """The object groups an OBJ holds, in file order; [] when it is not an OBJ.

    The scoped export knows the names it wrote; this is for 3D-Coat's own whole-scene
    export, where the only record of what went out is the file itself.
    """
    if not path or not path.lower().endswith(".obj") or not os.path.isfile(path):
        return []
    names = []
    try:
        with open(path, encoding="utf-8", errors="replace") as stream:
            for line in stream:
                if line.startswith(("o ", "g ")):
                    label = line[2:].strip()
                    if label and label not in names:
                        names.append(label)
    except OSError as exc:
        log("could not read the exported model's node names: %s" % exc)
    return names


def volume_shaders(names):
    """{node name: shader name}, read from 3D-Coat itself.

    CMD.GetCurVolumeShader reads the *current* volume, so each name is made current
    in turn and the previous selection is put back afterwards: a send must not leave
    a different node selected than it found.  Nothing here raises - a build without
    these commands, or a name that is no longer a volume, costs that node's shader
    and nothing else.
    """
    found = {}
    if CMD is None or not names:
        return found
    try:
        previous = CMD.GetCurVolume()
    except Exception:
        previous = ""
    try:
        for name in names:
            try:
                if CMD.SetCurVolume(name) is False:      # some builds answer None on success
                    log("shader map: no volume named %s" % name)
                    continue
                shader = (CMD.GetCurVolumeShader() or "").strip()
            except Exception as exc:
                log("shader map: shader of %s unreadable: %s" % (name, exc))
                continue
            if shader:
                found[name] = shader
    finally:
        if previous:
            try:
                CMD.SetCurVolume(previous)
            except Exception:
                pass
    return found


def drive_is_worth_asking(root):
    """Whether Windows should be asked about a drive at all.

    Only two answers matter: a fixed or removable drive that is really there.  Asking a
    disconnected network mapping whether a path exists blocks for tens of seconds, and the
    drive type is answered without touching the drive - so this check must never be the
    thing that hangs.  Off Windows there is nothing to ask, and the answer is yes.
    """
    try:
        import ctypes

        kinds = {0: "unknown", 1: "none", 2: "removable", 3: "fixed",
                 4: "remote", 5: "cdrom", 6: "ram"}
        kind = kinds.get(ctypes.windll.kernel32.GetDriveTypeW(str(root)), "unknown")
    except Exception:
        kind = "unknown"
    if kind in ("none", "remote", "cdrom"):
        return False
    try:
        return os.path.exists(root)
    except OSError:
        return False


def install_drives():
    """The drive letters to look for a 3D-Coat install on, looked up once per session."""
    if _DRIVES_LOOKED_UP:
        return _INSTALL_DRIVES
    for letter in _DRIVE_LETTERS:
        if drive_is_worth_asking("%s:/" % letter):
            _INSTALL_DRIVES.append(letter)
    _DRIVES_LOOKED_UP.append(True)          # the answer does not change mid-session
    return _INSTALL_DRIVES


def install_roots_with_shaders():
    """Every program folder that really carries a shader library, newest name last."""
    tops = []
    for drive in install_drives():
        tops += ["%s:/Program Files" % drive, "%s:/Program Files (x86)" % drive]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        tops.append(os.path.join(local, "Programs"))   # a per-user install lands here
    found = []
    for top in tops:
        try:
            entries = sorted(os.listdir(top))
        except OSError:
            continue
        for entry in entries:
            lowered = entry.lower()
            # measured: the folder is "3DCoat-2025" on some installs, "3DCoat2025" on
            # others, so both spellings count - and only one that has the library
            if not (lowered.startswith("3dcoat") or lowered.startswith("3d-coat")):
                continue
            folder = os.path.join(top, entry)
            if os.path.isdir(os.path.join(folder, "UserPrefs", "Shaders")):
                found.append(folder)
    return sorted(found, key=lambda path: os.path.basename(path).lower())


def install_root():
    """3D-Coat's program folder, or "" when none is found.

    The folder carries a year in its name and can sit on any drive, so it is looked for
    instead of assumed - the same reason tests/check_coat_api.py looks for it.  With two
    installs side by side the newest name wins, so a preset is read from the build the
    artist is most likely running.  Read once per session (memoised), because the search
    walks the program-folder listing of every drive.
    """
    if _INSTALL_ROOT:
        return _INSTALL_ROOT[0]
    found = install_roots_with_shaders()
    _INSTALL_ROOT.append(found[-1] if found else "")
    return _INSTALL_ROOT[0]


def shader_preset_roots():
    """Where the shaders are kept: the user's copy first, then the installation's."""
    roots = [os.path.join(user_data_dir(), *SHADER_ROOT_PARTS)]
    install = install_root()
    if install:
        roots.append(os.path.join(install, *SHADER_ROOT_PARTS))
    return [root for root in roots if os.path.isdir(root)]


def presets_under(root, depth=4):
    """Folders under ``root`` that hold a ShaderParams.xml - a preset, by its own mark.

    They are filed in families and categories (#Metal/Gold2) and can also sit straight
    under a family, so the walk goes a few levels down and stops at any folder that
    identifies itself as a preset.
    """
    found = []
    pending = [(root, 0)]
    while pending:
        current, level = pending.pop()
        try:
            entries = sorted(os.listdir(current))
        except OSError:
            continue
        for entry in entries:
            path = os.path.join(current, entry)
            if not os.path.isdir(path):
                continue
            if os.path.isfile(os.path.join(path, "ShaderParams.xml")):
                found.append(path)
            elif level + 1 < depth:
                pending.append((path, level + 1))
    return found


def preset_folder(shader):
    """The preset folder a shader name points at, or "".

    Measured: GetCurVolumeShader answers with the shader's place in 3D-Coat's library -
    "PbrShaders/Gold2/mcubes" - where the last part names the shader *file* inside the
    preset folder (measured across the whole library: every preset carries
    "mcubes.glsl"), so the part before it is the preset.  That path is tried **exactly
    first**, under the shader folder and then under the default family, because the same
    preset name exists twice in the shipped library (a loose "PbrShaders/Gold2" and a
    categorised "PbrShaders/#Metal/Gold2" are different presets with different stored
    values) and only the path says which one a volume is using.  Name matching stays as
    the fallback for the forms that are not paths - a bare name ("Aluminum") and a
    category-qualified one ("#Metal/Aluminum") name the same preset - where any folder
    holding a ShaderParams.xml wins.  Cached per shader string: a send asks once per
    volume.
    """
    wanted = (shader or "").replace("\\", "/").strip("/")
    if not wanted:
        return ""
    if wanted in _PRESET_FOLDERS:
        return _PRESET_FOLDERS[wanted]
    parts = [part for part in wanted.split("/") if part]
    names = []
    for name in ((parts[-2] if len(parts) > 1 else ""), parts[-1] if parts else ""):
        if name and name not in names:
            names.append(name.lower())
    # Two forms come back from 3D-Coat: a path inside the library, whose last part is the
    # shader file ("PbrShaders/Gold2/mcubes"), and a name relative to the library, which is
    # a folder outright ("#Metal/Aluminum").  Both are tried with and without the default
    # family in front of them, and only a folder that carries a ShaderParams.xml counts.
    relatives = []
    for candidate in (parts, parts[:-1]):
        if not candidate:
            continue
        relatives.append(os.path.join(*candidate))
        if candidate[0].lower() != SHADER_DEFAULT_FAMILY.lower():
            relatives.append(os.path.join(SHADER_DEFAULT_FAMILY, *candidate))
    relatives = [relative for index, relative in enumerate(relatives)
                 if relative and relative not in relatives[:index]]
    found = ""
    for root in shader_preset_roots():
        for relative in relatives:
            exact = os.path.join(root, relative)
            if os.path.isfile(os.path.join(exact, "ShaderParams.xml")):
                found = exact
                break
        if found:
            break
        for folder in presets_under(root):
            if os.path.basename(folder).lower() in names:
                found = folder
                break
        if found:
            break
    _PRESET_FOLDERS[wanted] = found
    return found


def preset_names():
    """{preset folder name, lower case: how many folders carry it} over both copies.

    Measured on the shipped library: four names are used twice - "Gold2", "Copper",
    "Skin" (a loose preset and a categorised one) and "Default" (PbrShaders and
    NGPreview) - and those are different presets, so a material named after the bare
    name alone would quietly mix two shaders.
    """
    if not _PRESET_NAMES:
        counts = {}
        for root in shader_preset_roots():
            for folder in presets_under(root):
                name = os.path.basename(folder).lower()
                counts[name] = counts.get(name, 0) + 1
        _PRESET_NAMES.append(counts)
    return _PRESET_NAMES[0]


def relative_preset_path(folder):
    """A preset's path inside the library: "#" dropped, the default family dropped.

    ".../Shaders/PbrShaders/#Metal/Gold2" -> "Metal/Gold2"; one sitting straight under the
    default family keeps just its own name, and another family keeps its family name
    ("NGPreview/Default").
    """
    for root in shader_preset_roots():
        prefix = root.rstrip("/\\") + os.sep
        if folder.lower().startswith(prefix.lower()):
            parts = [part for part in folder[len(prefix):].replace("\\", "/").split("/") if part]
            if parts and parts[0] == SHADER_DEFAULT_FAMILY:
                parts = parts[1:]
            return "/".join(part.lstrip("#") for part in parts)
    return ""


def shader_material_name(folder, shader=""):
    """The name to give a material for this shader: "Gold2", or "Metal/Gold2" if needed.

    The preset's own name is the name, unless the library holds another preset with that
    name - then the folder's place in the library says which is which.  When no folder
    could be worked out, the shader string itself is read instead: measured as
    "PbrShaders/Gold2/mcubes", dropping the leading family and the trailing shader file
    leaves the preset's name.
    """
    if folder:
        base = os.path.basename(folder)
        if preset_names().get(base.lower(), 0) <= 1:
            return base
        return relative_preset_path(folder) or base
    parts = [part for part in str(shader or "").replace("\\", "/").split("/") if part]
    if len(parts) > 1 and parts[0].lower() == SHADER_DEFAULT_FAMILY.lower():
        parts = parts[1:]
    if len(parts) > 1:
        parts = parts[:-1]          # the shader file every preset of this family carries
    return parts[-1] if parts else ""


def shader_params(shader):
    """The stored parameters of a preset: {ID: value}; {} when it is not found.

    These are the values the preset *ships* with: 3D-Coat's per-volume sliders are not
    readable from outside (CMD offers SetShaderProperty and no getter), so a value
    dragged in 3D-Coat cannot be read back.  Colour is stored as 8 hex digits, alpha
    first (A R G B), and a preset whose colour comes from a texture is flagged - there
    the stored colour is an unused fallback, which the Blender half has to know before
    it puts it on a material.
    """
    folder = preset_folder(shader)
    path = os.path.join(folder, "ShaderParams.xml") if folder else ""
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError as exc:
        log("shader preset unreadable (%s): %s" % (shader, exc))
        return {}
    params = {}
    textured_colour = False
    for block in re.findall(r"<ExShaderParam>(.*?)</ExShaderParam>", text, re.S):
        fields = dict(re.findall(r"<(ID|Type|Usage|\$Default)>(.*?)</\1>", block, re.S))
        ident = fields.get("ID", "").strip()
        kind = fields.get("Type", "").strip()
        if not ident:
            continue
        if kind in ("texture", "method"):
            if ident == "CustomSampler1" and "USE_COLORTEX" in fields.get("Usage", ""):
                textured_colour = True
            continue
        value = fields.get("$Default", "").strip()
        if value:
            params[ident] = value
    if textured_colour:
        params["color_from_texture"] = True
    return params


def remove_shader_map(root):
    """Drop the map: no export is waiting for it any more."""
    path = shader_map_path(root)
    try:
        if os.path.isfile(path):
            os.remove(path)
            return True
    except OSError as exc:
        log("shader map not removable: %s" % exc)
    return False


def write_shader_map(root, names=None, model=""):
    """Record which shader each exported node carries, beside the model.

    Written after every export and *removed* when nothing could be read, so a stale
    map can never describe a newer model.  Never raises: refusing to send a model
    because a shader could not be read would be worse than having no map at all.
    """
    try:
        return _write_shader_map(root, names=names, model=model)
    except Exception as exc:
        log("shader map: not written (%s: %s)" % (type(exc).__name__, exc))
        return {}


def _write_shader_map(root, names=None, model=""):
    if names is None:
        names = model_nodes(model)
    names = [name for name in (names or []) if name]
    # The library can change between sends (a shader installed, a preset moved), and what
    # the map says about names and parameters must not be a stale picture of it.
    _PRESET_FOLDERS.clear()
    del _PRESET_NAMES[:]
    found = volume_shaders(names)
    batched = receipts.parse_model(model)[0] == "return"
    if not found:
        if not batched:
            remove_shader_map(root)
        log("shader map: nothing recorded (%d node(s) checked)" % len(names))
        return {}
    nodes = {}
    for name in names:
        shader = found.get(name)
        if not shader:
            continue
        entry = {"shader": shader}
        entry.update(shader_params(shader))
        # The name a material for this shader should carry: the preset's own name, or its
        # place in the library when two presets share that name.  The Blender half has no
        # way to work this out - it never sees the library - so it is decided here.
        preset_name = shader_material_name(preset_folder(shader), shader)
        if preset_name:
            entry["preset"] = preset_name
        nodes[name] = entry
    if batched:
        return nodes
    data = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "model": os.path.basename(model or model_path(root, EXPORT_FORMAT)),
            "nodes": nodes}
    path = shader_map_path(root)
    temporary = path + ".tmp"
    try:
        ensure_folder(root)
        with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=1, sort_keys=True)
        os.replace(temporary, path)
    except OSError as exc:
        log("shader map not written: %s" % exc)
        if os.path.exists(temporary):
            try:
                os.remove(temporary)
            except OSError:
                pass
        return {}
    log("shader map: %d of %d node(s): %s"
        % (len(nodes), len(names),
           ", ".join("%s=%s" % (name, nodes[name]["shader"]) for name in sorted(nodes)[:6])))
    return nodes


# --------------------------------------------------------------------------
# settings (plain json next to the 3D-Coat user data, no coat API needed)
# --------------------------------------------------------------------------

def log_path():
    """A small append-only log next to the 3D-Coat user data, so a silent
    failure inside 3D-Coat can be diagnosed from outside."""
    return os.path.join(user_data_dir(), "CoatLink.log")


def log_text(limit=200):
    """The tail of the log: used by the tests, and by me when diagnosing from
    outside 3D-Coat."""
    try:
        with open(log_path(), "r", encoding="utf-8", errors="replace") as handle:
            return "\n".join(handle.read().splitlines()[-limit:])
    except OSError:
        return ""


def log(message, exc=False):
    if exc:
        try:
            import traceback
            traceback.print_exc()
        except Exception:
            pass
    try:
        LINES = 400
        path = log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.read().splitlines()
            if len(lines) > LINES:
                with open(path, "w", encoding="utf-8", newline="\n") as handle:
                    handle.write("\n".join(lines[-LINES // 2:]) + "\n")
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            # the same three-field shape the Blender half and the after-import helper
            # write, so one file can be read by all three and a line can be told apart
            # by who wrote it
            handle.write("%s | 3dcoat | %s\n" % (time.strftime("%H:%M:%S"), message))
        return True
    except Exception:
        return False


def state_path():
    return os.path.join(user_data_dir(), STATE_FILE)


def load_state():
    try:
        import json

        with open(state_path(), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(data):
    """Merge into the state file: the panel, the close handler and the menu
    registration all write different keys and must not wipe each other.

    Written through a temporary file and renamed, because a half-written state file costs
    every setting in it - and the units and axis the Blender half reads live in there too.
    """
    try:
        import json

        merged = load_state()
        merged.update(data)
        os.makedirs(os.path.dirname(state_path()), exist_ok=True)
        receipts.write(state_path(), merged)
        return True
    except Exception:
        return False


def reduction_percent():
    """The percentage the panel slider holds (0 = no reduction)."""
    try:
        value = int(load_state().get(REDUCTION_KEY, 0))
    except (TypeError, ValueError):
        return 0
    return max(0, min(99, value))


def flatten_imported_group(group):
    """Only called for a fresh, empty wrapper with a confirmed import handle."""
    if not group or not nodes.confirmed_empty(group):
        return []
    root = coat.Scene.sculptRoot()
    if group == root or group.parent() != root:
        return []
    children = [group.child(i) for i in range(group.childCount())]
    moved = []
    for child in children:
        for index in (-1, root.childCount()):
            try:
                child.moveTo(root, index)
                if child.parent() == root:
                    moved.append(_element_name(child))
                    break
            except Exception:
                continue
    if children and len(moved) == len(children) and not group.childCount():
        group.remove()
    return moved


def sculpt_snapshot():
    """Snapshot nodes before an explicit import. Failure disables replacement."""
    def walk(node, depth):
        if depth > 128:
            raise RuntimeError("tree depth limit")
        found.append(node)
        for i in range(node.childCount()):
            walk(node.child(i), depth + 1)
    found = []
    try:
        walk(coat.Scene.sculptRoot(), 0)
        return found
    except Exception as exc:
        log("could not snapshot import identity: %s" % exc)
        return None


def finish_linked_import(root, element, model, replace=False, previous=None, job=None, detected=None):
    """Never execute a script from the shared queue for a manual import."""
    stem = os.path.splitext(os.path.basename(model))[0]
    group, incoming = detected or nodes.imported(element, previous, stem)
    names = [_element_name(node) or stem for node in incoming]
    moved, notes = [], []
    try:
        if group is not None:
            moved = flatten_imported_group(group)
        notes.extend(nodes.finish(incoming, previous, job, replace=replace))
    except Exception as exc:
        notes.append("kept separately: %s" % exc)
    return moved, notes, names


def finish_automatic(model, voxelize=False):
    """AppLink supplies no import handle. Only a unique per-job wrapper is safe."""
    job = receipts.read_job(model)
    if not job or not receipts.matches(model, job.get("version")):
        return 0
    if receipts.received(model, "3dcoat", job["version"]):
        return 0
    stem = os.path.splitext(os.path.basename(model))[0]
    all_nodes = sculpt_snapshot()
    if not all_nodes:
        return 0
    candidates = [n for n in all_nodes if n.name() == stem]
    root = coat.Scene.sculptRoot()
    if len(candidates) != 1 or candidates[0].parent() != root:
        log("automatic import left untouched: no unique wrapper for this batch")
        return 0
    group = candidates[0]
    incoming = [group.child(i) for i in range(group.childCount())]
    if (not incoming or len(incoming) != len(job["objects"]) or not nodes.confirmed_empty(group)
            or any(node.childCount() or not nodes.geometry_present(node) for node in incoming)
            or not all(nodes.match(incoming, job))):
        log("automatic import left untouched: unverified volume list")
        return 0
    previous = [n for n in all_nodes if n != group and n not in incoming]
    with receipts.lock(os.path.dirname(model), "receive"):
        if receipts.received(model, "3dcoat", job["version"]):
            return 0
        names = [node.name() for node in incoming]
        if receipts.read_job(model) != job or not receipts.acknowledge(model, "3dcoat", job["version"], names):
            return 0
        if voxelize:
            for node in incoming:
                try:
                    if not node.Volume().isVoxelized():
                        node.Volume().toVoxels()
                    if not node.Volume().isVoxelized():
                        log("voxel request did not convert " + node.name())
                except Exception as exc:
                    log("voxel request unconfirmed: %s" % exc)
        moved = flatten_imported_group(group)
        for note in nodes.finish(incoming, previous, job, replace=False):
            log(note)
    coat_settings_info()
    return len(moved)


def send_scope():
    """Which part of the scene Send hands over - "selected" unless changed."""
    value = str(load_state().get(SEND_SCOPE_KEY, "selected")).lower()
    return value if value in SEND_SCOPES else "selected"


def set_send_scope(value):
    if value not in SEND_SCOPES:
        return False
    return save_state({SEND_SCOPE_KEY: value})


def export_kind():
    """What an export hands over - "sculpt" unless the panel says paint."""
    value = str(load_state().get(KIND_KEY, "sculpt")).lower()
    return value if value in KINDS else "sculpt"


def set_export_kind(value):
    if value not in KINDS:
        return False
    return save_state({KIND_KEY: value})


def reduction_note(percent=None):
    """Report the requested percentage. The actual reduction is host-dependent."""
    if percent is None:
        percent = reduction_percent()
    return " (reduction requested %d%% (unverified))" % percent if percent > 0 else ""


def set_reduction_percent(value):
    try:
        value = max(0, min(99, int(value)))
    except (TypeError, ValueError):
        return False
    return save_state({REDUCTION_KEY: value})


def capture_reduction(save=None):
    """Read the percentage 3D-Coat's export dialog is showing and remember it.

    Used the first time (and whenever the stored value is cleared): the user sets
    it once in 3D-Coat's own dialog, we keep it and apply it automatically from
    then on - so the dialog never has to be filled in twice.
    """
    if CMD is None:
        return "reduction: no CMD api in this build"
    try:
        raw = float(CMD.GetSliderValue(REDUCTION_SLIDER))
    except Exception as exc:
        return "could not read the reduction slider: %s" % exc
    percent = int(round(raw))
    if percent <= 0 or percent > 99:
        return "reduction read as %s - nothing stored" % raw
    if not (save or set_reduction_percent)(percent):
        return "could not remember reduction %d%%" % percent
    return "remembered reduction %d%% from 3D-Coat" % percent


def apply_textures():
    """The native exporter shares a dialog with texture export."""
    if CMD is None:
        raise RuntimeError("no CMD api in this build")
    CMD.SetBoolField(TEXTURES_FIELD, False)
    if CMD.GetBoolField(TEXTURES_FIELD):
        raise RuntimeError("3D-Coat did not disable texture export")
    return "geometry only"


def apply_reduction(percent=None):
    """Push the percentage into 3D-Coat's own decimation slider.

    Called while 3D-Coat's export dialog is up (see _export_via_applink), which is
    what the shipped scripts do.  Returns a note for the log; "" when nothing was
    asked for, and an explanation when the API refused, so a silent no-op can
    never look like success.
    """
    try:
        percent = reduction_percent() if percent is None else min(99, int(percent))
    except (TypeError, ValueError):
        return "reduction: bad value"
    if percent <= 0:
        return ""
    if CMD is None:
        return "reduction %d%%: no CMD api in this build" % percent
    try:
        CMD.SetSliderValue(REDUCTION_SLIDER, float(percent))
    except Exception as exc:
        return "reduction %d%% failed: %s" % (percent, exc)
    try:
        got = CMD.GetSliderValue(REDUCTION_SLIDER)
    except Exception:
        return "reduction %d%% set" % percent
    return "reduction %d%% set (slider reads %s)" % (percent, got)


# --------------------------------------------------------------------------
# headless actions, for the tool-panel buttons (no UI at all)
# --------------------------------------------------------------------------

#: tool id -> label shown in the room tool panel (and in the hotkey editor)
#: what the panel's buttons say (the tool-strip buttons use ACTION_LABELS instead)
PANEL_ACTION_LABELS = {"SendToBlender": "Export", "PullFromBlender": "Import"}

#: 3D-Coat labels a panel control by its own name unless that name is translated, so
#: without this the panel reads "SendScope", "ReductionPercent", "RefreshStats" - the
#: words the code uses, not words a person uses.  The wording matches the Blender menu
#: wherever the two mean the same thing.
PANEL_LABELS = {
    "ExportType": "Export type",
    "SendScope": "Export range",
    "ReductionPercent": "Reduction percent",
    "CopyDetails": "Copy details",
    "CopyFullDetails": "Copy full details",
    "RefreshStats": "Refresh status",
    "ShowMore": "More options",
    "ShowLess": "Fewer options",
    "Detect": "Detect",
    "OpenFolder": "Open folder",
    "StartBlender": "Start Blender",
    "RemoveLauncher": "Remove tool buttons",
    "SelectedToVoxel": "Selected To Voxel",
    "ReplaceInPlace": "Replace in place",
}

ACTION_LABELS = {
    "CoatLink_Send": ("SendToBlender", "Export to Blender"),
    "CoatLink_Pull": ("PullFromBlender", "Import from Blender"),
    "CoatLink_Setup": ("OpenPanel", "CoatLink"),
}


def scene_scale_note():
    """3D-Coat's export scale and unit name.

    Scene.GetSceneScale() is documented as "the length of 1 scene unit when you
    export the scene", which is exactly the factor that makes a model come home at
    a different size - so it goes into the log on every action.
    """
    try:
        return "3D-Coat units=%s scale=%s" % (coat.Scene.GetSceneUnits(), coat.Scene.GetSceneScale())
    except Exception as exc:
        return "3D-Coat scale unknown (%s)" % exc


def _measurement():
    """Keep the bounds and the element together for a possible transform."""
    try:
        element = coat.Scene.current()
        box = element.Volume().calcWorldSpaceAABB()
        sizes = (float(box.GetSizeX()), float(box.GetSizeY()), float(box.GetSizeZ()))
        # Empty volumes can return -inf without raising. A planar mesh has a valid zero axis.
        if not all(math.isfinite(side) and side >= 0 for side in sizes):
            return None
        return element, box, sizes + (str(coat.Scene.GetSceneUnits() or ""),)
    except Exception as exc:
        log("size: could not measure the current object (%s)" % exc)
        return None


def current_size():
    """(x, y, z, units) of the element 3D-Coat has current, or None."""
    measurement = _measurement()
    return measurement[2] if measurement else None


def size_line():
    """The panel's size readout."""
    measured = current_size()
    if not measured:
        return "Size: no object selected"
    x, y, z, units = measured
    return "Size: %.3f x %.3f x %.3f %s" % (x, y, z, units)


def scale_to_size(target, only_if_larger=False):
    """Scale the current element so its longest side measures `target`.

    Everything happens inside 3D-Coat (mat4.ScalingAt about the object's own
    centre, applied with transform_single), so nothing is exported, re-imported
    or otherwise round-tripped to change a size.
    """
    try:
        target = float(target)
    except (TypeError, ValueError, OverflowError):
        return "target size is not a number"
    if not math.isfinite(target) or target <= 0:
        return "target size must be above zero"
    measurement = _measurement()
    if not measurement:
        return "select something in 3D-Coat first"
    element, box, measured = measurement
    largest = max(measured[:3])
    if largest <= 0:
        return "the current object has no measurable size"
    if only_if_larger and largest >= target:
        return "already %.3f (target %.3f, left alone)" % (largest, target)
    factor = target / largest
    if not math.isfinite(factor) or factor <= 0:
        return "invalid scale factor"
    try:
        center = box.GetCenter()
        if not all(math.isfinite(v) for v in (center.x, center.y, center.z)):
            return "invalid object center"
        element.transform_single(coat.mat4.ScalingAt(center, factor))
    except Exception as exc:
        return "scaling failed: %s" % exc
    log("size: longest side %.4f -> %.4f (x%.4f)" % (largest, target, factor))
    return "Size %.3f -> %.3f (x%.4f)" % (largest, target, factor)


COMPONENT_FILES = ("CoatLink.py", "CoatLinkLib.py", "CoatLinkMenu.py", "CoatLinkNodes.py",
                   "CoatLinkReceipts.py", "CoatLinkScopedExport.py", "CoatLink_Send.py",
                   "CoatLink_Pull.py", "CoatLink_Setup.py")
try:
    BUILD = receipts.build_id(os.path.dirname(os.path.abspath(__file__)), COMPONENT_FILES)
except OSError:
    BUILD = "incomplete"


def _live_scene_status():
    """A manual Detect can attest to an empty test scene without saving or closing it."""
    try:
        if coat.io.currentSceneFilepath():
            return "open project"
        if coat.Scene.PaintObjectsCount():
            return "paint objects"
        if coat.Scene.curvesRoot().childCount():
            return "curves"
        tree = sculpt_snapshot()
        if not tree:
            return "unknown"
        for node in tree[1:]:
            if node.childCount() or node.Volume().getPolycount() != 0:
                return "sculpt objects"
        model = coat.Model.fromRetopo()
        if model.vertsCount() or model.facesCount():
            return "retopo or modeling objects"
        return "empty"
    except Exception:
        return "unknown"


def coat_settings_info(check_scene=False):
    """3D-Coat's own size and axis settings, written into the state file so the
    Blender side can match them without anyone typing numbers.

    Scene.GetSceneScale() is documented as "the length of 1 scene unit when you
    export the scene", and 3D-Coat's export option ApplyMeasurementScale applies
    exactly that factor to hand out natural units - so a model coming in from
    Blender looks small by that factor until the sender multiplies by it.
    SwapYZ is 3D-Coat's "swap the Y and Z scene axes" option (for Z-up
    applications such as Rhino or 3ds Max).
    """
    info = {"reported_at": time.time(), "exchange": primary_root(), "menu": _menu_present(MENU_ID),
            "build": BUILD, "source": os.path.abspath(__file__), "pid": os.getpid()}
    readers = (
        ("scene_scale", lambda: float(coat.Scene.GetSceneScale())),
        ("scene_units", lambda: str(coat.Scene.GetSceneUnits())),
        ("swap_yz", lambda: bool(coat.settings.getBool("SwapYZ"))),
    )
    for key, reader in readers:
        try:
            info[key] = reader()
        except Exception as exc:
            info[key] = None
            log("coat settings: could not read %s (%s)" % (key, exc))
    if check_scene:
        info["scene_check"] = _live_scene_status()
    if not save_state({"coat": info}):
        log("Could not save 3D-Coat settings")
    log("coat settings: scale=%s units=%s swap Y/Z=%s" % (info.get("scene_scale"),
                                                          info.get("scene_units"),
                                                          info.get("swap_yz")))
    return info


def add_translations():
    """Give the tool buttons readable labels.  3D-Coat shows the raw id until a
    translation exists, so every action calls this when it runs."""
    for name, label in PANEL_LABELS.items():
        try:
            coat.ui.addTranslation(name, label)
        except Exception:
            pass  # a missing translation is cosmetic; never break registration
    for tool_id, (_method, label) in ACTION_LABELS.items():
        try:
            coat.ui.addTranslation(tool_id, label)
        except Exception:
            pass
        # the panel's own buttons are methods, and 3D-Coat labels them by name
        # unless they are translated: "Send" / "Pull", the same words the Blender
        # menu uses.  The tool-strip buttons keep the longer labels above, because
        # there they stand on their own.
        try:
            coat.ui.addTranslation(_method, PANEL_ACTION_LABELS.get(_method, label))
        except Exception:
            pass


def ensure_launcher():
    """Make sure the menu entry and the tool buttons are in place.

    ``CoatLinkMenu`` writes both files and clears out what older builds left
    behind (its docstring has the reasoning).  This is what the extension calls in
    ``onStartup``, and calling it again when the panel opens is what repairs a
    machine where the XML files went missing.
    """
    try:
        import CoatLinkMenu
        info = CoatLinkMenu.ensure()
    except Exception as exc:
        log("could not register the launcher: %s" % exc)
        info = {}
    # the entry itself is inserted rather than declared: see register_menu_item()
    return list(info.get("written", [])) + register_menu_item()


def run_action(tool_id):
    """Run one bridge action headless and report the outcome with 3D-Coat's own
    floating message - no window, no dialog."""
    method, label = ACTION_LABELS.get(tool_id, ("", tool_id))
    add_translations()
    panel = CoatLinkPanel()
    action = getattr(panel, method, None)
    if action is None:
        return "unknown action: %s" % tool_id
    log("tool %s -> %s" % (tool_id, label))
    if tool_id == "CoatLink_Setup":
        ensure_launcher()         # the panel's own entry, XML or no XML
    coat_settings_info()          # also logs 3D-Coat's scale/units/axis
    try:
        action()
    except Exception as exc:
        panel.status = "%s failed: %s" % (label, exc)
        panel._report(panel.status, "")
    return panel.status


# --------------------------------------------------------------------------
# the panel
# --------------------------------------------------------------------------

def voxelize_via_tree(element, name):
    """Press the tree row's own S/V badge.  True when the object turned voxel.

    Verified by reading the volume back instead of trusting the press: for an object
    3D-Coat does not offer the badge on, nothing happens and the caller falls back to
    the Volume API.  Never raises - this runs from a button, in a live scene.

    The badge raises a small dialog (its OK is `$DialogButton#1`), and 3D-Coat calls
    the callback we hand to `ui.cmd` on every frame that dialog is up - so the dialog
    is accepted here instead of waiting for a click per object.
    """
    if not name:
        return False

    def accept():
        try:
            coat.ui.cmd("$DialogButton#1")
        except Exception:
            pass

    try:
        coat.ui.cmd(VOXEL_TOGGLE_ID % name, accept)
    except TypeError:                     # a build whose ui.cmd takes one argument
        try:
            coat.ui.cmd(VOXEL_TOGGLE_ID % name)
        except Exception:
            return False
    except Exception:
        return False
    for _ in range(VOXEL_TOGGLE_POLLS):
        try:
            coat.io.step(2)          # let 3D-Coat carry the conversion out
            if element.Volume().isVoxelized():
                return True
        except Exception:
            return False
    return False


def _model_label(names):
    """Show useful object names while keeping IDs and long lists in diagnostics."""
    if names and len(names) <= 2:
        label = ", ".join(names)
        if len(label) <= 24 and not label.startswith("bridge_"):
            return label
    return "1 object" if len(names) == 1 else "%d objects" % len(names)


def panel_text_rows(text, count):
    """Bound native label width/height without querying the host or the disk."""
    lines = textwrap.wrap(str(text), width=44) or [""]
    if len(lines) > count:
        lines = lines[:count]
        lines[-1] = lines[-1][:41] + "..."
    return ["##" + (line or " ") for line in lines + [""] * (count - len(lines))]


# Keep confirmed host handles across panel reopens, never across a scene change.
_PENDING_RECEIPTS = {}


class CoatLinkPanel(object):
    """State object for the dialog: attributes become controls, the ui() list
    is the layout, methods whose names appear in that list become buttons."""

    def __init__(self):
        self.status = "Ready"
        self.detail = ""
        self._reported = None
        self._brief = ""
        self._expanded = False
        self._failed_controls = None
        self._queued = ""
        # native controls: "Name,[min,max]" is a number field bound to the
        # attribute, "Name,[#A|#B]" a droplist.  This is the layout syntax
        # 3D-Coat's own Autoexport example panel uses.
        self.ReductionPercent = reduction_percent()
        self.ExportType = KINDS.index(export_kind())
        self.SendScope = SEND_SCOPES.index(send_scope())
        self.ReplaceInPlace = load_state().get('replace_linked', False) is True
        self.SizeLabel = "Size: -"
        #: queue state, recomputed only by explicit actions (disk I/O)
        self.QueueLabel = ""
        #: how much of the tree is still surface, recomputed by RefreshStats only
        self.ModeLabel = ""
        self._saved_controls = (self.ReductionPercent, self.ExportType, self.SendScope,
                                self.ReplaceInPlace)
        self.refresh_stats()

    # ---- layout -----------------------------------------------------------

    def ui(self):
        self.process()  # Cached controls only. Never poll the host or queue on redraw.
        items = ["[1 1]", "SendToBlender", "PullFromBlender", "---", "#Export options",
                 "ExportType,[%s]" % KIND_LABELS]
        painting = (0 <= int(self.ExportType) < len(KINDS)
                    and KINDS[int(self.ExportType)] == "paint")
        if not painting:
            items.append("SendScope,[%s]" % SEND_SCOPE_LABELS)
        items.append("ReductionPercent,[0,99]")
        if not painting and self.SendScope == 0:
            items.append("##Selected nodes and descendants")
        if self._expanded:
            items.append("##Geometry only")
            if not self.ReductionPercent:
                items.append("##0 uses 3D-Coat settings")

        items.extend(["---", "#Import options", "[1 1]", "ReplaceInPlace", "SelectedToVoxel", "[1]"])
        if self.ReplaceInPlace or self._expanded:
            items.append("##Replace in place: manual Import only")
        items.extend(["---", "#Setup", "[1 1]", "Detect", "ShowLess" if self._expanded else "ShowMore"])
        if self._expanded:
            items.extend(["[1 1]", "OpenFolder", "StartBlender", "[1]", "RemoveLauncher",
                          "##" + REOPEN_HINT])
        items.extend(["[1]", "---", "#Status"])
        if self.QueueLabel:
            items.extend(panel_text_rows(self.QueueLabel, 1))
        if self._failed_controls:
            items.extend(panel_text_rows("Settings not saved. Retry Export or Import.", 1))
        items.extend(panel_text_rows(self._headline(), 2))
        items.append("#" + self.SizeLabel)
        items.extend(panel_text_rows(getattr(self, "StatsLabel", "Snapshot unavailable"), 1))
        if self.ModeLabel:
            items.extend(panel_text_rows(self.ModeLabel, 1))
        items.extend(["[1 1]", "RefreshStats", "CopyDetails", "[1]"])
        if self._expanded:
            items.extend(["CopyFullDetails", "##Full details include local paths"])
        return items

    def ShowMore(self):
        self._expanded = True

    def ShowLess(self):
        self._expanded = False

    def _headline(self):
        # Keep full reports for the log and clipboard, including transfer IDs.
        return self._brief if self.status == self._reported else self.status

    def CopyDetails(self):
        self._copy_details(False)

    def CopyFullDetails(self):
        self._copy_details(True)

    def _copy_details(self, full):
        info = load_state().get("coat", {})
        details = [PANEL_CAPTION + " " + BUILD, self.status, self.SizeLabel,
                   getattr(self, "StatsLabel", "Statistics not refreshed"), self.ModeLabel,
                   self.QueueLabel, "Menu confirmed: %s" % info.get("menu"),
                   "Units: %s x %s, swap Y/Z: %s" % (
                       info.get("scene_units"), info.get("scene_scale"), info.get("swap_yz")),
                   "Reported: %s" % time.ctime(info.get("reported_at") or 0)]
        if full:
            details.extend([self.detail, self._queued, primary_root(), os.path.abspath(__file__)])
        report = "\n".join(details) if full else receipts.safe_details(details)
        try:
            if sys.platform == "darwin":
                subprocess.run(["/usr/bin/pbcopy"], input=report.encode("utf-8"), check=True, timeout=5)
            elif sys.platform == "win32":
                subprocess.run(["clip.exe"], input=report.encode("utf-16"),
                               check=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                raise RuntimeError("clipboard copying is unavailable on this platform")
        except Exception as exc:
            self._report("Could not copy details: %s" % exc, "Use the CoatLink log instead")
            return
        # Preserve the diagnostic readout being copied, rather than replacing it.
        try:
            coat.ui.showInfoMessage("Full details copied (includes paths)" if full else "Details copied", 2500)
        except Exception:
            pass

    def process(self):
        """Persist each control edit once. Failed writes retry only on an explicit action."""
        self._store_controls()
        return False

    def _store_controls(self, retry=False):
        self.ReductionPercent = max(0, min(99, int(self.ReductionPercent)))
        current = (self.ReductionPercent, int(self.ExportType), int(self.SendScope),
                   bool(self.ReplaceInPlace))
        if current == self._saved_controls:
            self._failed_controls = None
            return True
        if current == self._failed_controls and not retry:
            return False
        percent, kind, scope, replace = current
        if (0 <= kind < len(KINDS) and 0 <= scope < len(SEND_SCOPES)
                and save_state({REDUCTION_KEY: percent, KIND_KEY: KINDS[kind],
                                SEND_SCOPE_KEY: SEND_SCOPES[scope], "replace_linked": replace})):
            self._saved_controls = current
            self._failed_controls = None
            return True
        self._failed_controls = current
        return False

    def _voxel_targets_under(self, roots):
        """The leaf volumes under these nodes, hidden or unreadable ones skipped.

        Leaves only: a node with children is packaging (the group 3D-Coat wraps an
        import in), and converting it would leave a stray extra volume behind.
        Returns (targets, skipped branch count); never raises, bounded.
        """
        targets = []
        seen = set()
        hidden = [0]

        def walk(element, depth=0):
            if element is None or id(element) in seen or depth > 128:
                return
            seen.add(id(element))
            try:
                visible = element.visible()
            except Exception:
                visible = False
            if not visible:
                hidden[0] += 1
                return
            try:
                count = element.childCount()
            except Exception:
                hidden[0] += 1
                return
            if count:
                for index in range(count):
                    try:
                        walk(element.child(index), depth + 1)
                    except Exception:
                        continue
                return
            targets.append(element)

        for element in roots:
            try:
                ancestor = getattr(element, "parent", lambda: None)()
                depth = 0
                while ancestor is not None and ancestor != coat.Scene.sculptRoot():
                    if depth > 128 or not ancestor.visible():
                        hidden[0] += 1
                        break
                    ancestor = ancestor.parent()
                    depth += 1
                else:
                    walk(element)
            except Exception:
                hidden[0] += 1
        return targets, hidden[0]

    def _visible_voxel_targets(self):
        """Every object the Sculpt Tree is showing right now - what the readout counts."""
        try:
            root = coat.Scene.sculptRoot()
        except Exception:
            return [], 0
        # the sculpt root is the container, never an object: walking from it would
        # treat an empty tree as one node whose volume cannot be read
        try:
            count = root.childCount()
        except Exception:
            count = 0
        roots = []
        for index in range(count):
            try:
                roots.append(root.child(index))
            except Exception:
                continue
        return self._voxel_targets_under(roots)

    def _selected_voxel_targets(self):
        """The volumes under the Sculpt Tree's selection, children included.

        When the build cannot report a selection the current node stands in for it -
        the same fallback a send makes - and the status line says which happened.
        Returns (targets, skipped branch count, "selection" or "current").
        """
        roots = []
        how = "selection"
        if scoped_export is not None:
            try:
                roots = [element for element in scoped_export.selected_nodes(coat)
                         if element is not None]
            except Exception:
                roots = []
        if not roots:
            how = "current"
            try:
                current = coat.Scene.current()
            except Exception:
                current = None
            if current is not None:
                roots = [current]
        targets, hidden = self._voxel_targets_under(roots)
        return targets, hidden, how

    def refresh_stats(self):
        """The object readouts, gathered at explicit moments and never during a redraw."""
        try:
            self.RefreshStats()
        except Exception:
            pass

    def SelectedToVoxel(self):
        """Turn the selected Sculpt Tree volumes into voxel volumes.

        The import mode is not ours to force - 3D-Coat decides that from import.txt -
        and it has been handing models over in surface mode whatever the mode line
        says.  This is the one click that puts what you selected where the sculpting
        tools want it: the selected nodes and their children, leaves only.  Objects
        that are already voxelized are counted and left alone, a failure is a sentence
        in the status line rather than an exception.
        """
        targets, hidden, how = self._selected_voxel_targets()
        if not targets and not hidden:
            self.status = ("Nothing selected to convert" if how == "selection"
                           else "Nothing in the Sculpt Tree to convert")
            return
        converted = already = failed = 0
        via_tree = 0
        for element in targets:
            try:
                volume = element.Volume()
                if volume.isVoxelized():
                    already += 1
                    continue
                # 3D-Coat's own badge first: it is the conversion the user trusts
                if voxelize_via_tree(element, _element_name(element)):
                    converted += 1
                    via_tree += 1
                    continue
                volume.toVoxels()
                if element.Volume().isVoxelized():
                    converted += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
        parts = []
        if converted:
            parts.append("%d to voxels" % converted)
        if via_tree:
            parts.append("%d via 3D-Coat's tree button" % via_tree)
        if already:
            parts.append("%d already voxel" % already)
        if hidden:
            parts.append("%d hidden/unreadable branches, left alone" % hidden)
        if failed:
            parts.append("%d could not be converted" % failed)
        if how == "current":
            parts.append("no selection to read, used the current node")
        self.status = "Selected To Voxel: " + (", ".join(parts) if parts else "nothing to do")
        log(self.status)
        self.refresh_stats()

    @staticmethod
    def volume_mode(volume):
        """` · voxel volume` / ` · surface mode`, or "" when it cannot be told.

        The Sculpt Tree shows the same thing as one letter (V / S), and it is the first
        question after an import, so it belongs in the readout where it can be read
        without hunting for the object in the tree.
        """
        for name, text in (("isVoxelized", " · voxel volume"),
                           ("isSurface", " · surface mode")):
            try:
                if getattr(volume, name)():
                    return text
            except Exception:
                continue
        return ""

    def RefreshStats(self):
        """Refresh the cached queue and scene snapshot without importing."""
        self._refresh_queue()
        self.SizeLabel = size_line()
        self.ModeLabel = self.mode_summary()
        try:
            volume = coat.Scene.current().Volume()
            count = int(volume.getPolycount())
            self.StatsLabel = "Snapshot: %d faces%s" % (count, self.volume_mode(volume))
        except Exception as exc:
            self.StatsLabel = "Statistics unavailable: %s" % exc

    def mode_summary(self):
        """How many of the visible tree objects are still surfaces.

        The number the user asked for: after an import it is not obvious how much of
        the scene is in surface mode, and that is what decides whether `Selected To
        Voxel` still has work to do.  Explicit action only - it walks the tree, which
        must never happen during a redraw.
        """
        try:
            targets, _hidden = self._visible_voxel_targets()
        except Exception:
            return ""
        surface = 0
        counted = 0
        for element in targets:
            try:
                voxel = bool(element.Volume().isVoxelized())
            except Exception:
                continue
            counted += 1
            if not voxel:
                surface += 1
        if not counted:
            return ""
        return "%d of %d visible objects in surface mode" % (surface, counted)

    def _refresh_queue(self):
        queued = next((model for _, model in queued_models()), "")
        self.QueueLabel = ""
        if queued:
            if not os.path.isfile(queued):
                self.QueueLabel = "Waiting for model from Blender"
            elif receipts.parse_model(queued)[0] or len(os.path.basename(queued)) > 22:
                self.QueueLabel = "Model from Blender · Press Import"
            else:
                self.QueueLabel = "%s · Press Import" % os.path.basename(queued)
        self._queued = queued

    def refresh_detail(self):
        root = primary_root()
        self._refresh_queue()
        if not root:
            self.detail = "exchange folder not found - press Detect"
            return
        self.detail = "Folder: %s | waiting: %s" % (
            os.path.basename(root), os.path.basename(self._queued) or "nothing")

    # ---- actions ----------------------------------------------------------

    def SendToBlender(self):
        """Each click owns a fresh file. A failed export leaves the mailbox alone."""
        if not self._store_controls(retry=True):
            self._report("Export paused: settings not saved", "Check the settings folder and retry")
            return
        root = primary_root()
        if not root:
            self._report("exchange folder not found - press Detect", "")
            return
        try:
            coat_settings_info()
            folder = ensure_folder(root)
            path = receipts.model(folder, "return", receipts.identifier())
            sculpt = KINDS[int(self.ExportType)] == "sculpt"
            if sculpt and SEND_SCOPES[int(self.SendScope)] == "selected":
                return self._export_selected(root, path)
            if scoped_export is None:
                raise RuntimeError("Reinstall the export helper")
            method = "direct"
            if not self._export_direct(path):
                if (not sculpt or os.path.exists(signal_path(root)) or os.path.exists(path)
                        or not self._export_via_applink(path)):
                    raise RuntimeError("No new model was written")
                method = "AppLink"
            groups, faces = scoped_export.inspect_obj(path)
            names = [label for label in groups if label]
            shaders = write_shader_map(root, names, path) if sculpt else {}
            write_signal(root, path, names, shaders, sculpt=sculpt)
            scope = "visible objects" if sculpt else "paint geometry"
            reduction = reduction_note(self.ReductionPercent)
            self._report("Exported %s (%s, %d faces)%s" % (
                os.path.basename(path), scope, faces, reduction), "via %s | %s" % (method, folder),
                "Exported %s · %d faces%s" % (scope, faces, reduction))
        except Exception as exc:
            self._report("Export failed: %s" % exc, "Earlier returns retained")

    def _export_selected(self, root, path):
        if scoped_export is None:
            raise RuntimeError("Reinstall the export helper")
        try:
            names, faces, chosen = scoped_export.export_subtree(coat, path, self.ReductionPercent)
        except Exception as exc:
            self._report("Nothing sent: %s" % exc, "select a node in the Sculpt Tree")
            return
        shaders = write_shader_map(root, names, path)
        write_signal(root, path, names, shaders)
        what = "selected node + subtree" if chosen <= 1 else "%d selected nodes + subtrees" % chosen
        collapsed = ""
        if chosen > 1 and len(names) <= 1:
            collapsed = " - 3D-Coat merged the %d selected nodes into one object" % chosen
        reduction = reduction_note(self.ReductionPercent)
        self._report("Exported %s: %s (%s)%s%s"
                     % (os.path.basename(path), ", ".join(names), what, reduction, collapsed),
                     "%d faces | folder: %s" % (faces, app_folder(root)),
                     "Exported %s · %d faces%s" % (
                         _model_label(names), faces,
                         " · %d nodes merged" % chosen if collapsed else reduction))

    def PullFromBlender(self):
        """Only import an explicit Blender job. Do not fall back to our own return."""
        if not self._store_controls(retry=True):
            self._report("Import paused: settings not saved", "Check the settings folder and retry")
            return
        coat_settings_info()
        for root, model in queued_models():
            if not os.path.isfile(model):
                self._report("Waiting for model", os.path.basename(model))
                return
            try:
                with receipts.lock(ensure_folder(root), "receive"):
                    self._import_job(root, model)
            except Exception as exc:
                self._report("Import failed: %s" % exc, "Queue retained for retry")
            return
        self._report("Nothing to pull", "send a model from Blender first",
                     "No new model. Export from Blender first.")

    def _confirm_import(self, model, version, names, elements):
        try:
            if receipts.acknowledge(model, "3dcoat", version, names):
                _PENDING_RECEIPTS.pop(model, None)
                return True
        except OSError as exc:
            log("receipt write failed: %s" % exc)
        _PENDING_RECEIPTS[model] = (version, tuple(elements), names)
        if len(_PENDING_RECEIPTS) > 64:
            _PENDING_RECEIPTS.pop(next(iter(_PENDING_RECEIPTS)))
        self._report("Imported, receipt unavailable", "Queue retained, press Import to retry confirmation")
        return False

    def _import_job(self, root, model):
        queue = receipts.fingerprint(import_txt(root))
        if read_import_model(root) != model:
            raise RuntimeError("Queue changed")
        version = receipts.fingerprint(model)
        job = receipts.read_job(model)
        if receipts.parse_model(model)[0] == "send" and version != job.get("version"):
            raise ValueError("Waiting for a matching transfer record")
        if receipts.received(model, "3dcoat", version):
            consume_import(root, model, queue)
            self._report("Already received", os.path.basename(model))
            return
        previous = sculpt_snapshot()
        if previous is None:
            raise RuntimeError("Cannot confirm Sculpt Tree state")
        pending = _PENDING_RECEIPTS.get(model)
        if pending is not None:
            last_version, elements, names = pending
            if last_version == version:
                present = sum(node in previous for node in elements)
                if present == len(elements):
                    if self._confirm_import(model, version, names, elements):
                        consume_import(root, model, queue)
                        self._report("Import confirmed", "Receipt restored without reimporting")
                    return
                if present:
                    self._report("Import incomplete", "Restore missing volumes or remove this batch before retry")
                    return
            _PENDING_RECEIPTS.pop(model, None)
        element = coat.Scene.importMesh(model)
        if not receipts.matches(model, version) or (job and receipts.read_job(model) != job):
            self._report("Transfer changed during import", "New version left queued, review scene")
            return
        # The wrapper returned by some builds may be removed during flattening.
        detected = nodes.imported(element, previous, os.path.splitext(os.path.basename(model))[0])
        current = sculpt_snapshot()
        if not current or any(node not in current for node in detected[1]):
            raise ValueError("Cannot confirm the new volumes in the Sculpt Tree")
        moved, details, names = finish_linked_import(
            root, element, model, replace=bool(self.ReplaceInPlace), previous=previous, job=job,
            detected=detected)
        for message in details:
            log(message)
        if not self._confirm_import(model, version, names, detected[1]):
            return
        consumed = consume_import(root, model, queue)
        note = "%s | unparented %d object(s)" % (
            "queue file consumed" if consumed else "queue file left alone", len(moved))
        brief = "Imported " + _model_label(names)
        if self.ReplaceInPlace:
            replaced = sum(line.endswith(" replaced linked object") for line in details)
            brief += " · %d replaced, %d separate" % (replaced, len(names) - replaced)
        self.refresh_stats()
        self._report("Imported %s from %s" % (", ".join(names), os.path.basename(model)),
                     " | ".join([note] + details), brief)

    def OpenPanel(self):
        """Open the panel: 3D-Coat's own dialog, nothing Qt."""
        panel = show_panel(force=True)
        if panel is None:
            self._report("could not open the panel", REOPEN_HINT)
            return
        self._report(panel.status, REOPEN_HINT)

    def ApplySize(self):
        """Scale the current object so its longest side is the target size."""
        self._report(scale_to_size(self.TargetSize), "")

    def Detect(self):
        register_menu_item()
        info = coat_settings_info(check_scene=True)
        self.refresh_stats()
        root = primary_root()
        if not root:
            self._report("no exchange folder found", "start 3D-Coat once so it creates it")
            return
        folder = ensure_folder(root)
        self._report("%s | %s x%s | menu %s" % (
            APP_FOLDER, info.get("scene_units") or "unknown units", info.get("scene_scale"),
            "confirmed" if info.get("menu") else "unconfirmed"), folder)

    def OpenFolder(self):
        root = primary_root()
        if not root:
            self._report("no exchange folder found", "")
            return
        folder = app_folder(root)
        os.makedirs(folder, exist_ok=True)
        try:
            if hasattr(os, "startfile"):
                os.startfile(folder)
            else:
                subprocess.Popen(["xdg-open", folder] if sys.platform != "darwin" else ["open", folder])
            self._report("Opened the exchange folder", folder)
        except Exception as exc:
            self._report("Could not open the folder: %s" % exc, folder)

    def StartBlender(self):
        if sys.platform == "darwin":
            try:
                subprocess.run(["/usr/bin/open", "-a", "Blender"], check=True)
                self._report("Started Blender", "Blender.app")
            except (OSError, subprocess.CalledProcessError) as exc:
                self._report("Could not start Blender: %s" % exc, "Start Blender manually")
            return
        exe = find_blender_executable()
        if not exe:
            self._report("Blender not found", "install Blender or start it manually")
            return
        try:
            subprocess.Popen([exe], cwd=os.path.dirname(exe))
            self._report("Started Blender", exe)
        except Exception as exc:
            self._report("Could not start Blender: %s" % exc, exe)

    def RemoveLauncher(self):
        """Disable room buttons without losing the user's layout."""
        import CoatLinkMenu
        try:
            removed, saved = CoatLinkMenu.remove_buttons()
        except OSError as exc:
            self._report("Could not remove tool buttons", str(exc))
            return
        note = "Removed %s" % ", ".join(removed or ["nothing"])
        if saved:
            note += " | Layout saved as " + ", ".join(saved)
        self._report("Launcher removed", note + " | Open Scripts > CoatLink to restore buttons")

    # ---- internals --------------------------------------------------------

    def _remember_reduction(self, value):
        self.ReductionPercent = value
        return self._store_controls()

    def _export_via_applink(self, path):
        """Let 3D-Coat's own AppLink target do the export: it writes the model
        and its own export.txt, which is exactly what Blender waits for."""
        target = "$" + APP_FOLDER
        try:
            if not coat.ui.presentInUI(target):
                return False
        except Exception:
            return False
        applied = [""]

        def _confirm():
            # 3D-Coat's export dialog is up.  A stored percentage is pushed into
            # 3D-Coat's own decimation slider and OK is pressed without the user
            # ever seeing it - the first time around (nothing stored) we read the
            # value the dialog is showing and remember it instead.
            note = (apply_reduction(self.ReductionPercent) if self.ReductionPercent
                    else capture_reduction(self._remember_reduction))
            applied[0] = " | ".join(part for part in (note, apply_textures()) if part)
            coat.ui.cmd("$DialogButton#1")

        try:
            if self.ReductionPercent:
                apply_reduction(self.ReductionPercent)  # covers the skip-dialog path too
            apply_textures()
            coat.ui.setFileForFileDialog(path)
            coat.ui.cmd(target, _confirm)
            coat.io.step(4)
        except Exception:
            return False
        if applied[0]:
            log("export settings: %s" % applied[0])
        return (os.path.isfile(path) and os.path.getsize(path) > 0
                and signal_matches(signal_path(primary_root()), path))

    def _export_direct(self, path):
        """Request geometry and check that this call actually produced a new file."""
        if CMD is None:
            return False
        before = file_stamp(path)
        try:
            notes = [part for part in (apply_reduction(self.ReductionPercent), apply_textures()) if part]
            if notes:
                log("export settings: %s" % " | ".join(notes))
            CMD.ExportObjectsAndTextures(path)
            coat.io.step(4)
        except Exception:
            return False
        after = file_stamp(path)
        if after is None:
            log("export: no %s was written" % os.path.basename(path))
            return False
        if after == before:
            log("export: %s is unchanged - the exporter wrote nothing"
                % os.path.basename(path))
            return False
        return True

    def _report(self, status, detail, brief=""):
        log(status + (" | " + detail if detail else ""))
        self.status = self._reported = status
        self.detail = detail
        self._brief = brief or status
        try:
            self._refresh_queue()
        except Exception:
            self.QueueLabel = "Queue unavailable · Refresh status"
        try:
            coat.ui.showInfoMessage(self._brief, 2500)
        except Exception:
            pass


def _element_name(element):
    for attribute in ("name",):
        method = getattr(element, attribute, None)
        if callable(method):
            try:
                return str(method())
            except Exception:
                return ""
    return ""


def find_blender_executable():
    """Newest stable Blender on this machine, using 3D-Coat's own index when it
    has one."""
    folders = []
    try:
        folders = list(coat.io.listBlenderInstallFolders())
    except Exception:
        folders = []
    candidates = []
    for folder in folders:
        if os.path.isfile(folder) and folder.lower().endswith(".exe"):
            candidates.append(folder)
            continue
        for name in ("blender.exe", "blender"):
            path = os.path.join(folder, name)
            if os.path.isfile(path):
                candidates.append(path)
    return sorted(candidates)[-1] if candidates else ""


# --------------------------------------------------------------------------
# entry point: register in the Scripts menu once, then show the panel
# --------------------------------------------------------------------------

def register_menu_item():
    """Put the Scripts entry into 3D-Coat's own menu list.

    This used to be an ``ExtraMenuItems`` XML and nothing else.  On the machine this is
    developed against that file is written, and read at every start, and the entry still
    never appears - while a run-time ``coat.ui.insertInMenu`` shows up straight away and
    survives, because 3D-Coat records the insertion itself.  So the insertion is the
    route now and the XML is retired; the guard matters because an id that is both
    declared in the XML and inserted at run time is listed *twice*, and because every
    start would otherwise add another copy.
    """
    try:
        coat.ui.addTranslation(MENU_ID, PANEL_CAPTION)
    except Exception:
        pass
    try:
        import CoatLinkMenu
        CoatLinkMenu.retire_menu_xml()
    except Exception as exc:
        log("could not retire the menu file: %s" % exc)
    if _menu_present(MENU_ID):
        log("menu entry already in place: %s" % MENU_ID)
        return []
    # 3D-Coat wants forward slashes here, exactly as in the XML it used to read
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "CoatLink_Setup.py").replace("\\", "/")
    try:
        coat.ui.insertInMenu(MENU_PATHS[0], MENU_ID, script)
    except Exception as exc:
        log("could not insert the menu entry: %s" % exc)
        return []
    if not _menu_present(MENU_ID):
        log("Scripts > CoatLink requested, waiting for host confirmation")
        return []
    log("verified the menu entry: %s > %s" % (MENU_PATHS[0], MENU_ID))
    return ["menu"]


def register_room_tools():
    """Write the tool buttons of the rooms listed in TOOL_ROOMS.

    Same reasoning as register_menu_item(): one XML file, read at every start, one
    entry per button per room.  A run-time insert gives every room a single generic
    button instead, and lists it twice when the XML also carries the id.  The labels
    come from the translation table filled in by register_menu_item().
    """
    try:
        import CoatLinkMenu
        return CoatLinkMenu.write_tools_xml()
    except Exception as exc:
        log("could not write the tool buttons: %s" % exc)
        return []


def _menu_present(menu_id):
    try:
        return bool(coat.ui.checkIfMenuItemInserted(menu_id))
    except Exception:
        return False


def _on_press(button):
    """The panel closed (button 1 = Close): nothing to keep but the menu record."""
    try:
        save_state({"menus": load_state().get("menus", [])})
    except Exception:
        pass


def show_panel(force=False):
    """Open the panel.  A second click within a couple of seconds is ignored so
    a double click cannot stack two panels; a stale marker never blocks."""
    import time

    now = time.time()
    if not force and now - _LAST_OPEN[0] < 3.0:
        return None
    _LAST_OPEN[0] = now

    panel = CoatLinkPanel()
    coat.dialog() \
        .caption(PANEL_CAPTION) \
        .noModal() \
        .topRight() \
        .width(320) \
        .buttons("Close") \
        .params(panel) \
        .onPress(_on_press) \
        .show()
    _on_press(1)
    return panel
