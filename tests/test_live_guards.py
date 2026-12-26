# SPDX-License-Identifier: GPL-3.0-or-later
"""Test the live checker offline, including unrelated equal-size return files."""
from pathlib import Path
import shutil
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import applink, bridge, receipts, ctx
import live_roundtrip as live


def refused(call, *args):
    try:
        call(*args)
    except live.NotStarted:
        return
    raise AssertionError("unsafe preflight accepted")


def step(name, value):
    pass


f.reset()
roots = [str(f.root), str(f.other)]
source = f.REPO / "coat_side" / "CoatLinkLib.py"
host = dict(source=str(source), build=live._coat_build(receipts), exchange=roots[0], pid=123,
            menu=True, reported_at=time.time(), scene_check="empty",
            scene_scale=1, scene_units="CENTIMETERS", swap_yz=False)
args = (applink, receipts, roots[0], step)
for system, output in (("Darwin", b"123\n"), ("Windows", b'"3DCoatGL64.exe","123","user"\r\n')):
    with patch.object(applink.platform, "system", return_value=system), \
            patch.object(applink.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=output)):
        assert applink.coat_processes() == {123}
with patch.object(applink, "coat_state", return_value=host):
    for pids in (None, set(), {124}, {123, 128}):
        with patch.object(applink, "coat_processes", return_value=pids):
            refused(live._check_host, *args)
with patch.object(applink, "coat_processes", return_value={123}):
    with patch.object(applink, "coat_state", return_value=host):
        live._check_host(*args)
    for field, bad in (("scene_check", "open project"), ("scene_check", "unknown"),
                       ("reported_at", time.time() - 200), ("exchange", roots[1]), ("scene_scale", 0),
                       ("source", ""), ("build", "stale"), ("swap_yz", None)):
        with patch.object(applink, "coat_state", return_value=dict(host, **{field: bad})):
            refused(live._check_host, *args)
live._check_idle(applink, receipts, roots)
for path in (f.root / "import.py", f.other / "import.txt", f.signal,
             f.folder / "a.obj.ready", f.folder / ("bridge_send_" + "a" * 32 + ".obj.pending")):
    path.write_bytes(b"busy")
    refused(live._check_idle, applink, receipts, roots)
    assert path.read_bytes() == b"busy"
    path.unlink()
print("PASS new live preflight checks process, builds, freshness, units, scene and all queue slots")

failure_cases = {
    "uncollected": "did not pick",
    "no host receipt": "left no receipt",
    "no return": "no confirmed",
    "wrong batch": "no confirmed",
    "wrong size": "size changed",
    "wrong position": "position changed",
    "no Blender receipt": "no confirmed",
}
for scenario in ("normal", "origin", *failure_cases):
    f.reset()
    host["exchange"] = str(f.root)
    old = f.cube("Existing")
    steps = []
    acknowledge = receipts.acknowledge

    def simulate_receipt(path, receiver, *args, **kwargs):
        if scenario == "no Blender receipt" and receiver == "blender":
            raise PermissionError("simulated unavailable destination")
        return acknowledge(path, receiver, *args, **kwargs)

    def simulate_peer(name, value):
        steps.append(name)
        if name != "sent" or scenario == "uncollected":
            return
        sent, back = f.pickup()
        if scenario == "no host receipt":
            return
        job = receipts.read_job(sent)
        assert receipts.acknowledge(sent, "3dcoat", job["version"], ["BridgeTestCube"])
        if scenario == "no return":
            return
        if scenario == "wrong batch":
            back = Path(receipts.model(str(f.folder), "back", receipts.identifier()))
        if scenario in ("wrong size", "wrong position"):
            parts = sent.read_text(encoding="utf-8").splitlines()
            for i, line in enumerate(parts):
                if line.startswith("v "):
                    xyz = list(map(float, line.split()[1:4]))
                    if scenario == "wrong size":
                        xyz[0] *= 2
                    else:
                        xyz[0] += job["scale"]
                    parts[i] = "v %g %g %g" % tuple(xyz)
            back.write_text("\n".join(parts), encoding="utf-8")
        else:
            shutil.copyfile(sent, back)
        f.post(back)

    with patch.object(applink, "coat_state", return_value=host), \
            patch.object(live, "PICKUP_SECONDS", 0.02), \
            patch.object(receipts, "acknowledge", simulate_receipt):
        try:
            live.trip(simulate_peer, str(f.root), [str(f.root), str(f.other)], 0.25, scenario == "origin")
        except live.Failed as exc:
            assert scenario in failure_cases and failure_cases[scenario] in str(exc), (scenario, exc)
            if scenario in ("wrong batch", "no Blender receipt"):
                assert f.signal.is_file() and len(ctx.scene.objects) == 2
            if scenario == "uncollected":
                assert f.queue.exists()
        else:
            assert scenario in ("normal", "origin") and "return confirmed" in steps, scenario
        assert old.name == "Existing"
    if scenario == "no Blender receipt":
        snapshot = bridge.INBOX.last
        assert not receipts.received(snapshot.original, "blender")
        bridge.pull(ctx)
        assert receipts.received(snapshot.original, "blender")
        assert not f.signal.exists() and len(ctx.scene.objects) == 2
print("PASS live checker rejects missing receipts, timeouts, wrong positions, sizes and unrelated batches")
f.finish()
print("LIVE CHECKER OFFLINE TESTS PASSED")
