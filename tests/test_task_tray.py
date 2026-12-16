"""Exercise local task host controls without registering a tray or changing sign-in."""

from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nimwing.tasks import tray


@pytest.fixture
def ui():
    host = Mock(state="waiting", accepting=True, release_unconfirmed=False)
    surface = tray.Tray(host)
    surface.notify = Mock()
    surface.icon = Mock()
    surface.icon_added = True
    return surface


@pytest.mark.skipif(sys.platform != "win32", reason="Native pywin32 menu serialization")
@pytest.mark.parametrize("fault", [False, True])
def test_windows_tray_menu_items_without_showing_popup(ui, monkeypatch, fault):
    import win32gui as gui

    def menu_choice(menu, *args):
        items = [gui.GetMenuItemID(menu, i) for i in range(gui.GetMenuItemCount(menu))]
        assert items[-5:] == [tray._START, tray._STOP, tray._SIGN_IN, 0, tray._EXIT]
        assert (tray._RELEASE in items) is fault
        return tray._STOP

    ui.hwnd = 1
    if fault:
        ui.host.state, ui.host.release_unconfirmed = "fault", True
    monkeypatch.setattr(tray, "startup_enabled", lambda: False)
    monkeypatch.setattr(gui, "GetCursorPos", lambda: (0, 0))
    monkeypatch.setattr(gui, "SetForegroundWindow", Mock())
    monkeypatch.setattr(gui, "PostMessage", Mock())
    monkeypatch.setattr(gui, "TrackPopupMenu", menu_choice)
    ui.menu()
    ui.host.stop_accepting.assert_called_once()


def test_stop_accepting_does_not_stop_task_and_exit_waits_for_release(ui):
    ui.command(tray._STOP)
    ui.host.stop_accepting.assert_called_once()
    ui.command(tray._START)
    ui.host.start.assert_called_once()
    ui.host.state = "busy"
    ui.command(tray._EXIT)
    assert not ui.exiting and ui.tick()
    ui.host.exit_ready.assert_not_called()
    assert "Stop" in ui.notify.call_args.args[0]
    ui.host.state = "stopping"
    ui.command(tray._EXIT)
    ui.host.exit_ready.side_effect = [False, True]
    assert ui.tick()
    assert not ui.tick()
    ui.host.close.assert_not_called()


def test_exit_racing_submission_keeps_tray_alive(ui):
    ui.command(tray._EXIT)
    ui.host.state = "busy"
    ui.host.exit_ready.return_value = False
    assert ui.tick() and not ui.exiting
    ui.notify.assert_called_once()
    assert ui.tick()
    ui.host.exit_ready.assert_called_once()


@pytest.mark.parametrize(("uncertain", "detail"), [(False, "Start"), (True, "release")])
def test_fault_shown_once_per_transition(ui, uncertain, detail):
    ui.host.release_unconfirmed = uncertain
    ui.host.state = "fault"
    assert ui.tick() and ui.tick()
    ui.notify.assert_called_once()
    assert detail in ui.notify.call_args.args[0]


def test_manual_release_confirmation_is_local_and_does_not_restart(ui, monkeypatch):
    constants = SimpleNamespace(MB_YESNO=4, MB_DEFBUTTON2=256, MB_ICONWARNING=48, IDYES=6)
    gui = Mock()
    gui.MessageBox.side_effect = [7, 6]
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", constants)
    ui.hwnd = 123
    ui.host.release_unconfirmed = True
    ui.host.state = "busy"
    ui.command(tray._RELEASE)
    gui.MessageBox.assert_not_called()
    ui.host.state = "fault"
    ui.command(tray._RELEASE)
    assert gui.MessageBox.call_args.args[-1] & constants.MB_DEFBUTTON2
    ui.host.confirm_release.assert_not_called()
    ui.command(tray._RELEASE)
    ui.host.confirm_release.assert_called_once()
    ui.host.start.assert_not_called()
    ui.host.stop_accepting.assert_not_called()


@pytest.fixture
def startup(tmp_path, monkeypatch):
    # Only the redirected, temporary fake Startup folder can be accessed.
    folder = tmp_path / "redirected"
    folder.mkdir()
    target = tmp_path / "runtime" / "pythonw.exe"
    target.parent.mkdir()
    target.touch()
    dest = folder / "test.lnk"
    monkeypatch.setattr(tray, "startup_path", lambda: dest)
    monkeypatch.setattr(tray, "_pythonw", lambda: target)
    monkeypatch.setattr(tray, "_icon_file", lambda: tmp_path / "no-icon.ico")
    return dest, target


