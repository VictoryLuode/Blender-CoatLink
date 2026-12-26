# SPDX-License-Identifier: GPL-3.0-or-later
"""Small shared AppLink primitives. Both installable halves ship this file."""

import hashlib
import json
import math
import os
import re
import tempfile
import time
import uuid
from contextlib import contextmanager


SUFFIX = ".coatlink.json"
ID = re.compile(r"[a-f0-9]{32}")
MODEL = re.compile(r"bridge_(send|back|return)_([a-f0-9]{32})\.obj", re.I)


def identifier():
    return uuid.uuid4().hex


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def valid_version(data):
    return (isinstance(data, dict) and type(data.get("mtime_ns")) is int
            and type(data.get("size")) is int and data["size"] > 0
            and isinstance(data.get("sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", data["sha256"]) is not None)


def valid_conversion(data):
    if not isinstance(data, dict):
        return False
    scale, swap = data.get("scale"), data.get("swap")
    try:
        return (type(scale) in (float, int) and math.isfinite(scale) and scale > 0
                and "swap" in data and (swap is None or isinstance(swap, bool)))
    except OverflowError:
        return False


def valid_owner(data):
    return valid_conversion(data) and all(
        valid_id(data.get(key)) for key in ("project", "scene", "batch", "id"))


def manifest(path):
    return os.fspath(path) + SUFFIX


def model(folder, kind, batch):
    if kind not in ("send", "back", "return") or not valid_id(batch):
        raise ValueError("invalid transfer name")
    return os.path.join(folder, "bridge_%s_%s.obj" % (kind, batch))


def parse_model(path):
    match = MODEL.fullmatch(os.path.basename(path))
    return match.groups() if match else ("", "")


def load(path):
    try:
        with open(path, encoding="utf-8-sig") as stream:
            data = json.load(stream)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def write(path, data, exclusive=False):
    """Publish a complete file. An occupied single-slot mailbox must survive."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".coatlink-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            if isinstance(data, dict):
                data = json.dumps(data, ensure_ascii=True, allow_nan=False).encode("ascii")
            if isinstance(data, str):
                data = data.encode("utf-8")
            stream.write(data)
        if exclusive:
            try:
                os.link(tmp, path)
            except FileExistsError:
                return False
            except OSError:
                # Windows rename refuses to replace an existing destination, even
                # on volumes which do not implement hard links.
                if os.name != "nt":
                    raise
                try:
                    os.rename(tmp, path)
                except FileExistsError:
                    return False
        else:
            os.replace(tmp, path)
        return True
    finally:
        discard(tmp)


def discard(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass


def stamp(path):
    info = os.stat(path)
    return (info.st_mtime_ns, info.st_size, info.st_ctime_ns, info.st_ino)


def fingerprint(path, copy_to=None):
    """Read one immutable version, optionally spooling it for the receiver."""
    before = stamp(path)
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            if copy_to is not None:
                copy_to.write(chunk)
    if stamp(path) != before:
        raise BlockingIOError("model changed while reading")
    return {"sha256": digest.hexdigest(), "size": before[1], "mtime_ns": before[0]}


def matches(path, version):
    return isinstance(version, dict) and fingerprint(path) == version


def consume(path, expected):
    """Claim only the notification observed before the import, including its bytes."""
    if not expected:
        return False
    try:
        if not matches(path, expected):
            return False
        claimed = os.fspath(path) + ".claim-" + identifier()
        os.rename(path, claimed)
    except OSError:
        return False
    try:
        if matches(claimed, expected):
            discard(claimed)
            return True
        # A newer writer won between the check and rename. Never overwrite a
        # third writer. Keep both announcements available to the receiver.
        with open(claimed, "rb") as stream:
            incoming = stream.read()
        if write(path, incoming, exclusive=True):
            discard(claimed)
        elif os.path.basename(path) == "export.txt" or str(path).endswith(".ready"):
            os.replace(claimed, claimed + ".ready")
        return False
    except OSError:
        return False


@contextmanager
def lock(folder, name):
    """Cooperate across running copies. The OS releases the lock after a crash."""
    path = os.path.join(folder, ".coatlink-" + name + ".lock")
    with open(path, "a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def acknowledge(path, receiver, version, names, *, verified=False):
    if not names or not version:
        return False
    if not verified and not matches(path, version):
        return False
    info = os.stat(path)
    if (info.st_size, info.st_mtime_ns) != (version["size"], version["mtime_ns"]):
        return False
    write(os.fspath(path) + ".receipt.json", {
        "receiver": receiver, "version": version, "objects": list(names),
        "received_at": time.time(),
    })
    return True


def received(path, receiver, expected=None):
    data = load(os.fspath(path) + ".receipt.json")
    names = data.get("objects")
    if (data.get("receiver") != receiver or not isinstance(names, list) or not names
            or any(not isinstance(name, str) or not name for name in names)):
        return None
    try:
        if expected is None:
            expected = fingerprint(path)
        if data.get("version") == expected:
            return data
    except OSError:
        pass
    return None


def read_job(path):
    """Only the sender's record next to the exact queued file can identify a job."""
    kind, batch = parse_model(path)
    if kind != "send":
        return {}
    data = load(manifest(path))
    objects = data.get("objects")
    if (data.get("id") != batch or data.get("direction") != "to_coat"
            or not valid_version(data.get("version")) or not valid_conversion(data)
            or not valid_id(data.get("project")) or not valid_id(data.get("scene"))
            or not isinstance(objects, list) or not objects):
        return {}
    if any(not isinstance(item, dict) or not valid_id(item.get("id"))
           or not isinstance(item.get("alias"), str) or not item["alias"] for item in objects):
        return {}
    if len({o["alias"] for o in objects}) != len(objects) or len({o["id"] for o in objects}) != len(objects):
        return {}
    return data


def pending(folder):
    try:
        entries = os.listdir(folder)
    except OSError:
        return []
    paths = []
    for name in entries:
        if not name.endswith(".pending") or parse_model(name[:-8])[0] != "send":
            continue
        path = os.path.join(folder, name)
        try:
            paths.append((os.stat(path).st_mtime_ns, path[:-8]))
        except OSError:
            continue
    return [path for _, path in sorted(paths)]


def build_id(folder, names=None):
    """Short content ID for comparing code loaded by each host with a candidate."""
    digest = hashlib.sha256()
    if names is None:
        names = [n for n in os.listdir(folder) if n.endswith(".py")]
    for name in sorted(names):
        digest.update(name.encode("utf-8"))
        with open(os.path.join(folder, name), "rb") as handle:
            digest.update(handle.read().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:12]


def safe_details(lines):
    """Remove entire path-bearing fields. Preserve useful numeric measurements."""
    safe = []
    for text in lines:
        for line in str(text).splitlines():
            if re.search(r"(?:[A-Za-z]:[\\/]|\\\\|/[^ /]+/|/Users/|/home/|^/|[~][\\/])", line):
                line = "[local path hidden]"
            safe.append(line)
    return "\n".join(safe)
