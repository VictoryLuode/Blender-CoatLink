"""Native panel layout contract; fake host, not visual verification."""
import pathlib, sys, tempfile, importlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import fake_coat
with tempfile.TemporaryDirectory() as tmp:
    fake_coat.make_exchange_tree(tmp)
    host, cmd = fake_coat.build_environment(tmp)
    lib = importlib.import_module('CoatLinkLib')
    panel = lib.CoatLinkPanel()
    items = panel.ui()
    assert "##Selected nodes and descendants" in items
    assert "##Geometry only" not in items and "ReductionPercent,[0,99]" in items
    assert not any(s.startswith("Textures,") for s in items)
    assert "RemoveLauncher" not in items and "CopyFullDetails" not in items and "ShowMore" in items
    controls = [i for i in items if not i.startswith(("#", "[", "---"))]
    assert len(controls) == 11, controls
    initial = lib.load_state()
    panel.ShowMore()
    expanded = panel.ui()
    assert all(i in expanded for i in ("RemoveLauncher", "CopyFullDetails", "##Geometry only", "ShowLess"))
    assert "##Full details include local paths" in expanded
    assert "##Replace in place: manual Import only" in expanded
    assert lib.load_state() == initial
    panel.ShowLess()
    assert items == panel.ui()
    assert [entry for entry in items if entry in (
        "#Export options", "#Import options", "#Setup", "#Status")] == [
        "#Export options", "#Import options", "#Setup", "#Status"]
    panel.ReplaceInPlace = True
    assert "##Replace in place: manual Import only" in panel.ui()

    # Failed settings must never send the stale saved range or retry every frame.
    writes, original = [], lib.save_state
    lib.save_state = lambda data: writes.append(data) or False
    panel.SendScope = lib.SEND_SCOPES.index("scene")
    for _ in range(100):
        panel.ui()
        panel.process()
    assert len(writes) == 1 and any("not saved" in row for row in panel.ui())
    panel.SendToBlender()
    assert len(writes) == 2 and "paused" in panel.status
    panel.PullFromBlender()
    assert len(writes) == 3 and "paused" in panel.status and not host.scene_imports
    lib.save_state = original
    panel.PullFromBlender()
    assert lib.send_scope() == "scene" and not panel._failed_controls
    assert not any("not saved" in row for row in panel.ui())
print("PASS compact layout, advanced actions and failed-setting recovery")
