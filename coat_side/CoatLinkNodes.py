# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep source IDs on Sculpt Tree leaves. Labels are local to one verified import."""

from collections import Counter, defaultdict
import json
import re

import CoatLinkReceipts as receipts


PREFIX = "coatlink://source/"
KEYS = ("project", "scene", "id")


def source(owner):
    return tuple(owner.get(k) for k in KEYS)


def registered(node):
    entries = []
    try:
        for i in range(node.linkedObjectCount()):
            path = node.getLinkedPath(i)
            if not path.startswith(PREFIX):
                continue
            item = json.loads(path[len(PREFIX):])
            if not receipts.valid_owner(item):
                return {}
            entries.append(item)
    except Exception:
        return {}
    return entries[0] if len(entries) == 1 else {}


def _register(node, job, row):
    owner = {"project": job["project"], "scene": job["scene"], "batch": job["id"],
             "id": row["id"], "scale": job["scale"], "swap": job["swap"]}
    try:
        if not registered(node):
            node.addLinkedPath(PREFIX + json.dumps(owner, separators=(",", ":")))
        return registered(node) == owner
    except Exception:
        return False


def returned(nodes, names):
    """Keep unique per-batch links and report common units only for a uniform set."""
    labels = defaultdict(list)
    by_key = Counter()
    for node in nodes or []:
        item = registered(node)
        labels[node.name()].append(item)
        if item:
            by_key[source(item), item["batch"]] += 1
    owners = {}
    for name in names:
        options = labels.get(name, ())
        if len(options) == 1 and options[0] and by_key[source(options[0]), options[0]["batch"]] == 1:
            owners[name] = options[0]
    scales = {(o["scale"], o["swap"]) for o in owners.values()}
    if len(scales) == 1 and len(owners) == len(names):
        scale, swap = scales.pop()
        return owners, {"scale": scale, "swap": swap}
    return owners, {}


def geometry_present(element):
    try:
        return element.Volume().getPolycount() > 0
    except Exception:
        return False


def confirmed_empty(element):
    """A failing host query is never permission to remove a group."""
    try:
        return element.Volume().getPolycount() == 0
    except Exception:
        return False


def imported(element, previous, stem):
    """The caller must capture the tree *before* calling importMesh."""
    if element is None or previous is None or element in previous:
        raise ValueError("No new import handle")
    group = element
    if not element.childCount():
        parent = element.parent()
        if parent is not None and parent not in previous and parent.name() == stem:
            group = parent
    if not group.childCount():
        if not geometry_present(element):
            raise ValueError("No new mesh was confirmed")
        return None, [element]
    incoming = [group.child(i) for i in range(group.childCount())]
    if any(child is None or child in previous for child in incoming):
        raise ValueError("Cannot confirm new nodes")
    if not any(geometry_present(n) for n in incoming):
        raise ValueError("No new mesh was confirmed")
    if group.name() != stem or not confirmed_empty(group):
        group = None
    return group, incoming


def match(incoming, job):
    by_alias = {item["alias"]: item for item in job.get("objects", [])}
    rows = []
    for node in incoming:
        name = node.name()
        row = by_alias.get(name)
        if not row and len(by_alias) == len(incoming) == 1:
            row = next(iter(by_alias.values()))
        elif not row:
            # Only host-generated suffixes, never strip an exact numbered alias.
            base = re.sub(r"(?:\.\d{3,}|_copy\d+)$", "", name)
            row = by_alias.get(base)
        rows.append(row)
    matched = Counter(row["id"] for row in rows if row)
    return [row if row and matched[row["id"]] == 1 else None for row in rows]


def _replace(old, new):
    parent, visible, label = old.parent(), old.visible(), old.name()
    index = next(i for i in range(parent.childCount()) if parent.child(i) == old)
    original, initial = new.parent(), new.name()
    position = next(i for i in range(original.childCount()) if original.child(i) == new)
    initial_visibility = new.visible()
    try:
        new.moveTo(parent, index)
        if new.parent() != parent or parent.child(index) != new:
            raise RuntimeError("replacement move failed")
        new.setVisibility(visible)
        if new.visible() != visible:
            raise RuntimeError("replacement visibility failed")
        old.rename("CoatLink_replace_" + receipts.identifier())
        new.rename(label)
        if new.name() != label:
            raise RuntimeError("replacement rename failed")
        count = parent.childCount()
        old.remove()
        if parent.childCount() == count and any(parent.child(i) == old for i in range(count)):
            raise RuntimeError("the previous volume was not removed")
    except Exception:
        try:
            new.rename(initial)
        finally:
            old.rename(label)
            new.setVisibility(initial_visibility)
            new.moveTo(original, position)
        raise


def finish(incoming, previous, job, replace=False):
    if not job:
        return ["legacy import kept separately"]
    linked = defaultdict(list)
    taken = set()
    for old in previous:
        item = registered(old)
        if item:
            linked[source(item)].append(old)
        taken.add(old.name())
    notes = []
    for node, row in zip(incoming, match(incoming, job)):
        if not row or node.childCount() or not geometry_present(node):
            notes.append("ambiguous, grouped or empty import kept separately")
            continue
        alias = row["alias"]
        if not _register(node, job, row):
            notes.append("host cannot register " + alias + ", kept separately")
            continue
        matches = linked[(job["project"], job["scene"], row["id"])]
        try:
            if replace and len(matches) == 1 and not matches[0].childCount():
                _replace(matches[0], node)
                notes.append(alias + " replaced linked object")
            else:
                name, suffix = alias, 1
                while name in taken:
                    name = "%s.%03d" % (alias, suffix)
                    suffix += 1
                node.rename(name)
                taken.add(node.name())
                reason = "ambiguous or grouped, " if replace and matches else ""
                notes.append(alias + " " + reason + "imported separately")
        except Exception as exc:
            notes.append("replacement not completed: %s" % exc)
    return notes
