"""Read-only phone preview and local controls. Approval belongs to the host's F8 listener."""

from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable

from PIL import Image, ImageDraw, ImageOps

from .. import brand
from ..overlay import _LIMIT, _PULSE, _clean, _emblem, _font, _inside, _marker, _write

_WIDTH, _HEIGHT = 340, 708
_VIEW = (20, 96, 320, 554)
_THUMB = (2 * (_VIEW[2] - _VIEW[0]), 2 * (_VIEW[3] - _VIEW[1]))
_TOGGLE = (14, 652, 166, 694)
_STOP = (174, 652, 326, 694)
_STATUS = {
    "starting": ("Starting", "#9F87FF"),
    "ready": ("Ready", "#3BE0B0"),
    "reviewing": ("Review", brand.AMBER),
    "acting": ("Acting", "#78A8FF"),
    "paused": ("Paused", brand.AMBER),
    "stopped": ("Stopped", brand.MUTED_DARK),
}


def _send_update(stream, image=None, **message):
    """Send only a bounded RGB thumbnail, without screenshot metadata or temporary files."""
    if image is not None:
        thumb = ImageOps.contain(image, _THUMB, Image.Resampling.LANCZOS).convert("RGB")
        _write(stream, **message, source=image.size, size=thumb.size)
        stream.write(thumb.tobytes())
        stream.flush()
    else:
        _write(stream, **message)


def _receive(stream):
    message = json.loads(stream.readline(16384))
    if "size" in message:
        w, h = message.pop("size")
        if not (0 < w <= _THUMB[0] and 0 < h <= _THUMB[1]):
            raise ValueError("Invalid phone thumbnail.")
        message["frame"] = (message.pop("source"), Image.frombytes("RGB", (w, h), stream.read(w * h * 3)))
    return message


