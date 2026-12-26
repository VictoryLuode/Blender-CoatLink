# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - a small, predictable Blender <-> 3D-Coat model bridge.

"""Queue separate OBJ batches and apply verified returns in Blender."""

from collections import Counter
import json
import math
import os
import time
import traceback
from datetime import datetime

import bpy
from mathutils import Matrix, Vector

from . import applink, transfer, receipts, geometry
from .inbox import Inbox, Snapshot

ROOT = __package__.split(".")[0]

#: the one format we send with: OBJ carries geometry, UVs and materials without
#: unit ambiguity, and 3D-Coat hands its own FBX back regardless
SEND_FORMAT = "obj"

#: where an object remembers the model it came from, and the name it had when it left.
#: Objects linked by an earlier build carry these under the old module's prefix
#: (`coat_bridge_*`); reads accept both, so an open scene keeps its links across the
#: rename instead of importing a second copy of every model on the next round trip.
#: Writes only ever use the new names.
LINK_KEY = "coatlink_file"
SOURCE_KEY = "coatlink_source_name"
LEGACY_LINK_KEY = "coat_bridge_file"
LEGACY_SOURCE_KEY = "coat_bridge_source_name"

#: the shift a send applied to land the model on the other end's origin, kept on the
#: object that carried it.  No earlier build wrote this one.
OFFSET_KEY = "coatlink_sent_offset"


def link_path(obj):
    """The model file an object is linked to - the new key, or the old build's key."""
    return obj.get(LINK_KEY) or obj.get(LEGACY_LINK_KEY) or ""


def source_alias(obj):
    """The name the object had when it was sent - the new key, or the old build's."""
    return obj.get(SOURCE_KEY) or obj.get(LEGACY_SOURCE_KEY) or ""


def adopt_link(obj):
    """Move an old build's link onto the new keys, the first time we touch the object."""
    for new, old in ((LINK_KEY, LEGACY_LINK_KEY), (SOURCE_KEY, LEGACY_SOURCE_KEY)):
        if not obj.get(new) and obj.get(old):
            obj[new] = obj[old]


def clear_link(obj):
    """Drop the link, whichever build recorded it."""
    for key in (LINK_KEY, LEGACY_LINK_KEY, SOURCE_KEY, LEGACY_SOURCE_KEY, OFFSET_KEY, geometry.BINDING, geometry.RESULT):
        if key in obj.keys():
            del obj[key]

STATE = {
    "target": None,     # {"object": name, "file": path} of the last send
    "seen": {},         # signal file -> mtime already handled
    "last_send": 0.0,
    "last_pull": 0.0,
    "imported_versions": {},  # canonical path -> (mtime_ns, size) successfully imported
    "message": "Ready",
    "log": [],
}


#: Display name only; ownership is tracked separately by instance.
REMESH_MODIFIER = "CoatLink Remesh"
_remesh_owned = []  # exact (object, modifier) instances, never user-owned names


def auto_voxel_size(obj):
    """A voxel size for an object that was not given one.

    About 64 voxels across its largest dimension: fine enough to keep the shape,
    coarse enough that a metre-scale model does not become millions of faces.
    """
    try:
        biggest = max(obj.dimensions)
    except Exception:
        biggest = 0.0
    return biggest / 64.0 if biggest else 0.01


def add_remesh(objects, voxel_size=0.0, adaptivity=0.0):
    """Put a voxel Remesh modifier on every mesh in `objects`; returns the count.

    Non-destructive on purpose: it changes what the export writes, not the mesh in
    the scene, and `remove_remesh` takes it off again after the export.  A failure on
    one object is logged and skipped rather than stopping the send.
    """
    added = 0
    for obj in objects:
        if getattr(obj, "type", "") != "MESH":
            continue
        try:
            modifier = obj.modifiers.new(REMESH_MODIFIER, "REMESH")
            _remesh_owned.append((obj, modifier))
            modifier.mode = "VOXEL"
            modifier.voxel_size = voxel_size if voxel_size > 0 else auto_voxel_size(obj)
            try:
                modifier.adaptivity = min(1.0, max(0.0, adaptivity))
            except Exception:
                pass                  # older builds without the option still remesh
            added += 1
        except Exception as error:                 # never let this stop a send
            remove_remesh([obj])
            _log("remesh: skipped %s (%s)" % (obj.name, error))
    return added


def remove_remesh(objects):
    """Take our modifier off again, and only ours."""
    for obj, modifier in list(_remesh_owned):
        try:
            if obj not in objects:
                continue
            obj.modifiers.remove(modifier)
        except ReferenceError:
            pass  # object/modifier was already removed by the host
        else:
            _remesh_owned.remove((obj, modifier))
            continue
        _remesh_owned.remove((obj, modifier))


def prefs(context=None):
    ctx = context or bpy.context
    addons = getattr(ctx.preferences, "addons", None)
    if addons is None:
        return None
    entry = addons.get(ROOT)
    return entry.preferences if entry else None


def status(context=None):
    return STATE["message"]


#: the record of what has already been imported, kept in the exchange folder
HISTORY_NAME = "pull-history.json"
_HISTORY_LOADED = [False]


def _history_path(p):
    """Where the between-sessions pull record lives.

    In the exchange folder we own rather than in Blender's config: it describes
    these files, so clearing the folder should clear it too.
    """
    root = applink.exchange_roots(p.exchange_folder)[0]
    folder = applink.ensure_app_folder(root)
    # a record written under the old folder name describes these very same files
    return applink.carry_legacy_file(root, HISTORY_NAME, folder)


def load_history(p, force=False):
    """Recall what earlier sessions already handled.

    Without this, restarting Blender forgets everything and the return file still
    sitting in the exchange folder is imported a second time - the duplicate
    import the user reported.  Only files that are already on disk are recalled,
    and a model whose version changed is imported normally again.
    """
    root = applink.exchange_roots(p.exchange_folder)[0]
    if STATE.get("history_root") != root:
        STATE.update(history_root=root, seen={}, imported_versions={}, receipts={})
        _HISTORY_LOADED[0] = False
        INBOX.clear()
    if _HISTORY_LOADED[0] and not force:
        return STATE["seen"], STATE["imported_versions"]
    try:
        with open(_history_path(p), encoding="utf-8") as stream:
            data = json.load(stream)
        for key, record in (data.get("receipts") or {}).items():
            if isinstance(record, dict) and isinstance(record.get("names"), list):
                STATE.setdefault("receipts", {}).setdefault(key, record)
        for signal, mtime in (data.get("seen") or {}).items():
            STATE["seen"].setdefault(signal, mtime)
        for key, version in (data.get("imported_versions") or {}).items():
            if isinstance(version, list) and len(version) in (2, 3):
                STATE["imported_versions"].setdefault(key, tuple(version))
    except (AttributeError, OSError, ValueError, TypeError):
        pass                    # no record yet, or a damaged one: import normally
    _HISTORY_LOADED[0] = True
    return STATE["seen"], STATE["imported_versions"]


