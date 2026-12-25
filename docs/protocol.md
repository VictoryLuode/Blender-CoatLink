# The exchange, in full

## The file layout

```
Documents/AppLinks/3D-Coat/Exchange/     <- the job file goes here (3D-Coat polls the root)
    import.txt                               what to load, where to return, how to open it
    CoatLinkBridge/                     <- our folder; everything else lives in here
        run.txt                                 empty marker: makes the folder appear in File > Export To
        bridge_send_<id>.obj                    a model from Blender; <id> is new for every send
        bridge_send_<id>.obj.coatlink.json      its record: scene, objects, units, axis, content hash
        bridge_send_<id>.obj.pending            present until the job has been published
        bridge_back_<id>.obj                    the same trip, exported with File > Export To
        bridge_return_<id>.obj                  a model from the 3D-Coat panel, with its own record
        <model>.receipt.json                    written by the side that imported that exact model
        export.txt                              names a returned model
        <model>.ready                           the same, when export.txt was still occupied
        paused-<id>/                            a job moved aside by Take over queue
        pull-history.json                       what we already imported, so a restart does not re-import it
    CoatLink_AfterImport.py                  the script that unparents the import: dropped in by the add-on
    CoatLink_AfterImport.py.ran              its own note that it started: dated, written before anything else
    import.py                                the file 3D-Coat runs itself after an import: runs the script above
    import.py.ran                            and the note that it got that far

Documents/3DCoat/Exchange/               <- 3D-Coat's own root: watched, never written to
    CoatLinkBridge/                     a return from an older session can still be sitting here
```

The folder name **is** the name in 3D-Coat's `File > Export To` list, and the entry comes from
the `run.txt` marker inside it rather than from the folder (measured: a folder renamed to
`*.removed` while keeping its marker is still listed, and `Documents/3DCoat/Exchange/Blender`
without one is not).  That is why the rename from `CoatLink` to `CoatLinkBridge` had to be two
steps - publish the new name, delete the old marker - and why the target is not simply called
`CoatLink`: 3D-Coat's Scripts menu entry for this extension is `CoatLink`, and one name for two
different rows is the thing being fixed.  The old folder is left in place with its files: a
`export.txt` written before the rename still names a model that is still there, and it is still
read as ours.

Both halves put `Documents/AppLinks/3D-Coat/Exchange` first (the Blender add-on in
`applink._candidate_exchange_folders`, the 3D-Coat script in `CoatLinkLib.candidate_roots`), and that
is measured, not preferred: 3D-Coat's engine picks a job file up **only** from that root - a job left
in `Documents/3DCoat/Exchange` sat untouched for two minutes.  With one shared primary a return lands
in the same folder the send used.  When the two sides
disagreed, a trip left half its files in each folder and the untouched half looked like "3D-Coat never
exported".

### One trip

1. Blender exports copies of the objects to `bridge_send_<id>.obj`, writes the record, then
   the `.pending` note.
2. When `import.txt` is free, the oldest pending send becomes the job.  Its second line names
   `bridge_back_<id>.obj`, the name 3D-Coat is asked to return this trip under.  An
   occupied `import.txt`, or an `import.py` CoatLink did not write, makes the send wait.
3. The 3D-Coat extension imports the job, puts the source record on each new leaf node and
   writes a receipt for that exact content.
4. A return is announced in `export.txt`.  Blender waits for the file to stop changing, copies
   it, imports the copy, checks it, and only then changes the scene.  Then it writes its
   receipt and removes the notification, unless the notification has changed meanwhile.

A record is matched by content hash, so a file that was rewritten is a new version even at the
same size and time.  A receipt that cannot be written keeps the notification: the next Import
writes the receipt first and does not import the model again.  Models from builds before
0.2.2, or from another exporter in our folder, have no record and are imported as new objects.

### Shaders

