# SPDX-License-Identifier: GPL-3.0-or-later
import pathlib
import sys
import types
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import CoatLinkReceipts as receipts


class Node:
    def __init__(self, name, parent=None, faces=12):
        self.label, self.up, self.faces = name, parent, faces
        self.children, self.links = [], []
        self.hidden, self.deleted = False, False
        if parent:
            parent.children.append(self)
    def name(self): return self.label
    def rename(self, name): self.label = name; return self
    def parent(self): return self.up
    def childCount(self): return len(self.children)
    def child(self, i): return self.children[i]
    def Volume(self): return types.SimpleNamespace(getPolycount=lambda: self.faces)
    def linkedObjectCount(self): return len(self.links)
    def getLinkedPath(self, i): return self.links[i]
    def addLinkedPath(self, path): self.links.append(path)
    def visible(self): return not self.hidden
    def setVisibility(self, visible): self.hidden = not visible
    def moveTo(self, parent, index):
        self.up.children.remove(self)
        self.up = parent
        parent.children.insert(len(parent.children) if index < 0 else index, self)
    def remove(self):
        self.up.children.remove(self)
        self.deleted = True


def send(folder, aliases=("Hull",), previous=None, project=None):
    job = {"id": receipts.identifier(), "direction": "to_coat", "scale": 100, "swap": False,
           "project": project or (previous or {}).get("project", receipts.identifier()),
           "scene": (previous or {}).get("scene", receipts.identifier()), "objects": []}
    path = pathlib.Path(receipts.model(str(folder), "send", job["id"]))
    body = []
    for i, alias in enumerate(aliases):
        key = previous["objects"][i]["id"] if previous else receipts.identifier()
        job["objects"].append({"id": key, "alias": alias})
        body.append("o %s\nv 0 0 0\nv 0 1 0\nv 1 0 0\nf 1 2 3\n" % alias)
    path.write_text("".join(body), encoding="utf-8")
    job["version"] = receipts.fingerprint(path)
    receipts.write(receipts.manifest(path), job)
    return path, job