def save_history(p):
    """Write the record atomically.  Unwritable folders must not break a pull."""
    try:
        path = _history_path(p)
        payload = {"seen": STATE["seen"], "receipts": STATE.get("receipts", {}),
                   "imported_versions": {key: list(value)
                                         for key, value in STATE["imported_versions"].items()}}
        receipts.write(path, payload)
        return True
    except (OSError, TypeError, ValueError):
        return False


#: what the after-import helper writes on every run, in the shared log
AFTER_IMPORT_MARK = "after-import ran"


def after_import_seen(roots=None):
    """Did 3D-Coat run the after-import step since our last send?

    True means dated execution evidence after the last send; False means unconfirmed,
    not proof of non-execution. None means no send or an unreadable log.
    This is diagnostic evidence, not a per-job success receipt.

    The helper's own marker is checked first, because it is the one record that
    survives a machine where the shared log cannot be reached from inside 3D-Coat -
    and because "the step never ran" and "it ran but could not write anything" used
    to look exactly the same from out here.
    """
    sent = STATE.get("last_send") or 0.0
    if not sent:
        return None
    for root in roots or []:
        for marker in applink.after_import_markers(root):
            try:
                if os.path.isfile(marker) and os.path.getmtime(marker) >= sent - 1.0:
                    return True
            except OSError:
                continue
    try:
        with open(applink.shared_log_path(), "rb") as handle:
            handle.seek(0, os.SEEK_END)
            start = max(0, handle.tell() - 65536)
            handle.seek(start)
            if start:
                handle.readline()  # discard a partial first line
            tail = handle.read(65536).decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in reversed(tail):
        fields = line.split("|", 2)
        if (len(fields) != 3 or fields[1].strip() != "3dcoat"
                or not fields[2].strip().startswith(AFTER_IMPORT_MARK + ":")):
            continue
        stamp = fields[0].strip()
        try:
            when = datetime.fromisoformat(stamp).timestamp()
        except ValueError:
            continue
        if sent <= when <= time.time():
            return True
    return False


def refresh_diagnostics(context, *, full=False):
    p = prefs(context)
    if p is None:
        return []
    root = applink.exchange_roots(p.exchange_folder)[0]
    info = applink.coat_state()
    STATE["coat"] = info
    lines = []
    peer_root = info.get("exchange")
    same = peer_root and os.path.normcase(os.path.realpath(root)) == os.path.normcase(os.path.realpath(peer_root))
    lines.append("Exchange: " + ("matches" if same else "different roots" if peer_root else "unconfirmed"))
    lines.append("3D-Coat: %s, menu %s" % (
        info.get("build") or "unknown build", "confirmed" if info.get("menu") else "unconfirmed"))
    try:
        when = float(info.get("reported_at") or 0)
        updated = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(when)) if when else "never"
    except (ValueError, TypeError, OverflowError, OSError):
        updated = "unknown"
    lines.append("Units: %s x%s, swap Y/Z: %s" % (
        info.get("scene_units") or "unknown", info.get("scene_scale"), info.get("swap_yz")))
    lines.append("Reported: " + updated)
    source = info.get("source")
    if isinstance(source, str) and os.path.isabs(source):
        script = os.path.join(os.path.dirname(source), "CoatLink_Setup.py")
    else:
        script = "UserPrefs/Scripts/cExtensions/CoatLink/CoatLink_Setup.py"
    lines.append("Scripts > Run Script: " + script)
    lines.append("Blender log: " + applink.shared_log_path())
    if full:
        from . import bl_info
        build = receipts.build_id(os.path.dirname(__file__))
        lines.insert(0, "Blender %s, CoatLink %s (%s)" % (
            bpy.app.version_string, ".".join(map(str, bl_info["version"])), build))
        running = applink.is_coat_running()
        process = "unknown" if running is None else "running" if running else "not detected"
        lines.insert(1, "3D-Coat process: " + process)
        STATE["diagnostics"] = lines
    return lines


def review_copies(objects):
    return [obj for obj in objects if not obj.library and not obj.override_library
            and geometry.RESULT in obj and geometry.read(obj, geometry.RESULT).get("review")]


def refresh_reviews():
    previous = len(STATE.get("review", ()))
    STATE["review"] = [obj.name for obj in review_copies(bpy.data.objects)]
    if previous != len(STATE["review"]) and not bpy.app.background:
        for window in getattr(bpy.context.window_manager, "windows", ()):
            for area in getattr(window, "global_areas", ()):
                if area.type == "TOPBAR":
                    area.tag_redraw()


def replay(context):
    last = INBOX.last
    if not last:
        raise RuntimeError("No return snapshot in this file session")
    imported = _import_and_link(context, last.original, last, replay=True)
    message = "Re-read last return: " + ", ".join(imported)
    _set_message(message)
    return message


def short_name(name, limit=24):
    """Keep suffixes visible so numbered duplicates are distinguishable."""
    return name if len(name) <= limit else name[:limit - 6] + "…" + name[-5:]


def preview(context, p, objects):
    """A size reference and the effects of this export, using only cached units."""
    if not objects:
        return ["Select a mesh or choose Visible objects" if p.scope != "scene" else "No visible mesh"]
    active = context.view_layer.objects.active
    obj = active if active in objects else objects[0]
    cm = getattr(context.scene.unit_settings, "scale_length", 1) * 100.0
    name = short_name(obj.name, 18)
    lines = ["%s: %.4g × %.4g × %.4g cm" % (name, *(value * cm for value in obj.dimensions))]
    info = STATE.get("coat") or {}
    if p.coat_scale:
        scale = "×%g (manual)" % p.coat_scale
    elif units_factor(info)[0] is not None:
        scale = "×%g (%s)" % (transfer_scale(context, info=info)[0], info["scene_units"])
    else:
        scale = "Units unconfirmed"
    if geometry.remeshing(p):
        hint = "Voxel ~%.5g BU" % geometry.size_hint(obj, p)
    else:
        hint = "Apply modifiers" if p.apply_modifiers else "Keep topology"
    lines.append("%s   ·   %s" % (hint, scale))
    return lines