class Preview:
    """One session, one Tk process. Keep at most one update in flight and one waiting."""

    def __init__(
        self,
        device: str,
        task: str,
        on_pause: Callable[[], None],
        on_resume: Callable[[], None],
        on_stop: Callable[[], None],
    ):
        self.device, self.task = _clean(device, 64), _clean(task, 180)
        self._pause, self._resume, self._stop = on_pause, on_resume, on_stop
        self.proc = None
        self._threads = []
        self._closed = threading.Event()
        self._changed = threading.Condition()
        self._pending = None
        self._seq = self._sent = self._visible = 0

    def start(self) -> None:
        starting = False
        try:
            with self._changed:
                if self.proc or self._closed.is_set():
                    raise RuntimeError("A Nimwing phone preview cannot be reused.")
                starting = True
                self.proc = subprocess.Popen(
                    [sys.executable, "-I", "-m", "nimwing.mobile.preview"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._last = time.monotonic()
                self.update("starting")
                for job in (self._read, self._send, self._monitor):
                    thread = threading.Thread(target=job, name="Nimwing phone " + job.__name__, daemon=True)
                    thread.start()
                    self._threads.append(thread)
            if not self.wait_visible(5):
                raise RuntimeError("Could not display the Nimwing phone preview. Session canceled.")
        except Exception:
            if starting:
                self._finish(True)
                self.close()
            raise

    def update(
        self,
        state: str,
        detail: str = "",
        image: Image.Image | None = None,
        point: tuple[int, int] | None = None,
        bounds: tuple[int, int, int, int] | None = None,
    ) -> None:
        """Queue a snapshot. Point and optional (left, top, right, bottom) use native phone pixels."""
        if state not in _STATUS:
            raise ValueError("Unknown phone preview state.")
        if state == "reviewing" and (not detail or not detail.isprintable() or len(detail) > 180):
            raise ValueError("Provide a short, printable action review.")
        if state != "reviewing":
            detail = _clean(detail, 180)
        with self._changed:
            if not self.proc or self._closed.is_set():
                raise RuntimeError("The Nimwing phone preview is unavailable.")
            self._seq += 1
            # A status-only update must preserve an unsent frame or an unsent clear.
            pending = self._pending or {}
            if state in ("paused", "stopped"):
                pending = {"clear": True}
                point = bounds = None
            elif image is not None:
                pending["image"] = image
            pending.update(seq=self._seq, state=state, detail=detail, point=point, bounds=bounds)
            self._pending = pending
            self._changed.notify_all()

    def wait_visible(self, timeout: float = 2.0) -> bool:
        """A superseded, timed-out or failed review must never authorize an action."""
        with self._changed:
            seq = self._seq
            self._changed.wait_for(lambda: self._closed.is_set() or self._seq != seq or self._visible == seq, timeout)
            return seq > 0 and self._seq == self._visible == seq and not self._closed.is_set()

    def _send(self):
        try:
            with self.proc.stdin as sink:
                _write(sink, device=self.device, task=self.task)
                while True:
                    with self._changed:
                        self._changed.wait_for(
                            lambda: self._closed.is_set() or (self._pending and self._sent == self._visible)
                        )
                        if self._closed.is_set():
                            return
                        pending, self._pending = self._pending, None
                        self._sent_at = time.monotonic()
                        self._sent = pending["seq"]
                    _send_update(sink, **pending)
                    del pending
        except (OSError, ValueError, TypeError):
            pass
        finally:
            self._finish(True)

    def _read(self):
        try:
            with self.proc.stdout as source:
                while not self._closed.is_set():
                    message = json.loads(source.readline(1024))
                    event = message["event"]
                    self._last = time.monotonic()
                    if event == "ack":
                        with self._changed:
                            if message["seq"] != self._sent or self._visible == self._sent:
                                return
                            self._visible = self._sent
                            self._changed.notify_all()
                    elif event == "pause":
                        self._pause()
                    elif event == "resume":
                        self._resume()
                    elif event != "pulse":
                        return
        except (OSError, ValueError, TypeError, KeyError):
            pass
        finally:
            self._finish(True)

    def _monitor(self):
        while not self._closed.wait(_PULSE):
            # A responsive event loop alone cannot establish that an update was displayed.
            with self._changed:
                since = self._sent_at if self._sent != self._visible else self._last
            if time.monotonic() - since > _LIMIT:
                self._finish(True)
                return

    def _finish(self, failed: bool):
        with self._changed:
            if self._closed.is_set():
                return
            self._closed.set()
            self._pending = None
            self._changed.notify_all()
        try:
            if self.proc:
                if self.proc.poll() is None:
                    self.proc.kill()
                self.proc.wait()
        finally:
            if failed:
                self._stop()

    def close(self) -> None:
        self._finish(False)
        for thread in self._threads:
            if thread is not threading.current_thread():
                thread.join()


def _fit(value, font, width, suffix="…"):
    if font.getlength(value) <= width:
        return value
    low, high = 0, len(value)
    while low < high:
        mid = (low + high + 1) // 2
        if font.getlength(value[:mid] + suffix) <= width:
            low = mid
        else:
            high = mid - 1
    return value[:low] + suffix


def _details(detail, review):
    font = _font(26, review)
    for index in range(3):
        if not detail:
            return
        line = _fit(detail, font, 616, "")
        if len(line) < len(detail):
            if index == 2:
                if review:
                    raise ValueError("The complete action review must fit in the preview.")
                yield _fit(detail, font, 616)
                return
            if (space := line.rfind(" ")) > 0:
                line = line[:space]
        yield line
        detail = detail[len(line) :].lstrip()


def _project(frame, x, y):
    """Map native pixels into the same double-resolution space used by the renderer."""
    (width, height), thumb = frame
    ox, oy = (_WIDTH * 2 - thumb.width) // 2, _VIEW[1] + _VIEW[3] - thumb.height // 2
    return ox + round(x * thumb.width / width), oy + round(y * thumb.height / height)


def _draw_phone(panel, frame, point, bounds):
    (width, height), thumb = frame
    ox, oy = _project(frame, 0, 0)
    panel.paste(thumb, (ox, oy))
    if bounds:
        l, t, r, b = bounds
        if not (0 <= l < r <= width and 0 <= t < b <= height):
            raise ValueError("Target is outside the phone frame.")
        box = (*_project(frame, l, t), *_project(frame, r, b))
        art = ImageDraw.Draw(panel)
        art.rectangle(box, outline=brand.WHITE, width=6)
        art.rectangle(box, outline=brand.BLUE, width=4)
    if point:
        if not _inside((0, 0, width, height), *point):
            raise ValueError("Pointer is outside the phone frame.")
        x, y = _project(frame, *point)
        pointer = _marker(1.4, False)
        if x + pointer.width // 2 > ox + thumb.width:
            pointer = ImageOps.mirror(pointer)
        if y + pointer.height // 2 > oy + thumb.height:
            pointer = ImageOps.flip(pointer)
        panel.alpha_composite(pointer, (x - pointer.width // 2, y - pointer.height // 2))


def _panel(scale, device, task, state, detail="", frame=None, point=None, bounds=None):
    """Render offscreen at twice logical size, preserving the full phone aspect ratio."""
    panel = Image.new("RGBA", (_WIDTH * 2, _HEIGHT * 2), brand.BLACK)
    art = ImageDraw.Draw(panel)
    label, accent = _STATUS[state]
    paused, review = state == "paused", state == "reviewing"
    if paused or state == "stopped":
        frame = None
    elif not frame and (point or bounds):
        raise ValueError("Cannot show a target without a phone frame.")

    def text(x, y, value, size, color=brand.WHITE, bold=False, anchor="lm", width=308):
        font = _font(size * 2, bold)
        art.text((x * 2, y * 2), _fit(value, font, width * 2), fill=color, font=font, anchor=anchor)

    panel.alpha_composite(_emblem(68), (24, 12))
    text(53, 23, "Nimwing", 16, bold=True)
    text(324, 23, label, 13, accent, True, "rm")
    x = 628 - round(_font(26, True).getlength(label))
    art.ellipse((x - 7, 39, x + 7, 53), fill=accent)
    text(16, 51, task or "Phone session", 14, brand.SURFACE, True)
    text(16, 72, device, 12, brand.MUTED_DARK, width=204)
    if frame:
        text(324, 72, "%d × %d" % tuple(frame[0]), 12, brand.MUTED_DARK, anchor="rm", width=100)
    art.rounded_rectangle((24, 176, 656, 1124), 24, brand.SURFACE_DARK, brand.EDGE_DARK, 2)
    if frame:
        _draw_phone(panel, frame, point, bounds)
    else:
        art.rounded_rectangle((307, 550, 373, 672), 12, outline=accent, width=4)
        art.line((328, 658, 352, 658), accent, width=4)
        message = {"paused": "Preview paused", "stopped": "Session ended"}.get(state, "Waiting for a phone image")
        text(170, 360, message, 14, brand.SURFACE, True, "mm")
    if review:
        text(16, 581, "Press", 14, accent, True)
        art.rounded_rectangle((116, 1140, 178, 1184), 9, "#382A19", accent, 2)
        text(73, 581, "F8", 13, accent, True, "mm")
        text(96, 581, "to approve this action", 14, accent, True)
    for i, line in enumerate(_details(detail, review)):
        text(16, (603 if review else 584) + 17 * i, line, 13, brand.SURFACE if review else brand.MUTED_DARK, review)

    zones = {"resume" if paused else "pause": _TOGGLE, "stop": _STOP}
    for action, box in zones.items():
        color = {"pause": "#1F2B47", "resume": brand.BLUE, "stop": "#B42E4B"}[action]
        art.rounded_rectangle(tuple(2 * v for v in box), 20, color)
        cx, cy = box[0] + box[2] - round(_font(28, True).getlength(action.title()) / 2) - 10, box[1] + box[3]
        if action == "pause":
            for dx in (-10, 4):
                art.rounded_rectangle((cx + dx, cy - 12, cx + dx + 6, cy + 12), 2, brand.WHITE)
        elif action == "resume":
            art.polygon([(cx - 9, cy - 14), (cx - 9, cy + 14), (cx + 12, cy)], brand.WHITE)
        else:
            art.rounded_rectangle((cx - 10, cy - 10, cx + 10, cy + 10), 4, brand.WHITE)
        text(cx / 2 + 15, cy / 2, action.title(), 14, bold=True)
    size = round(_WIDTH * scale), round(_HEIGHT * scale)
    boxes = {action: tuple(round(v * scale) for v in box) for action, box in zones.items()}
    return panel.resize(size, Image.Resampling.LANCZOS), boxes


def _probes(scale, frame, point, bounds):
    """Check the actual target as well as the phone, F8 prompt, detail lines and controls."""
    probes = [(l + r, t + b) for l, t, r, b in (_TOGGLE, _STOP)]
    probes.extend((2 * x, 2 * y) for y in (581, 603, 620, 637) for x in range(16, 325, 22))
    if frame:
        if point:
            probes.append(_project(frame, *point))
        if bounds:
            l, t, r, b = bounds
            probes.extend(_project(frame, x, y) for x in (l, (l + r) // 2, r - 1) for y in (t, (t + b) // 2, b - 1))
        left, top = _project(frame, 0, 0)
        right, bottom = _project(frame, *frame[0])
        probes.extend((x, y) for x in range(left, right, 64) for y in range(top, bottom, 64))
    return {(round(x * scale / 2), round(y * scale / 2)) for x, y in probes}


class _Window:
    """Tk stays on the child's main thread. The canvas has no phone input bindings."""

    def __init__(self, device, task):
        import tkinter as tk
        from ctypes import wintypes

        self.device, self.task = device, task
        self.frame = self.down = None
        self.boxes = {}
        self.pulse = self.paused_at = 0.0
        user32 = ctypes.windll.user32
        user32.SetProcessDPIAware()
        work = wintypes.RECT()
        if not user32.SystemParametersInfoW(48, 0, ctypes.byref(work), 0):
            raise OSError("Cannot determine the Windows work area.")
        dpi = user32.GetDpiForSystem() / 96
        self.scale = min(dpi, (work.right - work.left - 48) / _WIDTH, (work.bottom - work.top - 72 * dpi) / _HEIGHT)
        if self.scale < 0.75:
            raise RuntimeError("Display too small for phone controls.")
        width, height = round(_WIDTH * self.scale), round(_HEIGHT * self.scale)
        root = self.root = tk.Tk()
        root.withdraw()
        root.title("Nimwing · Phone preview")
        root.resizable(False, False)
        root.attributes("-topmost", True, "-toolwindow", True)
        root.geometry(f"+{work.right - width - 22}+{(work.top + work.bottom - height) // 2}")
        root.protocol("WM_DELETE_WINDOW", root.quit)
        root.report_callback_exception = lambda *_: root.quit()
        self.canvas = tk.Canvas(root, width=width, height=height, bg=brand.BLACK, highlightthickness=0)
        self.canvas.pack()
        self.item = self.canvas.create_image(0, 0, anchor="nw")
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Motion>", lambda e: self.canvas.configure(cursor="hand2" if self._button(e) else ""))

    def _button(self, event):
        return next((key for key, box in self.boxes.items() if _inside(box, event.x, event.y)), None)

    def _press(self, event):
        self.down = self._button(event)
        if self.down == "stop":
            self.root.quit()
        if self.down == "resume" and time.monotonic() - self.paused_at < 0.35:
            self.down = None

    def _release(self, event):
        first, self.down = self.down, None
        if first in ("pause", "resume") and first == self._button(event):
            _write(sys.stdout.buffer, event=first)

    def _available(self):
        if not self.canvas.winfo_viewable():
            return False
        x, y = self.canvas.winfo_rootx(), self.canvas.winfo_rooty()
        return all(self.root.winfo_containing(x + dx, y + dy) == self.canvas for dx, dy in self.probes)

    def _display(self, seq, state, clear=False, frame=None, **payload):
        from PIL import ImageTk

        if clear or state in ("paused", "stopped"):
            self.frame = None
        if frame and state not in ("paused", "stopped"):
            self.frame = frame
        first = not self.boxes
        if state == "paused" and "resume" not in self.boxes:
            self.paused_at = time.monotonic()
        image, self.boxes = _panel(self.scale, self.device, self.task, state, frame=self.frame, **payload)
        self.probes = _probes(self.scale, self.frame, payload.get("point"), payload.get("bounds"))
        self.interval = 0.1 if state == "reviewing" else _PULSE
        self.photo = ImageTk.PhotoImage(image, master=self.root)
        self.canvas.itemconfigure(self.item, image=self.photo)
        if first:
            self.root.deiconify()
        self.root.update_idletasks()
        if ctypes.windll.dwmapi.DwmFlush() < 0 or not self._available():
            raise RuntimeError("Phone controls not visible.")
        _write(sys.stdout.buffer, event="ack", seq=seq)

    def run(self, updates):
        def poll():
            try:
                message = updates.get_nowait()
            except queue.Empty:
                pass
            else:
                if message is None:
                    self.root.quit()
                    return
                self._display(**message)
            if self.boxes and time.monotonic() - self.pulse >= self.interval:
                if not self._available():
                    self.root.quit()
                    return
                _write(sys.stdout.buffer, event="pulse")
                self.pulse = time.monotonic()
            self.root.after(16, poll)

        self.root.after_idle(poll)
        try:
            self.root.mainloop()
        finally:
            self.root.destroy()
            _write(sys.stdout.buffer, event="stop")


def _child():
    updates = queue.Queue(maxsize=1)

    def receive():
        try:
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as source:
                while True:
                    updates.put(_receive(source))
        except (ValueError, OSError):
            pass
        finally:
            updates.put(None)

    threading.Thread(target=receive, daemon=True).start()
    initial = updates.get(timeout=_LIMIT)
    if initial:
        _Window(**initial).run(updates)


if __name__ == "__main__":
    _child()
