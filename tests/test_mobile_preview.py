"""Synthetic phone frames and private pipes only. No desktop capture or input."""

import io
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image, ImageChops

from nimwing.mobile import preview


def _frame(size):
    image = Image.new("RGB", size, "#b8d8f0")
    image.info["secret"] = "DO-NOT-TRANSMIT"
    stream = io.BytesIO()
    preview._send_update(stream, image, state="ready")
    preview._send_update(stream, state="paused", clear=True)
    assert b"DO-NOT-TRANSMIT" not in stream.getvalue()
    stream.seek(0)
    frame = preview._receive(stream)["frame"]
    assert preview._receive(stream) == {"state": "paused", "clear": True}
    return frame


@pytest.mark.parametrize("size", [(1080, 2160), (2160, 1080), (800, 800)])
def test_native_coordinates_and_letterboxing(size):
    w, h = size
    frame = _frame(size)
    source, thumb = frame
    assert tuple(source) == size
    assert thumb.width <= preview._THUMB[0] and thumb.height <= preview._THUMB[1]
    assert thumb.width / thumb.height == pytest.approx(w / h, abs=0.005)
    panel = Image.new("RGBA", (preview._WIDTH * 2, preview._HEIGHT * 2))
    preview._draw_phone(panel, frame, None, None)
    x, y, r, b = panel.getbbox()
    assert (r - x, b - y) == thumb.size
    assert x + r == panel.width
    assert y + b == 2 * (preview._VIEW[1] + preview._VIEW[3])
    target = panel.copy()
    preview._draw_phone(target, frame, (w // 4, h // 2), (0, 0, w // 2, h))
    delta = ImageChops.difference(target, panel).convert("RGB")
    assert delta.getpixel((x + thumb.width // 4, y + thumb.height // 2)) != (0, 0, 0)
    assert delta.getpixel((x, y + 20)) != (0, 0, 0)
    assert delta.getpixel((r - 2, b - 2)) == (0, 0, 0)
    for point, bounds in [((w, h), None), (None, (-1, 0, w, h))]:
        with pytest.raises(ValueError, match="outside"):
            preview._draw_phone(panel, frame, point, bounds)


@pytest.mark.parametrize("scale", [0.8, 1, 1.5, 2])
def test_pause_clears_frame_and_review_has_no_clickable_approval(scale):
    args = scale, "Pixel", "Check the calendar"
    frame = _frame((100, 200))
    paused, boxes = preview._panel(*args, "paused", frame=frame, point=(24, 12))
    blank, _ = preview._panel(*args, "paused")
    assert paused.tobytes() == blank.tobytes()
    assert set(boxes) == {"resume", "stop"}
    review, boxes = preview._panel(*args, "reviewing", "Tap at (24, 12)", frame, (24, 12))
    assert review.size == (round(preview._WIDTH * scale), round(preview._HEIGHT * scale))
    assert set(boxes) == {"pause", "stop"}
    assert boxes["pause"][2] < boxes["stop"][0]
    for l, t, r, b in boxes.values():
        assert 0 < l < r < review.width and 640 * scale < t < b < review.height
    with pytest.raises(ValueError, match="complete"):
        preview._panel(*args, "reviewing", "W" * 180)


def test_ignore_phone_clicks_and_accidental_resume(monkeypatch):
    events = []
    monkeypatch.setattr(preview, "_write", lambda stream, event: events.append(event))
    window = object.__new__(preview._Window)
    window.root = Mock()
    window.boxes = {"resume": preview._TOGGLE, "stop": preview._STOP}
    window.paused_at = time.monotonic()
    button = SimpleNamespace(x=50, y=675)
    screen = SimpleNamespace(x=50, y=350)
    window._press(button)
    window.paused_at -= 1
    window._release(button)
    window._press(screen)
    window._release(button)
    window._press(button)
    window._release(screen)
    assert not events
    window._press(button)
    window._release(button)
    assert events == ["resume"]
    window._press(SimpleNamespace(x=220, y=675))
    window.root.quit.assert_called_once()


def test_coalescing_and_pause_drop_stale_frames():
    control = preview.Preview("A\u202eB", "One\nline", Mock(), Mock(), Mock())
    control.proc = Mock()
    assert (control.device, control.task) == ("AB", "One line")
    with pytest.raises(ValueError, match="printable"):
        control.update("reviewing", "F8\nHidden")
    for n in range(50):
        control.update("ready", image=Image.new("RGB", (20 + n, 30)))
    control.update("reviewing", 'Type "a  b"')
    assert control._pending["image"].width == 69
    assert control._pending["detail"] == 'Type "a  b"'
    assert not control.wait_visible(0)
    control.update("paused", image=Image.new("RGB", (10, 10)), point=(2, 3))
    control.update("ready", "Waiting")
    assert control._pending["clear"] and "image" not in control._pending
    assert control._pending["point"] is None
    control.close()
    assert control._pending is None and not control.wait_visible(0)


def test_start_failure_and_lost_pulse_stop_once(monkeypatch):
    stopped = Mock()
    control = preview.Preview("Phone", "Task", Mock(), Mock(), stopped)
    monkeypatch.setattr(subprocess, "Popen", Mock(side_effect=OSError("launch failed")))
    with pytest.raises(OSError):
        control.start()
    control.close()
    stopped.assert_called_once()

    stopped.reset_mock()
    control = preview.Preview("Phone", "Task", Mock(), Mock(), stopped)
    control.proc = Mock()
    control.proc.poll.return_value = None
    monkeypatch.setattr(preview, "_PULSE", 0.001)
    control._last = time.monotonic() - preview._LIMIT - 1
    control._monitor()
    control.close()
    control.proc.kill.assert_called_once()
    stopped.assert_called_once()


@pytest.mark.skipif(sys.platform != "win32", reason="Requires Windows Tk.")
@pytest.mark.parametrize("crash", [False, True])
def test_withdrawn_window_receipts_events_and_shutdown(monkeypatch, crash):
    """Run the actual child loop with its only window permanently withdrawn."""
    original = subprocess.Popen
    source = str(Path(preview.__file__).resolve().parents[2])
    script = f"""
import sys
sys.path.insert(0, {source!r})
from nimwing.mobile import preview
class Hidden(preview._Window):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.root.deiconify = lambda: None
    def _available(self):
        assert not self.canvas.winfo_ismapped()
        return True
    def _display(self, seq, state, **fields):
        super()._display(seq, state, **fields)
        if state == 'reviewing':
            assert self.frame[0] == [100, 200]
            preview._write(sys.stdout.buffer, event='pause')
        if state == 'paused':
            assert self.frame is None
            preview._write(sys.stdout.buffer, event='resume')
preview._Window = Hidden
preview._child()
"""

    def launch(argv, **kwargs):
        assert argv == [sys.executable, "-I", "-m", "nimwing.mobile.preview"]
        return original([argv[0], "-I", "-c", script], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", launch)
    pause, resume, stop = threading.Event(), threading.Event(), threading.Event()
    control = preview.Preview("Phone", "Task", pause.set, resume.set, stop.set)
    try:
        control.start()
        control.update("ready", image=Image.new("RGB", (100, 200), "white"))
        control.update("reviewing", "Tap Calendar", point=(40, 90))
        assert control.wait_visible() and pause.wait(2)
        control.update("paused")
        assert control.wait_visible() and resume.wait(2)
        assert not stop.is_set()
        if crash:
            control.proc.kill()
            assert stop.wait(3)
            assert not control.wait_visible()
    finally:
        control.close()
    assert stop.is_set() == crash
    assert control.proc.poll() is not None
    assert all(not thread.is_alive() for thread in control._threads)
    with pytest.raises(RuntimeError, match="unavailable"):
        control.update("ready")