def detail_lines(context=None):
    p = prefs(context)
    if p is None:
        return ["Add-on preferences unavailable"]
    roots = applink.exchange_roots(p.exchange_folder)
    lines = ["Job file: %s" % applink.import_txt(roots[0])]
    lines.append("Model folder: %s" % applink.app_folder(roots[0]))
    for extra in roots[1:]:
        lines.append("Also watching: %s" % applink.app_folder(extra))
    target = STATE["target"]
    lines.append("Target object: %s" % (target["object"] if target else "none"))
    if STATE.get("last_export_scale"):
        lines.append(STATE["last_export_scale"])
    seen = after_import_seen(roots)
    if seen is True:
        lines.append("After-import step: 3D-Coat ran it")
    elif STATE.get("last_send"):
        lines.append("After-import step: not confirmed (no readable dated record)")
    lines.append("Last send %s / last pull %s" % (_stamp(STATE["last_send"]), _stamp(STATE["last_pull"])))
    linked = [obj for obj in bpy.data.objects if link_path(obj)]
    lines.append("Linked objects: %s" % (", ".join(obj.name for obj in linked) or "none"))
    lines += refresh_diagnostics(context or bpy.context, full=True)
    lines += STATE.get("result") or []
    lines += STATE["log"][-3:]
    return lines


#: how many of 3D-Coat's scene units one metre is, keyed by what
#: Scene.GetSceneUnits() reports
UNITS_PER_METRE = {
    "METERS": 1.0, "METER": 1.0, "M": 1.0,
    "CENTIMETERS": 100.0, "CENTIMETER": 100.0, "CM": 100.0,
    "MILLIMETERS": 1000.0, "MILLIMETER": 1000.0, "MM": 1000.0,
    "INCHES": 39.3700787, "INCH": 39.3700787,
    "FEET": 3.2808399, "FOOT": 3.2808399,
}

def units_factor(info=None):
    state = applink.coat_state() if info is None else info
    units = str(state.get("scene_units") or "").strip().upper()
    factor = UNITS_PER_METRE.get(units.replace("METRE", "METER"))
    if factor is None:
        return None, "3D-Coat has not reported its units yet (%s)" % (units or "nothing")
    try:
        scene_scale = float(state.get("scene_scale"))
    except (TypeError, ValueError, OverflowError):
        scene_scale = 0.0
    if (isinstance(state.get("scene_scale"), bool) or not math.isfinite(scene_scale * factor)
            or scene_scale <= 0):
        return None, "Invalid 3D-Coat scene scale"
    return factor * scene_scale, "3D-Coat units=%s" % units


def transfer_scale(context, info=None):
    """(factor, where it came from): Blender units -> 3D-Coat scene units.

    Why a model used to arrive small: Blender writes metres, 3D-Coat's scene is
    in centimetres, so 3D-Coat read the file 100x smaller than intended.  That is
    a **unit conversion** - not the scene scale, which is 1.0 on the machines
    seen so far, which is why reading scene_scale alone fixed nothing.  A value
    in `3D-Coat scale` overrides the calculation.
    """
    p = prefs(context)
    if p is not None and p.coat_scale > 0:
        return float(p.coat_scale), "set here"
    factor, note = units_factor(info)
    if factor is None:
        return 1.0, note
    metres = 1.0
    settings = getattr(getattr(context, "scene", None), "unit_settings", None)
    try:
        metres = float(getattr(settings, "scale_length", 1.0) or 1.0)
    except (TypeError, ValueError):
        metres = 1.0
    return factor * metres, note


#: formats that declare their own axes AND units (FBX does: unit scale plus
#: up-axis).  For those the file decides and the bridge keeps its hands off -
#: converting a second time is how a model ends up rotated or 100x off twice.
SELF_DESCRIBING_AXES = ("fbx",)


def axis_swap(context, p=None, fmt=None, info=None):
    """True/False/None for the axis convention; None = leave it to the file.

    OBJ has no axis metadata, so there the bridge must say which convention the
    file is in - one rule, used for the export and the import alike, which is
    what keeps the two directions from drifting apart.  FBX declares its own
    axes, so overriding them there is how a model ends up rotated twice.
    """
    if fmt in SELF_DESCRIBING_AXES:
        return None
    p = p or prefs(context)
    if p is None:
        return None
    if p.axis_mode == "swap":
        return True
    if p.axis_mode == "normal":
        return False
    reported = (applink.coat_state() if info is None else info).get("swap_yz")
    return None if reported is None else bool(reported)


