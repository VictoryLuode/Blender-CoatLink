# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - a small, predictable Blender <-> 3D-Coat model bridge.
# Copyright (C) 2026  VictoryLuode
#
# This program is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later
# version.

"""3D-Coat AppLink protocol - the two files that matter.

    <root>/import.txt                    job file: what to load, nothing else
    <root>/CoatLinkBridge/              our folder: the model goes here
    <root>/CoatLinkBridge/export.txt    3D-Coat writes it when it sends a model back

3D-Coat registers more than one root (it logs both on startup):

    Documents/AppLinks/3D-Coat/Exchange   the shared one: jobs in, returns out
    Documents/3DCoat/Exchange             its own root, watched but not written to

Measured on 3D-Coat 2025/2026: the job file is only polled in the ROOT (a copy
inside the app folder is ignored), and an export made with File > Export To >
<App> lands in <app folder> of 3D-Coat's own root.  So: write the job to the
primary root, look for the return in every root's app folder.

Measured again, live: 3D-Coat's engine picks the job file up from the AppLinks
root only - a job written into Documents/3DCoat/Exchange sat there untouched for
two minutes.  The AppLinks root is therefore the primary for the whole bridge:
this add-on writes its job there and the 3D-Coat script
(coat_side/CoatLinkLib.py) writes its returns there too, so a return lands on
the very file the send wrote and there is one file to look at.

Reference: "3D-Coat AppLinks specifications" (applinks.rst), shipped with
3D-Coat in UserPrefs/PythonAPI/docs/source/.
"""

import ctypes
import glob
import json
import os
import platform
import subprocess
import time

from . import after_import, receipts

# Folder name that shows up in 3D-Coat's File > Export To menu.  Kept separate
# from the official AppLink folder ("Blender") so both add-ons can coexist, and
# deliberately not the add-on's own name: "CoatLink" in the export list and
# "CoatLink" in 3D-Coat's Scripts menu read as one thing and are not.
APP_FOLDER = "CoatLinkBridge"

#: what the export target was called before the rename, oldest first.  The name
#: 3D-Coat lists comes from the run.txt marker inside the folder, so the old entry
#: leaves the menu only once that marker is gone - see retire_legacy_app_folders().
LEGACY_APP_FOLDERS = ("CoatLink",)

#: What the 3D-Coat half writes beside the model: which shader each exported node
#: carries.  A sculpt shader is 3D-Coat's *display* shading, its exporters write no
#: material names at all ("usemtl " with nothing after it), so this file is the only
#: place the shader-to-object assignment survives the trip.  The 3D-Coat half
#: (coat_side/CoatLinkLib.py) carries the same constant.
SHADER_MAP_NAME = "shaders.json"

_MODEL_NAME = "bridge"
_COAT_EXE = "3DCoatGL64.exe"

#: 3D-Coat names its user data folder after the version on recent builds
#: (3DCoat2025, 3DCoat2026) and carried a hyphen in the 4.x line (3D-CoatV48),
#: so the name is matched rather than assumed.
_COAT_DATA_PREFIXES = ("3dcoat", "3d-coat")


def _windows_documents():
    """The real Documents folder, which may be relocated (spec, Application 3).

    ``COATLINK_DOCS`` names it outright - the override the installer's doors and
    the 3D-Coat half honour too, and how the test suite stands in for another
    machine.
    """
    override = os.environ.get("COATLINK_DOCS")
    if override:
        return override
    try:
        import ctypes.wintypes as wintypes

        buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        # CSIDL_PERSONAL = 5
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
            return buf.value or None
    except Exception:
        pass
    return None


def _documents_bases():
    """Every place a 3D-Coat folder may live, most likely first."""
    home = os.path.expanduser("~")
    bases = []
    if platform.system() == "Windows":
        docs = _windows_documents()
        if docs:
            bases.append(docs)
    bases.append(os.path.join(home, "Documents"))
    if platform.system() == "Darwin":
        bases.insert(0, home)
    elif platform.system() != "Windows":
        bases = [home]
    return [os.path.normpath(base) for base in dict.fromkeys(bases)]


def _looks_like_coat_data(path):
    """A 3D-Coat user data folder, not merely a folder carrying the name.

    The real folders hold ``UserPrefs`` (2021+) or ``Exchange``/``data``; a folder
    we have written our own state file into counts too, because that is the one a
    running 3D-Coat handed the settings to.
    """
    for name in ("UserPrefs", "Exchange", "data"):
        if os.path.isdir(os.path.join(path, name)):
            return True
    return os.path.isfile(os.path.join(path, "CoatLink.json"))


