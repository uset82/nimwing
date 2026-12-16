"""Small, verified adapters for the Windows task executor. No untrusted app arguments."""

from __future__ import annotations

import ctypes
import hashlib
import math
import os
from pathlib import Path
import re
import time

from PIL import Image, ImageChops, ImageDraw


class Blocked(RuntimeError):
    """A user-visible, non-sensitive reason to pause."""


class Moved(Blocked):
    """Target moved before dispatch. Safe to locate again."""


def fitted(points, size):
    """Use an inset square so an ellipse stays round even on a wide canvas."""
    w, h = size
    side = min(w, h) - 18
    if side < 100:
        raise Blocked("The visible canvas is too small.")
    return [(round((w - side) / 2 + x * side), round((h - side) / 2 + y * side)) for x, y in points]


def compare(image, paths):
    """Compare both ways: expected ink near the path AND no unexplained marks."""
    ink = image.convert("L").point(lambda p: 255 if p < 210 else 0)
    if not paths:
        return not ink.getbbox() and all(low >= 226 for low, _ in image.getextrema())
    wanted = Image.new("L", image.size)
    draw = ImageDraw.Draw(wanted)
    for path in paths:
        pts = fitted(path, image.size)
        draw.line(pts, 255, width=11, joint="curve")
        for x, y in pts:
            draw.ellipse((x - 5, y - 5, x + 5, y + 5), 255)
    if ImageChops.subtract(ink, wanted).getbbox():
        return False
    # Verify each segment set separately so a missing whisker fails even on a detailed drawing.
    for path in paths:
        samples = []
        coords = fitted(path, image.size)
        for (x, y), (u, v) in zip(coords, coords[1:]):
            count = max(1, math.ceil(math.hypot(u - x, v - y) / 3))
            samples.extend((round(x + (u - x) * i / count), round(y + (v - y) * i / count)) for i in range(count + 1))
        if sum(bool(ink.crop((x - 3, y - 3, x + 4, y + 4)).getbbox()) for x, y in samples) < len(samples) * 0.96:
            return False
    return True


_APPS = {
    "paint": ("mspaint.exe", "Microsoft.Paint"),
    "notepad": ("notepad.exe", "Microsoft.WindowsNotepad"),
    "calculator": ("calculatorapp.exe", "Microsoft.WindowsCalculator"),
}


def _identity(pid, app):
    from .. import native_win32 as w
    import win32api
    import win32process

    h = win32api.OpenProcess(0x1000, False, pid)
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_ulong(len(buf))
        if not w._k.QueryFullProcessImageNameW(int(h), 0, buf, ctypes.byref(size)):
            raise Blocked("Cannot verify this app.")
        path = Path(buf.value)
        name, package = _APPS[app]
        from win32com.shell import shell, shellcon

        # An MCP client can supply a minimal environment without ProgramFiles.
        base = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAM_FILES, 0, 0)) / "WindowsApps"
        windows = Path(win32api.GetSystemDirectory())
        if path.name.lower() != name or not (
            (
                path.is_relative_to(base)
                and path.relative_to(base).parts[0].startswith(package + "_")
                and path.relative_to(base).parts[0].endswith("__8wekyb3d8bbwe")
            )
            or (app in ("paint", "notepad") and path.parent == windows)
        ):
            raise Blocked("Unexpected Windows application. Check the target.")
        return str(win32process.GetProcessTimes(h)["CreationTime"])
    finally:
        h.Close()


def _wait(check, cancelled, timeout=6):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not cancelled():
        try:
            result = check()
            if result:
                return result
        except (Moved, OSError):
            pass
        time.sleep(0.05)
    raise Blocked("Could not confirm the intended app. Check the foreground window.")


