
# <img src="docs/brand/coatlink.svg" width="56" alt=""> CoatLink

**Send meshes between Blender and 3D-Coat.** CoatLink tracks the source of each object.
If you edit a mesh while it is away, its return arrives as a separate copy for review.

<img src="docs/images/blender-menu.png" width="100%" alt="Blender's CoatLink menu showing two selected parts, one in-place update and one returned copy awaiting review">

In this Blender example a simulated return updated the bearing bracket. The bushing had
been edited after export, so **Review copies** selects its return and leaves the edit intact.
The manual scale shown is specific to this example. Leave **Export scale** at zero for automatic units.

- Both panels start with **Export** and **Import**. See the [menu guide](docs/menus.md) for the controls in each application.
- Each linked part carries its own units and axes, even when one return combines several sends.
- **Send to origin** shifts the exported copies as a group. **Remesh on send** is optional for sculpt modes.
- CoatLink transfers geometry. Baking, texture nodes and scene layout are outside its scope.

## Install

### Blender - no commands at all

1. Download **`CoatLink-<version>.zip`** from the [latest release](../../releases/latest).
2. In Blender: **Edit > Preferences > Add-ons > ▾ (top right) > Install from Disk…** and pick
   that zip (Blender 4.2 and newer).
3. Enable **CoatLink** in the add-on list, then press **Detect** in its menu.

*Upgrading from an older build?*  Everything used to be called `CoatBridge` / `coat_bridge`:
the add-on's folder, the 3D-Coat scripts folder, the exchange folder, the log, and the tool
and menu ids.  Both sides clean up after themselves — `install.sh` / `install.ps1` move
the old `coat_bridge` add-on folder out of Blender's way, and at startup the 3D-Coat
extension moves `Scripts\CoatBridge` to
`CoatBridge.removed` and deletes the old menu files — so the only
thing left to do is enable **CoatLink** once and press **Detect**.  Links between your
objects and the models they came from survive; the add-on's own settings go back to their
defaults.

### 3D-Coat - install it from inside 3D-Coat

Download **`CoatLink-<version>.3dcpack`** from the latest release, then in 3D-Coat open
**Scripts > Install Extension** and pick that file.  It is 3D-Coat's own package format: nothing
to unzip, no console, no path to edit - and no script Windows has to be persuaded to run.

3D-Coat then lists it under **Windows > Panels > Extensions**.  Tick **CoatLink** there once and
**restart** 3D-Coat.  (3D-Coat loads an extension by the name listed in its `cExtensions/startup.txt`
and only its own install can add that line, so the tick is needed exactly once.)

On that first start the extension puts its menu in place with **your** paths - the entries 3D-Coat
reads carry absolute paths, so they cannot travel inside the package - and it moves whatever an
older build left behind out of the way.  Look for **Scripts > CoatLink**, and for the three tool
buttons at the end of the Voxels and Paint tool lists.

Nothing is written outside 3D-Coat's user folder, and the tool buttons take 3D-Coat's default icon:
deliberate, because a button icon would mean writing into `C:\Program Files`.

### macOS installation from a checkout

Open Blender and 3D-Coat once to create their user folders, then run
`bash install.sh` in the checkout with Python 3 available. Enable CoatLink in
Blender Preferences, restart 3D-Coat, and press **Detect** in Blender.
Both sides look for `~/AppLinks/3D-Coat/Exchange` first.

### Windows installation from a checkout

Run `./install.sh` in Git Bash or `.\install.ps1` in PowerShell to install both halves.
`install.cmd` installs the 3D-Coat extension by default. The installer follows the system
Documents folder, including redirected locations such as OneDrive.

If Windows refuses to run scripts, start the PowerShell one explicitly - normal and safe for a
script you just downloaded and read:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1
```

**Every door ends in the same place** (`coat_side/CoatLinkInstall.py`) - which is also where the
`.3dcpack` puts it.  A test installs with each door into a throwaway tree and compares the results
file by file, so they cannot drift apart.

Then **restart 3D-Coat** and look for **Scripts > CoatLink**.  Three tool buttons also appear
at the end of the Sculpt and Paint tool lists.  To take it all back out:
`install.cmd --uninstall` (or `.\install.ps1 -Uninstall`, `./install.sh --uninstall`,
`python CoatLinkInstall.py --uninstall`) - it removes its own files and nothing else.

Copying the files by hand and explicit install paths:
[docs/install.md](docs/install.md).

## Use

1. `Export range` picks the selected objects (default) or every visible one, and the lines at the
   end of `Export options` show what will be sent.  `Import as` picks how 3D-Coat opens it -
   `Sculpt Object` by default.  `Remesh on send` (off by default, sculpt modes only) remeshes
   the exported copy; the scene, the names and your own modifiers stay as they are.
2. **`Export`**.  If 3D-Coat is not running, the job waits in the exchange folder until it is -
   `Start 3D-Coat` is right there in the menu.
3. Work in 3D-Coat, select the volumes you want to return and press **Export** in its
   CoatLink panel. **File > Export To > CoatLinkBridge** is also available. A return that
   lacks a matching source record always arrives as a separate object.
4. In Blender, **Auto receive** picks up completed returns. With **Replace in place** enabled,
   matching topology and an unchanged source allow a vertex update that preserves the origin,
   UVs, material slots and children. **Restore previous mesh** reverses the last update.
5. For a changed or uncertain match, the number beside **CoatLink** counts copies awaiting review.
   Open **Status** and press **Review copies** to select them. **Keep as copies** dismisses
   the visible copies without deleting anything. To replace a mesh explicitly, select one
   return and make the destination active, then choose **Apply return to active…**.
   The confirmation lists both objects. This replaces the whole mesh and unlinks the target.

**Shaders as materials** can give new objects a simple material based on a sculpt shader's
preset. This approximates its colour and metallic values. Existing user materials stay intact.

From the 3D-Coat side, `Export` hands over **the nodes selected in the Sculpt Tree plus their
children** - one node or several.  `Export range: Visible objects` uses 3D-Coat's own export
instead.  Both send geometry only, no textures.  `Selected To Voxel` converts the selected
nodes and their children by pressing 3D-Coat's own S/V badge, and accepts the dialog for you.

Blender groups the controls under **Export options**, **Import options**, **Setup** and
**Status**. Setup starts folded. If the menu stays open during a transfer, click the refresh
icon beside **Copy details** to see the latest result.

What every entry does, on both sides: [docs/menus.md](docs/menus.md).

## How it works

One exchange folder, one file layout, one vocabulary:

```
<3D-Coat exchange root>/
    import.txt                 the current job, published after the model and callback are ready
    import.py                  callback for this job only
    CoatLinkBridge/            our folder - everything else lives in here
        run.txt                empty marker: makes the folder a File > Export To target
        bridge_send_<id>.obj   one model per send, with a .coatlink.json record beside it
        bridge_back_<id>.obj   the same trip coming back through File > Export To
        bridge_return_<id>.obj a model exported from the 3D-Coat panel
        export.txt             written by 3D-Coat when it hands a model back
        pull-history.json      what was already imported, so a restart does not repeat it
    CoatLink_AfterImport.py    checks the batch before removing an empty import wrapper
