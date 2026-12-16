"""Rollback tests use disposable runtimes and synthetic IDE profile data only."""

import json
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import nimwing_task_backup as backup
finally:
    sys.path.pop(0)


@pytest.fixture()
def layout(tmp_path, monkeypatch):
    if sys.platform != "win32":
        monkeypatch.setattr(backup, "_seal", lambda data: data[::-1])
        monkeypatch.setattr(backup, "_unseal", lambda data: data[::-1])
    result = backup.Layout(tmp_path / "home", tmp_path / "Nimwing", tmp_path / "Startup")
    for folder in backup.TREES:
        (result.install / folder).mkdir(parents=True)
    for name in set(backup.FILES) | backup.REQUIRED:
        path = result.install / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"patched")
    (result.install / backup.META).write_text("Name: nimwing\nVersion: 4.1.0\n", encoding="utf-8")
    (result.install / "nimwing-install.txt").write_text("Nimwing for Windows\n", encoding="utf-8")
    for name, path in result.settings.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if name != backup.STARTUP:
            path.write_bytes(b"\xef\xbb\xbfprivate-profile\r\n")
    monkeypatch.setattr(backup, "windows_layout", lambda: result)
    return result


def test_cli_seals_profiles_and_checks_integrity(layout, capsys):
    assert backup.main(["create"]) == 0
    (folder,) = layout.backups.iterdir()
    assert backup.main(["verify", folder.name]) == 0
    text = capsys.readouterr().out
    assert "IDE files  7" in text and "shortcut present  False" in text
    assert "private-profile" not in text
    assert all(b"private-profile" not in p.read_bytes() for p in folder.iterdir())
    with (folder / "installation.zip").open("ab") as archive:
        archive.write(b"tampered")
    assert backup.main(["verify", folder.name]) == 1
    with pytest.raises(ValueError, match="integrity"):
        backup.restore(layout, folder.name, apply=True)


def test_runtime_repair_restores_patched_sources_and_generated_cache(layout):
    ipc = layout.install / backup.SITE / "nimwing/tasks/ipc.py"
    pyc = layout.install / backup.SITE / "nimwing/tasks/__pycache__/ipc.cpython-313.pyc"
    pyc.parent.mkdir()
    pyc.write_bytes(b"generated cache")
    key = backup.create(layout)
    ipc.write_bytes(b"original MSI")
    pyc.unlink()
    pyc.parent.rmdir()
    assert backup.restore(layout, key) == 2
    assert ipc.read_bytes() == b"original MSI" and not pyc.exists()
    assert backup.restore(layout, key, apply=True) == 2
    assert ipc.read_bytes() == b"patched" and pyc.read_bytes() == b"generated cache"
    assert backup.restore(layout, key, apply=True) == 0


def test_changed_settings_preserved_until_explicit_restore(layout, monkeypatch):
    profile = layout.settings["WorkBuddy AI"]
    previous = profile.read_bytes()
    shortcut = layout.settings[backup.STARTUP]
    key = backup.create(layout)
    profile.write_bytes(b"new")
    shortcut.write_bytes(b"not ours")
    with pytest.raises(ValueError, match="replace-settings"):
        backup.restore(layout, key, apply=True)
    monkeypatch.setattr(backup, "_owned", lambda layout: False)
    with pytest.raises(ValueError, match="Unrecognized sign-in shortcut"):
        backup.restore(layout, key, apply=True, replace_settings=True)
    assert profile.read_bytes() == b"new" and shortcut.read_bytes() == b"not ours"
    monkeypatch.setattr(backup, "_owned", lambda layout: True)
    assert backup.restore(layout, key, apply=True, replace_settings=True) == 2
    assert profile.read_bytes() == previous and not shortcut.exists()
    (safety,) = [p for p in layout.backups.iterdir() if p.name != key]
    _, saved = backup.verify(layout, safety.name)
    assert saved["WorkBuddy AI"] == b"new" and saved[backup.STARTUP] == b"not ours"