def send(context):
    """Produce an immutable outbound model. Publish or wait behind an occupied job."""
    p = prefs(context)
    if p is None:
        raise RuntimeError("add-on preferences unavailable")
    roots = applink.exchange_roots(p.exchange_folder)
    primary = roots[0]
    if not os.path.isdir(primary):
        raise RuntimeError("exchange folder not found: %s (press Detect in the panel)" % primary)
    objects, scope = _send_objects(context, p.scope == "scene")
    active = context.view_layer.objects.active
    if active not in objects:
        active = objects[0]
    if not transfer.ensure_module(SEND_FORMAT):
        raise RuntimeError(transfer.missing_reason(SEND_FORMAT) or "OBJ unavailable")
    context.view_layer.update()
    units = applink.coat_state()
    STATE["coat"] = units
    if not p.coat_scale:
        peer = units.get("exchange")
        if peer and (not isinstance(peer, str) or
                     os.path.normcase(os.path.realpath(primary)) != os.path.normcase(os.path.realpath(peer))):
            raise RuntimeError("Different exchange folders. Check Detect and Setup > Export scale.")
        factor, reason = units_factor(units)
        if factor is None:
            raise RuntimeError("Check Setup > Export scale or run CoatLink_Setup.py in 3D-Coat. " + reason)
    scale, source = transfer_scale(context, info=units)
    if not math.isfinite(scale) or scale <= 0:
        raise RuntimeError("Check Setup > Export scale")
    swap = (units.get("swap_yz") if p.axis_mode == "auto"
            else axis_swap(context, p, SEND_FORMAT))
    for root in roots:
        applink.ensure_app_folder(root)
    job = geometry.job(context, objects, active, p, scale, swap, units)
    job["time"] = time.time()
    folder = applink.app_folder(primary)
    path = receipts.model(folder, "send", job["id"])
    overrides = dict(global_scale=scale, export_materials=not geometry.remeshing(p))
    overrides.update(transfer.axis_overrides(SEND_FORMAT, "export", swap))
    keys = (LINK_KEY, SOURCE_KEY, OFFSET_KEY, geometry.BINDING)
    owners = [(obj, keys) for obj in objects] + [(context.scene, (geometry.PROJECT, geometry.SCENE))]
    previous = [(obj, key, obj.get(key)) for obj, keys in owners for key in keys]
    try:
        with geometry.export_copies(context, objects, job, p) as copies:
            dropped = transfer.export_model(path, SEND_FORMAT, copies, geometry.remeshing(p), overrides)
            if "global_scale" in dropped and scale != 1:
                raise RuntimeError("OBJ exporter cannot apply Export scale")
            geometry.label_export(path, copies, job)
        inspected = receipts.stamp(path)
        job["version"] = receipts.fingerprint(path)
        receipts.write(receipts.manifest(path), job)
        geometry.bind(context, objects, job, path)
        receipts.write(path + ".pending", {"id": job["id"]})
    except Exception:
        for owner, key, value in previous:
            if value is not None:
                owner[key] = value
            elif key in owner:
                del owner[key]
        for failed in (path, os.path.splitext(path)[0] + ".mtl", receipts.manifest(path), path + ".pending"):
            receipts.discard(failed)
        raise

    item = next(row for row in job["objects"] if row["name"] == active.name)
    STATE["target"] = {"object": active.name, "file": path, "id": job["id"],
                       "version": job["version"], "diagonal": item["diagonal"]}
    STATE["last_send"] = job["time"]
    STATE["last_export_scale"] = "Last export: x%s (%s)" % (_trim(scale), source)
    STATE["last_error"] = ""
    STATE["panel_message"] = None
    STATE["queued"] = True
    try:
        def just_exported(queued, version):
            if queued == path and version == job["version"] and receipts.stamp(path) == inspected:
                return True
            return INBOX.check_send(queued, version)
        published = applink.dispatch(primary, check=just_exported)
    except (OSError, RuntimeError) as exc:
        _log("queued for retry: %s" % exc)
        published = ""
    STATE["queued"] = published != path
    where = ["x%s (%s)" % (_trim(scale), source)]
    try:
        stale = bool(units) and time.time() - float(units.get("reported_at") or 0) > 3600
    except (ValueError, TypeError, OverflowError):
        stale = True
    if stale and not p.coat_scale:
        where.append("unit report may be stale - press Detect")
    if swap is not None:
        where.append("swap Y/Z" if swap else "Y up")
    if job["at_origin"]:
        where.append("to origin " + _vector_text(Vector(item["offset"])))
    if item["remeshed"]:
        where.append("remeshed")
    action = "Queued behind another job" if STATE["queued"] else "Sent"
    note = "%s %s (%d objects) (%s) [%s]" % (action, active.name, len(objects), scope, ", ".join(where))
    if not STATE["queued"]:
        note += " - waiting for 3D-Coat"
    _set_message(note)
    # Keep the complete transfer record for diagnostics, including the active
    # object, while the menu gives priority to actionable warnings.
    brief = "Queued behind another job" if STATE["queued"] else "Sent · Waiting for 3D-Coat"
    if stale and not p.coat_scale:
        brief += ". Unit report may be stale. Press Detect."
    STATE["panel_message"] = brief
    _log("sent %s: %s" % (os.path.basename(path), note))
    if dropped:
        STATE["log"].append("dropped unsupported options: %s" % ", ".join(dropped))
    return path


def advance_queue(context, take_over=False, *, background=False):
    p = prefs(context)
    root = applink.exchange_roots(p.exchange_folder)[0]
    if time.monotonic() - STATE.get("checked", -100) > 15:
        STATE["checked"] = time.monotonic()
        STATE["coat"] = applink.coat_state()
    path = applink.dispatch(root, take_over=take_over, check=INBOX.check_send if background else None)
    STATE["queue_error"] = ""
    target = STATE.get("target") or {}
    if path and path == target.get("file"):
        STATE["queued"] = False
        _set_message("Sent %s - waiting for 3D-Coat" % target["object"])
    if target.get("file") and target.get("version") and STATE["last_send"] > STATE["last_pull"]:
        receipt = receipts.received(target["file"], "3dcoat", target["version"])
        if receipt and STATE["message"].startswith(("Sent ", "Job picked up", "Queued behind ")):
            STATE["queued"] = False
            _set_message("3D-Coat received %s - waiting for return" % target["object"])
        elif (not receipt and STATE["message"].startswith("Sent ")
              and not os.path.exists(applink.import_txt(root))):
            _set_message("Job picked up, receipt unconfirmed: " + target["object"])
    return path


PULLING = [False]
INBOX = Inbox()


def reset_session():
    """A persistent timer must never carry an unsaved source across file loads."""
    INBOX.clear()
    _HISTORY_LOADED[0] = False
    STATE.update(target=None, seen={}, last_send=0., last_pull=0., imported_versions={},
                 message="Ready", log=[], last_error="", queued=False, last_export_scale="",
                 history_root="", diagnostics=[], summary="", review=[], result=[], coat={},
                 counts=(0, 0, 0), panel_message=None,
                 checked=-100, queue_error="", receipts={})


def pull(context, force=False, *, background=False, expected_job=None):
    if PULLING[0]:
        return ["a pull is already running - skipped"]
    PULLING[0] = True
    try:
        return _pull_once(context, force, background, expected_job)
    finally:
        PULLING[0] = False


#: (path, size, mtime) we have already written a traceback for.  A returned model can
#: arrive in pieces, and one trip used to fill the log with 50 identical tracebacks,
#: burying the one that mattered.
_TRACED = {}

#: how long to give a file that is still being written before importing it anyway
SETTLE_SECONDS = 0.1
SETTLE_TRIES = 3


