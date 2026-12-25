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
    assert "##Geometry only" in items and "ReductionPercent,[0,99]" in items
    assert not any(s.startswith("Textures,") for s in items)
    assert "RemoveLauncher" in items and "CopyFullDetails" in items
    assert items == panel.ui()
    assert [entry for entry in items if entry in (
        "#Export options", "#Import options", "#Setup", "#Status")] == [
        "#Export options", "#Import options", "#Setup", "#Status"]
print("PASS native layout and stable repeated draws")
