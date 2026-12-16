"""Per-login Windows task host controls. Only the tray menu can opt in to sign-in."""

from __future__ import annotations

from contextlib import suppress
import os
from pathlib import Path
import sys
import tempfile
import time

TITLE = "Nimwing Task Host"
ARGUMENTS = "-I -m nimwing task-tray"
DESCRIPTION = "Nimwing Task Host - wait for locally approved IDE tasks"
_START, _STOP, _SIGN_IN, _EXIT, _RELEASE = range(1, 6)
_LABELS = {
    "waiting": "Waiting for an IDE",
    "busy": "Task active",
    "starting": "Starting",
    "stopping": "Stopping",
    "stopped": "Not accepting tasks",
    "fault": "Check host and select Start",
}


def startup_path() -> Path:
    from win32com.shell import shell, shellcon

    return Path(shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, 0, 0)) / f"{TITLE}.lnk"


def _pythonw():
    return Path(sys.executable).resolve().with_name("pythonw.exe")


def _icon_file():
    runtime = _pythonw().parent
    root = runtime.parent if runtime.name.lower() == "scripts" else runtime.parent.parent
    return root / "nimwing.ico"


def _shell_link():
    import pythoncom
    from win32com.shell import shell

    link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
    return link, link.QueryInterface(pythoncom.IID_IPersistFile)


def owns_shortcut(path: Path, pythonw: Path) -> bool:
    """Inspect the stored command without resolving, repairing or launching the target."""
    if path.is_symlink() or not path.is_file():
        return False
    try:
        from win32com.shell import shell

        link, file = _shell_link()
        file.Load(str(path), 0)
        return (
            link.GetDescription() == DESCRIPTION
            and link.GetArguments() == ARGUMENTS
            and Path(link.GetPath(shell.SLGP_RAWPATH)[0]) == pythonw
        )
    except Exception:
        return False


def startup_enabled() -> bool:
    return owns_shortcut(startup_path(), _pythonw())


def remove_startup_shortcut() -> bool:
    path = startup_path()
    if not owns_shortcut(path, _pythonw()):
        return False
    path.unlink()
    return True


def _enable_startup():
    dest, target = startup_path(), _pythonw()
    if not target.is_file() or os.path.lexists(dest):
        raise FileExistsError("Cannot create the sign-in shortcut.")
    # Save and verify outside Startup, then rename without replacing an existing link.
    with tempfile.TemporaryDirectory(dir=dest.parent.parent) as tmp:
        path = Path(tmp) / dest.name
        link, file = _shell_link()
        link.SetPath(str(target))
        link.SetArguments(ARGUMENTS)
        link.SetDescription(DESCRIPTION)
        link.SetWorkingDirectory(str(target.parent))
        icon = _icon_file()
        if icon.is_file():
            link.SetIconLocation(str(icon), 0)
        file.Save(str(path), 1)
        if not owns_shortcut(path, target):
            raise ValueError("Cannot verify the sign-in shortcut.")
        path.rename(dest)


def _login_mutex():
    import win32api
    import win32event
    import win32security as security
    import winerror
    from . import ipc

    token = security.OpenProcessToken(win32api.GetCurrentProcess(), 8)
    try:
        if security.GetTokenInformation(token, security.TokenElevation):
            raise PermissionError("Start Nimwing Task Host with your normal Windows account, without elevation.")
    finally:
        token.Close()
    sid = security.ConvertSidToStringSid(ipc.logon())
    handle = win32event.CreateMutex(None, False, "Local\\Nimwing.TaskHost." + sid)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        handle.Close()
        return None
    return handle


