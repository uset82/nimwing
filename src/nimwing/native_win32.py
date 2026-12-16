"""Win32 calls for the user-approved, visible Nimwing desktop session.

Loaded only on Windows. Never retain a frame, user input or an application handle.
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from pathlib import PureWindowsPath
import os
import threading
import time

import mss
from PIL import Image


class Mouse(c.Structure):
    _fields_ = [
        ("x", w.LONG),
        ("y", w.LONG),
        ("data", w.DWORD),
        ("flags", w.DWORD),
        ("time", w.DWORD),
        ("tag", c.c_size_t),
    ]


class Key(c.Structure):
    _fields_ = [("key", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("tag", c.c_size_t)]


class _Payload(c.Union):
    _fields_ = [("mouse", Mouse), ("key", Key)]


class Input(c.Structure):
    _anonymous_ = ("payload",)
    _fields_ = [("kind", w.DWORD), ("payload", _Payload)]


class _KeyEvent(c.Structure):
    _fields_ = [("vk", w.DWORD), ("scan", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("tag", c.c_size_t)]


class _Monitor(c.Structure):
    _fields_ = [("size", w.DWORD), ("bounds", w.RECT), ("work", w.RECT), ("flags", w.DWORD), ("device", w.WCHAR * 32)]


class _Gui(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("flags", w.DWORD),
        ("active", w.HWND),
        ("focus", w.HWND),
        ("capture", w.HWND),
        ("menu", w.HWND),
        ("move", w.HWND),
        ("caret", w.HWND),
        ("rect", w.RECT),
    ]


class _ProcessEntry(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("usage", w.DWORD),
        ("pid", w.DWORD),
        ("heap_id", c.c_size_t),
        ("module_id", w.DWORD),
        ("threads", w.DWORD),
        ("parent_pid", w.DWORD),
        ("priority", w.LONG),
        ("flags", w.DWORD),
        ("exe", w.WCHAR * 260),
    ]


_ANCESTOR_STOP_EXES = frozenset(
    {
        "explorer.exe",
        "sihost.exe",
        "svchost.exe",
        "services.exe",
        "wininit.exe",
        "winlogon.exe",
        "csrss.exe",
        "smss.exe",
        "system",
        "runtimebroker.exe",
        "applicationframehost.exe",
    }
)


_u = c.WinDLL("user32", use_last_error=True)
_k = c.WinDLL("kernel32", use_last_error=True)
_s = c.WinDLL("shcore", use_last_error=True)
_a = c.WinDLL("advapi32", use_last_error=True)

_Enum = c.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, w.LPRECT, w.LPARAM)
_Hook = c.WINFUNCTYPE(w.LPARAM, c.c_int, w.WPARAM, w.LPARAM)


def _bind(dll, name, restype, *args):
    func = getattr(dll, name)
    func.restype = restype
    func.argtypes = args
    return func


_bind(_u, "SetProcessDpiAwarenessContext", w.BOOL, w.HANDLE)
_bind(_u, "SetThreadDpiAwarenessContext", w.HANDLE, w.HANDLE)
_bind(_u, "OpenInputDesktop", w.HDESK, w.DWORD, w.BOOL, w.DWORD)
_bind(_u, "CloseDesktop", w.BOOL, w.HDESK)
_bind(_u, "GetThreadDesktop", w.HDESK, w.DWORD)
_bind(_u, "GetUserObjectInformationW", w.BOOL, w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPDWORD)
_bind(_u, "EnumDisplayMonitors", w.BOOL, w.HDC, w.LPRECT, _Enum, w.LPARAM)
_bind(_u, "GetMonitorInfoW", w.BOOL, w.HMONITOR, c.POINTER(_Monitor))
_bind(_s, "GetDpiForMonitor", c.c_long, w.HMONITOR, c.c_int, w.LPUINT, w.LPUINT)
_bind(_u, "GetForegroundWindow", w.HWND)
_bind(_u, "WindowFromPoint", w.HWND, w.POINT)
_bind(_u, "GetAncestor", w.HWND, w.HWND, w.UINT)
_bind(_u, "GetWindowThreadProcessId", w.DWORD, w.HWND, w.LPDWORD)
_bind(_u, "GetGUIThreadInfo", w.BOOL, w.DWORD, c.POINTER(_Gui))
_bind(_u, "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
_bind(_u, "GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
_bind(_u, "GetWindowLongW", w.LONG, w.HWND, c.c_int)
_bind(_u, "IsWindowVisible", w.BOOL, w.HWND)
_bind(_k, "GetCurrentThreadId", w.DWORD)
_bind(_k, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)
_bind(_k, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
_bind(_k, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, w.LPDWORD)
_bind(_k, "CloseHandle", w.BOOL, w.HANDLE)
_bind(_k, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
_bind(_k, "Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(_ProcessEntry))
_bind(_k, "Process32NextW", w.BOOL, w.HANDLE, c.POINTER(_ProcessEntry))
_bind(_a, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, w.PHANDLE)
_bind(_a, "GetTokenInformation", w.BOOL, w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPDWORD)
_bind(_u, "GetCursorPos", w.BOOL, w.LPPOINT)
_bind(_u, "GetSystemMetrics", c.c_int, c.c_int)
_bind(_u, "GetAsyncKeyState", w.SHORT, c.c_int)
_bind(_u, "SendInput", w.UINT, w.UINT, c.POINTER(Input), c.c_int)
_bind(_u, "PeekMessageW", w.BOOL, w.LPMSG, w.HWND, w.UINT, w.UINT, w.UINT)
_bind(_u, "GetMessageW", c.c_int, w.LPMSG, w.HWND, w.UINT, w.UINT)
_bind(_u, "PostThreadMessageW", w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
_bind(_u, "SetWindowsHookExW", w.HHOOK, c.c_int, _Hook, w.HINSTANCE, w.DWORD)
_bind(_u, "UnhookWindowsHookEx", w.BOOL, w.HHOOK)
_bind(_u, "CallNextHookEx", w.LPARAM, w.HHOOK, c.c_int, w.WPARAM, w.LPARAM)


def prepare():
    _u.SetProcessDpiAwarenessContext(-4)


@contextmanager
def physical():
    previous = _u.SetThreadDpiAwarenessContext(-4)  # PER_MONITOR_AWARE_V2
    if not previous:
        raise RuntimeError("Windows cannot supply physical screen coordinates.")
    try:
        yield
    finally:
        _u.SetThreadDpiAwarenessContext(previous)


def _is_default(desktop):
    name = c.create_unicode_buffer(128)
    needed = w.DWORD()
    return (
        desktop
        and _u.GetUserObjectInformationW(desktop, 2, name, c.sizeof(name), c.byref(needed))
        and name.value.casefold() == "default"
    )


def ensure_active():
    desktop = _u.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    try:
        if not _is_default(desktop) or not _is_default(_u.GetThreadDesktop(_k.GetCurrentThreadId())):
            raise RuntimeError("The ordinary Windows desktop is unavailable. Stop and reconnect.")
    finally:
        if desktop:
            _u.CloseDesktop(desktop)


def displays():
    found = []

    @_Enum
    def visit(handle, _dc, _region, _data):
        info = _Monitor(size=c.sizeof(_Monitor))
        dx = w.UINT()
        dy = w.UINT()
        if (
            not _u.GetMonitorInfoW(handle, c.byref(info))
            or _s.GetDpiForMonitor(handle, 0, c.byref(dx), c.byref(dy))
            or not dx.value
        ):
            return False
        r = info.bounds
        found.append(
            (
                info.flags & 1,
                dict(
                    id=info.device.removeprefix("\\\\.\\"),
                    x=r.left,
                    y=r.top,
                    width=r.right - r.left,
                    height=r.bottom - r.top,
                    scale=dx.value / 96,
                ),
            )
        )
        return True

    if not _u.EnumDisplayMonitors(None, None, visit, 0) or not found:
        raise RuntimeError("Cannot determine the active displays and scale.")
    return [d for _, d in sorted(found, key=lambda item: -item[0])]


def capture(d):
    with mss.MSS() as camera:
        frame = camera.grab(dict(left=d["x"], top=d["y"], width=d["width"], height=d["height"]))
        return Image.frombytes("RGB", (frame.width, frame.height), frame.bgra, "raw", "BGRX")


def _process(pid):
    process = _k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        raise RuntimeError("Cannot verify the target process.")
    token = w.HANDLE()
    try:
        length = w.DWORD(32768)
        path = c.create_unicode_buffer(length.value)
        elevation = w.DWORD()
        size = w.DWORD()
        if not (
            _k.QueryFullProcessImageNameW(process, 0, path, c.byref(length))
            and _a.OpenProcessToken(process, 8, c.byref(token))  # TOKEN_QUERY
            and _a.GetTokenInformation(token, 20, c.byref(elevation), c.sizeof(elevation), c.byref(size))
            and not elevation.value
        ):
            raise RuntimeError("Elevated or unknown processes cannot be controlled.")
        return PureWindowsPath(path.value).name
    finally:
        if token.value:
            _k.CloseHandle(token)
        _k.CloseHandle(process)


def _text(func, hwnd):
    result = c.create_unicode_buffer(128)
    func(hwnd, result, len(result))
    return result.value


def _identity(hwnd):
    pid = w.DWORD()
    if not hwnd or not _u.GetWindowThreadProcessId(hwnd, c.byref(pid)) or not pid.value or pid.value == os.getpid():
        raise RuntimeError("An unknown or local controller window cannot be targeted.")
    return pid.value


def _inspect(hwnd):
    kind = _text(_u.GetClassNameW, hwnd)
    if not kind or ("edit" in kind.casefold() and _u.GetWindowLongW(hwnd, -16) & 0x20):
        raise RuntimeError("Cannot target a password or unknown control.")
    return kind


def window(point=None, *, require_focus=False):
    """Return verified top-level identity and a best-effort button label only."""
    leaf = _u.WindowFromPoint(w.POINT(*point)) if point is not None else _u.GetForegroundWindow()
    top = _u.GetAncestor(leaf, 2) if leaf else None
    pid = _identity(top)
    if _identity(leaf) != pid or not _u.IsWindowVisible(top):
        raise RuntimeError("Window ownership changed. Observe the screen again.")
    app = _process(pid)
    title = _text(_u.GetWindowTextW, top).strip().casefold()
    if (
        not app
        or app.casefold()
        in {
            "consent.exe",
            "credentialuibroker.exe",
            "logonui.exe",
            "lockapp.exe",
            "winlogon.exe",
            "securityhealthsystray.exe",
            "useraccountcontrolsettings.exe",
            "securityhealthservice.exe",
            "sechealthui.exe",
            "microsoft.aad.brokerplugin.exe",
            "credentialui.exe",
        }
        or title in {"nimwing", "nimwing pointer", "skydive", "skydive pointer"}
        or title.startswith(("nimwing  ·", "skydive  ·", "windows security", "user account control"))
        or _text(_u.GetClassNameW, top) in {"NimwingSessionControls", "SkyDiveSessionControls"}
    ):
        raise RuntimeError("Security and Nimwing windows require manual control.")
    target = dict(hwnd=top, pid=pid, app=app)
    if point is None:
        gui = _Gui(size=c.sizeof(_Gui))
        has_focus = _u.GetGUIThreadInfo(0, c.byref(gui)) and gui.focus
        if (require_focus and not has_focus) or _u.GetForegroundWindow() != top:
            raise RuntimeError("No stable keyboard focus. Observe the screen again.")
        target["focus_hwnd"] = gui.focus if has_focus else 0
        if has_focus:
            leaf = gui.focus
        if _identity(leaf) != pid or _u.GetAncestor(leaf, 2) != top:
            raise RuntimeError("The focused input belongs to another window.")
    else:
        target["control_hwnd"] = leaf
    kind = _inspect(leaf)
    button = kind.casefold() == "button"
    role = "button" if button else "field" if "edit" in kind.casefold() else "control"
    control = dict(class_name=kind, role=role, title=_text(_u.GetWindowTextW, leaf) if button else "")
    if _identity(top) != pid or _identity(leaf) != pid:
        raise RuntimeError("Target window changed.")
    return target, leaf, control


def window_bounds(hwnd):
    import win32gui

    return win32gui.GetWindowRect(hwnd)


def cursor():
    p = w.POINT()
    if not _u.GetCursorPos(c.byref(p)):
        raise RuntimeError("Cannot verify the pointer position.")
    return p.x, p.y


def client_pids() -> frozenset[int]:
    """Return ancestor PIDs of this MCP process up to the Windows shell boundary."""
    invalid = c.c_void_p(-1).value
    snap = _k.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == invalid:
        return frozenset()
    table: dict[int, tuple[int, str]] = {}
    try:
        entry = _ProcessEntry(size=c.sizeof(_ProcessEntry))
        if _k.Process32FirstW(snap, c.byref(entry)):
            while True:
                table[entry.pid] = (entry.parent_pid, entry.exe.casefold())
                if not _k.Process32NextW(snap, c.byref(entry)):
                    break
    finally:
        _k.CloseHandle(snap)
    found: set[int] = set()
    cur = os.getpid()
    seen = {cur}
    for _ in range(12):
        info = table.get(cur)
        if not info:
            break
        parent, _ = info
        if not parent or parent in seen:
            break
        seen.add(parent)
        pinfo = table.get(parent)
        if not pinfo or pinfo[1] in _ANCESTOR_STOP_EXES:
            break
        found.add(parent)
        cur = parent
    return frozenset(found)


def foreground_pid() -> int:
    hwnd = _u.GetForegroundWindow()
    if not hwnd:
        return 0
    pid = w.DWORD()
    if not _u.GetWindowThreadProcessId(hwnd, c.byref(pid)):
        return 0
    return int(pid.value)


def window_pid(x: int, y: int) -> int:
    leaf = _u.WindowFromPoint(w.POINT(x, y))
    if not leaf:
        return 0
    top = _u.GetAncestor(leaf, 2) or leaf
    pid = w.DWORD()
    if not _u.GetWindowThreadProcessId(top, c.byref(pid)):
        return 0
    return int(pid.value)


def virtual_bounds():
    return tuple(_u.GetSystemMetrics(i) for i in range(76, 80))


def held():
    return any(_u.GetAsyncKeyState(vk) < 0 for vk in (1, 2, 4, 5, 6, 16, 17, 18, 91, 92))


def dispatch(tag, kind, value, flags, x=0, y=0):
    if kind == "mouse":
        event = Input(kind=0, mouse=Mouse(x, y, value, flags, 0, tag))
    else:
        event = Input(kind=1, key=Key(value if not flags & 4 else 0, value if flags & 4 else 0, flags, 0, tag))
    if _u.SendInput(1, c.byref(event), c.sizeof(Input)) != 1:
        raise RuntimeError("Windows declined desktop input. Check the app and observe again.")


class Watch:
    """A short-lived event loop. Forward only takeover, Esc and approval signals."""

    def __init__(self, listener):
        self.listener = listener
        self.ready = threading.Event()
        self.thread = threading.Thread(name="Nimwing user control", target=self._run, daemon=True)
        self.closing = threading.Event()
        self.tid = None
        self.started = False

    def start(self):
        self.thread.start()
        if not self.ready.wait(4) or not self.started:
            self.close()
            raise RuntimeError("Could not enable desktop takeover. No input is available.")

    def alive(self):
        return self.started and not self.closing.is_set() and self.thread.is_alive()

    def close(self):
        self.closing.set()
        if self.tid and self.thread.is_alive():
            _u.PostThreadMessageW(self.tid, 0x0012, 0, 0)
        if self.thread.ident and self.thread != threading.current_thread():
            self.thread.join(2)

    def _run(self):
        @_Hook
        def key(code, msg, ptr):
            if code == 0:
                try:
                    event = _KeyEvent.from_address(ptr)
                    if hasattr(self.listener, "event_ns"):
                        self.listener.event_ns = None
                    if self.listener.key(event.vk, bool(event.flags & 0x80), bool(event.flags & 0x10), event.tag):
                        return 1
                except Exception:
                    self.listener.stop()
            return _u.CallNextHookEx(None, code, msg, ptr)

        @_Hook
        def mouse(code, msg, ptr):
            if code == 0:
                try:
                    event = Mouse.from_address(ptr)
                    if hasattr(self.listener, "event_ns") and not event.flags & 1:
                        age = (c.windll.kernel32.GetTickCount() - event.time) & 0xFFFFFFFF
                        self.listener.event_ns = time.monotonic_ns() - min(age, 60_000) * 1_000_000
                    self.listener.mouse(bool(event.flags & 1), event.tag, msg, (event.x, event.y))
                    if hasattr(self.listener, "event_ns"):
                        self.listener.event_ns = None
                except Exception:
                    self.listener.stop()
            return _u.CallNextHookEx(None, code, msg, ptr)

        installed = []
        try:
            _process(os.getpid())  # Nimwing must never run elevated.
            self.tid = _k.GetCurrentThreadId()
            message = w.MSG()
            _u.PeekMessageW(c.byref(message), None, 0, 0, 0)
            self.listener._f8_down = _u.GetAsyncKeyState(0x77) < 0
            for kind, callback in ((13, key), (14, mouse)):
                hook = _u.SetWindowsHookExW(kind, callback, _k.GetModuleHandleW(None), 0)
                if not hook:
                    return
                installed.append(hook)
            self.started = True
            self.ready.set()
            while not self.closing.is_set() and _u.GetMessageW(c.byref(message), None, 0, 0) > 0:
                pass
        except (RuntimeError, OSError):
            return
        finally:
            for hook in installed:
                _u.UnhookWindowsHookEx(hook)
            self.ready.set()
            if self.started and not self.closing.is_set():
                self.listener.stop()
