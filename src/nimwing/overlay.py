"""The floating controls for one IDE-owned desktop session.

The child owns two non-activating windows and a private pipe. It cannot capture,
connect, or send desktop input. Only the child's local controls emit user events.
"""

from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache
import json
import os
from pathlib import Path
import queue
import struct
import subprocess
import sys
import threading
import time
from typing import Callable

from PIL import Image, ImageDraw, ImageFont

from . import brand

_STATES = {
    "running": ("Running", "#3BE0B0"),
    "waiting": ("Waiting", "#F5B84B"),
    "done": ("Done", "#3BE0B0"),
    "preview": ("Preview", "#78A8FF"),
    "active": ("Active", "#3BE0B0"),
    "review": ("Review", "#F5B84B"),
    "paused": ("Paused", "#F5B84B"),
    "checking": ("Checking", "#9F87FF"),
    "stopped": ("Stopped", "#9AA7C4"),
}
_PULSE = 0.4
_LIMIT = 3.0


def _clean(value, length):
    return "".join(c for c in " ".join(str(value).split()) if c.isprintable())[:length]


def _write(stream, **payload):
    stream.write(json.dumps(payload).encode("ascii") + b"\n")
    stream.flush()


def _inside(box, x, y):
    return box[0] <= x < box[2] and box[1] <= y < box[3]


class Overlay:
    def __init__(
        self,
        client: str,
        task: str,
        on_pause: Callable[[], None],
        on_resume: Callable[[], None],
        on_stop: Callable[[], None],
    ):
        self.client, self.task = _clean(client, 64), _clean(task, 180)
        self.pause, self.resume, self.stop = on_pause, on_resume, on_stop
        self.capture_excluded = False
        self.pid = 0
        self.rect = (0, 0, 0, 0)
        self.proc = None
        self._ready = threading.Event()
        self._closed = threading.Event()
        self._lock = threading.Lock()
        self._updates = queue.Queue(maxsize=32)
        self._last = 0.0
        self._acks = {}
        self._seq = 0
        self.on_user_stop = None
        self.presented = 0

    def contains(self, x: int, y: int) -> bool:
        return _inside(self.rect, x, y)

    def start(self):
        if self.proc or self._closed.is_set():
            raise RuntimeError("The Nimwing bar cannot be reused.")
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-m", "nimwing.overlay"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.pid = self.proc.pid
        self._last = time.monotonic()
        for job in (self._read, self._send, self._monitor):
            threading.Thread(target=job, daemon=True, name="Nimwing bar " + job.__name__).start()
        if not self._ready.wait(5) or self._closed.is_set():
            self.close()
            raise RuntimeError("Could not display the Nimwing controls. Session canceled.")

    def update(
        self,
        state: str,
        detail: str = "",
        point: tuple[int, int] | None = None,
        clicked: bool = False,
        *,
        task_update=False,
        path=None,
    ):
        if state not in _STATES:
            raise ValueError("Unknown Nimwing state.")
        if self._closed.is_set() or not self.proc:
            raise RuntimeError("The Nimwing controls are unavailable.")
        review = task_update or state == "review" or "F8" in detail
        if review and (not detail or not detail.isprintable() or len(detail) > 180):
            raise ValueError("Use a short, printable single-line review.")
        with self._lock:
            self._seq += 1
            seq = self._seq
            if review:
                self._acks[seq] = ack = threading.Event()
        try:
            self._updates.put_nowait(
                dict(
                    state=state,
                    detail=detail if review else _clean(detail, 180),
                    point=point,
                    clicked=clicked,
                    ack=seq if review else 0,
                    **({"path": path or []} if task_update else {}),
                )
            )
            if review and (not ack.wait(2) or self._closed.is_set()):
                raise RuntimeError("Nimwing could not display the full review. Action canceled.")
            if task_update:
                return self.presented
        except queue.Full:
            self._finish(True)
            raise RuntimeError("Nimwing controls stopped responding.") from None
        finally:
            if review:
                with self._lock:
                    self._acks.pop(seq, None)

    def _read(self):
        try:
            with self.proc.stdout as source:
                for line in source:
                    if self._closed.is_set():
                        break
                    msg = json.loads(line)
                    event = msg["event"]
                    self._last = time.monotonic()
                    if event == "bar":
                        self.rect = tuple(msg["rect"])
                        self.capture_excluded = msg["excluded"]
                        self._ready.set()
                    elif event == "ack":
                        with self._lock:
                            if ack := self._acks.get(msg["seq"]):
                                self.presented = msg.get("presented", 0)
                                ack.set()
                    elif event == "user_stop" and self.on_user_stop:
                        self.on_user_stop()
                    elif event == "pause":
                        self.pause()
                    elif event == "resume":
                        self.resume()
                    elif event != "pulse":
                        break
        except (KeyError, OSError, ValueError, TypeError):
            pass  # A broken or invalid child reply must end the session.
        finally:
            self._finish(True)

    def _send(self):
        try:
            with self.proc.stdin as sink:
                _write(sink, client=self.client, task=self.task)
                while not self._closed.is_set():
                    try:
                        update = self._updates.get(timeout=_PULSE)
                    except queue.Empty:
                        update = {}
                    _write(sink, **update)
        except OSError:
            self._finish(True)

    def _monitor(self):
        # A stuck GUI or blocked writer must never leave a session unsupervised.
        while not self._closed.wait(_PULSE):
            if time.monotonic() - self._last > _LIMIT:
                self._finish(True)
                return

    def _finish(self, failed: bool):
        with self._lock:
            if self._closed.is_set():
                return
            self._closed.set()
            self._ready.set()
            for ack in self._acks.values():
                ack.set()
        try:
            if failed:
                self.stop()
        finally:
            if self.proc:
                if self.proc.poll() is None:
                    self.proc.kill()
                self.proc.wait(timeout=2)

    def close(self):
        self._finish(False)


