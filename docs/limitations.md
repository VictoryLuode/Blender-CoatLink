# Known limitations, in full

Stated plainly, because a bridge that silently does half the job is worse than one that says
so.  The short version is on the [README](../README.md).

## Verified incompletely or not at all

* **`Export type: paint object` has never been run on a real pair.**  It sends the painting
  room's geometry through 3D-Coat's own exporter, without textures.  Which paint objects that
  exporter includes, and whether they carry UVs, has only been checked against the stand-in.
* **A live round trip has been run once, on an earlier build**, on Blender 5.2 and 3D-Coat 2025.17 (2026-09-23).
  3D-Coat's own log shows it reading the job file this side wrote - `[vox]`, `[SkipImport]`,
  `[SkipExport]`, `[pythonfile …]` - and importing the OBJ (its `Model info:` line counted the
  objects), and the return leg left a dated receipt naming the object it pulled.  What that
  does **not** cover: grouping, positions, scale and axis on real geometry (including
  `Send to origin`, whose file is checked here but which has never been watched landing on the
  origin in a running 3D-Coat), a second machine,
  a second 3D-Coat build, or the selected-node export.  **Several nodes selected in the Sculpt
  Tree go out as one model** (the extraction's `all_selected` flag, documented in 3D-Coat's own
  `CoreAPI.h`); that path is unit-tested against the fake 3D-Coat only - whether the live build
  brings each selected node's **children** along as well is expected, not measured.
  Version 0.2.2 changed the files, the records and the return rules, and has not been run live
  at all.  `tests/live_roundtrip.sh` does it with 3D-Coat open and exits 0 only when the model
  came back at the right size and place - until then, "works on a live pair" is an
  expectation, not a fact.
* **The `[vox]` import mode is asked for, not guaranteed.**  The mode line is written and
  3D-Coat's own log shows it being read, but on the build this was developed against the model
  still arrives in *surface* mode (`S` in the Sculpt Tree, `Volume.isSurface()` against
  `isVoxelized()`).  Two suspects, neither confirmed: the `[SkipImport]` / `[SkipExport]` lines
  that make the trip silent (3D-Coat documents `[SkipImport]` as "skip the import dialog,
  default options will be used", and the official Blender AppLink never adds it), and the
  `[pythonfile …]` line.  **`Selected To Voxel` in the panel is the reliable route** - see below.
* **`[pythonfile …]` is not executed on 2025.17, and the unparenting no longer depends on it.**
  A live trip on 2026-09-23 (Blender 5.2, 3D-Coat 2025.17) settled it: the job file carried the
  line, 3D-Coat's own log printed it as part of the job, and nothing ran - no `PyImportFile`
  line for the helper, no marker, no log line.  The unparenting now rides on `import.py`, which
  is what that log shows being run and what the shipped AppLinks spec describes: a file with
  that name beside the job is executed by 3D-Coat itself, and deleted with the job when the
  import is through.  The `[pythonfile …]` line is kept as a spare for builds that do run it.
  **Not yet confirmed on a live pair:** that 3D-Coat runs *our* `import.py` (it also has a file
  of that name of its own), so the panel reports the step as evidence, not as a guarantee.  Two
  dated notes are accepted as that evidence - the job's `import.py.ran` and the helper's
  `CoatLink_AfterImport.py.ran` - and a note says the step started, never that the voxel
  conversion or the unparenting then succeeded.
* **A returned model can arrive in pieces.**  3D-Coat's own AppLink export writes the model and
  the signal itself, and the signal can land while the file is still growing.  Auto receive
  waits until the file is unchanged between two checks, copies it, and checks it again before
  the scene is touched.  A program that pauses for several seconds in the middle of a write
  can still look finished.
* **The selected-node export has not been through a live round trip.**  The API calls are the
  documented ones (`Scene.current()`, `fromVolume`, `fromReducedVolume`, `Mesh.Write`), the OBJ
  it produces is validated line by line, and everything that could go wrong has a test - but
  grouping, positions and units after a real send still have to be confirmed.
* **The reduction percentage is not verified end to end.**  The panel writes the same slider
  3D-Coat's own scripts write, and that field belongs to the "decimate to Retopo" flow in
  3D-Coat's sources; whether every AppLink export path honours it is untested.  The panel calls
  its number an estimate.
* **`Selected To Voxel` accepts the conversion dialog's defaults**, because it presses that dialog's OK
  itself (otherwise every object would need a click).  Consequence: a single object cannot be
  skipped mid-run - switch it off in the tree first, and it will be left alone.
* **The face count in 3D-Coat's sculpt tree was reported to climb while the panel was open.**
  The panel's redraw path is proven side-effect free (500 idle redraws touch no host API, no
  state file and no queue file) and its statistics are manual, but the live cause was never
  reproduced.  If you see it, close the panel; nothing else in the bridge depends on it.

## Deliberately narrow

* **Models only.**  No baking, no texture nodes, no scene surgery.  Exports from the 3D-Coat
  panel switch texture export off.