def settled(path):
    """Manual imports wait briefly. Automatic imports use the next timer tick."""
    last = None
    for _ in range(SETTLE_TRIES):
        try:
            stat = os.stat(path)
        except OSError:
            return False
        current = (stat.st_size, stat.st_mtime_ns)
        if last == current:
            return True
        last = current
        time.sleep(SETTLE_SECONDS)
    return False


def _trace_once(key, version):
    """True the first time this exact file version fails, False afterwards."""
    if _TRACED.get(key) == version:
        return False
    _TRACED[key] = version
    if len(_TRACED) > 64:
        del _TRACED[next(iter(_TRACED))]
    return True


def _already_imported(key, version):
    history = STATE["imported_versions"]
    known = history.get(key)
    if known == version or (known and len(known) == 2 and known == version[:2]):
        return True
    # Mirrors of a legacy return carry the same basename, file time AND bytes.
    # Copies of a batch can have a fresh local timestamp in a second Exchange root.
    # Reused legacy filenames still need the timestamp as well as the content.
    batch = receipts.parse_model(key)[1]
    for path, stamp in history.items():
        if os.path.basename(path) != os.path.basename(key):
            continue
        if stamp == version or (batch and stamp[1:] == version[1:]):
            return True
    return False


def retry_receipt(context, snapshot, key, messages):
    """Retry a failed confirmation without applying the same geometry again."""
    if not snapshot.unchanged():
        return False
    pending = STATE.setdefault("receipts", {}).get(key)
    if pending and pending.get("version") == snapshot.version:
        try:
            if not receipts.acknowledge(snapshot.original, "blender", snapshot.version,
                                        pending["names"], verified=True):
                raise OSError("version check failed")
        except OSError as exc:
            messages.append("Receipt pending: %s" % exc)
            return False
        STATE["receipts"].pop(key, None)
        save_history(prefs(context))
        messages.append("Return confirmed without reimporting")
    return True


def _deliver(context, path, force, background, messages, completed, expected_job):
    key = os.path.normcase(os.path.realpath(path))
    stamp = receipts.stamp(path)
    if background and INBOX.suspended.get(path) == stamp:
        return False
    snapshot = None
    try:
        if not background and not settled(path):
            raise BlockingIOError("file is still being written")
        snapshot = INBOX.fetch(path, not _strip_enabled(), background)
        if snapshot is None:
            return False
        if expected_job is not None and not snapshot.matches_job(expected_job):
            messages.append("Unrelated return left queued: " + os.path.basename(path))
            return False
        stamp = snapshot.stamp
        version = (stamp[0], stamp[1], snapshot.version["sha256"])
        if not force and (_already_imported(key, version) or receipts.received(path, "blender", snapshot.version)):
            return retry_receipt(context, snapshot, key, messages)
        imported = _import_and_link(context, path, snapshot)
        if not imported:
            raise ValueError("no mesh objects")
        versions = STATE["imported_versions"]
        versions.pop(key, None)
        versions[key] = version
        while len(versions) > 256:
            del versions[next(iter(versions))]
        STATE["last_pull"] = time.time()
        INBOX.remember(snapshot)
        remembered, snapshot = snapshot, None
        warning = ""
        confirmed = False
        try:
            if not remembered.unchanged():
                messages.append("Pulled previous version. New model waiting.")
                save_history(prefs(context))
                return False
            confirmed = receipts.acknowledge(path, "blender", remembered.version, imported, verified=True)
        except OSError as exc:
            _log("receipt failed: %s" % exc)
        if not confirmed:
            STATE.setdefault("receipts", {})[key] = {"version": remembered.version, "names": imported}
            warning += " - receipt pending, notification retained"
        else:
            STATE.setdefault("receipts", {}).pop(key, None)
        if not save_history(prefs(context)):
            warning += " - history unavailable"
        names = ", ".join(imported[:3]) + (" ..." if len(imported) > 3 else "")
        message = "Pulled %s from %s (%d objects)%s" % (
            names, os.path.basename(path), len(imported), warning)
        messages.append(message)
        if not warning:
            completed.add(message)
        return confirmed
    except (BlockingIOError, FileNotFoundError):
        messages.append("Waiting for complete model: " + os.path.basename(path))
    except Exception as exc:
        name = os.path.basename(path)
        message = "import failed for %s: %s" % (name, exc)
        if _trace_once(key, stamp):
            _log("import traceback:\n%s" % traceback.format_exc().strip())
        if isinstance(exc, ValueError):
            INBOX.suspended[path] = stamp
            message += " - check the file and press Import to retry"
        messages.append(message)
        STATE["last_error"] = message
    finally:
        if snapshot:
            snapshot.close()
    return False


def _pull_once(context, force, background, expected_job):
    p = prefs(context)
    if p is None:
        raise RuntimeError("add-on preferences unavailable")
    roots = applink.exchange_roots(p.exchange_folder)
    load_history(p)
    STATE["last_error"] = ""
    messages, done, reports, completed = [], {}, [], set()
    folder = applink.app_folder(roots[0])
    signals = [s for s in applink.signal_files(roots) if os.path.isfile(s) and not os.path.islink(s)]
    if not signals and not force:
        if INBOX.jobs or INBOX.observed:
            for path in set(INBOX.jobs) | set(INBOX.observed):
                INBOX.cancel(path)
        return []
    os.makedirs(folder, exist_ok=True)
    with receipts.lock(folder, "receive"):
        # Another Blender may have finished this exact job while we were waiting.
        load_history(p, force=True)
        for signal in signals:
            try:
                expected = receipts.fingerprint(signal)
                paths = list(dict.fromkeys(applink.read_export_paths(signal)))
                if not paths or not receipts.matches(signal, expected):
                    continue
            except OSError:
                continue
            if expected_job is not None and (len(paths) != 1
                                             or receipts.parse_model(paths[0])[0] not in ("return", "back")):
                messages.append("Unrelated notification left queued")
                continue
            complete = True
            for path in paths:
                if not _is_ours(path, roots):
                    if not background or STATE["seen"].get(signal) != expected["mtime_ns"]:
                        messages.append("Ignored export.txt outside our own folder: " + os.path.basename(path))
                        STATE["seen"][signal] = expected["mtime_ns"]
                    complete = False
                    continue
                if receipts.parse_model(path)[0] == "send":
                    messages.append("Ignored outbound model: " + os.path.basename(path))
                    continue
                if os.path.splitext(path)[1].lower().lstrip(".") not in transfer.FORMATS:
                    complete = False
                    continue
                if not os.path.isfile(path):
                    messages.append("returned file is missing: " + os.path.basename(path))
                    complete = False
                    continue
                if path not in done:
                    try:
                        previous = INBOX.last
                        done[path] = _deliver(context, path, force, background, messages,
                                              completed, expected_job)
                        if INBOX.last is not previous:
                            reports.append((STATE["counts"], STATE["result"]))
                    except OSError as exc:
                        messages.append("Waiting for %s: %s" % (os.path.basename(path), exc))
                        done[path] = False
                complete = complete and done[path]
            if complete:
                receipts.consume(signal, expected)
        for path in set(INBOX.jobs) | set(INBOX.observed):
            if path not in done:
                INBOX.cancel(path)
    if len(reports) > 1:
        _summarize(tuple(map(sum, zip(*(counts for counts, _ in reports)))))
        STATE["result"] = [line for _, lines in reports for line in lines]
    if messages:
        # A later success must not hide an earlier warning from another signal.
        text = STATE["last_error"] or next((m for m in reversed(messages) if m not in completed), messages[-1])
        if not background or text != STATE.get("message"):
            _set_message(text)
            # A complete pull already has a summary and per-object details. Keep
            # the full filenames in the log, and never hide a warning or error.
            if text in completed:
                STATE["panel_message"] = ""
            for message in messages:
                _log("pull: " + message)
    return messages


