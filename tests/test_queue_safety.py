# SPDX-License-Identifier: GPL-3.0-or-later
"""Queue handoff must be reversible even if the new job cannot be published."""
from pathlib import Path
import sys
from threading import get_ident
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import applink, bridge, ctx, receipts


def blocked():
    f.reset()
    f.cube()
    script = f.root / "import.py"
    script.write_bytes(b"# a different AppLink\n")
    Path(applink.after_import_path(str(f.root))).write_bytes(b"# previous helper\n")
    f.queue.write_bytes(b"another job\n")
    sent = f.send()
    assert bridge.STATE["queued"]
    return sent, script


def check_preserved(sent, script):
    assert f.queue.is_file() and f.queue.read_bytes() == b"another job\n", "previous job displaced"
    assert script.is_file() and script.read_bytes() == b"# a different AppLink\n"
    assert Path(str(sent) + ".pending").exists()
    assert Path(applink.after_import_path(str(f.root))).read_bytes() == b"# previous helper\n"


sent, script = blocked()
sent.write_bytes(b"incomplete")
try:
    bridge.advance_queue(ctx, take_over=True)
except RuntimeError:
    pass
else:
    raise AssertionError("An incomplete job must not be published")
check_preserved(sent, script)
print("PASS takeover checks the outgoing model before moving a previous job")

sent, script = blocked()
write = receipts.write


def fail_publish(path, data, **options):
    if Path(path) == f.queue:
        raise PermissionError("busy queue")
    return write(path, data, **options)


with patch.object(receipts, "write", fail_publish):
    try:
        bridge.advance_queue(ctx, take_over=True)
    except PermissionError:
        pass
    else:
        raise AssertionError("Expected an interrupted handoff")
check_preserved(sent, script)
assert Path(bridge.advance_queue(ctx, take_over=True)) == sent
paused, = f.folder.glob("paused-*")
assert (paused / applink.AFTER_IMPORT_NAME).read_bytes() == b"# previous helper\n"
assert f.pickup()[0] == sent
print("PASS interrupted takeover restores the old job and permits retry")

sent, script = blocked()
f.queue.unlink()
script.unlink()
with patch.object(receipts, "write", fail_publish):
    try:
        bridge.advance_queue(ctx)
    except PermissionError:
        pass
assert not f.queue.exists() and not script.exists(), "orphaned helper affects other applications"
assert Path(bridge.advance_queue(ctx)) == sent
assert f.pickup()[0] == sent
print("PASS no orphaned script on interrupted publication")

sent, script = blocked()


def new_claim(path, data, **options):
    if Path(path) == f.queue:
        script.write_bytes(b"# new application")
        f.queue.write_bytes(b"new application")
    return write(path, data, **options)


with patch.object(receipts, "write", new_claim):
    assert not bridge.advance_queue(ctx, take_over=True)
assert script.read_bytes() == b"# new application" and f.queue.read_bytes() == b"new application"
paused, = f.folder.glob("paused-*")
assert (paused / "import.txt").read_bytes() == b"another job\n"
assert (paused / "import.py").read_bytes() == b"# a different AppLink\n"
assert (paused / applink.AFTER_IMPORT_NAME).read_bytes() == b"# previous helper\n"
print("PASS new concurrent job and all three files of the previous task survive takeover contention")

sent, script = blocked()
f.queue.unlink()
assert not bridge.advance_queue(ctx), "a foreign script owns the slot too"
script.unlink()
main_thread = get_ident()
reads = []
matches = receipts.matches


def watch_reads(path, version):
    if Path(path) == sent:
        reads.append(get_ident())
    return matches(path, version)


with patch.object(receipts, "matches", watch_reads):
    assert not bridge.advance_queue(ctx, background=True)
    limit = time.monotonic() + 5
    while time.monotonic() < limit and not f.queue.exists():
        time.sleep(0.02)
        bridge.advance_queue(ctx, background=True)
assert reads and main_thread not in reads and f.pickup()[0] == sent, reads
print("PASS new queued OBJ verification runs off Blender's main thread")

# A stalled process may leave a marker after the peer has already acknowledged it.
sent, script = blocked()
f.queue.unlink()
script.unlink()
version = receipts.fingerprint(sent)
assert receipts.acknowledge(sent, "3dcoat", version, ["Part"])
assert not bridge.advance_queue(ctx, background=True)
assert not Path(str(sent) + ".pending").exists() and not f.queue.exists()
assert not bridge.STATE["queued"] and "3D-Coat received" in bridge.status()
print("PASS confirmed job is never published twice, stale pending marker retired")

sent, script = blocked()
job = receipts.read_job(sent)
assert receipts.acknowledge(sent, "3dcoat", job.pop("version"), ["Part"])
for invalid in (None, {}, {"size": 1, "sha256": "bad", "mtime_ns": 1}):
    receipts.write(receipts.manifest(sent), dict(job, version=invalid))
    with patch.object(receipts, "fingerprint", side_effect=AssertionError("unexpected blocking read")):
        try:
            bridge.advance_queue(ctx, take_over=True)
        except RuntimeError as exc:
            assert "Incomplete queued" in str(exc)
        else:
            raise AssertionError("Incomplete job was treated as confirmed")
    check_preserved(sent, script)
print("PASS missing or invalid manifest version cannot claim an unrelated receipt")

f.finish()
print("QUEUE SAFETY TESTS PASSED")