def coat_data_dirs():
    """3D-Coat's user data folders, the one in use first.

    A folder 3D-Coat has already written to (it holds ``CoatLink.json``) is the
    one in use; after that the newest name wins, because a machine can hold
    3DCoat2025 and 3DCoat2026 side by side.
    """
    custom = after_import.custom_data_folder()
    if custom:
        return [custom]
    found = []
    for base in _documents_bases():
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for name in names:
            if not name.lower().startswith(_COAT_DATA_PREFIXES):
                continue
            path = os.path.join(base, name)
            if os.path.isdir(path) and _looks_like_coat_data(path):
                found.append(path)
    found.sort(key=lambda path: (os.path.isfile(os.path.join(path, "CoatLink.json")),
                                 os.path.basename(path).lower()),
               reverse=True)
    return found


def _candidate_exchange_folders():
    """Exchange roots in preference order (the one jobs are read from first).

    AppLinks/3D-Coat/Exchange leads because that is the only root 3D-Coat's
    engine polls for the job file - measured live, a job left in
    3DCoat/Exchange was never picked up.  The 3D-Coat script side leads with it
    too, so a return lands on the very bridge.obj the send wrote.  Every user
    data folder 3D-Coat actually has follows, so a renamed one (``3DCoat2025`` /
    ``3DCoat2026``) is not missed.
    """
    roots = []
    for base in _documents_bases():
        roots.append(os.path.join(base, "AppLinks", "3D-Coat", "Exchange"))
    for folder in coat_data_dirs():
        roots.append(os.path.join(folder, "Exchange"))
    if not after_import.custom_data_folder():
        roots.append(os.path.join(_documents_bases()[0], "3DCoat", "Exchange"))
    return [os.path.normpath(root) for root in dict.fromkeys(roots)]


def _existing(paths):
    return [path for path in paths if os.path.isdir(path)]


def resolve_exchange(configured=""):
    """The root the job file goes to.

    An explicitly configured folder is always honoured - even when it is wrong -
    so a typo surfaces as an error instead of silently writing somewhere else.
    """
    if configured:
        return os.path.normpath(configured)
    if platform.system() == "Darwin":
        shared = [os.path.join(base, "AppLinks", "3D-Coat", "Exchange") for base in _documents_bases()]
        return next((root for root in shared if os.path.isdir(root)), shared[0])
    existing = _existing(_candidate_exchange_folders())
    return existing[0] if existing else _candidate_exchange_folders()[0]


def detect_exchange(configured=""):
    """Best guess for "where is 3D-Coat's exchange folder right now"."""
    if configured and os.path.isdir(configured):
        return os.path.normpath(configured)
    if platform.system() == "Darwin":
        return resolve_exchange()
    existing = _existing(_candidate_exchange_folders())
    if existing:
        return existing[0]
    return os.path.normpath(configured) if configured else _candidate_exchange_folders()[0]


def exchange_roots(configured=""):
    """Every exchange root worth watching, the primary one first."""
    primary = resolve_exchange(configured)
    roots = [primary]
    for path in _existing(_candidate_exchange_folders()):
        if os.path.normcase(path) not in [os.path.normcase(root) for root in roots]:
            roots.append(path)
    return roots


def app_folder(root):
    return os.path.join(root, APP_FOLDER)


def app_folder_names():
    """Every folder name of ours, the current one first."""
    return (APP_FOLDER,) + LEGACY_APP_FOLDERS


def is_our_folder(path, roots):
    """Is ``path`` a file inside one of our folders under one of ``roots``?

    A pre-rename folder counts.  A model 3D-Coat handed back before the rename is
    still this bridge's model, and refusing it would strand the transfer.
    """
    if not os.path.isabs(path) or os.path.islink(path):
        return False
    folder = os.path.normcase(os.path.realpath(os.path.dirname(path)))
    for root in roots:
        for name in app_folder_names():
            if folder == os.path.normcase(os.path.join(os.path.realpath(root), name)):
                return True
    return False


