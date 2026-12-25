
# <img src="docs/brand/coatlink.svg" width="56" alt=""> CoatLink

**A small, predictable two-way model bridge between Blender and 3D-Coat.** Models only: no
baking, no texture nodes, no scene surgery.
<img width="1280" height="640" alt="coatlink-social-1280x640" src="https://github.com/user-attachments/assets/e6fbd0d4-d4b8-4a5a-81f6-817fa5ed7119" />
<img src="docs/images/blender-menu.png" width="300" alt="The CoatLink menu, opened from the single CoatLink button in Blender's top bar">
<img src="docs/images/3dcoat-panel.jpg" width="620" alt="The CoatLink panel in 3D-Coat: export range, Export/Import, Selected To Voxel, export options, setup and status">

<sub>The CoatLink menu in Blender's top bar &nbsp;·&nbsp; the CoatLink panel in 3D-Coat.  The
screenshots show an earlier version, so some labels differ.</sub>

* one **CoatLink** button in Blender's top bar and one panel in 3D-Coat - both carry the same
  sections in the same order with the same words
* `Export` / `Import` in both directions.  A return updates the object it came from only when
  that is safe, and arrives as a separate object when it is not
* units and axes are read from 3D-Coat itself, so 2 m in Blender is 2 m in 3D-Coat
* optional `Send to origin`: hand the model to 3D-Coat's world origin instead of from where it
  sits in the scene - and take it back to the same place when it returns
* optional voxel remesh on send (over the exported copy only), and `Selected To Voxel` in
  3D-Coat for the nodes selected in the Sculpt Tree

## Install

### Blender - no commands at all

1. Download **`CoatLink-<version>.zip`** from the [latest release](../../releases/latest).
2. In Blender: **Edit > Preferences > Add-ons > ▾ (top right) > Install from Disk…** and pick
   that zip (Blender 4.2 and newer).
3. Enable **CoatLink** in the add-on list, then press **Detect** in its menu.

*Upgrading from an older build?*  Everything used to be called `CoatBridge` / `coat_bridge`:
the add-on's folder, the 3D-Coat scripts folder, the exchange folder, the log, and the tool
and menu ids.  Both sides clean up after themselves — `install.sh` / `install.ps1` move
the old `coat_bridge` add-on folder out of Blender's way, and the 3D-Coat installer (or the
extension itself, the next time 3D-Coat starts) moves `Scripts\CoatBridge` to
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

Prefer a command, or working from a checkout?  `install.cmd`, `./install.sh`
(git-bash/MSYS/WSL) and `.\install.ps1` (PowerShell, both halves) run the same installer and put
the 3D-Coat half exactly where the package would.  Both folders are worked out on the spot,
wherever 3D-Coat is: the program folder from the uninstall entries Windows keeps, the data folder
by following **your** Documents folder - which is where it is *not* once Documents is redirected to
OneDrive.  3D-Coat from a folder of your own, on any drive, works too.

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
3. Work in 3D-Coat, then **`File > Export To > CoatLinkBridge`** (or `Bring object back`).
   With **Auto receive** on, the model is imported within a few seconds.  With **Replace in
   place** on (the default) it updates the object it came from, keeping its origin, UVs,
   materials and children, as long as that object is unchanged since the send and the topology
   is the same.  After sculpting, the topology usually differs: the return then arrives as a
   separate object and Status says why.  `Apply return to active…` puts it on a mesh you
   choose, and `Restore previous mesh` undoes an update.  **Shaders as materials** (also on by
   default) gives each returning object a material named after the 3D-Coat shader it was sent
   with - a sculpt shader is display shading that 3D-Coat's exporters never write, so the
   assignment is carried beside the model instead.  Where the shader library holds two presets
   of one name the material is named after the preset's place in it (`Metal/Gold2`), so the two
   never end up as one material.  The values come from the shader preset
   itself: its base colour and metallic come over, so a returned material already reads as
   the shader it stood for.  The texture that gives the shader its fine look does not
   travel, so what 3D-Coat shows on screen is approximated, not reproduced.

From the 3D-Coat side, `Export` hands over **the nodes selected in the Sculpt Tree plus their
children** - one node or several.  `Export range: Visible objects` uses 3D-Coat's own export
instead.  Both send geometry only, no textures.  `Selected To Voxel` converts the selected
nodes and their children by pressing 3D-Coat's own S/V badge, and accepts the dialog for you.

The menu's four sections - `Export options`, `Import options`, `Setup`, `Status` - are fold-out headers,
the way Blender's own popovers group things.  `Setup` starts folded, everything else open.

What every entry does, on both sides: [docs/menus.md](docs/menus.md).

## How it works

One exchange folder, one file layout, one vocabulary:

```
<3D-Coat exchange root>/
    import.txt                 the job: what to load, where to return, how to open it
    CoatLinkBridge/            our folder - everything else lives in here
        run.txt                empty marker: makes the folder a File > Export To target
        bridge_send_<id>.obj   one model per send, with a .coatlink.json record beside it
        bridge_back_<id>.obj   the same trip coming back through File > Export To
        bridge_return_<id>.obj a model exported from the 3D-Coat panel
        export.txt             written by 3D-Coat when it hands a model back
        pull-history.json      what was already imported, so a restart does not repeat it
    CoatLink_AfterImport.py    run after the import: drops 3D-Coat's wrapper node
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
* **No live round trip has been run on this release.**  Both suites run headless against a
  stand-in host; `tests/live_roundtrip.sh` runs a real one and only exits 0 when the model
  came back at the right size and place.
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
tests/live_roundtrip.sh 900                           # the real thing: 3D-Coat open, this build installed
./verify.sh                                           # versions, syntax, both suites, packaging
```

No 3D-Coat and no Blender GUI are needed for the suites: the Blender tests drive throwaway
script and exchange folders, and the 3D-Coat tests run against a stand-in `coat` module on
3D-Coat's own Python.  The scripts pick the newest Blender build and 3D-Coat's bundled Python
themselves; `BLENDER=`, `COAT_PYTHON=` and `COAT_DIR=` override.

Both runners end with an `ALL … TESTS PASSED` line and a non-zero exit status when anything
fails.  Neither replaces a live round trip.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE).  Copyright (C) 2026 VictoryLuode.
