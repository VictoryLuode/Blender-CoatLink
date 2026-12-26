# SPDX-License-Identifier: GPL-3.0-or-later
"""Issue 1. Measure OBJ and imported mesh, not just the configured multiplier."""
from pathlib import Path
import sys
import json
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import applink, bridge, ctx, p

applink._documents_bases = lambda: [str(f.home), str(f.home / "Documents")]
now = time.time()
for name, age, units in (("3DCoat2026", 0, "cm"), ("3DCoat2025", 300, "m")):
    folder = (f.home / "Documents" if not age else f.home) / name
    folder.mkdir(parents=True)
    report = {"scene_units": units, "scene_scale": 1, "reported_at": now - age}
    (folder / "CoatLink.json").write_text(json.dumps({"coat": report}))
assert Path(applink.shared_log_path()).parent.name == "3DCoat2026"
assert applink.coat_state()["scene_units"] == "cm", "old settings stole the current scene"
for remesh, length, manual, span in ((False, 1, 0, 100), (True, 1, 0, 100),
                                     (False, .01, 0, 100), (False, 1, 7, 7)):
    f.reset()
    obj = f.cube()
    obj.scale = [0.5 / length] * 3
    ctx.scene.unit_settings.system = "METRIC"
    ctx.scene.unit_settings.length_unit = "CENTIMETERS"
    ctx.scene.unit_settings.scale_length = length
    ctx.view_layer.update()
    p.replace_in_place = False
    p.remesh, p.coat_scale = remesh, manual
    applink.coat_state = lambda: {"scene_units": "Centimetres", "scene_scale": 1}
    path = f.send()
    xs = [float(line.split()[1]) for line in path.read_text().splitlines() if line.startswith("v ")]
    width = max(xs) - min(xs)
    assert not remesh or len(xs) > 1000
    print("OBJ width", width, "remesh", remesh, "scale length", length)
    assert abs(width / span - 1) < .03
    applink.coat_state = lambda: {"scene_units": "mm", "scene_scale": 1}
    f.give_back(path)
    ctx.view_layer.update()
    assert len(ctx.scene.objects) == 2
    assert all(abs(side * length - 1) < .03 for o in ctx.scene.objects for side in o.dimensions)
for state in ({}, {"scene_units": "cm", "scene_scale": 1, "exchange": str(f.other)},
              {"scene_units": "cm"}, {"scene_units": "cm", "scene_scale": True}, {"scene_units": "cm", "scene_scale": -1},
              {"scene_units": "cm", "scene_scale": "nan"}):
    f.reset()
    f.cube()
    p.coat_scale = 0
    applink.coat_state = lambda: state
    try:
        f.send()
    except RuntimeError as exc:
        assert "Export scale" in str(exc)
    else:
        raise AssertionError("unverified automatic scale published a job")
    assert not f.queue.exists()
f.finish()
print("ISSUE 1 PASSED")