def retire_legacy_app_folders(root):
    """Take the old target name off 3D-Coat's File > Export To menu.

    The menu entry comes from the run.txt marker inside the folder, not from the
    folder itself (measured: a folder renamed to ``*.removed`` while keeping its
    marker is still listed), so deleting the marker is what retires a name.  The
    folder and everything in it stay: a returned model still sits where the
    export.txt naming it points, which is also where is_our_folder() looks.
    """
    notes = []
    for name in LEGACY_APP_FOLDERS:
        folder = os.path.join(root, name)
        marker = os.path.join(folder, "run.txt")
        if not os.path.isfile(marker):
            continue
        try:
            os.remove(marker)
        except OSError as exc:
            notes.append("could not retire the old export target %s (%s)" % (folder, exc))
            continue
        notes.append("retired the old export target %s: its run.txt marker is gone" % folder)
    return notes


def carry_legacy_file(root, name, folder=None):
    """Bring a file of ours over from a pre-rename folder, and answer with its path.

    The pull record is the reason this exists: its keys are absolute model paths,
    so it survives the folder change, while leaving it behind would let an old
    signal import the same model a second time.  A file already in the new folder
    wins - it is the newer one by definition of having been written there.
    """
    folder = folder or app_folder(root)
    target = os.path.join(folder, name)
    if os.path.isfile(target):
        return target
    for legacy in LEGACY_APP_FOLDERS:
        source = os.path.join(root, legacy, name)
        if os.path.isfile(source):
            try:
                os.replace(source, target)
            except OSError:
                pass
            break
    return target


def _log_shared(message):
    """One line into the log both halves write; logging never breaks a transfer."""
    try:
        path = shared_log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("%s | blender | %s\n" % (time.strftime("%H:%M:%S"), message))
    except Exception:
        pass


def model_path(root, extension=None, name=_MODEL_NAME):
    """Single, fixed name inside the app folder - no per-send file names."""
    stem = name if not extension else "%s.%s" % (name, extension.lstrip("."))
    return os.path.join(app_folder(root), stem)


def shader_map_path(model):
    """The shader map beside a model file, "" when the model has no folder yet."""
    folder = os.path.dirname(model or "")
    if not folder:
        return ""
    return os.path.join(folder, SHADER_MAP_NAME)


def ensure_app_folder(root):
    """Create <root>/CoatLinkBridge/ with the one file AppLink requires.

    run.txt only has to exist (it may be empty) for 3D-Coat to list the target
    in File > Export To.  No extension.txt: measured on 3D-Coat 2026, it ignores
    it and hands back FBX.  Publishing the new name also retires the old one, so
    the export list never offers both.
    """
    folder = app_folder(root)
    os.makedirs(folder, exist_ok=True)
    marker = os.path.join(folder, "run.txt")
    if not os.path.isfile(marker):
        _write(marker, "")
    for note in retire_legacy_app_folders(root):
        _log_shared(note)
    return folder


def import_txt(root):
    """The job file.  It is polled in the root only, never in the app folder."""
    return os.path.join(root, "import.txt")


def shared_log_path():
    """The log both sides of the bridge write to (the 3D-Coat user folder), so a
    scale mismatch or a silent failure can be diagnosed in one place.

    The same folder the 3D-Coat half picks for itself, so the two never end up
    writing one log each on a machine whose Documents folder moved.
    """
    folders = coat_data_dirs()
    if folders:
        return os.path.join(folders[0], "CoatLink.log")
    return os.path.join(_documents_bases()[0], "3DCoat", "CoatLink.log")


def signal_files(roots):
    """Where a returned model is announced, in every root.

    The app folder signal is ours by definition; the root one is an
    announcement that has to point into an app folder to be accepted.  A
    pre-rename folder is watched as well: a return 3D-Coat announced before the
    rename still counts, and the model it names is still on disk.
    """
    files = []
    for root in roots:
        for name in app_folder_names():
            folder = os.path.join(root, name)
            files.append(os.path.join(folder, "export.txt"))
            files.extend(sorted(glob.glob(os.path.join(glob.escape(folder), "*.ready"))))
        files.append(os.path.join(root, "export.txt"))
    return files


#: 3D-Coat parks an imported file under a parent node named after it (bridge.obj
#: -> "bridge"), which Blender has no equivalent of.  import.txt can run a python
#: file after the import (documented for 3D-Coat 2025.12+ as "[pythonfile ...]"),
#: so the job carries this script along: it moves the imported objects up to the
#: sculpt root and drops the empty parent, and the tree ends up like Blender's.
#: Kept as a real file next to this module so it can be read, compiled and tested.
AFTER_IMPORT_NAME = "CoatLink_AfterImport.py"
AFTER_IMPORT_SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "after_import.py")


