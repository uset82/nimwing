"""Offscreen and isolated-pipe tests. Never display a real overlay or inject input."""

import io
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from unittest.mock import Mock

import pytest

from freefall import skydive_overlay as bar


@pytest.mark.parametrize("scale", [0.8, 1.0, 1.5, 2])
def test_dpi_and_regions(scale):
    for state in bar._STATES:
        image, zones = bar._bar(scale, "Codex · 0123abcd", "Chart export", state, "", False)
        assert image.width == round(560 * scale)
        assert set(zones) == {"dock", "stop", "resume" if state == "paused" else "pause"}
        assert all(0 < x < r < image.width and 0 < y < b < image.height for x, y, r, b in zones.values())
        assert image.getpixel((0, 0))[3] == 0
    pending, sent = (bar._marker(scale, clicked) for clicked in (False, True))
    assert pending.size == sent.size
    assert pending.tobytes() != sent.tobytes()
    assert sent.getpixel((sent.width // 2, sent.height // 2))[3] > 0


def test_review_must_fit():
    image, _ = bar._bar(1, "Codex", "Task", "review", "F8 to allow " + "Wi " * 40, False)
    assert image.height == 109
    with pytest.raises(ValueError, match="complete review"):
        bar._bar(1, "Codex", "Task", "review", "F8 " + "W" * 150, False)
    overlay = bar.Overlay("a\nb\u202ec", "one\n\nline", Mock(), Mock(), Mock())
    assert (overlay.client, overlay.task) == ("a bc", "one line")
    overlay.proc = Mock()
    with pytest.raises(ValueError, match="printable"):
        overlay.update("review", "F8\nHidden")
    with pytest.raises(ValueError, match="state"):
        overlay.update("resume")


def test_untrusted_mouse_and_release_cannot_resume(monkeypatch):
    events = []
    monkeypatch.setattr(bar, "_write", lambda stream, event: events.append(event))
    window = object.__new__(bar._Windows)
    window.boxes = {"resume": (1, 1, 40, 40), "stop": (60, 1, 100, 40), "dock": (1, 50, 50, 85)}
    window.from_pause = time.monotonic()
    window.done = window.at_top = window.dirty = False
    down, up = 0x201, 0x202
    window._mouse(down, 5, 5, True)
    window._mouse(up, 5, 5, True)
    assert not events  # Pause appeared under the mouse during physical takeover.
    window._mouse(down, 5, 5, True)
    window.from_pause -= 1
    window._mouse(up, 5, 5, True)
    assert not events  # Releasing a held press after the guard time cannot resume.
    for first, second in [(False, True), (False, False), (True, False)]:
        window._mouse(down, 5, 5, first)
        window._mouse(up, 5, 5, second)
    window._mouse(down, 5, 5, True)
    window._mouse(up, 50, 6, True)
    assert not events
    window._mouse(down, 5, 5, True)
    window._mouse(up, 5, 5, True)
    window._mouse(up, 5, 5, True)
    assert events == ["resume"]
    window._mouse(down, 6, 65, True)
    window._mouse(up, 6, 65, True)
    assert window.at_top and window.dirty
    window._mouse(down, 75, 15, True)
    assert window.done


def test_marker_uses_physical_negative_coordinates(monkeypatch):
    window = object.__new__(bar._Windows)
    window.state, window.detail, window.dirty = "active", "", False
    window.last_rect, window.mark = (100, 80, 600, 140), 123
    window._surface, window._hide, window._draw = Mock(), Mock(), Mock()
    window._scale = lambda x, y: 1.5
    window.update("active", "", [-1300, -51], False)
    assert window._surface.call_args.args[:3] == (123, -1351, -102)
    window.update("paused", "", [-10, 100], False)
    window._hide.assert_called_once_with(123, 0)
    assert window.hide_at == 0
    window._available = lambda: False
    window._flush = lambda: 0
    writes = Mock()
    monkeypatch.setattr(bar, "_write", writes)
    with pytest.raises(RuntimeError, match="not visible"):
        window.update("review", "F8 to allow click", [0, 0], False, 1)
    writes.assert_not_called()


def test_event_stream_closes_once_and_ignores_unknown_commands():
    stop, pause, resume = Mock(), Mock(), Mock()
    control = bar.Overlay("Codex", "Test", pause, resume, stop)
    control.proc = Mock()
    control.proc.stdout = io.BytesIO(
        b"".join(
            json.dumps(msg).encode("utf-8") + b"\n"
            for msg in [
                dict(event="bar", rect=(-50, -200, 45, 12), excluded=True),
                dict(event="pulse"),
                dict(event="pause"),
                dict(event="resume"),
                dict(event="bad"),
                dict(event="resume"),
            ]
        )
    )
    control._read()
    control.close()
    assert control.contains(-50, -200) and control.contains(-10, -30)
    assert not control.contains(45, 0) and not control.contains(0, 12)
    assert control.capture_excluded
    pause.assert_called_once()
    resume.assert_called_once()
    stop.assert_called_once()


def test_lost_heartbeat_stops_once(monkeypatch):
    stop = Mock()
    control = bar.Overlay("WorkBuddy", "Test", Mock(), Mock(), stop)
    control.proc = Mock()
    control.proc.poll.return_value = None
    monkeypatch.setattr(bar, "_PULSE", 0.001)
    control._last = time.monotonic() - bar._LIMIT - 1
    control._monitor()
    assert control._closed.is_set()
    control.proc.kill.assert_called_once()
    stop.assert_called_once()


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows.")
def test_hidden_native_layers_and_private_pipes(monkeypatch):
    """Keep both native surfaces withdrawn and check that reviews wait for drawing."""
    original = subprocess.Popen
    root = str(Path(bar.__file__).resolve().parents[1])
    script = f"""
import sys
sys.path.insert(0, {root!r})
from freefall import skydive_overlay as overlay
class Offscreen(overlay._Windows):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Never call ShowWindow(SW_SHOW*) or SetWindowPos(SWP_SHOWWINDOW).
        self._position = lambda *args: True
        self._available = lambda: True
        self._flush = lambda: 0
        self._real_visible = self._visible
        self._visible = lambda hwnd: True
        assert not self._real_visible(self.bar) and not self._real_visible(self.mark)
    def _surface(self, hwnd, *args):
        super()._surface(hwnd, *args)
        assert not self._real_visible(hwnd)
overlay._Windows = Offscreen
overlay._child()
"""

    def launch(argv, **kwargs):
        assert argv[1:] == ["-I", "-m", "nimwing.overlay"]
        return original([argv[0], "-I", "-c", script], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch)
    stopped = threading.Event()
    control = bar.Overlay("WorkBuddy · 12345678", "Chart export", Mock(), Mock(), stopped.set)
    try:
        control.start()
        assert control.pid > 0 and control.contains(*control.rect[:2])
        control.update("preview", "Target", (-1350, 100))
        control.update("review", "F8 to allow click", (-1350, 100))
        assert not control._acks
        assert not stopped.is_set()
        control.proc.kill()
        assert stopped.wait(3)
        with pytest.raises(RuntimeError, match="unavailable"):
            control.update("active")
    finally:
        control.close()
