# The installation doors, installing by hand, and explicit paths

The 3D-Coat half is installed by 3D-Coat itself, from its own package format; the Blender half is
installed by Blender.  Both also have a command-line door, for when that is easier:

| Door | What the user does | Needs |
| --- | --- | --- |
| `CoatLink-<version>.3dcpack` | **Scripts > Install Extension** in 3D-Coat, then tick **CoatLink** once under **Windows > Panels > Extensions** and restart | 3D-Coat alone: nothing to unzip, no shell, no elevation |
| `install.cmd` | double-clicks it, in a checkout or GitHub's source archive | Windows |
| `install.sh` / `install.ps1` | runs it in a shell (PowerShell does both halves) | bash, or Windows PowerShell |

**Why the pack needs that one tick:** a pack installs files relative to 3D-Coat's user folder, but
every `ExtraMenuItems` XML needs an **absolute** script path - `%USERPROFILE%\…`, `~/…` and even
`Scripts/…` relative to the user folder all fail in a live 3D-Coat - and a pack cannot register an
extension either: a `cExtension` folder that is not listed in `cExtensions/startup.txt` is not
loaded, and a pack can only replace that file, never add a line to it.  So the extension writes
the tool-button XML at startup and registers the Scripts menu entry with the running host.
The tick in the Extensions panel enables that startup code.  Every door ends in the same folder, so switching
between them changes nothing.

The rest of this page is for the case where you would rather place the files yourself, or where
automatic detection needs help.

## The five destinations

`<ver>` is your Blender version folder, and `<Documents>` is Windows' own Documents folder - not
always `%USERPROFILE%\Documents`: redirect Documents to OneDrive and 3D-Coat (data, and the Python
it ships) moves with it.

| What | From | To |
| --- | --- | --- |
| Blender add-on | `coatlink\` (10 `.py` files) | `%APPDATA%\Blender Foundation\Blender\<ver>\scripts\addons\coatlink\` |
| 3D-Coat extension | `coat_side\CoatLink.py`, `CoatLinkLib.py`, `CoatLinkMenu.py`, `CoatLinkReceipts.py`, `CoatLinkNodes.py`, `CoatLinkScopedExport.py` and the three entry scripts (9 files - exactly what `SCRIPT_FILES` lists, and what the `.3dcpack` carries) | `<Documents>\3DCoat\UserPrefs\Scripts\cExtensions\CoatLink\` |
| The startup line | - | `…\Scripts\cExtensions\startup.txt`, one added line: `CoatLink` (a copy of the original is kept as `startup.txt.bak`) |
| Menu entry and tool buttons | - | the entry is inserted into 3D-Coat's own menu list; `…\Scripts\ExtraMenuItems\CoatLinkTools.xml` (tool buttons), written by the extension itself on its first start: the `Command` entries carry absolute paths, so they cannot be shipped |

An earlier build called everything `CoatBridge` / `coat_bridge`: the add-on folder, the 3D-Coat
scripts folder (now `Scripts\cExtensions\CoatLink`), the exchange folder (now `<exchange>\CoatLinkBridge`), the
shared log and state file (now `CoatLink.log` / `CoatLink.json`) and the tool and menu ids (now
`CoatLink_*`).  Both installers clear the old name away: `install.sh` / `install.ps1` move the
old `coat_bridge` add-on folder to `<scripts>\coat_bridge.removed-<id>`, and the 3D-Coat
extension moves `Scripts\CoatBridge` to `Scripts\CoatBridge.removed` on startup and removes the old
`CoatBridge.xml` / `CoatBridgeTools.xml` — that deletion is what takes the old tool buttons
away.  Installing the add-on by hand from the zip instead?  Delete the `coat_bridge` folder
yourself, so Blender's list shows one CoatLink and not two.

Then start Blender, enable **CoatLink** and press **Detect**.

The extension writes its own tool-button file and menu entry on its first start, so there is
no XML to write by hand.

## Explicit paths

When detection is not enough:

* PowerShell: `-BlenderAddons`, `-CoatScripts`, plus `-BlenderOnly` / `-CoatOnly` for one half
* bash: the same two in that order, plus `--blender-only` / `--coat-only`, or
  `BLENDER_ADDON_DIR` and `COAT_SCRIPTS_DIR`
* Python: `--addons`, `--scripts`, `--blender-only`, `--uninstall`

A 3D-Coat program folder is still accepted from older command lines and is not used: nothing
is written there.

### When the folders are somewhere else

The shell installers compare Blender version numbers, so 5.10 takes precedence
over 5.9. A new profile with only a `config` directory can receive its first add-on.
For 3D-Coat the Python installer looks for a data folder with `UserPrefs` or `Scripts`.
Windows uses the system Documents folder and checks redirected locations such as OneDrive.
macOS checks the home folder and Documents. Versioned data directories such as
`3DCoat2026` are supported. To target a specific installation, supply its Scripts path.

A `python.exe` on `PATH` may be the Windows Store stub, which opens the Store and runs
nothing; the Windows command and PowerShell installers skip WindowsApps aliases.

If you use [3D-Coat's custom data folder](https://3dcoat.com/documentation/manual/getting-started/folders-structure/custom-documents-folder/),
set `COAT_FILES_PATH` to the absolute folder containing `UserPrefs` for 3D-Coat, Blender
and the installer. This also directs CoatLink's log and unit reports to that folder.
The shared AppLinks exchange still follows the system Documents folder on Windows
and the home directory on macOS. Check the exchange path in both applications with **Detect**.

You can also specify individual settings for setup.

* `COATLINK_DOCS` sets the Documents path on Windows.
* `COATLINK_PYTHON` selects a Python interpreter for setup.
* `COATLINK_PREFS` sets the installer’s UserPrefs directory explicitly.

## Uninstalling

`install.cmd --uninstall`, `.\install.ps1 -Uninstall`, `./install.sh --uninstall` or
`python coat_side/CoatLinkInstall.py --uninstall` (the one double-click downloader only
installs; use one of these to take it out again).

`install.sh` and `install.ps1` handle both halves unless told otherwise.  `install.cmd` and the
Python installer handle the 3D-Coat half; add `--addons <folder>` to include Blender.  Each
removes the scripts and menu files CoatLink installed and its line in `startup.txt`.  Panel
settings, models in the exchange folder and other files in the extension folder stay where they are.
If you customized the room buttons, uninstall saves the original bytes under
`ExtraMenuItems/CoatLinkTools.xml.bak` or a numbered backup when that name is taken.
In the 3D-Coat panel, **Setup > More options > Remove tool buttons** uses the same rule. To restore a layout after
reinstalling, check the script paths in the backup and copy it back to `CoatLinkTools.xml`
with 3D-Coat closed.
If setup fails, it exits with status 1 and attempts to restore its earlier writes.
A file edited by another application during setup stays as edited. The setup report
identifies any files it could not restore.