def test_missing_profile_is_not_a_deletion_request(layout):
    new = layout.settings["Antigravity Legacy"]
    new.unlink()
    key = backup.create(layout)
    new.write_bytes(b"created later")
    with pytest.raises(ValueError, match="newly created"):
        backup.restore(layout, key, apply=True, replace_settings=True)
    assert new.read_bytes() == b"created later"


def test_starts_disabled_or_restores_exact_owned_shortcut(layout, monkeypatch):
    shortcut = layout.settings[backup.STARTUP]
    shortcut.write_bytes(b"registered host")
    monkeypatch.setattr(backup, "_owned", lambda layout: False)
    with pytest.raises(ValueError, match="Unrecognized sign-in shortcut"):
        backup.create(layout)
    monkeypatch.setattr(backup, "_owned", lambda layout: True)
    key = backup.create(layout)
    shortcut.unlink()
    assert backup.restore(layout, key, apply=True, replace_settings=True) == 1
    assert shortcut.read_bytes() == b"registered host"


@pytest.mark.parametrize(
    "supervisor,state,expected",
    [("stopped", "stopped", 1), ("inactive", "ready", 1), ("inactive", "unreadable", 1), ("inactive", "missing", 0)],
)
def test_restore_requires_closed_tray_and_no_listener(layout, monkeypatch, supervisor, state, expected):
    from nimwing import session
    from nimwing.tasks import ipc
    from unittest.mock import Mock

    key = backup.create(layout)
    owner = Mock()
    monkeypatch.setattr(session, "Ownership", lambda: owner)
    monkeypatch.setattr(ipc, "_supervisor", lambda: (supervisor, None))
    monkeypatch.setattr(ipc, "_waiting_host", lambda: (None, state))
    if sys.platform != "win32":
        monkeypatch.setattr(ipc, "waiting_status", lambda: {"supervisor_state": supervisor, "state": state})
    assert backup.main(["restore", key, "--apply"]) == expected
    owner.take.assert_called_once()
    owner.release.assert_called_once()


def test_reject_wrong_installation_and_non_cache_archive_entries(layout):
    key = backup.create(layout)
    with pytest.raises(ValueError, match="Invalid backup ID"):
        backup.verify(layout, "../" + key)
    marker = layout.install / backup.META
    saved = marker.read_bytes()
    marker.write_bytes(b"Version: 4.2.0")
    with pytest.raises(ValueError, match="4.1.0"):
        backup.restore(layout, key, apply=True)
    marker.write_bytes(saved)
    archive, _ = backup.verify(layout, key)
    with ZipFile(archive, "a") as z:
        z.writestr("runtime/python/../../../outside/__pycache__/x.cpython-313.pyc", b"avoid")
    # Even a regenerated manifest must never authorize an out-of-tree write.
    path = archive.parent / "manifest.dpapi"
    manifest = json.loads(backup._unseal(path.read_bytes()))
    manifest["sha256"] = backup._digest(archive)
    path.write_bytes(backup._seal(json.dumps(manifest).encode()))
    with pytest.raises(ValueError, match="missing a file"):
        backup.restore(layout, key, apply=True)
    assert not (layout.install.parent / "outside").exists()


def test_concurrent_edit_aborts_and_reverts_other_writes(layout, monkeypatch):
    ipc = layout.install / backup.SITE / "nimwing/tasks/ipc.py"
    profile = layout.settings["Codex"]
    key = backup.create(layout)
    ipc.write_bytes(b"reinstalled MSI")
    profile.write_bytes(b"edited")
    publish = backup.clients._publish

    def race(path, expected, data):
        if path == profile:
            path.write_bytes(b"concurrent edit")
        publish(path, expected, data)

    monkeypatch.setattr(backup.clients, "_publish", race)
    with pytest.raises(backup.clients.SetupError, match="Concurrent edit"):
        backup.restore(layout, key, apply=True, replace_settings=True)
    assert ipc.read_bytes() == b"reinstalled MSI"
    assert profile.read_bytes() == b"concurrent edit"