def export_meshes(context, whole_scene):
    """Preview, button availability and export must agree, including local views."""
    objects = context.visible_objects if whole_scene else context.selected_objects
    return [obj for obj in objects if obj.type == "MESH"]


def _send_objects(context, whole_scene=False):
    """The selected range never expands implicitly."""
    objects = export_meshes(context, whole_scene)
    if not objects:
        if whole_scene:
            raise RuntimeError("no visible mesh object in the scene")
        raise RuntimeError("Select a mesh or choose Visible objects")
    return objects, "visible objects" if whole_scene else "selection"


def _summarize(counts):
    STATE["counts"] = counts
    updated, created, pending = counts
    # Review copies are a subset of the new meshes.
    parts = ((updated, "updated"), (created - pending, "new"), (pending, "to review"))
    STATE["summary"] = " · ".join("%d %s" % (n, label) for n, label in parts if n)


def _import_and_link(context, path, snapshot=None, replay=False):
    """Stage and validate a whole return before committing any original data."""
    if snapshot is None:
        local = Snapshot(path, not _strip_enabled())
        try:
            return _import_and_link(context, path, local)
        finally:
            local.close()
    p = prefs(context)
    at_cursor = bool(getattr(p, "import_at_cursor", False))
    replace = _replace_enabled() and not at_cursor
    fmt = transfer.format_from_path(path)
    if not transfer.ensure_module(fmt):
        raise RuntimeError(transfer.missing_reason(fmt) or "Importer unavailable")
    options = snapshot.settings
    info = options.get("coat")
    if not isinstance(info, dict) or not info:
        info = None
    match = getattr(p, "match_scale", True)
    conversion = receipts.valid_conversion(options)
    swap = options["swap"] if conversion else axis_swap(context, fmt=fmt, info=info)
    overrides = transfer.axis_overrides(fmt, "import", swap)
    factor = options["scale"] if match and conversion else transfer_scale(context, info=info if match else None)[0]
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("Invalid transfer scale")
    if fmt not in SELF_DESCRIBING_AXES:
        overrides["global_scale"] = 1.0 / factor
    saved = geometry.selected(context)
    before = {geometry.session_id(o) for o in bpy.data.objects}
    meshes = {geometry.session_id(m) for m in bpy.data.meshes}
    materials = {geometry.session_id(m) for m in bpy.data.materials}
    changes = geometry.Changes()
    try:
        imported, dropped = transfer.import_model(snapshot.path, fmt, overrides)
        if "global_scale" in dropped and factor != 1 and fmt not in SELF_DESCRIBING_AXES:
            raise RuntimeError("Importer cannot reverse the transfer scale")
        if dropped:
            _log("dropped import options: " + ", ".join(dropped))
        arriving = []
        for obj in list(bpy.data.objects):
            if geometry.session_id(obj) in before:
                continue
            if obj.type != "MESH":
                bpy.data.objects.remove(obj, do_unlink=True)
                continue
            if not obj.data.vertices and not snapshot.owners:
                _log("dropped an empty group: %s" % obj.name)
                bpy.data.objects.remove(obj, do_unlink=True)
                continue
            if not obj.data.vertices or not all(map(math.isfinite, geometry.bulk(obj.data.vertices, "co", 3, "f"))):
                raise ValueError("Empty or invalid incoming mesh")
            alias = snapshot.labels.get(obj.name, obj.name)
            arriving.append((obj, alias))
        if not arriving:
            raise ValueError("the import produced nothing we can see")
        context.view_layer.update()
        owners = [snapshot.owners.get(alias, {}) for obj, alias in arriving]
        conversions = set()
        # The OBJ importer applies one conversion to the entire file. A sculpt
        # scene may contain volumes from jobs with different units and up axes.
        for (obj, _), owner in zip(arriving, owners):
            scale = owner["scale"] if owner and match else factor
            swapped = owner.get("swap", swap)
            conversions.add((scale, bool(swapped)))
            if scale != factor or bool(swapped) != bool(swap):
                angle = (bool(swap) - bool(swapped)) * math.pi / 2
                adjust = Matrix.Rotation(angle, 4, "X") @ Matrix.Scale(factor / scale, 4)
                obj.matrix_world = adjust @ obj.matrix_world
        if conversions != {(factor, bool(swap))}:
            context.view_layer.update()
        if at_cursor:
            points = [obj.matrix_world @ Vector(c) for obj, _ in arriving for c in obj.bound_box]
            centre = Vector([(min(v[i] for v in points) + max(v[i] for v in points)) / 2 for i in range(3)])
            translation = Matrix.Translation(context.scene.cursor.location - centre)
            matrices = [(obj, translation @ obj.matrix_world) for obj, _ in arriving]
            for obj, matrix in matrices:
                obj.matrix_world = matrix
            context.view_layer.update()

        targets = geometry.index(context)[0] if replace and snapshot.owners else {}
        counts = Counter(owner.get("id") for owner in owners)
        placements, names, notes = [], [], []
        conflicts = 0
        for (obj, alias), owner in zip(arriving, owners):
            if _strip_enabled():
                obj.data.materials.clear()
            target, record = None, {}
            if not replace:
                reason = "at cursor" if at_cursor else "replace is off"
            elif owner and counts[owner.get("id")] > 1:
                reason = "ambiguous source"
            else:
                target, record, reason = geometry.candidate(context, targets, owner)
            if not reason:
                result = geometry.prepare(target, obj, record)
                if result is not None:
                    changes.stage(target, obj, result, path)
                    notes.append("%s: %d -> %d vertices, origin kept" % (
                        target.name, len(target.data.vertices), len(result.vertices)))
                    names.append(target.name)
                    continue
                reason = "topology changed"
            if replace:
                conflicts += 1
                if target is not None and record.get("offset"):
                    obj.matrix_world = Matrix.Translation(Vector(record["offset"])) @ obj.matrix_world
            obj.name = record.get("name") or alias
            obj[LINK_KEY] = path
            obj[SOURCE_KEY] = alias
            obj[geometry.RESULT] = json.dumps({"reason": reason, "alias": alias, "review": replace,
                                               "matched": target is not None, "owner": owner.get("id", ""),
                                               "batch": owner.get("batch", "")})
            placements.append((obj, alias))
            notes.append("%s: new, %d vertices (%s)" % (obj.name, len(obj.data.vertices), reason))
            names.append("%s (%s)" % (obj.name, reason))

        file_materials = [m for m in bpy.data.materials if geometry.session_id(m) not in materials]
        if not _strip_enabled() and snapshot.shaders:
            _apply_shader_materials(path, placements, file_materials, lookup=snapshot.shaders)
        if not replay and not snapshot.unchanged():
            raise BlockingIOError("model changed during import")
        changes.commit()
    except Exception:
        changes.rollback()
        for obj in list(bpy.data.objects):
            if geometry.session_id(obj) not in before:
                bpy.data.objects.remove(obj, do_unlink=True)
        raise
    finally:
        geometry.restore_selection(context, saved)
        for mesh in list(bpy.data.meshes):
            if geometry.session_id(mesh) not in meshes:
                geometry.discard_mesh(mesh)
        for mat in list(bpy.data.materials):
            if geometry.session_id(mat) not in materials and not mat.users:
                bpy.data.materials.remove(mat)
    _summarize((len(changes.pending), len(placements), conflicts))
    refresh_reviews()
    if len(conversions) > 1:
        notes.append("Applied units and axes from %d source settings" % len(conversions))
    else:
        notes.append("Import scale x%s" % _trim(1.0 / next(iter(conversions))[0]))
    STATE["result"] = notes
    return names


