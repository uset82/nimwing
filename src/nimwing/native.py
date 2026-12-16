"""Local desktop I/O for a single, visible and user-approved Windows session.

The owner supplies the approved displays and approval status. Physical intervention
invalidates the current dispatch immediately, even before the owner processes it.
"""

from __future__ import annotations

import os
import math
import secrets
import threading
import time
from typing import Callable

from PIL import Image


_MOUSE_MOVE = 0xC001  # MOVE | ABSOLUTE | VIRTUALDESK
_LEFT_DOWN, _LEFT_UP, _WHEEL = 2, 4, 0x800
_EXTENDED, _UP, _UNICODE = 1, 2, 4
_ESCAPE, _F8 = 0x1B, 0x77
_KEYS = {
    "delete": 8,
    "backspace": 8,
    "tab": 9,
    "return": 13,
    "enter": 13,
    "escape": 27,
    "esc": 27,
    "space": 32,
    "pageup": 33,
    "pagedown": 34,
    "end": 35,
    "home": 36,
    "left": 37,
    "up": 38,
    "right": 39,
    "down": 40,
    "forwarddelete": 46,
}


class InputReleaseError(RuntimeError):
    """Windows did not acknowledge a matching key-up or mouse-up event."""


def _platform():
    if os.name != "nt":
        raise RuntimeError("Windows desktop access is available on Windows only.")
    from . import native_win32

    native_win32.prepare()
    return native_win32


