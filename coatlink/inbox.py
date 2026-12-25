# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable return snapshots. The worker only touches files, never Blender data."""

from concurrent.futures import ThreadPoolExecutor
import os
import tempfile
import time

from . import receipts


def _material_library(source, line, directory):
    # Only local numeric material properties. The bridge never reads maps or
    # follows a path into another application or an artist's project folder.
    name = os.fsdecode(line[7:].strip())
    path = os.path.join(os.path.dirname(source), name)
    if (not name or os.path.basename(name) != name or "/" in name or "\\" in name
            or not name.lower().endswith(".mtl") or not os.path.isfile(path)
            or os.path.islink(path)):
        return b""
    with open(path, "rb") as src, open(os.path.join(directory, "model.mtl"), "wb") as dst:
        for entry in src:
            if entry.startswith((b"newmtl ", b"Kd ", b"Ks ", b"Ka ", b"Ns ", b"Pr ", b"Pm ", b"d ")):
                dst.write(entry)
    return b"mtllib model.mtl\n"


def _normalise_obj(raw, path, source, materials):
    """Namespace incoming names before Blender can suffix or truncate them."""
    names = {}
    prefix = "CL_" + receipts.identifier() + "_"
    with open(raw, "rb") as src, open(path, "wb") as dst:
        for line in src:
            if line.startswith((b"o ", b"g ")):
                label = line[2:].strip().decode("utf-8", "replace")
                if label:
                    token = prefix + str(len(names))
                    names[token] = label
                    line = line[:2] + token.encode() + b"\n"
            elif line.startswith(b"mtllib "):
                line = _material_library(source, line, os.path.dirname(path)) if materials else b""
            elif not materials and line.startswith(b"usemtl "):
                continue
            dst.write(line)
    return names


class Snapshot:
    def __init__(self, path, materials):
        self.original = path
        self.folder = tempfile.TemporaryDirectory(prefix="CoatLink-return-")
        self.path = os.path.join(self.folder.name, "model" + os.path.splitext(path)[1])
        self.stamp = receipts.stamp(path)
        self.labels = {}
        self.owners = {}
        self.settings = {}
        self.shaders = {}
        self.created = time.time()
        self.direction, self.batch = receipts.parse_model(path)
        raw = self.path + ".source" if path.lower().endswith(".obj") else self.path
        with open(raw, "wb") as out:
            self.version = receipts.fingerprint(path, out)
        if raw != self.path:
            self.labels = _normalise_obj(raw, self.path, path, materials)
            receipts.discard(raw)
        directory = os.path.dirname(path)
        if self.direction == "send":
            raise ValueError("this file is a Blender export")
        if self.direction == "back":
            job = receipts.read_job(receipts.model(directory, "send", self.batch))
            if job:
                self.settings = job
                for row in job["objects"]:
                    self.owners[row["alias"]] = dict(row, project=job["project"],
                                                     scene=job["scene"], batch=job["id"])
        elif self.direction == "return":
            record = receipts.load(receipts.manifest(path))
            if (record.get("direction") != "to_blender" or record.get("id") != self.batch
                    or record.get("version") != self.version):
                raise BlockingIOError("waiting for a matching return record")
            self.owners = record.get("owners") or {}
            self.settings = record.get("settings") or {}
            if materials:
                self.shaders = record.get("shaders") or {}
        elif materials:
            old = receipts.load(os.path.join(directory, "shaders.json"))
            if not old.get("model") or old.get("model") == os.path.basename(path):
                self.shaders = old.get("nodes") or {}
        if not self.unchanged():
            raise BlockingIOError("model changed during staging")

    def unchanged(self):
        return self.stamp == receipts.stamp(self.original)

    def close(self):
        self.folder.cleanup()


class Inbox:
    """Observe stability across ticks. One file copy at a time limits peak memory."""

    def __init__(self):
        self.observed = {}
        self.jobs = {}
        self.executor = None
        self.last = None
        self.suspended = {}

    def fetch(self, path, materials, background):
        if not background:
            self.cancel(path)
            return Snapshot(path, materials)
        key = receipts.stamp(path), materials
        if self.observed.get(path) != key:
            self.cancel(path)
            self.observed[path] = key
            return None
        future = self.jobs.get(path)
        if future is None:
            if self.jobs:
                return None
            if not self.executor:
                self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="CoatLink")
            self.jobs[path] = self.executor.submit(Snapshot, path, materials)
            return None
        if not future.done():
            return None
        self.jobs.pop(path)
        self.observed.pop(path, None)
        return future.result()

    def remember(self, snapshot):
        if self.last and self.last is not snapshot:
            self.last.close()
        self.last = snapshot

    def cancel(self, path):
        future = self.jobs.pop(path, None)
        if future and not future.cancel():
            future.add_done_callback(_close_unused)
        self.observed.pop(path, None)
        self.suspended.pop(path, None)

    def clear(self):
        for path in list(self.jobs):
            self.cancel(path)
        if self.executor:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None
        self.observed.clear()
        self.suspended.clear()
        self.remember(None)


def _close_unused(future):
    if not future.cancelled() and not future.exception():
        future.result().close()
