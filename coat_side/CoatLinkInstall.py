# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - a small, predictable Blender <-> 3D-Coat model bridge.

"""Install (or remove) the 3D-Coat half of CoatLink.

It installs it the way a ``.3dcpack`` does: as an extension, into
``<scripts>/cExtensions/CoatLink``, with the name added to
``<scripts>/cExtensions/startup.txt``.  The two ``ExtraMenuItems`` XML files are
*not* installed - they carry absolute ``script:`` paths, so a package cannot hold
them - and are written by the extension itself the first time 3D-Coat starts it
(``coat_side/CoatLinkMenu.py``), which also moves an install of an older build out
of the way.

Three ways in, one implementation:

* from an unzipped release or a checkout, by double-clicking ``install.cmd``
  (Windows) or running ``./install.sh`` / ``./install.ps1``
* straight from this file on 3D-Coat's own Python
* from inside 3D-Coat, if you prefer its console::

      exec(open(r"...\\CoatLinkInstall.py", encoding="utf-8").read())

Both folders are worked out on the spot - no path is baked into anything - and
nothing outside 3D-Coat's user folder is written: the tool buttons take 3D-Coat's
default icon rather than installing one into the program folder.
"""

import argparse
import json
import os
import string
import tempfile
import uuid
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

#: the folder our scripts live in, under 3D-Coat's Scripts folder
APP_DIRNAME = "CoatLink"

#: what we install - the whole 3D-Coat half, entry point included, because a
#: .3dcpack would carry exactly these files into Scripts/cExtensions/CoatLink
SCRIPT_FILES = (
    "CoatLink.py",
    "CoatLinkLib.py",
    "CoatLinkMenu.py",
    "CoatLinkReceipts.py",
    "CoatLinkNodes.py",
    "CoatLinkScopedExport.py",
    "CoatLink_Send.py",
    "CoatLink_Pull.py",
    "CoatLink_Setup.py",
)

ICON_FILES = (
    "CoatLink.png",
    "CoatLink_Send.png",
    "CoatLink_Pull.png",
    "CoatLink_Setup.png",
)

MENU_FILES = ("CoatLink.xml", "CoatLinkTools.xml")

#: layouts this project used before; removed on sight so an upgrade cannot leave
#: a second copy of the bridge behind
STALE_FILES = (
    "CoatLink.py",
    "CoatLinkQt.py",
    "CoatLinkDialog.py",
)

#: what a release from before the rename installed (`CoatBridge`): a whole second copy of
#: the scripts, the two XML files that make its buttons, and its icons.  The scripts folder
#: is moved aside (never deleted); the XML and the icons go, because they would keep drawing
#: buttons that point at scripts which are no longer there.
LEGACY_APP_DIRNAME = "CoatBridge"
LEGACY_MENU_FILES = ("CoatBridge.xml", "CoatBridgeTools.xml")
LEGACY_ICON_FILES = (
    "CoatBridge.png",
    "CoatBridge_Send.png",
    "CoatBridge_Pull.png",
    "CoatBridge_Setup.png",
)

TOOLS_TEMPLATE = "tools/CoatLinkTools.xml.in"
PLACEHOLDER = "__SCRIPT_DIR__"

MENU_XML = """<ClassArray.ExtraMenuItem>
\t<ExtraMenuItem>
\t\t<MenuPath>Scripts</MenuPath>
\t\t<MenuItem>CoatLink</MenuItem>
\t\t<inRoom></inRoom>
\t\t<inSection></inSection>
\t\t<Command>script:{script_dir}/CoatLink_Setup.py</Command>
\t</ExtraMenuItem>
</ClassArray.ExtraMenuItem>
"""


def windows_path(path):
    """3D-Coat's XML wants forward slashes, whatever the shell gave us."""
    return str(path).replace("\\", "/")


def user_prefs():
    """3D-Coat's user folder (``<Documents>/3DCoat/UserPrefs``).

    ``COATLINK_PREFS`` overrides it, which is how the tests point somewhere safe.
    The folder under Documents is the one 3D-Coat is really using - it is named
    after the version on recent builds (``3DCoat2025``, ``3DCoat2026``) - so it is
    looked up rather than assumed.
    """
    override = os.environ.get("COATLINK_PREFS")
    if override:
        return Path(override)
    data = coat_data_dir()
    if data is not None:
        return data / "UserPrefs"
    return documents_dir() / "3DCoat" / "UserPrefs"