A sculpt shader is display shading, and 3D-Coat's OBJ writer emits `usemtl ` and `newmtl ` with
nothing after them, so a returned model carries one nameless material no matter how many shaders
the scene used.  The 3D-Coat half therefore reads each exported node's shader (make it current,
then `CMD.GetCurVolumeShader`), copies that preset's stored parameters along, and puts them in
the return's record; the Blender half uses them to name and assign a material per shader.  A
`shaders.json` from an older build is still read.

### What the 3D-Coat panel exports

An `Export` covers the Sculpt Tree's **own selection** - one
node or several, each with its children (`Mesh.fromVolume(…, with_subtree, all_selected)`, the
second flag set when more than one node is selected) - so nothing else in the scene can leave
by accident.

The file's groups are the objects.  A group with no faces is left out of the file.  A group with
faces is always kept, whatever its name.  Every face is counted against the object the mesh says
it belongs to (`Mesh.getFaceObject`), and the export is refused if a group lost or gained faces,
or if two nodes share one name, rather than handed over with objects nobody can tell apart.

Both sides also keep **one log and one state file**, in 3D-Coat's own data folder
(`Documents/3DCoat/CoatLink.log` and `CoatLink.json`): the log is what the 3D-Coat panel
shows, and the file is where the axis and unit records below are read from.  Each side works
that folder out from its own location instead of guessing at `Documents`, so a redirected
Documents (OneDrive) or a `COAT_FILES_PATH` install moves both together.  A side that lands one
folder lower - 3D-Coat's own `UserPrefs` - splits one trip's evidence across two files *and*
leaves the other side reading a stale axis/unit record, which is exactly what the old split did.

## What the two sides quietly handle for you

* **Units.**  3D-Coat's scene unit is read from its own state file (`Scene.GetSceneUnits()`:
  centimetres on a default install) and applied on the way out, divided back on the way in, so
  2 m in Blender is 2 m in 3D-Coat.  The factor used is stored with the trip and undone on the
  way back, so changing units in between, or resizing on purpose, is safe.  `Export scale` forces a
  factor;
  0 means auto.  A machine can have an older 3D-Coat data folder beside the current one, so the
  **newest** state file is the one read: the running half rewrites its own on every action, and a
  stale file is a scene that is no longer there.  When nothing has reported the units yet, no
  conversion is applied and the status line says `units unknown` - a silent 1:1 is how a model
  arrives a hundred times out.
* **Encoding.**  The files 3D-Coat writes (`export.txt`, the OBJ it hands back) are read in
  whatever encoding they turn out to be in - UTF-8, UTF-16 with or without a byte-order mark, or
  the machine's own code page - worked out from the bytes rather than assumed.  It matters twice
  over for the OBJ, which is rewritten without its empty groups: read as UTF-8
  with the unreadable bytes replaced, an object name outside ASCII would be quietly written back
  damaged.  Everything the bridge itself writes is UTF-8, and every JSON side file is pure ASCII
  (`json` escapes by default), so those reads never have to guess.
* **Axis.**  3D-Coat's `SwapYZ` ("swap the Y and Z scene axes", for Z-up applications) is
  detected the same way, and one rule covers both directions - which is what keeps them from
  drifting apart.  The convention used is stored with the trip.  `Axis` can force either.  Formats that carry their own axis
  (FBX) are left alone.
* **Reduction.**  A percentage in the 3D-Coat panel goes into 3D-Coat's own decimation slider
  (`$DecimationParams::ReductionPercent`) and the dialog's OK is pressed for you, so its export
  dialog is never seen; the selected-node route passes it to
  `fromReducedVolume(volume, reduction_percent, …)`, whose parameter carries that name.  The
  percentage means *removed*, not *kept*.
* **Textures.**  No switch.  The bridge carries models, so every export from the panel turns
  3D-Coat's own `$ExportOpt::ExportTextures` off, and stops if that does not take effect.