```

The export target is `CoatLinkBridge`, deliberately **not** the add-on's own name: 3D-Coat's
Scripts menu entry for this extension is `CoatLink`, and two different things answering to one
name was the confusing part.  A build from before the rename left its folder behind as
`CoatLink/`; it is not touched, but its marker goes so the old name drops out of the menu, and
anything 3D-Coat handed back into it is still pulled.

Only files inside one of our own folders (`CoatLinkBridge`, plus the pre-rename `CoatLink`)
are ever imported, with one shared file: the job `import.txt`.  3D-Coat polls that file only
at the exchange root, and the official Blender AppLink queues its jobs there too.  CoatLink
never overwrites a job that is already waiting: its own send waits in line until the file is
free, or until you press `Take over queue…`, which moves the other job to a `paused-` folder.
Models stay in the exchange folder after a trip; delete old ones there when you no longer
need them.  Measurements, the two exchange roots and the differences from the official
AppLink: [docs/protocol.md](docs/protocol.md).

## Requirements

Blender 4.2+ (developed on 5.2 LTS) · 3D-Coat **2025.12 or newer** (tested against 2025 and
2026) · **Windows** or **macOS** (experimental, pending a native round-trip test).
The unparenting step after an import - 3D-Coat runs the script the add-on drops beside the job -
needs 3D-Coat 2025.12, so older builds are not supported; 3D-Coat 2026 keeps its own Python and
user data in versioned folders and both halves look those up rather than assuming a name.
3D-Coat ships the Python its half needs, so nothing else has to be installed.

## Known limitations

Stated plainly, because a bridge that quietly does half the job is worse than one that says
so:

* **The `[vox]` import mode is asked for, not guaranteed.**  3D-Coat's own log shows it
  reading that line, but on the build this was developed against the model still arrives in
  *surface* mode (S in the Sculpt Tree).  `Selected To Voxel` in the panel is the reliable route; the
  cause has not been identified.
* **A native round trip remains unverified for this build.** The automated suites use a real
  background Blender and a simulated 3D-Coat API. The live test below checks both hosts.
* **The reduction percentage is an estimate**, and `Selected To Voxel` accepts the conversion
  dialog's defaults - so one object cannot be skipped mid-run.
* **The tool buttons have no icon of their own**: a button icon has to be written into
  3D-Coat's program folder, which needs administrator rights, so they use 3D-Coat's default.
* **3D-Coat's "Visible objects" export is 3D-Coat's own**, so what it covers is its decision.

The full list, including what is deliberately not shipped:
[docs/limitations.md](docs/limitations.md).

## Tests

```bash
tests/run_tests.sh                                   # Blender side, headless
coat_side/tests/run_tests.sh                         # 3D-Coat side, stand-in host
tests/test_coat_export.sh path/to/real-export.obj     # the return leg on a file 3D-Coat wrote
tests/live_roundtrip.sh 900                           # native pair, follow the preparation below
./verify.sh                                           # versions, syntax, both suites, committed packages
```

The offline suites use temporary user profiles and exchange folders. The scripts locate
Blender and the Python bundled with 3D-Coat. Set `BLENDER` or `COAT_PYTHON` to
override detection. `verify.sh` tests the checkout and builds both packages from the
latest **commit** in a temporary directory. It checks each archived script against Git
without replacing existing packages. Run `bash package.sh` after committing to keep the
verified pair under `dist/`, or `bash package.sh --check` to check the packages alone.

### Native round trip

Install both halves from the same checkout. Save any work first. Use one 3D-Coat instance
with a **new empty scene**, finish any queued transfers and turn off Auto receive in other
Blender sessions. Press **Detect** in 3D-Coat, then run `bash tests/live_roundtrip.sh 900`
within two minutes. The script starts a factory Blender in the background. When prompted,
select only the test box in the Sculpt Tree and press **Export** in the CoatLink panel.
Repeat with `--origin` and a fresh empty scene to check the displaced origin.

The script checks the source and batch, both receipts, the dimensions of a 100 × 62.5 × 37.5 cm
box, and its final position. It prints the location of a JSON report. Exit 0 means the trip
passed, 1 means a failure or timeout, and 2 means the test could not start. The scene probe
can identify existing geometry and saved projects. It cannot check every kind of unsaved work.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).  Copyright (C) 2026 VictoryLuode.
