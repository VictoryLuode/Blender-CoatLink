# CoatLink menus

In Blender, open **CoatLink** in the top bar. In 3D-Coat, use **Scripts > CoatLink**
or the CoatLink button in the Sculpt or Paint room. Both panels start with **Export**
and **Import**. The standalone 3D-Coat tool buttons say **Export to Blender** and
**Import from Blender**.

| Section | Blender | 3D-Coat |
| --- | --- | --- |
| Export options | Range, import mode, origin, remesh and preview | Export type, sculpt range and reduction |
| Import options | Auto receive, destination and materials | Manual replacement and voxel conversion |
| Setup | Folder, units, axes, modifiers and recovery | Folder, launcher and extra controls |
| Status | Results, review, restore and diagnostics | Queue, last action, size, faces and volume mode |

## Blender

Only **Export options** starts expanded. The other headings show the current import
policy, a **Detect** shortcut when units are missing, and the latest result. Status
messages and review actions stay visible with the details folded.

### Export options

| Control | What it does |
| --- | --- |
| Selected objects / Visible objects | Click either range to change it. Only meshes count. An empty selection never switches to all visible objects. |
| Import as | Chooses the requested 3D-Coat mode. **Sculpt Object** sends `[vox]`, which still produces a surface on the tested build. Check the Sculpt Tree. |
| Send to origin | Places the active object's origin at world zero in the export. Other parts retain their offsets. A matched update in Blender restores the shift. |
| Remesh on send | Remeshes the exported copy only. Available for sculpt modes. Other modes ignore the saved remesh setting. |
| Auto / Detail | Sizes each mesh separately using 32, 64 or 128 voxels across its longest world dimension. |
| Voxel size / Adaptivity | Turn off **Auto** for a fixed voxel size. Adaptivity can simplify flat areas in either mode. |

The heading counts all meshes in range. The dimensions below it describe the named
mesh only. The last line shows the topology or voxel size and the unit conversion.
Automatic export pauses when the conversion is unknown. If the 3D-Coat
menu is missing, use **Scripts > Run Script** to open
`UserPrefs/Scripts/cExtensions/CoatLink/CoatLink_Setup.py` inside its data
folder. Then press **Detect** in Blender. Use a manual multiplier only if
you know the conversion. Centimetres in Blender's display alone do not
determine it.

### Import options

**Auto receive** checks for completed returns about every two seconds while Blender
is idle in Object Mode. Switch it off for manual **Import**. Both routes use the
same destination and material choices. Existing preferences carry over.

| Destination | Result |
| --- | --- |
| Replace in place | The default. Updates a verified, unchanged original when topology matches. Keeps its origin, UVs, materials and children. Uncertain matches become review copies. |
| New objects | Adds separate objects in the incoming positions. |
| Import at cursor | Centres the new objects as a group at the 3D cursor and preserves their relative positions. |

| Materials | Result |
| --- | --- |
| Shaders as materials | The default. Uses available sculpt shader names and preset values for a simple approximation on new objects. |
| File materials | Keeps materials from the model file without converting sculpt shaders. |
| Without materials | Ignores incoming materials and shaders. Existing materials stay intact. |

### Setup

| Control | What it does |
| --- | --- |
| Detect / Open folder | Finds and prepares the exchange folder, or opens it. A custom folder can be set in Blender's add-on preferences. |
| Start 3D-Coat | Starts the application so it can pick up a waiting job. |
| Axis / Export scale | Uses 3D-Coat's reported axes and units by default. A scale of zero means automatic conversion. |
| Match scale on import | Reverses the conversion recorded for the transfer. Turn it off to use current units. Deliberate resizing survives either way. |
| Modifiers / Skip dialogs | Exports evaluated meshes, or lets 3D-Coat import and export with its current settings. |
| Unlink selected | Stops tracking the selected objects. Future returns cannot update them automatically. |
| Force re-read | Appears after a return. Imports the last snapshot of the current Blender file session again. The time identifies the snapshot. |
| Take over queue… | Appears while a job waits behind another job. Requires confirmation before pausing that job and publishing yours. |

