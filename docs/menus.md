# The two menus, entry by entry

Both menus start with **Export** and **Import**. The sections below them use the same order.
Blender opens a popover from the top bar. In 3D-Coat, choose **Scripts > CoatLink**
or the CoatLink button in the Sculpt or Paint room.

| Section | Blender | 3D-Coat |
| --- | --- | --- |
| Export options | Export range, Import as, Send to origin, Remesh on send, export preview | Export type, Export range for sculpt objects, Reduction percent |
| Import options | Auto receive, Without materials, Replace in place, Shaders as materials, Import at cursor | Replace in place for manual imports, Selected To Voxel |
| Setup | Units, axes, modifiers, Detect, Open folder, Start 3D-Coat, Force re-read, Take over queue, Unlink selected | Detect, Open folder, Start Blender, Remove tool buttons |
| Status | Transfer results, review and restore actions, refresh and diagnostic details | Object statistics, surface or voxel state, last action and diagnostic details |

The tool-strip buttons keep their longer labels (`Export to Blender`, `Import from Blender`)
because there they stand on their own, outside any menu; the panel's buttons say `Export` and
`Import`, like Blender's.

The 3D-Coat panel is 3D-Coat's **own** dialog (`coat.dialog()...topRight()`), never a window
of ours and never Qt, and its controls are native too, using the layout 3D-Coat's shipped
Autoexport panel uses: `Name,[min,max]` is a number field, `Name,[#a|#b]` a droplist, `Name`
a checkbox.  Controls are labelled through 3D-Coat's own translation table, so the panel
reads `Export range`, `Reduction percent` rather than the identifiers the code uses.

In Blender, **Export options**, **Import options** and **Status** start open.
**Setup** starts folded. The number next to **CoatLink** in the top bar counts copies
awaiting review across the file. If the menu stayed open during a transfer, use
**Refresh status** to see the latest result. In 3D-Coat, all four sections are visible.

## Blender menu, entry by entry

| Entry | Meaning |
| --- | --- |
| Export / Import | The opening row: export the selection and queue it / take a returned model now |
| Export range | `Selected objects` (default) or `Visible objects` |
| Lines under Export options | How many meshes will be sent, the active one's size, the unit conversion and where it came from, and whether the export is remeshed |
| Import as | Requests a mode. The default Sculpt Object sends `[vox]`. The tested 3D-Coat build still imports a surface. Check Status in 3D-Coat. |
| Send to origin | Off by default: send the model to 3D-Coat's world origin instead of from where it sits here.  The active object's origin moves to `0,0,0` in the exported file. Other parts keep their offsets. Blender restores the shift for a matching source with Replace in place enabled |
| Remesh on send | Off by default.  Voxel-remesh the exported copy only.  Available for the sculpt modes; UV, retopo and reference exports keep their topology |
| Auto / Voxel size / Adaptivity / Resolution | `Auto` sizes voxels per object from its world size, at 32, 64 or 128 across (`Resolution`).  With it off, `Voxel size` applies |
| Auto receive | Watch the exchange folder every 2 s; off = manual **Import** only |
| Replace in place | On by default: a return updates the object it was sent from, keeping origin, UVs, materials and children, when that object is unchanged and the topology matches.  Otherwise, and always when off, it arrives as a separate object |
| Shaders as materials | On by default: give each returning object a material named after the 3D-Coat shader it was sent with, filled in from that shader preset's own stored values.  The look cannot come with it - a sculpt shader is 3D-Coat's display shading - and a material you made yourself is never written over |
| Without materials | A pulled model arrives as bare geometry |
| Import at cursor | Off by default. Imports new objects and moves their combined bounding-box centre to the 3D cursor, preserving relative positions. Overrides Replace in place; existing objects are untouched. Blender-side only |
| Replace in place (3D-Coat) | Off by default, in Import options. Applies to the panel's Import. Only an unambiguous registered leaf may be replaced; unrelated same-named objects and branches stay. Automatic AppLink replacement is not yet supported |
| Axis / Scale | Read from 3D-Coat, or forced |
| Match scale on import | On by default: undo the unit conversion recorded when the model was sent.  Off, today's units are used.  A deliberate resize in 3D-Coat is kept either way |
| Modifiers | Export evaluated meshes |
| Skip dialogs | Let 3D-Coat import and export with its current settings |
| Detect / Open folder | Find the exchange folder and prepare the AppLink folder / open it |
| Start 3D-Coat | Launch 3D-Coat so it picks up the queued import |
| Force re-read | Import the last return of this Blender session again, from the copy CoatLink kept |
| Take over queue… | Shown while a send waits behind another job.  Moves that job to a `paused-` folder and publishes yours |
| Unlink selected | Stop tracking, so the next pull becomes a new object |
| Refresh status | The refresh icon next to Copy details updates the open menu after automatic receipt. It does not import anything. |
| Review copies / Keep as copies | Select pending copies in the current view, or dismiss those visible copies while keeping the meshes. Unresolved copies survive later transfers and saving and reopening the file. |
| Apply return to active… | Shown with one return and one plain mesh selected: put the return's mesh on the active object and unlink it |
| Restore previous mesh | Swap back the mesh an update replaced, and unlink the object |
| Copy details / Copy full details | Status and diagnostics to the clipboard, without or with local paths |

## 3D-Coat panel, entry by entry

| Entry | Meaning |
| --- | --- |
| Export / Import | The opening row: hand a model to Blender / import the model Blender queued |
| Export type | `sculpt object` or `paint object`. Both send geometry only |
| Export range | `Selected objects` = the nodes selected in the Sculpt Tree plus their children; `Visible objects` = 3D-Coat's own export |
| Replace in place | Applies only to the panel’s manual Import. Automatic AppLink callbacks always keep existing sculpt nodes. |
| Selected To Voxel | Convert the selected volumes (and their children) to voxels, using 3D-Coat's own S/V badge.  With nothing selected the current node stands in and the status line says so |
| Reduction percent | 0 to 99, removed, not kept; 0 hands the choice back to 3D-Coat's dialog |
| Detect / Open folder / Start Blender | Exchange folder and Blender lookup |
| Remove tool buttons | Removes the room button XML. A custom layout is backed up beside the file. Open Scripts > CoatLink to recreate the default buttons. |
| Refresh statistics | Read size, face count and voxel state again |
| Copy details / Copy full details | Status and statistics to the clipboard, without or with local paths |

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