#: what a material this bridge made carries: the shader it stands for (which doubles
#: as the marker that the material is ours to replace) and the preset's parameters
SHADER_KEY = "coatlink_shader"
SHADER_PARAMS_KEY = "coatlink_shader_params"

def _shader_materials_enabled():
    p = prefs()
    return True if p is None else bool(getattr(p, "shader_materials", True))


def _without_suffix(name):
    """Blender's ".001" collision suffix dropped, for looking a node name up."""
    head, dot, tail = name.rpartition(".")
    return head if dot and tail.isdigit() else name


def _read_shader_map(path):
    """The {node: entry} map the 3D-Coat half wrote beside the model; {} when none."""
    where = applink.shader_map_path(path)
    if not where or not os.path.isfile(where):
        return {}
    try:
        with open(where, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        _log("shader map unreadable (%s): %s" % (where, exc))
        return {}
    nodes = data.get("nodes") if isinstance(data, dict) else None
    return nodes if isinstance(nodes, dict) else {}


def _shader_colour(value):
    """(r, g, b) from the preset's "FFE1AE75" - 8 hex digits, alpha first.

    A preset stores the colour as it shows it (display-referred); Blender's base
    colour is linear, so it is converted - without that every material would come
    back darker than the shader it stands for.
    """
    text = str(value or "").strip().lstrip("#")
    if len(text) != 8:
        return None
    try:
        channels = [int(text[index:index + 2], 16) / 255.0 for index in (2, 4, 6)]
    except ValueError:
        return None
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]


def _shader_float(value):
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return None


def _shader_first(entry, names):
    """The first of ``names`` the preset actually stores.

    The ids are the shader's own, and the library spells one of them two ways
    ("Metalness" on 106 presets, "Metallness" on 7 - measured across all 154 presets in
    the shipped library plus the downloaded ones).  Everything a preset stores is kept in
    the material's own record whether or not it is used, so an id that only some future
    pack uses can be mapped in one line here.
    """
    if not isinstance(entry, dict):
        return None
    for name in names:
        if name in entry and entry[name] not in (None, ""):
            return entry[name]
    return None


def _shader_material_name(entry, shader):
    """What to call the material: the preset's own name wherever it is known.

    The 3D-Coat half resolves the preset folder when it can and says so.  When it could
    not, all we have is the library path it handed over - measured as
    "PbrShaders/Gold2/mcubes", where the last part names the shader *file* every preset
    of that family carries ("mcubes"), so the part before it is the better name.  A bare
    name ("Aluminum") is used as it comes.
    """
    preset = str(entry.get("preset") or "").strip() if isinstance(entry, dict) else ""
    if preset:
        return preset
    parts = [part for part in str(shader or "").replace("\\", "/").split("/") if part]
    if not parts:
        return ""
    if len(parts) > 1 and parts[-1].lower().startswith("mcubes"):
        return parts[-2]
    return parts[-1]