def after_import_path(root):
    """Where the after-import script goes: next to the job file, in the root."""
    return os.path.join(root, AFTER_IMPORT_NAME)


def after_import_marker(root):
    """Where the helper says it started: beside itself, in the exchange root.

    The helper writes this before it touches anything, so it works even when the
    shared log cannot be reached from inside 3D-Coat - and its *absence* is not proof
    the step never ran, only a dated one from this trip is proof that it did.  See
    after_import_markers() for every note a trip can leave.
    """
    return after_import_path(root) + ".ran"


def import_shim_path(root):
    """The job's own import.py: the file 3D-Coat runs when it finds it there."""
    return os.path.join(root, after_import.IMPORT_SHIM_NAME)


def import_shim_marker(root):
    """Where that file says it started: beside itself, like the helper's own note."""
    return import_shim_path(root) + ".ran"


def after_import_markers(root):
    """Every note that says the after-import step started, in one list.

    Two files can leave one: the helper itself, and the job's ``import.py`` - which is
    the file 3D-Coat actually runs, and on some builds the only one that gets a chance
    to.  A note proves the step started, never that it worked.
    """
    return [after_import_marker(root), import_shim_marker(root)]


def _after_import_source(voxelize, stem):
    """Bake the batch stem and voxel request into this job's callback."""
    try:
        with open(AFTER_IMPORT_SOURCE, "r", encoding="utf-8") as handle:
            script = handle.read()
    except OSError:
        return ""
    if voxelize:
        marker = "VOXELIZE = False"
        if marker in script:
            script = script.replace(marker, "VOXELIZE = True", 1)
    if stem != "bridge":
        script = script.replace('MODEL_STEM = "bridge"', "MODEL_STEM = " + repr(stem), 1)
    return script


def _remove_written_script(path, contents):
    """Remove only our own script if a publisher lost the race for import.txt."""
    try:
        version = receipts.fingerprint(path)
        with open(path, "rb") as stream:
            ours = stream.read() == contents.encode("utf-8")
        if ours:
            receipts.consume(path, version)
    except OSError:
        pass


def write_import_txt(root, load_path, return_path, mode, skip_dialogs=True):
    """Claim the shared script first and publish the model location last."""
    target, shim = import_txt(root), import_shim_path(root)
    if os.path.lexists(target) or os.path.lexists(shim):
        return ""
    lines = [_slash(load_path), _slash(return_path), "[%s]" % mode]
    if skip_dialogs:
        lines.extend(("[SkipImport]", "[SkipExport]"))
    stem = os.path.splitext(os.path.basename(load_path))[0]
    helper = after_import_path(root)
    contents = _after_import_source(mode == "vox", stem)
    if not contents:
        raise RuntimeError("Cannot prepare the CoatLink import helper")
    lines.append("[pythonfile %s]" % _slash(helper))
    batch = receipts.parse_model(load_path)[1]
    script = after_import.import_shim_source(helper, import_shim_marker(root), batch)
    if not receipts.write(shim, script, exclusive=True):
        return ""
    published = prepared = False
    try:
        receipts.write(helper, contents)
        prepared = True
        published = receipts.write(target, "\n".join(lines) + "\n", exclusive=True)
        return target if published else ""
    finally:
        if not published:
            _remove_written_script(shim, script)
            if prepared:
                _remove_written_script(helper, contents)


def _restore_paused(root, moved, occupied):
    """Restore the script first, without overwriting a job from another application."""
    # A third party may have arrived in a slot that used to be empty.
    for path in (import_txt(root), import_shim_path(root), after_import_path(root)):
        if os.path.lexists(path) and (path not in occupied or any(path == p for p, _ in moved)):
            return
    for original, saved in reversed(moved):
        try:
            if os.name == "nt":
                os.rename(saved, original)  # refuses to replace an existing file
            else:
                os.link(saved, original)
                os.remove(saved)
        except OSError as exc:
            _log_shared("Earlier job retained in %s: %s" % (os.path.dirname(saved), exc))
            return


