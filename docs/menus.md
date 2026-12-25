# The two menus, entry by entry

Both halves are deliberate mirrors of each other: the same sections, in the same order, with
the same words.  Both open with the two action buttons - whatever the panel was opened for,
the thing the add-on exists for is the first row - and the options that shape those buttons
follow under **Export options**, export range first.  Switches share a line with switches, and
anything with a droplist keeps a whole line so its text is not cut off.

| | Blender | 3D-Coat |
| --- | --- | --- |
| Where | one **CoatLink** button in the top bar - the bar holds nothing else | three buttons at the end of the room tool list (Voxels / Paint) |
| The menu | the popover inside that button | the panel opened from the tool strip |
| Actions | the opening row: `Export`, `Import` | the opening row: `Export`, `Import` |
| Options | under **Export options**: `Export range`, `Import as` (voxel by default), `Send to origin`, `Remesh on send`, `Auto`, `Voxel size`, `Adaptivity`, `Resolution`, then what will be sent | the same export-range droplist first, then the reduction percentage - nothing else, because this half hands out what the scene already holds, so where the model lands is the sending side's business |
| Import | under **Import options**: `Auto receive`, `Without materials`, `Replace in place`, `Shaders as materials`, `Import at cursor` | under **Import options**: `Replace in place` (manual imports only), `Selected To Voxel`. No shader-to-material conversion on this side |
| Below that | under **Setup**: `Axis`, `Export scale (0 = auto)`, `Match scale on import`, `Modifiers`, `Skip dialogs`, `Detect`, `Open folder`, `Start 3D-Coat`, `Force re-read`, `Unlink selected`, and `Take over queue…` while a send is waiting.  Under **Status**: the readout, the actions for a return that needs a decision, `Copy details`, `Copy full details` | under **Setup**: `Detect`, `Open folder`, `Start Blender`, `Remove tool buttons`.  Under **Status**: size, face count, voxel-or-surface, `Refresh statistics`, `Copy details`, `Copy full details`, and the queue line |
| Source | `coatlink/` - Blender add-on, 10 files | `coat_side/` - 9 files, plus the tool-button XML the extension writes itself |

The tool-strip buttons keep their longer labels (`Export to Blender`, `Import from Blender`)
because there they stand on their own, outside any menu; the panel's buttons say `Export` and
`Import`, like Blender's.

The 3D-Coat panel is 3D-Coat's **own** dialog (`coat.dialog()...topRight()`), never a window
of ours and never Qt, and its controls are native too, using the layout 3D-Coat's shipped
Autoexport panel uses: `Name,[min,max]` is a number field, `Name,[#a|#b]` a droplist, `Name`
a checkbox.  Controls are labelled through 3D-Coat's own translation table, so the panel
reads `Export range`, `Reduction percent` rather than the identifiers the code uses.

Nothing on the panel explains a control in fine print: the labels say what they do, and the
words and the order of the sections are what make the two halves read as one product.  What
this side has to say about the objects themselves - size, face count, voxel-or-surface, how
much of the tree is still surface - is drawn in **Status**, next to the last action.
`Copy details` carries all of it without local paths; `Copy full details` includes them.

The Blender menu groups those same sections as **fold-out headers** (Blender's own popovers
do it this way): a small header per section, and the body drawn only while it is open.
`Export options`, `Import options` and `Status` start open and `Setup` starts folded - folding is for
putting a long tail away, never for the readout an error has to stay visible in. 3D-Coat's
panel format has no fold, so that side stays one page with the same headings in the same
order; folding is not what makes them the same, the words and the order are.

## Blender menu, entry by entry

| Entry | Meaning |
| --- | --- |
| Export / Import | The opening row: export the selection and queue it / take a returned model now |
| Export range | `Selected objects` (default) or `Visible objects` |
| Lines under Export options | How many meshes will be sent, the active one's size, the unit conversion and where it came from, and whether the export is remeshed |
| Import as | How 3D-Coat opens the mesh (`[vox]` by default, plus `[ppp]`, `[uv]`, `[autopo]`, …) |
| Send to origin | Off by default: send the model to 3D-Coat's world origin instead of from where it sits here.  The active object's own origin becomes `0,0,0`, the rest of the selection keeps its offset from it, and a model that comes back still lands where it was sent from |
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
| Review copies / Keep as copies | Shown when a return was kept separate: select those objects, or accept them as they are |
| Apply return to active… | Shown with one return and one plain mesh selected: put the return's mesh on the active object and unlink it |
| Restore previous mesh | Swap back the mesh an update replaced, and unlink the object |
| Copy details / Copy full details | Status and diagnostics to the clipboard, without or with local paths |

## 3D-Coat panel, entry by entry

| Entry | Meaning |
| --- | --- |
| Export / Import | The opening row: hand a model to Blender / import the model Blender queued |
| Export range | `Selected objects` = the nodes selected in the Sculpt Tree plus their children; `Visible objects` = 3D-Coat's own export |
| Selected To Voxel | Convert the selected volumes (and their children) to voxels, using 3D-Coat's own S/V badge.  With nothing selected the current node stands in and the status line says so |
| Reduction percent | 0 to 99, removed, not kept; 0 hands the choice back to 3D-Coat's dialog |
| Export type | `sculpt object` or `paint object`.  Both send geometry only |
| Detect / Open folder / Start Blender | Exchange folder and Blender lookup |
| Remove tool buttons | Takes the runtime menu and tool entries back out |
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
