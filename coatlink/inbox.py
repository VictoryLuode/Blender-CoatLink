# SPDX-License-Identifier: GPL-3.0-or-later
"""Immutable return snapshots. The worker only touches files, never Blender data."""

from concurrent.futures import ThreadPoolExecutor
import math
import os
import tempfile
import time

from . import receipts


def _stamp(path):
    try:
        return receipts.stamp(path)
    except FileNotFoundError:
        return None


def _material_library(source, raw_name, directory, track, index):
    name = os.fsdecode(raw_name.strip())
    if (not name or os.path.basename(name) != name or "/" in name or "\\" in name
            or ":" in name or "\0" in name or not name.lower().endswith(".mtl")):
        return b""
    path = os.path.join(os.path.dirname(source), name)
    if not track(path) or not os.path.isfile(path) or os.path.islink(path):
        return b""
    dest = "model_%d.mtl" % index
    fields = {b"Kd": 3, b"Ks": 3, b"Ka": 3, b"Ns": 1, b"Pr": 1, b"Pm": 1, b"d": 1}
    with open(path, "rb") as src, open(os.path.join(directory, dest), "wb") as dst:
        for entry in src:
            words = entry.removeprefix(b"\xef\xbb\xbf").partition(b"#")[0].split()
            if len(words) < 2:
                continue
            if words[0] != b"newmtl":
                if fields.get(words[0]) != len(words) - 1:
                    continue
                try:
                    if not all(math.isfinite(float(value)) for value in words[1:]):
                        continue
                except ValueError:
                    continue
            dst.write(b" ".join(words) + b"\n")
    return b"mtllib " + dest.encode("ascii") + b"\n"


def _normalise_obj(raw, path, source, materials, track):
    """Namespace names and give the importer access only to local numeric material data."""
    names = {}
    libraries = 0
    prefix = "CL_" + receipts.identifier() + "_"
    with open(raw, "rb") as src, open(path, "wb") as dst:
        for line in src:
            line = line.removeprefix(b"\xef\xbb\xbf").lstrip()
            if line.startswith((b"o", b"g", b"m", b"u")):
                parts = line.split(None, 1)
                key, value = parts[0], parts[1].strip() if len(parts) > 1 else b""
                if key in (b"o", b"g") and value:
                    token = prefix + str(len(names))
                    names[token] = value.decode("utf-8", "replace")
                    line = key + b" " + token.encode() + b"\n"
                elif key == b"mtllib":
                    if not materials:
                        continue
                    libraries += 1
                    line = _material_library(source, value, os.path.dirname(path), track, libraries)
                elif key == b"usemtl":
                    if not materials or not value:
                        continue
                    line = b"usemtl " + value + b"\n"
            dst.write(line)
    return names


class Snapshot:
    def __init__(self, path, materials):
        self.folder = tempfile.TemporaryDirectory(prefix="CoatLink-return-")
        try:
            self._stage(os.fspath(path), materials)
        except Exception:
            self.close()
            raise

    def _track(self, path):
        return self.inputs.setdefault(path, _stamp(path))

    def _stage(self, path, materials):
        self.original = path
        self.inputs = {}
        self.path = os.path.join(self.folder.name, "model" + os.path.splitext(path)[1])
        self.stamp = self._track(path)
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
            self.labels = _normalise_obj(raw, self.path, path, materials, self._track)
            receipts.discard(raw)
        directory = os.path.dirname(path)
        if self.direction == "send":
            raise ValueError("this file is a Blender export")
        if self.direction == "back":
            sent = receipts.model(directory, "send", self.batch)
            self._track(receipts.manifest(sent))
            job = receipts.read_job(sent)
            if job:
                self.settings = job
                for row in job["objects"]:
                    self.owners[row["alias"]] = dict(row, project=job["project"],
                                                     scene=job["scene"], batch=job["id"],
                                                     scale=job["scale"], swap=job["swap"])
        elif self.direction == "return":
            self._track(receipts.manifest(path))
            record = receipts.load(receipts.manifest(path))
            published = record.get("version")
            if (record.get("direction") != "to_blender" or record.get("id") != self.batch
                    or not isinstance(published, dict)
                    or any(published.get(k) != self.version[k] for k in ("size", "sha256"))):
                raise BlockingIOError("waiting for a matching return record")
            owners = record.get("owners")
            if isinstance(owners, dict):
                self.owners = {name: owner for name, owner in owners.items()
                               if receipts.valid_owner(owner)}
            settings = record.get("settings")
            self.settings = settings if isinstance(settings, dict) else {}
            if materials:
                self.shaders = record.get("shaders") or {}
        elif materials:
            shader_file = os.path.join(directory, "shaders.json")
            self._track(shader_file)
            old = receipts.load(shader_file)
            if not old.get("model") or old.get("model") == os.path.basename(path):
                self.shaders = old.get("nodes") or {}
        if not self.unchanged():
            raise BlockingIOError("model changed during staging")

    def matches_job(self, job):
        """Only accept a complete return of this source batch."""
        if self.direction not in ("return", "back") or not self.owners:
            return False
        expected = {item["id"] for item in job["objects"]}
        labels = list(self.labels.values())
        if len(labels) != len(expected) or set(labels) != set(self.owners):
            return False
        for owner in self.owners.values():
            if owner["batch"] != job["id"] or any(owner[k] != job[k] for k in ("project", "scene")):
                return False
        return expected == {owner["id"] for owner in self.owners.values()}

    def unchanged(self):
        return all(_stamp(path) == stamp for path, stamp in self.inputs.items())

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
        self.outbound = None

    def _submit(self, function, *args):
        if not self.executor:
            self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="CoatLink")
        return self.executor.submit(function, *args)

    def check_send(self, path, version):
        """A timer must not re-read a large queued OBJ on Blender's main thread."""
        key = path, version, receipts.stamp(path)
        if not self.outbound or self.outbound[0] != key:
            if self.outbound:
                self.outbound[1].cancel()
            self.outbound = (key, self._submit(receipts.matches, path, version))
            return None
        future = self.outbound[1]
        if not future.done():
            return None
        try:
            result = future.result()
        except Exception:
            self.outbound = None
            raise
        if result:
            self.outbound = None
        return result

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
            self.jobs[path] = self._submit(Snapshot, path, materials)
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
        if self.outbound:
            self.outbound[1].cancel()
            self.outbound = None
        if self.executor:
            self.executor.shutdown(wait=False, cancel_futures=True)
            self.executor = None
        self.observed.clear()
        self.suspended.clear()
        self.remember(None)


def _close_unused(future):
    if not future.cancelled() and not future.exception():
        future.result().close()