def dispatch(root, take_over=False, check=None):
    """Promote one verified send. An occupied AppLink slot requires explicit takeover."""
    folder = app_folder(root)
    if not receipts.pending(folder):
        return ""
    target, shim = import_txt(root), import_shim_path(root)
    with receipts.lock(folder, "publish"):
        pending = receipts.pending(folder)
        if not pending:
            return ""
        path = pending[0]
        occupied = [item for item in (target, shim) if os.path.lexists(item)]
        if occupied and not take_over:
            return ""
        job = receipts.read_job(path)
        if (not job or not os.path.isfile(path) or not is_our_folder(path, [root])
                or not isinstance(job.get("mode"), str) or not isinstance(job.get("skip"), bool)):
            raise RuntimeError("Incomplete queued model. Check the exchange folder.")
        if receipts.received(path, "3dcoat", job["version"]):
            # The host already consumed it, but the previous publish was interrupted.
            receipts.discard(path + ".pending")
            return ""
        valid = (check or receipts.matches)(path, job["version"])
        if valid is None:
            return ""  # background verification in progress
        if not valid:
            raise RuntimeError("Queued model changed. Check its .pending file before retrying.")
        back = receipts.model(folder, "back", job["id"])
        moved, backup, published = [], "", False
        try:
            if occupied:
                if os.path.lexists(after_import_path(root)):
                    occupied.append(after_import_path(root))
                backup = os.path.join(folder, "paused-" + receipts.identifier())
                os.mkdir(backup)
                for existing in occupied:
                    if not os.path.isfile(existing) or os.path.islink(existing):
                        raise RuntimeError("Cannot pause a redirected or invalid AppLink entry")
                    saved = os.path.join(backup, os.path.basename(existing))
                    os.rename(existing, saved)
                    moved.append((existing, saved))
                _log_shared("Paused earlier queue in " + backup)
            published = bool(write_import_txt(root, path, back, job["mode"], job["skip"]))
            if published:
                receipts.discard(path + ".pending")
                return path
            return ""
        finally:
            if not published and moved:
                _restore_paused(root, moved, occupied)
            if backup and not published:
                try:
                    os.rmdir(backup)
                except OSError:
                    pass


def read_text_file(path):
    """The text of a file another program wrote, whatever it wrote it in.

    3D-Coat writes its side of the protocol itself, and on Windows that can mean UTF-8,
    the machine's own code page (a user folder with an accent in it), or UTF-16 with or
    without a byte-order mark.  Reading all three as UTF-8 does not raise - it produces
    mojibake that then looks like a file name that does not exist, so the encoding is
    worked out from the bytes instead of assumed.
    """
    try:
        with open(path, "rb") as handle:
            blob = handle.read()
    except OSError:
        return ""
    if blob.startswith(b"\xef\xbb\xbf"):           # UTF-8 with a byte-order mark
        return blob.decode("utf-8-sig", "replace")
    if blob.startswith(b"\xff\xfe") or blob.startswith(b"\xfe\xff"):
        return blob.decode("utf-16", "replace")
    if b"\x00" in blob[:64]:
        # UTF-16 with the mark left off: which half the NULs sit in says the byte order
        order = "utf-16-le" if blob[1:2] == b"\x00" else "utf-16-be"
        return blob.decode(order, "replace")
    try:
        return blob.decode("utf-8")
    except UnicodeDecodeError:
        pass
    # A path written in the code page the machine runs in.  "mbcs" is that code page, but
    # on a machine set to UTF-8 worldwide it is UTF-8 again, so the common Western page is
    # tried on its own and latin-1 - which maps every byte - is the last net.
    for codec in ("mbcs", "cp1252"):
        try:
            return blob.decode(codec)
        except (LookupError, UnicodeDecodeError):
            continue
    return blob.decode("latin-1", "replace")


def read_export_paths(path):
    """Model paths listed in an export.txt (one per line and/or ';' separated)."""
    raw = read_text_file(path)
    out = []
    for chunk in raw.replace("\r", "\n").replace(";", "\n").split("\n"):
        chunk = chunk.strip().strip('"')
        if not chunk or chunk.startswith("["):
            continue
        out.append(os.path.normpath(chunk))
    return out


def coat_state():
    """What the 3D-Coat side last wrote about itself (scene scale, units, the
    swap-Y/Z option) - it keeps this in its own state file, which we only read.

    Both applications run on the same machine, so this is how the Blender side
    learns 3D-Coat's settings without asking the user: the 3D-Coat side refreshes
    it on every action.

    The newest file wins.  A machine can end up with more than one 3D-Coat data folder
    (an older install beside the current one), each with its own state file, and taking
    the first one found read settings the running 3D-Coat had long replaced - units and
    scene scale among them, which is how a model arrives 100x out with nothing to explain
    it.  The half that is running refreshes its file on every action, so the freshest
    file is the one to believe.
    """
    best = {}
    newest = None
    for folder in coat_data_dirs():
        path = os.path.join(folder, "CoatLink.json")
        if not os.path.isfile(path):
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        if newest is not None and mtime <= newest:
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        state = data.get("coat") if isinstance(data, dict) else None
        if isinstance(state, dict) and state:
            best = state
            newest = mtime
    return best