class Tray:
    def __init__(self, supervisor):
        self.host = supervisor
        self.exiting = False
        self.icon_added = False
        self.last_state = None

    def command(self, choice):
        if choice == _EXIT:
            self.host.stop_accepting()
            if self.host.state == "busy":
                self.notify("Use Stop on the floating bar. Wait for input release and select Exit again.")
                return
            self.exiting = True
        elif choice == _START:
            self.exiting = False
            self.host.start()
        elif choice == _STOP:
            self.host.stop_accepting()
        elif choice == _RELEASE and self.host.state == "fault" and self.host.release_unconfirmed:
            import win32con as c
            import win32gui as gui

            question = "Have you manually checked that the mouse buttons and keys are released?"
            flags = c.MB_YESNO | c.MB_DEFBUTTON2 | c.MB_ICONWARNING
            if gui.MessageBox(self.hwnd, question, TITLE, flags) == c.IDYES:
                self.host.confirm_release()
        elif choice == _SIGN_IN:
            try:
                if startup_enabled():
                    if not remove_startup_shortcut():
                        raise RuntimeError("Shortcut changed.")
                else:
                    _enable_startup()
            except Exception:
                self.notify("Could not change Start at sign-in. Check the Windows Startup folder.")

    def tick(self):
        self.host.tick()
        if self.exiting:
            if self.host.exit_ready():
                return False
            if self.host.state in ("busy", "fault"):
                self.exiting = False
                self.notify(
                    "Exit is waiting for confirmed input release. Check the floating bar and select Exit again."
                )
        state = self.host.state
        if state != self.last_state or not self.icon_added:
            self.icon(state)
            if state == "fault" and self.icon_added:
                if self.host.release_unconfirmed:
                    self.notify(
                        "Input release is unconfirmed. Check the controls before choosing Confirm input release."
                    )
                else:
                    self.notify("Task host stopped. Check the Nimwing installation and choose Start to retry.")
            self.last_state = state
        return True

    def icon(self, state):
        import win32gui as gui

        flags = gui.NIF_MESSAGE | gui.NIF_ICON | gui.NIF_TIP
        tip = f"{TITLE} · {_LABELS.get(state, state)}"
        try:
            gui.Shell_NotifyIcon(
                gui.NIM_MODIFY if self.icon_added else gui.NIM_ADD,
                (self.hwnd, 1, flags, self.callback, self.image, tip),
            )
            self.icon_added = True
        except gui.error:
            # Explorer may still be starting at login. Retry on the next tick.
            self.icon_added = False

    def notify(self, message):
        import win32gui as gui

        with suppress(gui.error):
            gui.Shell_NotifyIcon(
                gui.NIM_MODIFY, (self.hwnd, 1, gui.NIF_INFO, 0, 0, "", message, 10000, TITLE, gui.NIIF_ERROR)
            )

    def menu(self):
        import win32con as c
        import win32gui as gui

        menu = gui.CreatePopupMenu()
        try:
            unconfirmed = self.host.state == "fault" and self.host.release_unconfirmed
            label = "Check input release" if unconfirmed else _LABELS.get(self.host.state, TITLE)
            gui.AppendMenu(menu, c.MF_GRAYED, 0, label)
            gui.AppendMenu(menu, c.MF_SEPARATOR, 0, "")
            if unconfirmed:
                gui.AppendMenu(menu, 0, _RELEASE, "Confirm input release…")
            can_start = self.host.state in ("stopped", "fault") and not unconfirmed
            gui.AppendMenu(menu, 0 if can_start else c.MF_GRAYED, _START, "Start")
            gui.AppendMenu(menu, 0 if self.host.accepting else c.MF_GRAYED, _STOP, "Stop accepting tasks")
            try:
                sign_in = c.MF_CHECKED if startup_enabled() else 0
            except Exception:
                sign_in = c.MF_GRAYED
            gui.AppendMenu(menu, sign_in, _SIGN_IN, "Start at sign-in")
            gui.AppendMenu(menu, c.MF_SEPARATOR, 0, "")
            gui.AppendMenu(menu, 0, _EXIT, "Exit")
            x, y = gui.GetCursorPos()
            gui.SetForegroundWindow(self.hwnd)
            flags = c.TPM_RIGHTBUTTON | c.TPM_RETURNCMD | c.TPM_NONOTIFY
            choice = gui.TrackPopupMenu(menu, flags, x, y, 0, self.hwnd, None)
            gui.PostMessage(self.hwnd, c.WM_NULL, 0, 0)
        finally:
            gui.DestroyMenu(menu)
        self.command(choice)

    def run(self):
        import win32api
        import win32con as c
        import win32event
        import win32gui as gui

        def event(hwnd, msg, wp, lp):
            if msg == self.callback and lp in (c.WM_LBUTTONUP, c.WM_RBUTTONUP):
                self.menu()
            elif msg == c.WM_CLOSE:
                self.command(_EXIT)
            elif msg == restart:
                self.icon_added = False
            return 0

        self.callback = c.WM_APP + 20
        restart = gui.RegisterWindowMessage("TaskbarCreated")
        wc = gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = "Nimwing.TaskHost.Tray"
        wc.lpfnWndProc = {self.callback: event, c.WM_CLOSE: event, restart: event}
        gui.RegisterClass(wc)
        self.hwnd = gui.CreateWindow(wc.lpszClassName, TITLE, 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
        custom = _icon_file()
        custom_image = custom.is_file()
        self.image = None
        try:
            if custom_image:
                self.image = gui.LoadImage(0, str(custom), c.IMAGE_ICON, 16, 16, c.LR_LOADFROMFILE)
            else:
                self.image = gui.LoadIcon(0, c.IDI_APPLICATION)
            # At sign-in, Explorer may need time to create the notification area.
            # Wait for controls before accepting any task.
            limit = time.monotonic() + 60
            while not self.icon_added:
                if gui.PumpWaitingMessages() or self.exiting:
                    return
                self.icon("starting")
                if time.monotonic() > limit:
                    raise RuntimeError("Windows notification area is unavailable.")
                if not self.icon_added:
                    win32event.MsgWaitForMultipleObjects((), False, 250, c.QS_ALLINPUT)
            self.host.start()
            deadline = time.monotonic()
            while not gui.PumpWaitingMessages():
                if time.monotonic() >= deadline:
                    if not self.tick():
                        break
                    deadline = time.monotonic() + 0.25
                wait = max(1, int((deadline - time.monotonic()) * 1000))
                win32event.MsgWaitForMultipleObjects((), False, wait, c.QS_ALLINPUT)
        finally:
            if self.icon_added:
                with suppress(gui.error):
                    gui.Shell_NotifyIcon(gui.NIM_DELETE, (self.hwnd, 1))
            if self.image and custom_image:
                gui.DestroyIcon(self.image)
            gui.DestroyWindow(self.hwnd)
            gui.UnregisterClass(wc.lpszClassName, wc.hInstance)


def main():
    if sys.platform != "win32":
        raise RuntimeError("Nimwing Task Host requires Windows.")
    import win32con
    import win32gui
    from .supervisor import Supervisor

    try:
        mutex = _login_mutex()
        if mutex is None:
            return
        try:
            supervisor = Supervisor()
            try:
                Tray(supervisor).run()
            finally:
                supervisor.close()
        finally:
            mutex.Close()
    except PermissionError as error:
        win32gui.MessageBox(0, str(error), TITLE, win32con.MB_ICONERROR)
    except Exception:
        win32gui.MessageBox(
            0, "Could not run the task host. Check the Nimwing installation.", TITLE, win32con.MB_ICONERROR
        )