@lru_cache(maxsize=24)
def _font(size, bold):
    root = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    try:
        return ImageFont.truetype(str(root / ("seguisb.ttf" if bold else "segoeui.ttf")), size)
    except OSError:
        return ImageFont.load_default(size=size)


@lru_cache(maxsize=4)
def _emblem(size: int) -> Image.Image:
    return brand.render_mark(size, badge=False, dark_bg=True)


def _bar(scale, client, task, state, detail, dock_top):
    """Compose at twice final resolution for clear Nimwing visuals on scaled displays."""
    review = state == "review" or "F8" in detail
    lines = []
    while detail and len(lines) < 2:
        n = len(detail)
        while n and _font(26, True).getlength(detail[:n]) > 1052:
            n -= 1
        if n < len(detail):
            n = detail.rfind(" ", 1, n + 1) if " " in detail[1 : n + 1] else n
        lines.append(detail[:n])
        detail = detail[n:]
    if detail:
        if review:
            raise ValueError("The complete review must fit the Nimwing bar.")
        lines[-1] = lines[-1][:-2] + "…"
    width, height = 560, 66 + (7 + 18 * len(lines) if lines else 0)
    size = (round(width * scale), round(height * scale))
    image = Image.new("RGBA", (width * 2, height * 2))
    art = ImageDraw.Draw(image)
    label, accent = _STATES[state]
    paused = state == "paused"
    art.rounded_rectangle((0, 0, width * 2 - 1, height * 2 - 1), 34, brand.BLACK, "#3A4E86", 2)

    def text(x, y, value, room, size, color, bold=False):
        font = _font(size * 2, bold)
        if font.getlength(value) > room * 2:
            low, high = 0, len(value)
            while low < high:
                mid = (low + high + 1) // 2
                if font.getlength(value[:mid] + "…") <= room * 2:
                    low = mid
                else:
                    high = mid - 1
            value = value[:low] + "…"
        art.text((2 * x, 2 * y), value, font=font, anchor="lm", fill=color)

    # Nimwing winged infinity-cursor emblem and the dock chevron below it.
    image.alpha_composite(_emblem(62), (23, 21))
    a, b = (94, 103) if dock_top else (103, 94)
    art.line([(43, a), (54, b), (65, a)], "#9BB9FF", 3)
    text(52, 21, "Nimwing", 68, 14, brand.WHITE, True)
    art.ellipse((234, 36, 248, 50), accent)
    text(130, 21, label, 64, 13, accent, True)
    # Preserve the short session identifier even with longer client names.
    name, sep, sid = client.rpartition(" · ")
    if sep and len(sid) == 8:
        text(198, 21, name, 84, 12, "#B8C6E6")
        text(282, 21, sep + sid, 72, 12, "#B8C6E6")
    else:
        text(198, 21, client, 154, 12, "#B8C6E6")
    text(52, 44, task or "Windows desktop", 296, 14, "#F5F7FC")
    if lines:
        art.line((28, 122, 1092, 122), "#273355", 2)
        for i, line in enumerate(lines):
            text(16, 75 + 18 * i, line, 528, 13, "#FFE0A3", True)
    zones = {"dock": (5, 5, 49, 59), "resume" if paused else "pause": (358, 12, 458, 54), "stop": (466, 12, 548, 54)}
    art.rounded_rectangle((716, 24, 916, 108), 19, brand.BLUE if paused else "#1F2B47")
    if paused:
        art.polygon([(748, 53), (748, 80), (769, 66)], brand.WHITE)
    else:
        for x in (752, 767):
            art.rounded_rectangle((x, 54, x + 6, 78), 2, brand.WHITE)
    text(391 if paused else 394, 33, "Resume" if paused else "Pause", 62, 14, brand.WHITE, True)
    art.rounded_rectangle((932, 24, 1096, 108), 19, "#B42E4B")
    art.rounded_rectangle((962, 56, 981, 75), 4, brand.WHITE)
    text(498, 33, "Stop", 46, 14, brand.WHITE, True)
    boxes = {key: tuple(round(v * scale) for v in box) for key, box in zones.items()}
    return image.resize(size, Image.Resampling.LANCZOS), boxes