### Status and review

The top-bar number counts unresolved copies across the file. Use the refresh icon
beside **Status** if the popover stayed open during a transfer. It refreshes the
readout without importing again. Expand Status for measurements and diagnostics.

| Action | What happens |
| --- | --- |
| Review copy | Selects the return. When the same file, scene, object and batch identify one editable original, CoatLink selects it too and makes it active. No mesh changes. |
| Review copies | Selects visible pending copies. To work on one, select that copy and choose **Review copy**. |
| Keep copy / Keep selected / Keep all visible | Leaves the objects in place and clears review for the indicated copies. Selected pending copies take priority. Hidden copies stay pending. |
| Apply to … | Select one return and make the editable destination active. Check both names before confirming **Replace mesh**. This replaces the full mesh, keeps the return, saves the previous mesh and unlinks the target. UVs and attributes may change. |
| Restore previous mesh | Swaps the active mesh with its previous version and unlinks it. Repeating the action swaps them back. |
| Copy details / Copy full details | Copies diagnostics to the clipboard. The full report includes local paths. |

## 3D-Coat

The panel uses 3D-Coat's native non-modal dialog. **More options** reveals maintenance
and full diagnostic controls. **Fewer options** hides them again without changing a
transfer setting.

| Control | What it does |
| --- | --- |
| Export type | **sculpt object** or **paint object**. Both send geometry only. For paint, the native export determines the objects. |
| Selected objects / Visible objects | For sculpt, sends selected Sculpt Tree nodes and their descendants, or uses 3D-Coat's visible export. |
| Reduction percent | Requests the percentage to remove, from 0 to 99. Zero lets the native dialog decide. When it opens, CoatLink remembers the percentage and updates the panel. |
| Replace in place | Off by default. Applies only to the panel's manual **Import**. Only a uniquely registered leaf can be replaced. Automatic AppLink imports leave existing nodes alone. |
| Selected To Voxel | Converts selected volumes and their children using 3D-Coat's S/V badge. If no selection can be read, the status reports use of the current node. |
| Detect | Checks the exchange and updates units and menu status. |
| Open folder / Start Blender | Under **More options**. Opens the exchange folder or starts Blender. |
| Remove tool buttons | Under **More options**. Backs up a custom layout and removes the room button XML. Open **Scripts > CoatLink** to recreate the default buttons. |
| Refresh status | Checks incoming jobs in import order and refreshes the size, face count and surface or voxel state. Leaves the queue intact. |
| Copy details / Copy full details | Copies the last report and statistics. **More options** exposes the full report with local paths. |

## Where the 3D-Coat panel can live (and where it cannot)

| Spot | Works | How |
| --- | --- | --- |
| Viewport top-right, non-modal panel | yes | `coat.dialog().noModal().topRight().width()` |
| Room tool panel (a real button in a panel, with icon) | yes | `ui.insertInToolset(room, section, toolID)`, or the shipped XML |
| Main menus (24 places: File, Edit, View, Windows, Scripts, Voxels, Retopo, Bake, Layers, Textures, …) | yes | `ui.insertInMenu()` or `ExtraMenuItems/*.xml` |
| Room RMB panel | yes | `coat.start_rmb_panel()` / the room's `RMBMenu.py` |
| Whole custom workspace | yes | `Documents/3DCoat/UserPrefs/Rooms/CustomRooms/<ID>/` |
| Space-panel buttons | no | `show_space_panel("*Subset")` only takes built-in subsets |
| **Right-hand dock column (VoxTree / Layers / Multires / …)** | **no** | those are built-in window ids in each room's `Layout.xml`; the Python API has no call to register a window, `ui.enableWindow()` only toggles built-ins, and the Qt manager only undocks built-ins |