def _absolute(pixel, origin, size):
    """Center of a physical pixel, following clients/windows/src/keys.rs."""
    if type(pixel) is not int or not 0 < size <= 65536 or not 0 <= pixel - origin < size:
        raise ValueError("Point outside the addressable Windows desktop.")
    return ((pixel - origin) * 65536 + 32768 + (size - 1) // 2) // size


class _Listener:
    """Classify takeover locally. No transcript, event stream or key history."""

    def __init__(self, on_pause, on_stop, on_approve, *, should_pause=None):
        self.tag = secrets.randbits(31) or 1
        self.generation = 0
        self.stopped = False
        self.on_pause, self.on_stop, self.on_approve = on_pause, on_stop, on_approve
        self.should_pause = should_pause
        self._esc_down = self._f8_down = self._swallowed = False
        self._last_escape = float("-inf")

    def stop(self):
        if not self.stopped:
            self.stopped = True
            self.on_stop()

    def _pause(self, kind="other", msg=None, point=None, vk=None):
        if not self.stopped:
            self.generation += 1
            if self.should_pause is None or self.should_pause(kind, msg, point, vk):
                self.on_pause()

    def mouse(self, injected, tag, msg=None, point=None):
        if not (injected and tag == self.tag):
            self._pause("mouse", msg, point, None)

    def key(self, vk, up, injected, tag):
        if (injected and tag == self.tag) or self.stopped:
            return False
        if vk == _F8 and not injected:
            if up:
                self._f8_down = False
                swallowed, self._swallowed = self._swallowed, False
                return swallowed
            if not self._f8_down:
                self._f8_down = True
                self._swallowed = bool(self.on_approve and self.on_approve())
            if self._swallowed:
                return True
        if vk == _ESCAPE:
            if not up and not self._esc_down:
                now = time.monotonic()
                if now - self._last_escape <= 1:
                    self.stop()
                self._last_escape = now
            self._esc_down = not up
        if not up:
            self._pause("key", None, None, vk)
        return False


class WindowsDesktop:
    supports_pause_filter = True

    def __init__(self):
        self.api = _platform()
        self._watch = None
        self._closed = threading.Event()
        self._sending = threading.Lock()

    def watch(
        self,
        on_pause: Callable[[], None],
        on_stop: Callable[[], None],
        on_approve: Callable[[], bool] | None = None,
        *,
        should_pause: Callable[[str, int | None, tuple[int, int] | None, int | None], bool] | None = None,
    ):
        """Callbacks run on the local input thread and must return immediately."""
        if self._closed.is_set() or self._watch:
            raise RuntimeError("A new session is required.")
        self._watch = self.api.Watch(_Listener(on_pause, on_stop, on_approve, should_pause=should_pause))
        self._watch.start()

    def client_pids(self) -> frozenset[int]:
        fn = getattr(self.api, "client_pids", None)
        return fn() if fn else frozenset()

    def foreground_pid(self) -> int:
        fn = getattr(self.api, "foreground_pid", None)
        return fn() if fn else 0

    def window_pid(self, x: int, y: int) -> int:
        fn = getattr(self.api, "window_pid", None)
        return fn(x, y) if fn else 0

    def _active(self):
        if self._closed.is_set() or (self._watch and (not self._watch.alive() or self._watch.listener.stopped)):
            raise RuntimeError("Desktop session ended.")
        self.api.ensure_active()

    def displays(self) -> list[dict]:
        with self.api.physical():
            self._active()
            return self.api.displays()

    def grab(self, display: dict) -> Image.Image:
        with self.api.physical():
            self._active()
            if not self._watch:
                raise RuntimeError("User takeover must be active before capture.")
            if display not in self.api.displays():
                raise RuntimeError("Display configuration changed. Request access again.")
            frame = self.api.capture(display)
            try:
                self._active()
                if display not in self.api.displays() or frame.size != (display["width"], display["height"]):
                    raise RuntimeError("Screen configuration changed during capture.")
            except BaseException:
                frame.close()
                raise
            return frame

    def _window(self, point):
        with self.api.physical():
            self._active()
            return self.api.window(point)

    def target(self, x: int, y: int) -> dict:
        return self._window((x, y))[0]

    def foreground(self) -> dict:
        return self._window(None)[0]

    def control(self, x: int, y: int) -> dict:
        return self._window((x, y))[2]

    def send(self, action: dict, cancelled: Callable[[], bool], *, on_motion: Callable[[int], None] | None = None):
        if not self._watch or not self._sending.acquire(blocking=False):
            raise RuntimeError("Desktop input is unavailable or already busy.")
        try:
            with self.api.physical():
                self._active()
                listener = self._watch.listener
                generation = listener.generation

                def check():
                    if cancelled() or self._closed.is_set() or listener.stopped or generation != listener.generation:
                        raise RuntimeError("Input canceled. Observe again after resuming.")

                check()
                if self.api.held():
                    raise RuntimeError("Release the mouse and modifier keys before continuing.")
                op = action["op"]
                if op in ("type", "press"):
                    self._keyboard(action, listener.tag, check)
                elif op in ("click", "double", "drag", "scroll", "stroke"):
                    self._pointer(action, listener.tag, check, on_motion)
                else:
                    raise ValueError("Unknown desktop operation.")
                check()
        finally:
            self._sending.release()

    def _keyboard(self, a, tag, check):
        if a["op"] == "press":
            key = _KEYS.get(a["key"].lower())
            if not key:
                raise ValueError("Use a single named navigation key.")
            events = [(key, _EXTENDED if key >= 33 else 0)]
        else:
            text = a["text"]
            if not text or not text.isprintable() or len(text) > 4096:
                raise ValueError("Use one printable line of at most 4096 characters.")
            data = text.encode("utf-16le")
            events = [(data[i] | data[i + 1] << 8, _UNICODE) for i in range(0, len(data), 2)]
        target, focus, _ = self.api.window(None, require_focus=True)
        if a.get("_target", target) != target or a.get("_focus", focus) != focus:
            raise RuntimeError("The keyboard target changed. Observe again.")
        paced_keys = bool(a.get("_paced")) and a["op"] == "type"
        for idx, (value, flags) in enumerate(events):
            if paced_keys and idx > 0:
                check()
                time.sleep(0.0035)
            check()
            self._active()
            if self.api.window(None, require_focus=True)[:2] != (target, focus):
                raise RuntimeError("Keyboard focus changed. Observe again.")
            check()
            self.api.dispatch(tag, "key", value, flags)
            try:
                if paced_keys:
                    time.sleep(0.001)
                check()
            finally:
                self._release(tag, "key", value, flags | _UP)

    def _release(self, tag, kind, value, flags):
        try:
            self.api.dispatch(tag, kind, value, flags)
        except (OSError, ValueError, RuntimeError) as exc:
            raise InputReleaseError("Windows did not confirm input release.") from exc

    def _pointer(self, a, tag, check, on_motion=None):
        op = a["op"]
        point = a["x"], a["y"]
        bounds = self.api.virtual_bounds()
        left, top, width, height = bounds
        paced = op == "stroke" and os.environ.get("NIMWING_EXPERIMENTAL_PACING") == "1"
        last_dispatch = 0

        def coords(p):
            return _absolute(p[0], left, width), _absolute(p[1], top, height)

        def stable():
            if "_bounds" in a and (
                self.api.foreground_pid() != target["pid"]
                or self.api.window_bounds(target["hwnd"]) != tuple(a["_bounds"])
            ):
                raise RuntimeError("The approved window moved. Observe again.")

        def move(p):
            nonlocal last_dispatch
            check()
            self._active()
            x, y = coords(p)
            if self.api.virtual_bounds() != bounds:
                raise RuntimeError("Display layout changed. Observe again.")
            stable()
            check()
            if paced:
                last_dispatch = time.monotonic_ns()
            self.api.dispatch(tag, "mouse", 0, _MOUSE_MOVE, x, y)
            deadline = time.monotonic() + 0.05
            while True:
                check()
                if self.api.cursor() == p:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("Pointer position changed. Observe again.")
                time.sleep(0.003)

        coords(point)
        target, _, control = self.api.window(point)
        if a.get("_target", target) != target:
            raise RuntimeError("The pointer target changed. Observe again.")
        if op == "stroke":
            path = [tuple(p) for p in a["points"]]
            if not 2 <= len(path) <= 128 or path[0] != point:
                raise ValueError("Invalid stroke.")
            for p in path:
                coords(p)
        if op == "drag":
            end = a["to_x"], a["to_y"]
            coords(end)
            destination = self.api.window(end)[0]
            if a.get("_destination", destination) != destination:
                raise RuntimeError("Drag destination changed. Observe again.")
        if op == "scroll" and (type(a["delta"]) is not int or not 0 < abs(a["delta"]) <= 32767):
            raise ValueError("Provide a nonzero Windows wheel delta in range.")
        move(point)
        for _ in range(2 if op == "double" else 1):
            check()
            self._active()
            now, _, hovered = self.api.window(point)
            if self.api.cursor() != point or now != target or hovered != control:
                raise RuntimeError("Pointer target changed. Observe again.")
            stable()
            check()
            if op == "scroll":
                self.api.dispatch(tag, "mouse", a["delta"], _WHEEL)
                return
            if paced:
                last_dispatch = time.monotonic_ns()
            self.api.dispatch(tag, "mouse", 0, _LEFT_DOWN)
            try:
                check()
                if op == "stroke":
                    for (ax, ay), (bx, by) in zip(path, path[1:]):
                        # Short, interruptible segments. Spend more time on short, precise curves.
                        count = max(2, math.ceil(math.hypot(bx - ax, by - ay) / 7))
                        for i in range(1, count + 1):
                            check()
                            p = round(ax + (bx - ax) * i / count), round(ay + (by - ay) * i / count)
                            delay_ns = 5_000_000 if count > 6 else 9_000_000
                            if paced:
                                # Charge dispatch and cursor confirmation against this interval.
                                # Rebase on every move so a late frame never triggers a burst.
                                delay_ns -= time.monotonic_ns() - last_dispatch
                            if delay_ns > 0:
                                time.sleep(delay_ns / 1_000_000_000)
                            check()
                            if self.api.foreground_pid() != target["pid"] or self.api.window(p)[0] != target:
                                raise RuntimeError("Canvas moved during input.")
                            move(p)
                            if on_motion is not None and p != point:
                                # First confirmed displacement with the button held. A move
                                # to the starting point or a rounded duplicate isn't a stroke.
                                on_motion(time.monotonic_ns())
                                on_motion = None
                if op == "drag":
                    for i in range(1, 21):
                        p = tuple(round(v + (w - v) * i / 20) for v, w in zip(point, end))
                        time.sleep(0.008)
                        move(p)
                    if self.api.window(end)[0] != destination:
                        raise RuntimeError("Drag destination changed. Observe again.")
                    check()
            finally:
                self._release(tag, "mouse", 0, _LEFT_UP)

    def close(self):
        if self._closed.is_set():
            return
        self._closed.set()
        if self._watch:
            self._watch.close()