@lru_cache(maxsize=16)
def _marker(scale, clicked):
    image = Image.new("RGBA", (136, 136))
    art = ImageDraw.Draw(image)
    color = brand.MINT if clicked else brand.BLUE
    accent = brand.MINT if clicked else brand.VIOLET
    outer = 40 if clicked else 28
    for r, border, thickness in ((outer, brand.WHITE, 10), (outer - 2, accent, 6)):
        art.ellipse((68 - r, 68 - r, 68 + r, 68 + r), outline=border, width=thickness)
    arrow = [(68, 68), (80, 120), (91, 105), (106, 126), (118, 118), (102, 98), (121, 96)]
    art.line([*arrow, arrow[0]], brand.WHITE, 10, joint="curve")
    art.polygon(arrow, color)
    side = 2 * round(34 * scale)
    return image.resize((side, side), Image.Resampling.LANCZOS)


def _api(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, result
    return fn


class _Windows:
    """Win32 surfaces in a dedicated process. No activation, focus or taskbar entry."""

    def __init__(self, client, task):
        self.client, self.task = client, task
        self.state = "checking"
        self.detail = ""
        self.at_top = self.done = False
        self.dirty = True
        self.down = self.boxes = self.bar = self.mark = None
        self.last_rect = None
        self.from_pause = self.hide_at = 0.0
        self.track = None
        u = C.WinDLL("user32", use_last_error=True)
        g = C.WinDLL("gdi32", use_last_error=True)
        h, i, d, ptr, text = W.HANDLE, C.c_int, W.DWORD, C.c_void_p, W.LPCWSTR
        _api(u, "SetProcessDpiAwarenessContext", i, h)(-4)
        if not _api(u, "SetThreadDpiAwarenessContext", h, h)(-4):
            raise C.WinError(C.get_last_error())
        self._def = _api(u, "DefWindowProcW", C.c_ssize_t, h, W.UINT, W.WPARAM, W.LPARAM)
        self._position = _api(u, "SetWindowPos", i, h, h, i, i, i, i, W.UINT)
        self._visible = _api(u, "IsWindowVisible", i, h)
        self._window_at = _api(u, "WindowFromPoint", h, W.POINT)
        self._cursor = _api(u, "GetCursorPos", i, C.POINTER(W.POINT))
        self._hide = _api(u, "ShowWindow", i, h, i)
        self._destroy = _api(u, "DestroyWindow", i, h)
        self._source = _api(u, "GetCurrentInputMessageSource", i, ptr)
        self._work_area = _api(u, "SystemParametersInfoW", i, W.UINT, W.UINT, ptr, W.UINT)
        self._monitor = _api(u, "MonitorFromPoint", h, W.POINT, d)
        self._dpi = _api(C.WinDLL("shcore"), "GetDpiForMonitor", C.c_long, h, i, ptr, ptr)
        self._paint = _api(u, "UpdateLayeredWindow", i, h, h, ptr, ptr, h, ptr, d, ptr, d)
        self._flush = _api(C.WinDLL("dwmapi"), "DwmFlush", C.c_long)
        self._dc = _api(g, "CreateCompatibleDC", h, h)
        self._dib = _api(g, "CreateDIBSection", h, h, ptr, W.UINT, ptr, h, d)
        self._select = _api(g, "SelectObject", h, h, h)
        self._delete = _api(g, "DeleteObject", i, h)
        self._delete_dc = _api(g, "DeleteDC", i, h)
        self._peek = _api(u, "PeekMessageW", i, ptr, h, W.UINT, W.UINT, W.UINT)
        self._dispatch = _api(u, "DispatchMessageW", C.c_ssize_t, ptr)
        proc = C.WINFUNCTYPE(C.c_ssize_t, h, W.UINT, W.WPARAM, W.LPARAM)

        class WindowClass(C.Structure):
            _fields_ = [
                ("style", W.UINT),
                ("proc", proc),
                ("extra", i),
                ("win_extra", i),
                ("instance", h),
                ("icon", h),
                ("cursor", h),
                ("brush", h),
                ("menu", text),
                ("name", text),
            ]

        self._handler = proc(self._message)
        instance = _api(C.WinDLL("kernel32"), "GetModuleHandleW", h, text)(None)
        cursor = _api(u, "LoadCursorW", h, h, ptr)(None, 32512)
        wc = WindowClass(proc=self._handler, instance=instance, cursor=cursor, name="NimwingSessionControls")
        if not _api(u, "RegisterClassW", W.ATOM, ptr)(C.byref(wc)):
            raise C.WinError(C.get_last_error())
        create = _api(u, "CreateWindowExW", h, d, text, text, d, i, i, i, i, h, h, h, ptr)
        # WS_EX_NOACTIVATE | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST.
        flags = 0x08080088
        popup = 0x80000000
        self.bar = create(flags, wc.name, "Nimwing", popup, 0, 0, 1, 1, None, None, instance, None)
        self.mark = create(flags | 0x20, wc.name, "Nimwing pointer", popup, 0, 0, 1, 1, None, None, instance, None)
        if not self.bar or not self.mark:
            raise C.WinError(C.get_last_error())
        affinity = _api(u, "SetWindowDisplayAffinity", i, h, d)
        excluded = [affinity(hwnd, 0x11) for hwnd in (self.bar, self.mark)]
        self.excluded = sys.getwindowsversion().build >= 19041 and all(excluded)

    def _scale(self, x, y):
        dx, dy = W.UINT(), W.UINT()
        monitor = self._monitor(W.POINT(x, y), 2)
        if self._dpi(monitor, 0, C.byref(dx), C.byref(dy)) < 0:
            raise OSError("Cannot determine Windows display scale.")
        return dx.value / 96

    def _surface(self, hwnd, x, y, image):
        width, height = image.size
        header = struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, width * height * 4, 0, 0, 0, 0)
        pixels = image.convert("RGBa").tobytes("raw", "BGRa")
        dc = self._dc(None)
        if not dc:
            raise C.WinError(C.get_last_error())
        bits = C.c_void_p()
        bitmap = self._dib(dc, header, 0, C.byref(bits), None, 0)
        try:
            if not bitmap or not bits:
                raise C.WinError(C.get_last_error())
            C.memmove(bits, pixels, len(pixels))
            old = self._select(dc, bitmap)
            if not old:
                raise C.WinError(C.get_last_error())
            origin, size, zero = W.POINT(x, y), W.SIZE(width, height), W.POINT()
            blend = (C.c_ubyte * 4)(0, 0, 255, 1)  # AC_SRC_OVER, premultiplied alpha.
            try:
                if not self._paint(hwnd, None, C.byref(origin), C.byref(size), dc, C.byref(zero), 0, blend, 2):
                    raise C.WinError(C.get_last_error())
            finally:
                self._select(dc, old)
        finally:
            if bitmap:
                self._delete(bitmap)
            self._delete_dc(dc)
        # HWND_TOPMOST, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW.
        if not self._position(hwnd, -1, 0, 0, 0, 0, 0x53):
            raise C.WinError(C.get_last_error())

    def _draw(self):
        self.dirty = False
        work = W.RECT()
        if not self._work_area(48, 0, C.byref(work), 0):
            raise C.WinError(C.get_last_error())
        scale = min(self._scale(work.left, work.top), (work.right - work.left) / 560)
        if scale < 0.75:
            raise RuntimeError("Display too small for controls.")
        image, self.boxes = _bar(scale, self.client, self.task, self.state, self.detail, self.at_top)
        x = (work.left + work.right - image.width) // 2
        gap = round(18 * scale)
        y = work.top + gap if self.at_top else work.bottom - round(109 * scale) - gap
        self._surface(self.bar, x, y, image)
        rect = (x, y, x + image.width, y + image.height)
        if rect != self.last_rect:
            self.last_rect = rect
            _write(sys.stdout.buffer, event="bar", rect=rect, excluded=self.excluded)

    def _button(self, x, y):
        return next((name for name, rect in (self.boxes or {}).items() if _inside(rect, x, y)), None)

    def _available(self):
        if not self._visible(self.bar) or not self.last_rect:
            return False
        x, y = self.last_rect[:2]
        for box in (self.boxes["stop"], self.boxes.get("resume") or self.boxes["pause"]):
            center = W.POINT(x + (box[0] + box[2]) // 2, y + (box[1] + box[3]) // 2)
            if self._window_at(center) != self.bar:
                return False
        return True

    def _mouse(self, message, x, y, physical):
        button = self._button(x, y)
        if message == 0x0201:
            self.down = button if physical else None
            if self.down == "resume" and time.monotonic() - self.from_pause <= 0.35:
                self.down = None
            if self.down == "stop":
                _write(sys.stdout.buffer, event="user_stop")
                self.done = True
            return
        first, self.down = self.down, None
        if not physical or not button or first != button:
            return
        if button == "dock":
            self.at_top = not self.at_top
            self.dirty = True
        elif button in ("pause", "resume"):
            _write(sys.stdout.buffer, event=button)

    def _message(self, hwnd, msg, w, l):
        try:
            if msg == 0x21:  # WM_MOUSEACTIVATE
                return 3
            if msg == 0x84 and hwnd == self.mark:  # HTTRANSPARENT
                return -1
            if msg in (0x7E, 0x2E0, 0x1A):  # Display / DPI / work area changed.
                self.dirty = True
            if msg in (0x10, 0x16):  # Close / end session.
                self.done = True
                return 0
            if hwnd == self.bar and msg in (0x201, 0x202):
                source = (W.DWORD * 2)()
                physical = self._source(source) and source[1] == 1 and source[0] in (2, 4, 8, 16)
                self._mouse(msg, C.c_short(l).value, C.c_short(l >> 16).value, physical)
                return 0
            return self._def(hwnd, msg, w, l)
        except Exception:
            self.done = True
            return 0

    def update(self, state, detail, point, clicked, ack=0, path=None):
        if state != self.state:
            self.down = None
            if state == "paused":
                self.from_pause = time.monotonic()
        if state != self.state or self.detail != detail or self.dirty:
            self.state, self.detail = state, detail
            self._draw()
        self.track = None
        if path:
            xs, ys = zip(*path)
            rect = (min(xs), min(ys), max(xs), max(ys))
            for _ in range(2):
                left, top, right, bottom = self.last_rect
                if right <= rect[0] or left > rect[2] or bottom <= rect[1] or top > rect[3]:
                    break
                self.at_top = not self.at_top
                self._draw()
            else:
                raise RuntimeError("The gesture would cross the controls.")
            self.track = (rect, point)
        if point and state not in ("paused", "stopped") and not _inside(self.last_rect, *point):
            x, y = point
            image = _marker(self._scale(x, y), clicked)
            self._surface(self.mark, x - image.width // 2, y - image.height // 2, image)
            self.hide_at = 0 if ack else time.monotonic() + (0.55 if clicked else 2.5)
        else:
            self._hide(self.mark, 0)
            self.hide_at = 0
        if ack:
            if self._flush() < 0 or not self._available() or (point and _inside(self.last_rect, *point)):
                raise RuntimeError("Nimwing review is not visible.")
            _write(sys.stdout.buffer, event="ack", seq=ack, presented=time.monotonic_ns())

    def _track(self):
        if not self.track:
            return
        rect, last = self.track
        pt = W.POINT()
        if not self._cursor(C.byref(pt)):
            raise RuntimeError("Pointer unavailable.")
        x, y = pt.x, pt.y
        if (x, y) != last and rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
            mark = _marker(self._scale(x, y), False)
            self._surface(self.mark, x - mark.width // 2, y - mark.height // 2, mark)
            self.track = rect, (x, y)

    def run(self, updates):
        pulse = 0
        last = time.monotonic()
        msg = W.MSG()
        try:
            while not self.done:
                while self._peek(C.byref(msg), None, 0, 0, 1):
                    self._dispatch(C.byref(msg))
                if self.done:
                    break
                if self.dirty:
                    self._draw()
                self._track()
                now = time.monotonic()
                if now - last > _LIMIT or not self._visible(self.bar):
                    break
                if now - pulse >= _PULSE:
                    if not self._position(self.bar, -1, 0, 0, 0, 0, 0x13) or not self._available():
                        break
                    _write(sys.stdout.buffer, event="pulse")
                    pulse = now
                if self.hide_at and now >= self.hide_at:
                    self._hide(self.mark, 0)
                    self.hide_at = 0
                try:
                    data = updates.get(timeout=0.015)
                except queue.Empty:
                    continue
                last = time.monotonic()
                if data is None:
                    break
                if data:
                    self.update(**data)
        finally:
            _write(sys.stdout.buffer, event="stop")
            self._destroy(self.mark)
            self._destroy(self.bar)


def _child():
    updates = queue.Queue(40)

    def receive():
        try:
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as source:
                for line in source:
                    updates.put(json.loads(line))
        finally:
            updates.put(None)

    threading.Thread(target=receive, daemon=True).start()
    initial = updates.get(timeout=_LIMIT)
    if initial:
        _Windows(**initial).run(updates)


if __name__ == "__main__":
    _child()
