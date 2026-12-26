# SPDX-License-Identifier: GPL-3.0-or-later
"""One custom 3D-Coat data folder, including an unrelated more recent default folder."""
import os
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge_fixture as f
from bridge_fixture import applink, receipts
from coatlink import after_import

sys.path.insert(0, str(f.REPO / "coat_side"))
sys.path.insert(0, str(f.REPO / "coat_side" / "tests"))
import CoatLinkInstall as setup
from fake_coat import build_environment

coat, cmd = build_environment(str(f.home))
import CoatLinkLib as peer

docs = f.home / "Documents"
shared = docs / "AppLinks" / "3D-Coat" / "Exchange"
shared.mkdir(parents=True)
other = docs / "3DCoat2026"
(other / "UserPrefs" / "Scripts").mkdir(parents=True)
(other / "Exchange").mkdir()
custom = f.home / "Work files" / "Clay data"
scripts = custom / "UserPrefs" / "Scripts"
scripts.mkdir(parents=True)
(custom / "Exchange").mkdir()
(custom.parent / "AppLinks" / "3D-Coat" / "Exchange").mkdir(parents=True)

with patch.dict(os.environ, {"COATLINK_DOCS": str(docs), "COAT_FILES_PATH": str(custom)}), \
        patch.object(applink, "_documents_bases", return_value=[str(docs)]):
    assert setup.user_prefs() == custom / "UserPrefs"
    assert setup.apply(scripts=setup.user_prefs() / "Scripts").verified
    source = setup.extension_dir(scripts) / "CoatLinkLib.py"
    assert source.is_file()
    with patch.object(peer, "__file__", str(source)):
        assert Path(peer.user_data_dir()) == custom
        assert Path(peer.primary_root()) == shared
        peer.coat_settings_info()
    assert (custom / "CoatLink.json").is_file()
    assert Path(after_import.shared_log_path()) == Path(applink.shared_log_path()) == custom / "CoatLink.log"
    # A newer unrelated report cannot override the profile selected by the user.
    stale = other / "CoatLink.json"
    receipts.write(stale, {"coat": {"scene_units": "WRONG"}})
    os.utime(stale, (stale.stat().st_mtime + 5,) * 2)
    assert Path(applink.coat_state()["source"]) == source
    assert Path(applink.resolve_exchange()) == shared
    assert set(map(Path, applink.exchange_roots())) == {shared, custom / "Exchange"}
    assert setup.apply(scripts=setup.user_prefs() / "Scripts", remove=True).verified
    assert not source.exists() and not (other / "UserPrefs" / "Scripts" / "cExtensions").exists()
    assert stale.exists() and (custom / "CoatLink.json").exists()
print("CUSTOM PROFILE DISCOVERY PASSED")
f.finish()