* **No leftover parent node.**  3D-Coat wraps an imported file in a node named after it
  (`bridge_send_<id>`), which Blender has no equivalent of.  The unparenting is handed
  over twice, because one handover is not enough: the job file names the script with
  `[pythonfile CoatLink_AfterImport.py]`, and the same script is dropped in beside the job as
  `import.py` - the file 3D-Coat runs by itself when it finds it there, and the only one of
  the two that actually runs (on 2025.17 the directive is read - 3D-Coat prints it in its log
  - but never executed).  Either way
  the installed extension does the work: it looks for the one new wrapper carrying this trip's
  name, checks that its children are the objects that were sent, moves them to the sculpt root
  and removes the empty wrapper.  If anything does not match, the tree is left as 3D-Coat
  imported it.  Running the step twice does nothing the second time.
* **Selection, not the scene.**  `Export` covers the selected nodes and their children, so sculpting in progress cannot leak into Blender,
  and a return that loses its object groups is refused rather than merged.  When the sculpt tree's
  own selection is what drove the send, the status line names how many nodes went; if 3D-Coat's
  extraction merges them into a single object, it says that too - a merged model and a send that
  lost objects look identical otherwise.* **Names.**  Objects keep their names in both directions.  They are matched by the source
  record, not by name, so a renamed object is still found and an unrelated object with the
  same name is never overwritten.
* **Receipts.**  Both sides write down what they imported, so the status line can say
  "3D-Coat received …".  When the job file disappears without a receipt, it says
  "Job picked up, receipt unconfirmed" instead.

## Design notes, and what was measured

Reference implementations read while writing this: the official `io_coat3D` AppLink that ships
inside 3D-Coat (`data/ToolsPresets/InstallAppLinks/Blender4x/`, ~4200 lines across 7 files)
and its GitHub cousin `io-coat3d-main`.

| Official AppLink | CoatLink |
| --- | --- |
| Renames objects to `__Name` on export | Never touches names |
| Replaces mesh data, UVs and materials by hidden rules | Updates vertices when it is safe, otherwise adds a separate object |
| Bakes textures and builds its own node groups | Nothing to do with textures |
| `3DC2Blender` helper directory, applink object pools, folder size limits | one set of files per trip in one folder |
| `extension.txt`, `preset.txt`, parameter files, a 12-folder state layout | `import.txt`, the model and one record |

Measured on 3D-Coat 2025/2026:

* The job file is polled **in the exchange root only** - a copy inside the app folder is
  ignored, so it stays at the root.
* 3D-Coat registers **two** roots (it logs both on startup) and writes its exports into its own
  one, so the bridge watches the app folder of every root.
* 3D-Coat may also return a model into its own AppLink pool
  (`Documents/3DC2Blender/ApplinkObjects/`).  That is not our folder, so it is ignored.
* `extension.txt` in the app folder is ignored by 3D-Coat - it hands back what it wants to.
  The bridge reads the format from the returned file.
* Anything 3D-Coat puts inside a `CoatLinkBridge` or `CoatLink` folder is ours; anything else is left alone,
  so the official AppLink can stay enabled.
* The Blender UI is drawn the way other top-bar extras are: a panel with
  `bl_space_type = 'TOPBAR'`, `bl_region_type = 'HEADER'`, hooked into `TOPBAR_HT_upper_bar`
  and drawn only where `context.region.alignment == 'RIGHT'`.
* 3D-Coat's tree rows carry an S/V badge (`$VoxTreeBranch.VoxSurf.<object>`) whose tooltip is
  "Press this button to transform surface to voxel representation" - its own conversion, which
  is what `Selected To Voxel` presses.
* `import.txt` has no import-side field mechanism: the documented extra commands
  (`[SkipImport]`, `[SkipExport]`, `[TexOutput]`, `[Option=…]`, `[field …]`, `[click …]`) are
  all for the export side, and there is no `ImportOpt::` field namespace.  Voxelizing an import
  therefore has to happen after the import.
* Nothing in the Blender scene is renamed, joined or deleted.
