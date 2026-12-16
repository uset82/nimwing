"""Tests for desktop settle grace, idle jitter filtering, and controlling-IDE typing."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from unittest.mock import AsyncMock, Mock

from PIL import Image
import pytest

from nimwing import native, screen
from nimwing.session import Desktop


class FilterableWindows:
    supports_pause_filter = True

    def __init__(self, *, client_pids=frozenset({500}), fg_pid=500, point_pid=500):
        self.frames = [Image.new("RGB", (800, 600), "blue")]
        self.layout = [dict(id="DISPLAY1", width=800, height=600, x=0, y=0, scale=1.0)]
        self.focus = 1
        self.sends = []
        self.closed = False
        self._client_pids = frozenset(client_pids)
        self.fg_pid = fg_pid
        self.point_pid = point_pid
        self.listener = None

    def displays(self):
        return list(self.layout)

    def grab(self, _d):
        return self.frames[0].copy()

    def client_pids(self):
        return self._client_pids

    def foreground_pid(self):
        return self.fg_pid

    def window_pid(self, _x, _y):
        return self.point_pid

    def watch(self, pause, stop, approve, *, should_pause=None):
        self.listener = native._Listener(pause, stop, approve, should_pause=should_pause)

    def target(self, _x, _y):
        return dict(hwnd=1, pid=77, app="Notepad.exe")

    def foreground(self):
        return dict(hwnd=self.focus, pid=77, app="Notepad.exe")

    def control(self, _x, _y):
        return {"role": "button", "title": "OK"}

    def send(self, action, cancelled):
        assert not cancelled()
        self.sends.append(action)

    def close(self):
        self.closed = True


class StubBar:
    pid = 987
    capture_excluded = True

    def __init__(self, client, task, pause, resume, stop):
        self.client, self.task = client, task
        self.pause, self.resume, self.stop = pause, resume, stop
        self.updates = []
        self.closed = False

    def start(self):
        pass

    def update(self, *args):
        self.updates.append(args)

    def contains(self, _x, _y):
        return False

    def close(self):
        self.closed = True


async def _wait_for(fn):
    async with asyncio.timeout(3):
        while not fn():
            await asyncio.sleep(0.01)


def _desktop(monkeypatch, windows: FilterableWindows) -> Desktop:
    monkeypatch.setattr(screen, "_WATCH_INTERVAL", 0.01)
    monkeypatch.setattr(native, "WindowsDesktop", lambda: windows)
    import nimwing.overlay as overlay

    monkeypatch.setattr(overlay, "Overlay", StubBar)
    d = Desktop(from_ide=True)
    d.owner = Mock()
    d._prompt = AsyncMock()
    return d


def test_post_allow_and_resume_settle_plus_ide_typing(monkeypatch):
    win = FilterableWindows(client_pids={500}, fg_pid=500, point_pid=500)
    d = _desktop(monkeypatch, win)

    async def run():
        await d.connect_screen("drive", "Live test", "Antigravity")
        s = d.screen
        try:
            # Mouse drift and button release right after clicking Allow should not self-pause.
            win.listener.mouse(False, 0, screen._WM_MOUSEMOVE, (400, 500))
            win.listener.mouse(False, 0, 0x0202, (405, 505))
            win.listener.mouse(False, 0, screen._WM_MOUSEMOVE, (460, 540))
            assert s.state == "active"

            # Typing in the controlling IDE while idle does not pause.
            win.listener.key(0x41, False, False, 0)
            assert s.state == "active"

            # After the settle window expires, tiny jitter (<12px) does not pause,
            # while deliberate motion (>=12px) pauses immediately.
            s._settle_until = time.monotonic() - 1.0
            win.listener.mouse(False, 0, screen._WM_MOUSEMOVE, (463, 543))
            assert s.state == "active"
            win.listener.mouse(False, 0, screen._WM_MOUSEMOVE, (480, 560))
            assert s.state == "paused"

            # Resume grants a fresh settle window so moving mouse / clicking IDE / typing stays active.
            s.bar.resume()
            await _wait_for(lambda: s.state == "active")
            win.listener.mouse(False, 0, screen._WM_MOUSEMOVE, (520, 600))
            win.listener.mouse(False, 0, 0x0201, (520, 600))  # click inside controlling IDE (pid=500)
            win.listener.key(0x4C, False, False, 0)  # 'l' in Antigravity
            assert s.state == "active"

            # Clicking a non-IDE app pauses immediately even during settle.
            win.point_pid = 999
            win.listener.mouse(False, 0, 0x0201, (200, 200))
            assert s.state == "paused"

            # Resume again, then typing in a non-IDE app pauses immediately.
            s.bar.resume()
            await _wait_for(lambda: s.state == "active")
            win.fg_pid = 999
            win.listener.key(0x41, False, False, 0)
            assert s.state == "paused"
        finally:
            await d.stop()

    asyncio.run(run())


def test_escape_and_busy_action_always_cancel_immediately(monkeypatch):
    win = FilterableWindows(client_pids={500}, fg_pid=500, point_pid=500)
    d = _desktop(monkeypatch, win)

    async def run():
        await d.connect_screen("drive", "Safety check", "Antigravity")
        s = d.screen
        try:
            # Escape ALWAYS pauses even when controlling IDE has focus during settle.
            win.listener.key(screen._VK_ESCAPE, False, False, 0)
            assert s.state == "paused"
            win.listener.key(screen._VK_ESCAPE, True, False, 0)

            s.bar.resume()
            await _wait_for(lambda: s.state == "active")

            # During a pending action / F8 review, even a 1px mouse move or IDE key cancels immediately.
            v = await d.observe(True)
            await d.act(v["observation"], "click 200 150", operation_id="busy-test", defer=True)
            await _wait_for(lambda: s.approval is not None)
            win.listener.mouse(False, 0, screen._WM_MOUSEMOVE, (401, 500))
            await s.pending
            assert s.state == "paused"
            assert not win.sends

            # Resume and verify IDE typing also cancels an active review immediately.
            s.bar.resume()
            await _wait_for(lambda: s.state == "active")
            v = await d.observe(True)
            await d.act(v["observation"], "click 200 150", operation_id="busy-key", defer=True)
            await _wait_for(lambda: s.approval is not None)
            win.listener.key(0x41, False, False, 0)
            await s.pending
            assert s.state == "paused"
            assert not win.sends
        finally:
            await d.stop()

    asyncio.run(run())


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows.")
def test_win32_pid_helpers():
    from nimwing import native_win32

    pids = native_win32.client_pids()
    assert isinstance(pids, frozenset)
    assert os.getpid() not in pids
    assert all(isinstance(p, int) and p > 0 for p in pids)
    assert isinstance(native_win32.foreground_pid(), int)
    assert isinstance(native_win32.window_pid(0, 0), int)