def coat_data_dirs(base):
    """3D-Coat's user data folders directly below one Documents folder.

    The folder is named after the version on recent builds (``3DCoat2025``,
    ``3DCoat2026``) and carried a hyphen in the 4.x line (``3D-CoatV48``), so the
    name is matched, never assumed.  Only folders that really hold 3D-Coat's data
    count - see ``documents_dir``.
    """
    found = []
    try:
        names = os.listdir(base)
    except OSError:
        return found
    for name in names:
        lower = name.lower()
        if not (lower.startswith("3dcoat") or lower.startswith("3d-coat")):
            continue
        folder = Path(base) / name
        if (folder / "UserPrefs").is_dir() or (folder / "Scripts").is_dir():
            found.append(folder)
    return found


def coat_data_dir():
    """The 3D-Coat user data folder, or None when there is none yet."""
    folders = coat_data_dirs(documents_dir())
    if not folders:
        return None
    return sorted(folders, key=lambda path: path.name.lower())[-1]


def _registry_value(hive, subkey, name):
    """One registry value, or None - on any Windows, in any locale."""
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(hive, subkey) as key:
            value = winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None
    return None if value is None else str(value)


def _registry_subkeys(hive, subkey):
    """The names of the entries under one registry key, or []."""
    if os.name != "nt":
        return []
    try:
        import winreg
    except ImportError:
        return []
    try:
        with winreg.OpenKey(hive, subkey) as key:
            return [winreg.EnumKey(key, index) for index in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def shell_documents():
    """Windows' own idea of Documents, or None.

    Worth asking, because ``~/Documents`` is only a guess: redirect Documents to
    OneDrive and 3D-Coat keeps its data - and its bundled Python - somewhere else
    entirely.
    """
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    for subkey in (r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
                   r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"):
        raw = _registry_value(winreg.HKEY_CURRENT_USER, subkey, "Personal")
        if raw:
            return Path(os.path.expandvars(raw))
    return None


def documents_dir():
    """Where 3D-Coat keeps its data.

    What Windows says first, then ``~/Documents``, then the OneDrive spellings of
    both - but a candidate that really holds 3D-Coat's user data wins over that
    order, so a redirected machine is followed rather than missed.

    Only a folder that looks like 3D-Coat's own counts (it has ``UserPrefs`` or
    ``Scripts`` inside).  A bare ``3DCoat`` folder is something else: the bridge
    writes its own log into one, and letting that hoist a candidate to the front
    would send the next upgrade to a folder 3D-Coat never reads.
    """
    if os.environ.get("COATLINK_DOCS"):
        return Path(os.environ["COATLINK_DOCS"])
    home = Path(os.path.expanduser("~"))
    candidates = []
    shell = shell_documents()
    if shell:
        candidates.append(shell)
    if sys.platform == "darwin":
        candidates.append(home)
    candidates.append(home / "Documents")
    for var in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer"):
        base = os.environ.get(var)
        if base:
            candidates += [Path(base) / "Documents", Path(base)]
    for candidate in candidates:
        if coat_data_dirs(candidate):
            return candidate
    return candidates[0]


def _folder_from_registry_value(value):
    """The folder a registry path value points at, or None.

    ``InstallLocation`` is already a folder; ``DisplayIcon`` is usually
    ``"C:\\Program Files\\3DCoat-2025\\display.ico"`` (sometimes with ``,0``) and
    ``UninstallString`` is the uninstaller - the parent folder is what the icons
    need, and the caller drops anything that does not turn out to be an install.
    """
    if not value:
        return None
    text = str(value).strip()
    if text.startswith('"'):
        text = text[1:].split('"')[0]
    else:
        text = text.split(",")[0].strip()
    path = Path(os.path.expandvars(text))
    return path.parent if path.suffix else path


def registry_program_dirs():
    """3D-Coat folders Windows knows about, wherever they were installed.

    A folder 3D-Coat's installer creates is often not under ``Program Files`` at
    all, and the uninstall entries are the only place that says where it went.
    """
    if os.name != "nt":
        return []
    try:
        import winreg
    except ImportError:
        return []
    hives = (winreg.HKEY_LOCAL_MACHINE,
             winreg.HKEY_LOCAL_MACHINE,
             winreg.HKEY_CURRENT_USER)
    subkeys = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
               r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
               r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")
    found = []
    for hive, subkey in zip(hives, subkeys):
        for entry in _registry_subkeys(hive, subkey):
            lowered = entry.lower()
            if "3dcoat" not in lowered and "3d-coat" not in lowered:
                continue
            for name in ("InstallLocation", "DisplayIcon", "UninstallString"):
                folder = _folder_from_registry_value(
                    _registry_value(hive, "%s\\%s" % (subkey, entry), name))
                if folder is not None:
                    found.append(folder)
    return found


def environment_program_roots():
    """The Program Files folders as this system spells them.

    Reading the environment covers installs on a drive or in a folder that
    ``C:\\Program Files`` does not describe.
    """
    roots = []
    for var in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        value = os.environ.get(var)
        if value:
            roots.append(Path(value))
    return roots


def drive_program_roots():
    """``3DCoat*`` under Program Files on every drive, in both path spellings.

    Both on purpose: this installer normally runs on 3D-Coat's own Python (a
    Windows program, where ``/d/...`` is not a path) but an MSYS Python sees only
    the POSIX form.  A drive letter that does not exist costs one failed
    ``is_dir``.
    """
    roots = []
    for prefix in ("%s:/", "/%s/"):
        for letter in string.ascii_lowercase:
            root = Path(prefix % letter)
            try:
                if not root.is_dir():
                    continue
                for folder in ("Program Files", "Program Files (x86)"):
                    roots += sorted(root.glob("%s/3DCoat*" % folder))
                    roots += sorted(root.glob("%s/3D-Coat*" % folder))
            except OSError:
                # A drive Windows lists but will not answer for - a cloud drive, a card
                # reader with no card in it - raises out of the stat() behind glob():
                # measured on a machine with BaiduCloud's P: mapped, WinError 50 (the
                # request is not supported) out of Path.glob.  Skipping it is right:
                # a folder that cannot be read cannot hold the program folder either.
                continue
    return roots


def user_program_roots():
    """Per-user 3D-Coat installs - a per-user install lands in AppData."""
    home = Path(os.path.expanduser("~"))
    roots = []
    for pattern in ("AppData/Local/Programs/3DCoat*",
                    "AppData/Local/Programs/3D-Coat*",
                    "AppData/Local/3DCoat*"):
        roots += sorted(home.glob(pattern))
    return roots


def program_dir():
    """3D-Coat's program folder, for the button icons - best effort.

    Inside 3D-Coat the ``coat`` module is loaded from
    ``<install>/UserPrefs/PythonAPI``, which names the folder exactly; outside it
    the machine is asked: the uninstall entries first (they know about any install
    location), then the Program Files folders this system spells, then every
    drive, then per-user installs.  Icons are a nicety: a missing one costs a
    default icon on a tool button, never a broken button.
    """
    for name in ("coat", "CMD"):
        module = sys.modules.get(name)
        source = getattr(module, "__file__", None) if module else None
        if source:
            install = Path(source).resolve().parents[3]
            if (install / "data").is_dir():
                return install
    override = os.environ.get("COATLINK_COAT_DIR")
    if override:
        return Path(override)
    candidates = list(registry_program_dirs())
    candidates += environment_program_roots()
    candidates += drive_program_roots()
    candidates += user_program_roots()
    found = [candidate for candidate in candidates if (candidate / "data").is_dir()]
    if not found:
        return None
    # newest wins: a machine can hold 3DCoat-2025 and 3DCoat-2026 side by side, and
    # the icons belong beside the one being used (a plain first-match picks 2025)
    return sorted(found, key=lambda path: (path.name.lower(), str(path).lower()))[-1]


def read_payload():
    """The files to install, read from beside this module.

    The single-file build replaces this with an embedded copy of the same files.
    """
    scripts = {}
    for name in SCRIPT_FILES:
        scripts[name] = (HERE / name).read_bytes()
    icons = {}
    for name in ICON_FILES:
        icons[name] = (HERE / "icon" / name).read_bytes()
    template = (HERE / TOOLS_TEMPLATE).read_text(encoding="utf-8")
    return {"scripts": scripts, "icons": icons, "tools_xml": template}


class Report(object):
    def __init__(self):
        self.written = []
        self.removed = []
        self.skipped = []
        self.notes = []
        self.verified = True

    def line(self, text):
        self.notes.append(text)


BLENDER_FILES = (
    "__init__.py", "after_import.py", "applink.py", "bridge.py", "geometry.py",
    "inbox.py", "receipts.py", "transfer.py", "ui.py", "watcher.py",
)
OWNED_MENU = MENU_FILES + ("CoatBridge.xml", "CoatBridgeTools.xml", "CoatLink_Old.xml")


def startup_path(scripts_dir):
    return Path(scripts_dir) / "cExtensions" / "startup.txt"


def extension_dir(scripts_dir):
    return Path(scripts_dir) / "cExtensions" / APP_DIRNAME


def _startup_changes(scripts_dir, remove):
    path = startup_path(scripts_dir)
    if remove and not path.exists():
        return {}
    original = path.read_bytes() if path.exists() else b""
    body = original.decode("utf-8-sig")
    ending = "\r\n" if "\r\n" in body else "\n"
    lines = body.splitlines(keepends=True)
    ours = [i for i, line in enumerate(lines) if line.strip().casefold() == APP_DIRNAME.casefold()]
    kept = [line for i, line in enumerate(lines) if i not in ours or (not remove and i == ours[0])]
    if not remove and not ours:
        if kept and not kept[-1].endswith(("\r", "\n")):
            kept.append(ending)
        kept.append(APP_DIRNAME + ending)
    changed = "".join(kept).encode("utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8")
    if changed == original:
        return {}
    plan = {}
    backup = path.with_name(path.name + ".bak")
    if not remove and path.exists() and not backup.exists():
        plan[backup] = original
    plan[path] = changed
    return plan


def _atomic(path, content):
    if content is None:
        if path.exists():
            path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".coatlink-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
        if path.exists():
            os.chmod(temporary, path.stat().st_mode & 0o777)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _check_target(path, base):
    # Resolve inside the selected install root. Never follow redirected extension
    # folders, junctions or individual scripts into another add-on or a checkout.
    if path.is_symlink() or path.resolve() != base.resolve() / path.relative_to(base):
        raise OSError("Redirected destination: %s" % path)
    if path.exists() and not path.is_file():
        raise OSError("Expected a regular file: %s" % path)


def _files(plan, source, target, names, remove):
    if target.resolve() == source.resolve():
        raise OSError("The install destination is the source checkout")
    for name in names:
        data = None
        if not remove:
            data = (source / name).read_bytes()
            compile(data, name, "exec")
        plan[target / name] = data
    cache = target / "__pycache__"
    if cache.is_dir():
        stems = {Path(name).stem for name in names}
        for path in cache.glob("*.pyc"):
            if path.name.split(".", 1)[0] in stems:
                plan[path] = None


def apply(scripts=None, addons=None, remove=False, report=None):
    """Preflight both halves before the first write. Restore earlier files on failure."""
    report = report or Report()
    plan, original, applied, created = {}, {}, [], set()
    roots, targets = [], []
    try:
        if addons is not None:
            addons = Path(addons).absolute()
            roots.append(addons)
            target = addons / "coatlink"
            targets.append(target)
            _files(plan, HERE.parent / "coatlink", target, BLENDER_FILES, remove)
        if scripts is not None:
            scripts = Path(scripts).absolute()
            if not scripts.is_dir():
                raise OSError("3D-Coat Scripts folder missing: %s" % scripts)
            roots.append(scripts)
            target = extension_dir(scripts)
            targets.append(target)
            _files(plan, HERE, target, SCRIPT_FILES, remove)
            _check_target(startup_path(scripts), scripts)
            plan.update(_startup_changes(scripts, remove))
            if remove:
                for name in OWNED_MENU:
                    plan[scripts / "ExtraMenuItems" / name] = None
        for path in plan:
            base = next(root for root in roots if root in path.parents)
            _check_target(path, base)
            original[path] = path.read_bytes() if path.exists() else None
        for path, data in plan.items():
            if data == original[path]:
                continue
            if (path.read_bytes() if path.exists() else None) != original[path]:
                raise OSError("File changed during setup: %s" % path)
            for folder in path.parents:
                if folder.exists():
                    break
                created.add(folder)
            applied.append(path)
            _atomic(path, data)
            if (path.read_bytes() if path.exists() else None) != data:
                raise OSError("Read-back mismatch: %s" % path)
            (report.written if data is not None else report.removed).append(path)
        if scripts is not None:
            startup = startup_path(scripts)
            lines = startup.read_text("utf-8-sig").splitlines() if startup.exists() else []
            count = sum(line.strip().casefold() == APP_DIRNAME.casefold() for line in lines)
            if count != (0 if remove else 1):
                raise OSError("Could not verify startup registration")
        if addons is not None and not remove:
            legacy = addons / "coat_bridge"
            if legacy.is_dir():
                if legacy.resolve() != addons.resolve() / legacy.name:
                    raise OSError("Cannot move redirected legacy installation")
                aside = addons.parent / ("coat_bridge.removed-" + uuid.uuid4().hex)
                legacy.rename(aside)
                report.line("moved the older coat_bridge build aside to %s" % aside)
        for target in targets:
            report.line(("Removed owned files in " if remove else "Installed in ") + str(target))
            if remove:
                created.update((target, target / "__pycache__"))
    except (OSError, ValueError, SyntaxError, UnicodeError) as exc:
        report.verified = False
        report.skipped.append(("setup", str(exc)))
        report.written.clear()
        report.removed.clear()
        for path in reversed(applied):
            try:
                if (path.read_bytes() if path.exists() else None) != original[path]:
                    _atomic(path, original[path])
            except OSError as error:
                report.skipped.append(("rollback " + str(path), str(error)))
    for folder in sorted(created, key=lambda p: len(p.parts), reverse=True):
        try:
            folder.rmdir()  # Leave every user file and non-empty directory intact.
        except OSError:
            pass
    return report


def install(scripts_dir, program=None, report=None):
    return apply(scripts=scripts_dir, report=report)


def uninstall(scripts_dir, program=None, report=None):
    return apply(scripts=scripts_dir, remove=True, report=report)


def describe(report):
    for path in report.removed:
        print("removed %s" % path)
    for path in report.written:
        print("wrote   %s" % path)
    for name, why in report.skipped:
        print("skipped %s (%s)" % (name, why))
    for note in report.notes:
        print("note    %s" % note)
    print("ok" if report.verified else "INCOMPLETE")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Install or remove CoatLink.")
    parser.add_argument("--scripts", help="3D-Coat Scripts folder (auto-detected by default)")
    parser.add_argument("--coat", help="legacy program directory argument, no icons are written")
    parser.add_argument("--addons", help="include Blender at this addons folder")
    parser.add_argument("--blender-only", action="store_true")
    parser.add_argument("--uninstall", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if args.blender_only and not args.addons:
        parser.error("--blender-only requires --addons")
    scripts = None
    if not args.blender_only:
        scripts = Path(args.scripts) if args.scripts else user_prefs() / "Scripts"
    report = apply(scripts=scripts, addons=args.addons, remove=args.uninstall)
    if not report.verified or not args.quiet:
        describe(report)
        if report.verified:
            if args.uninstall:
                print("CoatLink removed. Restart the affected applications.")
            else:
                if args.addons:
                    print("Enable CoatLink in Blender Preferences > Add-ons.")
                if scripts is not None:
                    print("Restart 3D-Coat, then look for Scripts > CoatLink.")
    return 0 if report.verified else 1


if __name__ == "__main__":
    sys.exit(main())