def test_startup_disabled_by_default_and_explicit_toggle_only(monkeypatch, startup, ui):
    dest, target = startup
    shell = SimpleNamespace(SLGP_RAWPATH=4)
    monkeypatch.setitem(sys.modules, "win32com.shell", SimpleNamespace(shell=shell))
    link, file = Mock(), Mock()
    file.Save.side_effect = lambda name, flag: Path(name).write_text("temporary fixture")
    link.GetArguments.return_value = tray.ARGUMENTS
    link.GetDescription.return_value = tray.DESCRIPTION
    link.GetPath.return_value = str(target), None
    monkeypatch.setattr(tray, "_shell_link", lambda: (link, file))
    ui.command(tray._START)
    assert ui.tick() and not tray.startup_enabled() and not dest.exists()
    file.Save.assert_not_called()
    ui.command(tray._SIGN_IN)
    assert tray.startup_enabled()
    link.SetPath.assert_called_once_with(str(target))
    link.SetArguments.assert_called_once_with("-I -m nimwing task-tray")
    link.SetDescription.assert_called_once_with(tray.DESCRIPTION)
    ui.command(tray._SIGN_IN)
    assert not tray.startup_enabled() and not dest.exists()
    ui.notify.assert_not_called()


@pytest.mark.parametrize("change", ["description", "args", "path", "invalid"])
def test_foreign_shortcut_is_never_overwritten_or_removed(monkeypatch, startup, ui, change):
    dest, target = startup
    dest.write_text("someone else's shortcut")
    monkeypatch.setitem(sys.modules, "win32com.shell", SimpleNamespace(shell=SimpleNamespace(SLGP_RAWPATH=4)))
    link, file = Mock(), Mock()
    monkeypatch.setattr(tray, "_shell_link", lambda: (link, file))
    link.GetArguments.return_value = "other" if change == "args" else tray.ARGUMENTS
    link.GetDescription.return_value = "other" if change == "description" else tray.DESCRIPTION
    link.GetPath.return_value = (str(target.with_name("other.exe") if change == "path" else target), None)
    if change == "invalid":
        file.Load.side_effect = OSError()
    assert not tray.remove_startup_shortcut()
    ui.command(tray._SIGN_IN)
    ui.notify.assert_called_once()
    assert dest.read_text() == "someone else's shortcut"
    file.Save.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shell link serialization")
def test_windows_shell_link_round_trip_in_temporary_fixture(startup):
    dest, target = startup
    tray._enable_startup()
    assert tray.owns_shortcut(dest, target)
    assert tray.remove_startup_shortcut()
    assert not dest.exists()


def test_only_one_unelevated_supervisor_per_login(monkeypatch):
    from nimwing.tasks import ipc

    sec, api, event = Mock(TokenElevation=20), Mock(), Mock()
    monkeypatch.setitem(sys.modules, "win32security", sec)
    monkeypatch.setitem(sys.modules, "win32api", api)
    monkeypatch.setitem(sys.modules, "win32event", event)
    monkeypatch.setitem(sys.modules, "winerror", SimpleNamespace(ERROR_ALREADY_EXISTS=183))
    monkeypatch.setattr(ipc, "logon", lambda: "fake")
    sec.ConvertSidToStringSid.return_value = "login"
    sec.GetTokenInformation.return_value = 1
    with pytest.raises(PermissionError):
        tray._login_mutex()
    event.CreateMutex.assert_not_called()
    sec.GetTokenInformation.return_value = 0
    api.GetLastError.return_value = 183
    assert tray._login_mutex() is None
    event.CreateMutex.assert_called_once_with(None, False, r"Local\Nimwing.TaskHost.login")
    event.CreateMutex.return_value.Close.assert_called_once()
    api.GetLastError.return_value = 0
    assert tray._login_mutex() is event.CreateMutex.return_value
    assert sec.OpenProcessToken.return_value.Close.call_count == 3


def test_sign_in_waits_for_shell_and_reinstalls_icon_after_explorer_restart(monkeypatch, tmp_path):
    api = Mock()
    event = Mock()
    gui = Mock(
        error=OSError,
        NIM_ADD=0,
        NIM_MODIFY=1,
        NIM_DELETE=2,
        NIF_MESSAGE=1,
        NIF_ICON=2,
        NIF_TIP=4,
    )
    constants = SimpleNamespace(WM_APP=100, WM_CLOSE=16, IDI_APPLICATION=32512, QS_ALLINPUT=255)
    monkeypatch.setitem(sys.modules, "win32api", api)
    monkeypatch.setitem(sys.modules, "win32event", event)
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32con", constants)
    monkeypatch.setattr(tray, "_icon_file", lambda: tmp_path / "no-icon.ico")
    host = Mock(state="waiting")
    surface = tray.Tray(host)
    gui.Shell_NotifyIcon.side_effect = [OSError(), None, None, None, None]
    gui.RegisterWindowMessage.return_value = 222
    gui.PumpWaitingMessages.side_effect = [0, 0, 0, 1]

    def check_visible():
        assert surface.icon_added

    host.start.side_effect = check_visible
    surface.run()
    host.start.assert_called_once()
    event.MsgWaitForMultipleObjects.assert_any_call((), False, 250, 255)
    assert [call.args[0] for call in gui.Shell_NotifyIcon.call_args_list] == [0, 0, 1, 2]
    gui.WNDCLASS.return_value.lpfnWndProc[222](1, 222, 0, 0)
    assert surface.tick()
    assert gui.Shell_NotifyIcon.call_args.args[0] == gui.NIM_ADD