def find_coat_executable():
    """Where 3D-Coat's executable is, on any machine.

    The uninstall entries come first because they know about an install that is
    not under Program Files at all (a folder of your own, another drive), then
    the Program Files folders this system spells, then every drive.
    """
    if platform.system() == "Darwin":
        bundles = []
        for root in ("/Applications", os.path.expanduser("~/Applications")):
            for prefix in ("3DCoat", "3D-Coat"):
                for pattern in (prefix + "*.app", prefix + "*/" + prefix + "*.app"):
                    bundles.extend(glob.glob(os.path.join(root, pattern)))
        return max((p for p in bundles if os.path.isdir(p)), default="")
    roots = list(registered_install_dirs())
    for name in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        value = os.environ.get(name)
        if value:
            roots.append(value)
    for letter in "abcdefghijklmnopqrstuvwxyz":
        for folder in ("Program Files", "Program Files (x86)"):
            roots.append("%s:\\%s" % (letter, folder))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        roots.append(os.path.join(local, "Programs"))
        roots.append(local)
    found = []
    for root in dict.fromkeys(roots):
        if not root or not os.path.isdir(root):
            continue
        found += glob.glob(os.path.join(root, "3DCoat*", _COAT_EXE))
        found += glob.glob(os.path.join(root, "3D-Coat*", _COAT_EXE))
    return sorted(found)[-1] if found else ""


def registered_install_dirs():
    """3D-Coat folders Windows records, wherever they were installed."""
    if platform.system() != "Windows":
        return []
    try:
        import winreg
    except ImportError:
        return []
    keys = ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"))
    found = []
    for hive, subkey in keys:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                names = [winreg.EnumKey(key, index) for index in range(winreg.QueryInfoKey(key)[0])]
        except OSError:
            continue
        for name in names:
            entry = os.path.join(subkey, name)
            values = {}
            for value_name in ("DisplayName", "InstallLocation", "DisplayIcon", "UninstallString"):
                try:
                    with winreg.OpenKey(hive, entry) as key:
                        values[value_name] = str(winreg.QueryValueEx(key, value_name)[0])
                except OSError:
                    continue
            label = ("%s %s" % (name, values.get("DisplayName", ""))).lower()
            if "3d-coat" not in label and "3dcoat" not in label:
                continue
            for value_name in ("InstallLocation", "DisplayIcon", "UninstallString"):
                text = values.get(value_name, "").strip()
                if not text:
                    continue
                if text.startswith('"'):
                    text = text[1:].split('"')[0]
                else:
                    text = text.split(",")[0].strip()
                text = os.path.expandvars(text)
                folder = text if os.path.isdir(text) else os.path.dirname(text)
                if folder:
                    found.append(folder)
    return found


def coat_processes():
    """Process IDs, an empty set when closed, or None if the query failed."""
    try:
        if platform.system() == "Darwin":
            proc = subprocess.run(["pgrep", "-i", "3d-?coat"], capture_output=True, timeout=2)
            if proc.returncode not in (0, 1):
                return None
            return {int(line) for line in proc.stdout.splitlines() if line.isdigit()}
        if platform.system() != "Windows":
            return None
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq %s" % _COAT_EXE, "/FO", "CSV", "/NH"],
            capture_output=True, timeout=10, creationflags=flags,
        )
        if proc.returncode:
            return None
        # Only the ASCII executable and PID matter. Other columns use a local code page.
        result = set()
        for line in proc.stdout.splitlines():
            fields = line.strip(b'"').split(b'","', 2)
            if len(fields) >= 2 and fields[0].lower() == _COAT_EXE.lower().encode("ascii"):
                result.add(int(fields[1]))
        return result
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def is_coat_running():
    processes = coat_processes()
    return bool(processes) if processes is not None else None


def _slash(path):
    # The spec asks for '/' separators; 3D-Coat accepts them on every platform.
    return os.path.abspath(path).replace("\\", "/")


def _write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
