# SPDX-License-Identifier: GPL-3.0-or-later
#
# CoatLink - a small, predictable Blender <-> 3D-Coat model bridge.

"""Background polling of the exchange folder.

Cheap on purpose: it only looks at the exchange folder when auto-pull is on and
Blender is idle in object mode.
"""

import traceback

import bpy

from . import bridge

INTERVAL = 2.0  # seconds between two checks


def poll(force=False):
    """One polling step.  Returns the delay before the next one (needed by
    bpy.app.timers).  force=True skips the "is it a good moment" checks; the
    test suite uses it to exercise this path headless."""
    try:
        p = bridge.prefs()
        if p is None:
            return INTERVAL
        if not force and (bpy.app.background or bpy.app.is_job_running("RENDER")):
            return INTERVAL
        context = bpy.context
        if context.scene is None or context.mode != "OBJECT":
            return INTERVAL
        if "review" not in bridge.STATE:
            bridge.refresh_reviews()
        try:
            bridge.advance_queue(context, background=not force)
        except (OSError, RuntimeError) as exc:
            message = "Queue paused: %s" % exc
            if message != bridge.STATE.get("queue_error"):
                bridge.STATE["queue_error"] = message
                bridge._log(message)
                bridge._set_message(message)
        if p.auto_pull:
            bridge.pull(context, background=not force)
        if not force and (bridge.INBOX.jobs or (bridge.INBOX.outbound and not bridge.INBOX.outbound[1].done())):
            return 0.25
    except Exception:  # a broken poll must never kill the timer
        traceback.print_exc()
    return INTERVAL


@bpy.app.handlers.persistent
def _clear_state(_):
    bridge.reset_session()
    # A load replaces all ID handles. A saved file can recover its persistent IDs.
    bridge.geometry.EPOCH = bridge.receipts.identifier()


@bpy.app.handlers.persistent
def _refresh_reviews(*_):
    bridge.refresh_reviews()


def start():
    # Enabling the add-on in an already open file skips load_post. Rebuild its
    # badge once at idle, when Blender allows access to the scene again.
    bridge.STATE.pop("review", None)
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _refresh_reviews not in handlers:
            handlers.append(_refresh_reviews)
    if _clear_state not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(_clear_state)
    if not bpy.app.timers.is_registered(poll):
        bpy.app.timers.register(poll, first_interval=INTERVAL, persistent=True)


def stop():
    for handlers in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _refresh_reviews in handlers:
            handlers.remove(_refresh_reviews)
    if _clear_state in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_clear_state)
    bridge.reset_session()
    if bpy.app.timers.is_registered(poll):
        bpy.app.timers.unregister(poll)