* **A return updates an object in place only when nothing can be lost.**  The object has to be
  the one that was sent, in the same file and scene, visible, local, not sharing its mesh, and
  unchanged since the send, and the returned topology has to match.  Shape keys, vertex
  groups, constraints, animation, `Modifiers` and `Remesh on send` always give a separate
  object.  So does saving the file under another name between the send and the return.
  Sculpting normally changes the topology, so a sculpted model normally comes back as a
  separate object.
* **`Apply return to active…` replaces the whole mesh**, so UVs and attributes come from the
  return.  It refuses targets with modifiers, weights or shape keys.  One previous mesh is
  kept per object, and saved with the file.
* **`Force re-read` only knows the current Blender session.**  Opening another file or
  restarting clears it.
* **Models accumulate in the exchange folder**, one set of files per trip.  Nothing deletes
  them automatically.
* **Both halves have to be the same version.**  A return from a 0.2.1 panel carries no source
  record and is always imported as a new object.
* **Import at cursor** imports new objects even when `Replace in place` is on.
  The combined world-space bounding-box centre is placed at the 3D cursor;
  object origins are not changed and relative positions are preserved. Only
  cursor position is used, not its rotation. Like replacement-off imports,
  in-place updates and sent-offset restoration do not apply.
* **3D-Coat replacement is manual-only.**  `Replace in place` on that side defaults off and
  acts on the panel's `Import`.  It replaces an object only when both imports carry the same
  source record, exactly one registered object matches, and that object has no children.
  Objects are never matched by name alone.  Automatic AppLink imports never replace.  How
  long 3D-Coat keeps the registration (save and reopen) still needs a live check; the tests
  use a stand-in host.
* **A shader travels as its name and its preset's stored values, never as its look.**
  `Shaders as materials` gives each returned object a material named after the 3D-Coat shader it
  was sent with and fills in that preset's own base colour and metallic; everything else stays
  Blender's default.  The look itself cannot come along: a sculpt shader is a custom GPU shader
  (GLSL plus its own sampler textures) with no Blender equivalent, a per-volume slider someone
  moved is not readable from outside 3D-Coat (its Python API offers `SetShaderProperty` and no
  getter), and a shader that paints its colour from a texture ships an unused stored colour,
  which is deliberately left off the material.
* **3D-Coat's "Visible objects" export is 3D-Coat's own**, so what it covers is its decision (it can
  include hidden volumes).  Sending only the *visible* tree objects from 3D-Coat would need one
  of 3D-Coat's own commands (`Export Selected Objects`, or the decimate-and-export-all-visible
  action) and neither has been verified here, so nothing was guessed in.
* **A hidden parent excludes its descendants** in `Selected To Voxel`, and unreadable visibility or
  child lists are skipped conservatively - the status reports skipped branches rather than
  claiming an exact object count.
* **Try bringing 3D-Coat forward if a job is waiting.**  Background pause messages were observed
  while troubleshooting, but foreground-only polling is not established for every build.  The
  Send hint checks whether the process runs, not which window is active.
* **macOS support is experimental.** A send and return between the two running macOS applications still needs verification.
* **The job file `import.txt` is shared with 3D-Coat's official Blender AppLink.**  Only one
  such file exists at the exchange root.  CoatLink waits while another job is in it, and never
  imports or deletes a job that points outside its own folders.  The official add-on does not
  wait, so it can still overwrite a CoatLink job that 3D-Coat has not picked up yet.
* **3D-Coat 2025.12 or newer.**  The two handovers that unparent an imported model - the
  `[pythonfile …]` line and the job's `import.py` - are both documented for 2025.12 and later
  (`[scriptfile]` stopped working in that release), so older builds do not get the unparenting
  step and may not import at all.  Nothing here has been run against 4.8.x/2024, whose user
  data folders are named differently again (`3D-CoatV48`, with the `Scripts` folder directly
  under it).
* **The tool buttons have no icon of their own, by choice.**  A button icon has to live in
  3D-Coat's program folder (`data/Textures/icons64`), which needs administrator rights, so the
  buttons use 3D-Coat's default icon and nothing outside 3D-Coat's user folder is ever written.
  That is also why the `.3dcpack` installs with no elevation prompt at all.
* **The `.3dcpack` needs one tick before it runs, and that is 3D-Coat's design, not ours.**  The
  package carries the scripts (into `UserPrefs/Scripts/cExtensions/CoatLink/…`), but:
  1. every `ExtraMenuItems` XML that exists (ours, LKS's, CoatMenu's, 3D-Coat's own template)
     carries an **absolute** script path, and a pack cannot know the absolute path of the machine
     it lands on: `%USERPROFILE%\…`, `%USERPROFILE%/…`, `~/…` and a path relative to the user
     folder (`Scripts/…`) were all tried in a live 3D-Coat and all failed with "file not found" -
     only the absolute path worked, and
  2. a pack cannot self-register either: a `cExtension` folder that is not listed in
     `cExtensions/startup.txt` is **not loaded**, and a pack can only replace that file, not add a
     line to it (which would drop the user's other extensions).
  The extension deals with the first one itself: on its first start it writes both XML files with
  **this** machine's paths, and moves an install of an older build out of the way at the same
  time.  The second is why 3D-Coat's Extensions panel has to be used once - and why the
  installation ends with "restart 3D-Coat".  After that, nothing runs by hand.