class Windows:
    def __init__(self, send, cancelled):
        from .. import native_win32 as w
        from comtypes import client
        import win32gui

        self.gui = win32gui
        self.w = w
        client.gen_dir = None
        self.m = client.GetModule("UIAutomationCore.dll")
        self.ui = client.CreateObject(self.m.CUIAutomation, interface=self.m.IUIAutomation)
        self.send, self.cancelled = send, cancelled
        self.app = self.bound = self.base = None
        self.paths = []
        self.elements = {}
        self.launching = None

    def _element(self, name):
        if name not in self.elements:
            cond = self.ui.CreatePropertyCondition(30011, name)
            el = self.root.FindFirst(4, cond)
            if not el:
                raise Moved("Required control is not visible.")
            self.elements[name] = el
        return self.elements[name]

    def _rect(self, name):
        el = self._element(name)
        if el.CurrentIsOffscreen or not el.CurrentIsEnabled:
            raise Moved("Control is hidden or disabled.")
        r = el.CurrentBoundingRectangle
        if r.right <= r.left or r.bottom <= r.top:
            raise Moved("Invalid control bounds.")
        return r.left, r.top, r.right, r.bottom

    def _check(self):
        if self.cancelled():
            raise Blocked("Task interrupted.")
        self.w.ensure_active()
        if self.gui.GetForegroundWindow() != self.hwnd or self.w._identity(self.hwnd) != self.pid:
            raise Moved("Return to the approved document before resuming.")
        if self.app == "notepad" and self.w.window(None, require_focus=True)[1] != self.editor:
            raise Moved("The Notepad tab or keyboard focus changed.")
        if self.app == "paint":
            if not _untitled(self.gui.GetWindowText(self.hwnd)):
                raise Blocked("Expected the same untitled drawing.")
            if self._identity() != self.bound:
                raise Blocked("The Paint document or zoom changed.")

    def _identity(self):
        extra = ""
        if self.app == "paint":
            zoom = (
                self._element("ZoomSliderControl")
                .GetCurrentPattern(10003)
                .QueryInterface(self.m.IUIAutomationRangeValuePattern)
            )
            extra = (
                self._element("image").GetRuntimeId(),
                self._element("CanvasSizeTextBlock").CurrentName,
                zoom.CurrentValue,
            )
        return hashlib.sha256(
            repr((self.app, self.hwnd, self.pid, self.birth, self.editor, extra)).encode()
        ).hexdigest()

    def _attach(self, app, existing, *, launching=False):
        hwnd = self.gui.GetForegroundWindow()
        if not hwnd or hwnd in existing:
            return None
        pid = self.w._identity(hwnd)
        if self.w._process(pid).lower() != _APPS[app][0]:
            return None
        self.birth = _identity(pid, app)
        self.app, self.hwnd, self.pid = app, hwnd, pid
        self.root = self.ui.ElementFromHandle(hwnd)
        self.elements = {}
        self.editor = 0
        if app == "notepad":
            target, editor, control = self.w.window(None, require_focus=True)
            if target["hwnd"] != hwnd or control["class_name"].lower() not in ("edit", "richeditd2dpt", "richedit50w"):
                return None
            self.editor = editor
            if launching and not self._blank_tab(existing):
                return None
        self.bound = self._identity()
        self._check()
        return self.bound

    def _blank_tab(self, existing):
        """Never use a restored document, even if empty. At most one click on New tab."""
        if self.tab_window and self.tab_window != self.hwnd:
            raise Blocked("Return to the Notepad window with the new tab.")
        if self.editor not in existing and _untitled(self.gui.GetWindowText(self.hwnd)) and self._length() == 0:
            return True
        if self.tab_window or time.monotonic() < self.settle:
            return False
        button = self._element("AddButton")
        parent = self.ui.ControlViewWalker.GetParentElement(button)
        if not parent or parent.CurrentControlType != 50018 or button.CurrentControlType != 50000:
            raise Blocked("Cannot identify the New tab button in Notepad.")
        existing.add(self.editor)
        self.tab_window = self.hwnd
        self._click("AddButton")
        return False

    def _raise_target(self, app, existing):
        """Request normal foreground activation once if Windows launched the app behind Paint."""
        candidates = []

        def collect(hwnd, _):
            if not self.gui.IsWindowVisible(hwnd) or hwnd in existing:
                return
            try:
                pid = self.w._identity(hwnd)
                if self.w._process(pid).lower() == _APPS[app][0]:
                    _identity(pid, app)
                    if app != "notepad" or self.gui.GetClassName(hwnd) == "Notepad":
                        candidates.append(hwnd)
            except (OSError, RuntimeError):
                pass

        self.gui.EnumWindows(collect, None)
        if len(candidates) != 1 or self.cancelled():
            return
        self.raised = True
        hwnd = candidates[0]
        if self.gui.GetForegroundWindow() == hwnd:
            return
        try:
            if self.gui.IsIconic(hwnd):
                self.gui.ShowWindow(hwnd, 9)
            if not self.cancelled():
                self.gui.SetForegroundWindow(hwnd)
        except self.gui.error:
            raise Blocked("Bring the requested app to the front and resume here.") from None

    def _prepare_launch(self, app):
        import win32process

        existing = set()

        def remember(hwnd, _):
            try:
                pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                if self.w._process(pid).lower() != _APPS[app][0]:
                    return
                if app == "notepad":
                    self.gui.EnumChildWindows(hwnd, lambda child, _: existing.add(child), None)
                else:
                    existing.add(hwnd)
            except (RuntimeError, OSError):
                pass

        self.gui.EnumWindows(remember, None)
        if self.cancelled():
            raise Blocked("Task interrupted.")
        self.launching = (app, existing)
        self.tab_window = None
        self.raised = False
        self.settle = time.monotonic() + 0.65

    def open(self, app):
        self._prepare_launch(app)
        if app == "paint":
            os.startfile(r"shell:AppsFolder\Microsoft.Paint_8wekyb3d8bbwe!App")
        else:
            from ..open import _launch

            _launch("notepad.exe" if app == "notepad" else "calc.exe")
        return self.inspect_launch(app, 10)

    def inspect_launch(self, app, timeout=1):
        if self.launching is None and app == "notepad":
            # A freshly approved recovery can request a new tab in an already open
            # Notepad. No window launch, no adoption of any existing editor.
            self._prepare_launch(app)
            self.settle = 0
            timeout = 4
        if self.launching is None or self.launching[0] != app:
            raise Blocked("Cannot confirm the original launch. Stop and inspect the window.")
        existing = self.launching[1]
        self.paths = []
        self.base = None

        def locate():
            if not self.raised and time.monotonic() > self.settle:
                self._raise_target(app, existing)
            return self._attach(app, existing, launching=True)

        return _wait(locate, self.cancelled, timeout)

    def bind(self, app, fp, paths):
        if self._attach(app, set()) != fp:
            raise Blocked("Return to the exact approved document.")
        self.paths = list(paths)

    def _click(self, name):
        self._check()
        bounds = self.gui.GetWindowRect(self.hwnd)
        x1, y1, x2, y2 = self._rect(name)
        x, y = (x1 + x2) // 2, (y1 + y2) // 2
        target = self.w.window((x, y))[0]
        if target["hwnd"] != self.hwnd:
            raise Moved("The target is covered.")
        self.send(dict(op="click", x=x, y=y, _target=target, _bounds=bounds, _control=name))

    def _pencil(self):
        el = self._element("PencilTool")
        return el.GetCurrentPattern(10015).QueryInterface(self.m.IUIAutomationTogglePattern).CurrentToggleState == 1

    def _canvas(self):
        self._check()
        area = self._rect("image")
        clip = self._rect("scrollViewer")
        left, top = max(area[0], clip[0]), max(area[1], clip[1])
        right, bottom = min(area[2], clip[2]), min(area[3], clip[3])
        size = min(620, right - left - 32, bottom - top - 32)
        if size < 145:
            raise Blocked("Reveal more of the Paint canvas.")
        x, y = (left + right - size) // 2, (top + bottom - size) // 2
        # A moved window is OK. Never silently scale a partially finished drawing.
        geometry = (size, x - area[0], y - area[1])
        if self.base and self.base != geometry:
            raise Blocked("Restore the original canvas size before resuming.")
        self.base = geometry
        for i in (0.02, 0.5, 0.98):
            for j in (0.02, 0.5, 0.98):
                if self.w.window((x + int(size * i), y + int(size * j)))[0]["hwnd"] != self.hwnd:
                    raise Moved("Uncover the Paint canvas.")
        pixels = self.w.capture(dict(x=x, y=y, width=size, height=size))
        self._check()
        if self._rect("image") != area:
            raise Moved("The canvas moved during capture.")
        return pixels, x, y

    def _note(self):
        self._check()
        if not _untitled(self.gui.GetWindowText(self.hwnd)) and self._length() == 0:
            raise Blocked("A fresh untitled Notepad tab is required.")
        import win32con

        length = self._length()
        if length > 512:
            raise Blocked("Unexpected content in Notepad.")
        buf = ctypes.create_unicode_buffer(length + 2)
        read = self._message(win32con.WM_GETTEXT, length + 2, ctypes.addressof(buf))
        self._check()
        if read != length:
            raise Moved("Notepad text changed during verification.")
        return buf.value

    def _message(self, msg, a, b):
        import ctypes.wintypes as wt

        result = ctypes.c_size_t()
        func = ctypes.WinDLL("user32").SendMessageTimeoutW
        func.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM, wt.UINT, wt.UINT, ctypes.c_void_p]
        if not func(self.editor, msg, a, b, 2, 350, ctypes.byref(result)):
            raise Blocked("Notepad is not responding.")
        return result.value

    def _length(self):
        return self._message(14, 0, 0)

    def _number(self):
        self._check()
        label = self._element("CalculatorResults").CurrentName
        value = re.sub(r"^[^\d+-]*", "", label).strip()
        if not re.fullmatch(r"\d+(?:[.,\s]\d{3})*", value):
            return None
        return int(re.sub(r"\D", "", value))

    def inspect(self, step):
        if step["op"] == "stroke":
            im, _, _ = self._canvas()
            if compare(im, [*self.paths, step["points"]]):
                return "complete"
            if compare(im, self.paths):
                return "absent"
        elif step["op"] == "type":
            current = self._note()
            if current == step["text"]:
                return "complete"
            if not current:
                return "absent"
        elif step["op"] == "calculate":
            a, b = map(int, step["expression"].split("*"))
            if self._number() == a * b:
                return "complete"
        return "uncertain"

    def perform(self, step, verifying):
        op = step["op"]
        if op == "stroke":
            if not self._pencil():
                self._click("PencilTool")
                _wait(self._pencil, self.cancelled, 2)
            bounds = self.gui.GetWindowRect(self.hwnd)
            im, x, y = self._canvas()
            if not compare(im, self.paths):
                raise Blocked("Check the canvas for unexpected or missing marks.")
            path = [(x + a, y + b) for a, b in fitted(step["points"], im.size)]
            target = self.w.window(path[0])[0]
            if target["hwnd"] != self.hwnd or not self._pencil():
                raise Moved("Paint target changed.")
            self._check()
            self.send(dict(op="stroke", x=path[0][0], y=path[0][1], points=path, _target=target, _bounds=bounds))
        elif op == "type":
            if self._note() != "":
                raise Blocked("The new Notepad tab is no longer blank.")
            target, focus, _ = self.w.window(None, require_focus=True)
            if focus != self.editor:
                raise Moved("Notepad focus changed.")
            self.send(dict(op="type", text=step["text"], _target=target, _focus=focus))
        elif op == "calculate":
            a, b = step["expression"].split("*")
            if self._number() != 0:
                raise Blocked("A fresh Calculator is required.")
            for key in a + "*" + b + "=":
                name = {"*": "multiplyButton", "=": "equalButton"}.get(key, f"num{key}Button")
                self._click(name)
                if key == "*":
                    _wait(lambda: self._number() == int(a), self.cancelled, 1)
        else:
            raise ValueError("Unsupported action.")
        verifying()
        _wait(lambda: self.inspect(step) == "complete", self.cancelled, 1.4)

    def commit(self, step):
        if step["op"] == "stroke":
            self.paths.append(step["points"])


def _untitled(title):
    return bool(
        re.fullmatch(
            r"\s*\*?\s*(untitled|uten navn|navnløs|sin título|sin titulo)\s*\*?"
            r"(?:\s*[-–—]\s*(paint|notepad|notisblokk|bloco de notas|bloc de notas))?\s*",
            title,
            re.I,
        )
    )