def _shader_material(name, entry):
    """The material standing for one shader.

    Reused by name when it is already in the file: pulling the same model twice must
    not leave a trail of ".001" copies, and a material someone adjusted stays theirs.
    """
    existing = bpy.data.materials.get(name)
    if existing is not None and existing.get(SHADER_KEY) == name:
        return existing
    entry = entry if isinstance(entry, dict) else {}
    # The name is taken by a material this bridge did not make - the user's own Copper,
    # or one an imported file brought.  Handing that material to the arriving object
    # would misrepresent the shader *and* write nothing into it, so the shader gets a
    # name of its own.  The name is derived from the shader, never counted up blindly:
    # a second pull has to find the same material again, not make another one.
    qualified = "%s (CoatLink)" % name
    twin = bpy.data.materials.get(qualified)
    if twin is not None and twin.get(SHADER_KEY) == qualified:
        return twin
    if existing is not None:
        index = 2
        while bpy.data.materials.get(qualified) is not None:
            qualified = "%s (CoatLink %d)" % (name, index)
            index += 1
        _log("shader material named %s: '%s' was already taken" % (qualified, name))
        name = qualified
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    material[SHADER_KEY] = name
    material[SHADER_PARAMS_KEY] = json.dumps(entry, sort_keys=True)
    nodes = material.node_tree.nodes if material.node_tree else []
    node = next((item for item in nodes if item.type == "BSDF_PRINCIPLED"), None)
    if node is not None:
        try:
            # The preset's stored colour is the artist's own base tone, and it comes along
            # whether or not the preset's *look* comes from a texture: measured across the
            # shipped library, 77 of the 102 textured presets store a real tone (Copper
            # FF8E4E, Gold DFB331, Clay 9F8272), and only the glass/water family stores the
            # near-black placeholder its look ignores.  No texture is carried - the base
            # colour is where a material gets adjusted by hand anyway.
            colour = _shader_colour(_shader_first(entry, ("Color",)))
            if colour:
                node.inputs["Base Color"].default_value = (colour[0], colour[1], colour[2], 1.0)
            metalness = _shader_float(_shader_first(entry, ("Metalness", "Metallness")))
            if metalness is not None:
                node.inputs["Metallic"].default_value = metalness
            opacity = _shader_float(_shader_first(entry, ("Opacity",)))
            if opacity is not None:
                node.inputs["Alpha"].default_value = opacity
        except (KeyError, TypeError) as exc:
            _log("shader %s: parameters not applicable: %s" % (name, exc))
    return material


def _assign_shader_material(obj, material, file_materials=()):
    """Put a shader's material on an object; True when it was assigned.

    The object's own set-up wins: only an empty slot list, slots this bridge filled
    itself, or materials the imported file brought are written over.  A material
    someone else made is never touched - the same promise "Replace in place" makes
    about the mesh.  (Without the file-materials allowance nothing would ever be
    assigned: 3D-Coat's exporter writes an empty material name for every sculpt
    volume, so every import arrives carrying its own nameless "Material".)
    """
    for slot in obj.material_slots:
        current = slot.material
        if current is None or current.get(SHADER_KEY) or current in file_materials:
            continue
        return False
    dropped = [slot.material for slot in obj.material_slots if slot.material]
    while obj.data.materials:
        obj.data.materials.pop()
    for item in dropped:
        if item in file_materials and item.users == 0:
            bpy.data.materials.remove(item)
    obj.data.materials.append(material)
    return True


def _apply_shader_materials(path, placements, file_materials=(), lookup=None):
    """Give every arriving object the material of the shader it was sent with.

    The map beside the model is the only place the shader survives the trip: a sculpt
    shader is 3D-Coat's display shading, and its exporters write no material names.
    """
    if not placements or not _shader_materials_enabled():
        return
    if _strip_enabled():
        return
    if lookup is None:
        lookup = _read_shader_map(path)
    if not lookup:
        return
    made = {}
    assigned = []
    kept = []
    for obj, arriving in placements:
        entry = lookup.get(arriving) or lookup.get(_without_suffix(arriving)) or {}
        shader = str(entry.get("shader") or "").strip() if isinstance(entry, dict) else ""
        if not shader:
            continue
        # One material per shader, named the way 3D-Coat names it rather than by the
        # library path the map happens to carry.
        name = _shader_material_name(entry, shader) or shader
        material = made.get(name)
        if material is None:
            material = _shader_material(name, entry)
            made[name] = material
        if _assign_shader_material(obj, material, file_materials):
            assigned.append(obj.name)
        else:
            kept.append(obj.name)
    if assigned or kept:
        _log("shader materials: %d object(s) -> %s%s"
             % (len(assigned), ", ".join(sorted(made)) or "nothing",
                ("; kept the material on %s" % ", ".join(kept[:4])) if kept else ""))


def _diagonal(obj):
    """World-space bounding-box diagonal of a mesh object, in scene units."""
    bpy.context.view_layer.update()
    matrix = obj.matrix_world
    corners = [matrix @ Vector(corner) for corner in obj.bound_box]
    if not corners:
        return 0.0
    size = Vector((
        max(c.x for c in corners) - min(c.x for c in corners),
        max(c.y for c in corners) - min(c.y for c in corners),
        max(c.z for c in corners) - min(c.z for c in corners),
    ))
    return size.length


def _vector_text(vector):
    """(4, -3, 1.5) - short enough for the status line, exact enough to check."""
    return "(%s)" % ", ".join(_trim(part) for part in vector)


def _trim(value):
    """100.0 -> "100" but 0.01 stays readable."""
    text = ("%.6f" % float(value)).rstrip("0").rstrip(".")
    return text or "0"


def _strip_enabled():
    p = prefs()
    return bool(p is not None and p.strip_materials)


def _replace_enabled():
    """"Replace in place": may a return take the place of the object it came from?

    The switch for a pull that must not overwrite a model by name.  Off, every return
    stands on its own and nothing already in the scene is touched.
    """
    p = prefs()
    if p is None:
        return True                     # the documented default, not an accident
    return bool(getattr(p, "replace_in_place", True))


def _log(message):
    """Append a line to the log the 3D-Coat side writes too."""
    try:
        path = applink.shared_log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write("%s | blender | %s\n" % (time.strftime("%H:%M:%S"), message))
    except Exception:
        pass  # logging must never break a transfer


def _is_ours(path, roots):
    """A model inside one of our own folders is ours - nothing else is.

    The pre-rename folder name counts as ours too: a model 3D-Coat handed back
    before the rename belongs to this bridge, and refusing it would strand it.
    """
    return applink.is_our_folder(path, roots)


def _set_message(text):
    STATE["message"] = text
    STATE["panel_message"] = None
    scene = getattr(bpy.context, "scene", None)
    if scene is not None and hasattr(scene, "coatlink_status"):
        try:
            scene.coatlink_status = text
        except Exception:
            pass


def _stamp(value):
    return time.strftime("%H:%M:%S", time.localtime(value)) if value else "never"
