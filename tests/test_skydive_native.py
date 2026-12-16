"""Synthetic desktop takeover and dispatch. No hooks, input or screen access."""

from contextlib import nullcontext
from types import SimpleNamespace
import sys
from unittest.mock import Mock

from PIL import Image
import pytest

from freefall import skydive_native as native


D = dict(id="DISPLAY2", x=-1920, y=0, width=1920, height=1080, scale=1.5)
WINDOW = dict(hwnd=123, pid=54, app="Fixture.exe")
CLICK = dict(op="click", x=-1920, y=100, _target=WINDOW)


class FakeWatch:
    def __init__(self, listener):
        self.listener = listener
        self.running = False

    def start(self):
        self.running = True

    def close(self):
        self.running = False

    def alive(self):
        return self.running


class VirtualWindows:
    physical = staticmethod(nullcontext)
    Watch = FakeWatch

    def __init__(self):
        self.sent = []
        self.point = (0, 0)
        self.focus = 7
        self.target = WINDOW
        self.active = True
        self.layout = [D]
        self.capture = Mock(return_value=Image.new("RGB", (D["width"], D["height"])))
        self.after_event = lambda: None
        self.held = Mock(return_value=False)

    def ensure_active(self):
        if not self.active:
            raise RuntimeError("Secure desktop")

    def displays(self):
        return self.layout

    def virtual_bounds(self):
        return -1920, 0, 3840, 1080

    def cursor(self):
        return self.point

    def window(self, point, *, require_focus=False):
        return self.target, self.focus, dict(role="button", title="Go", class_name="Button")

    def dispatch(self, tag, kind, value, flags, x=0, y=0):
        self.sent.append((kind, value, flags))
        if kind == "mouse" and flags == native._MOUSE_MOVE:
            self.point = (x * 3840 // 65536 - 1920, y * 1080 // 65536)
        self.after_event()


@pytest.fixture
def desktop(monkeypatch):
    api = VirtualWindows()
    monkeypatch.setattr(native, "_platform", lambda: api)
    d = native.WindowsDesktop()
    d.watch(Mock(), Mock(), Mock(return_value=False))
    try:
        yield d
    finally:
        d.close()


def test_negative_origin_and_scale():
    assert native._absolute(-1920, -1920, 3840) == 9
    for pixel in range(-1920, 1920):
        assert native._absolute(pixel, -1920, 3840) * 3840 // 65536 - 1920 == pixel
    for value in (-1921, 1920, 0.1, False):
        with pytest.raises(ValueError):
            native._absolute(value, -1920, 3840)


def test_watch_classifies_own_input_and_f8():
    pause, stop, approve = Mock(), Mock(), Mock(return_value=True)
    user = native._Listener(pause, stop, approve)
    user.mouse(True, user.tag)
    user.key(0x41, False, True, user.tag)
    pause.assert_not_called()
    user.mouse(False, user.tag)
    pause.assert_called_once()
    # F8 from another tool cannot authorize an action.
    assert not user.key(native._F8, False, True, 123)
    approve.assert_not_called()
    assert user.key(native._F8, False, False, 0)
    assert user.key(native._F8, False, False, 0)
    assert user.key(native._F8, True, False, 0)
    approve.assert_called_once()
    approve.return_value = False
    assert not user.key(native._F8, False, False, 0)
    assert not user.key(native._F8, True, False, 0)
    assert pause.call_count == 3
    user.key(27, False, False, 0)
    user.key(27, False, False, 0)
    stop.assert_not_called()
    user.key(27, True, False, 0)
    user.key(27, False, False, 0)
    stop.assert_called_once()


def test_active_display_required(desktop):
    d = desktop
    assert d.displays() == [D]
    with pytest.raises(RuntimeError, match="Display"):
        d.grab({**D, "x": 0})
    d.api.capture.assert_not_called()
    assert d.grab(D).mode == "RGB"
    assert d.control(-120, 80)["title"] == "Go"
    assert d.target(-120, 80) == d.foreground() == WINDOW
    d.api.active = False
    with pytest.raises(RuntimeError, match="Secure"):
        d.grab(D)
    d.api.capture.assert_called_once()


def test_reject_layout_change_while_capturing(desktop):
    def changed(_):
        desktop.api.layout = []
        return Image.new("RGB", (D["width"], D["height"]))

    desktop.api.capture.side_effect = changed
    with pytest.raises(RuntimeError, match="changed"):
        desktop.grab(D)


def test_closed_session_stays_closed(desktop):
    desktop.close()
    assert not desktop._watch.alive()
    with pytest.raises(RuntimeError):
        desktop.grab(D)
    with pytest.raises(RuntimeError):
        desktop.send(CLICK, lambda: False)
    assert not desktop.api.sent


@pytest.mark.parametrize(
    "op,flags", [("click", [0xC001, 2, 4]), ("double", [0xC001, 2, 4, 2, 4]), ("scroll", [0xC001, 0x800])]
)
def test_mouse_dispatch(desktop, op, flags):
    desktop.send({**CLICK, "op": op, "delta": -120}, lambda: False)
    assert [e[2] for e in desktop.api.sent] == flags
    assert desktop.api.cursor() == (-1920, 100)


def test_no_click_if_pause_after_pointer_moved(desktop):
    desktop.api.after_event = lambda: desktop._watch.listener.mouse(False, 0)
    with pytest.raises(RuntimeError, match="canceled"):
        desktop.send(CLICK, lambda: False)
    assert desktop.api.sent == [("mouse", 0, 0xC001)]


def test_interrupted_drag_releases_button(desktop):
    with pytest.raises(RuntimeError, match="canceled"):
        desktop.send({**CLICK, "op": "drag", "to_x": -1800, "to_y": 400}, lambda: len(desktop.api.sent) == 3)
    assert desktop.api.sent == [("mouse", 0, 0xC001), ("mouse", 0, 2), ("mouse", 0, 0xC001), ("mouse", 0, 4)]


def test_task_stroke_stops_on_takeover_and_checks_window_bounds(desktop):
    bounds = (0, 0, 100, 100)
    desktop.api.foreground_pid = lambda: WINDOW["pid"]
    desktop.api.window_bounds = lambda hwnd: bounds
    stroke = dict(CLICK, op="stroke", _bounds=bounds, points=[[-1920, 100], [-1910, 104], [-1900, 115]])
    with pytest.raises(RuntimeError, match="canceled"):
        desktop.send(stroke, lambda: len(desktop.api.sent) == 3)
    assert [e[-1] for e in desktop.api.sent] == [0xC001, 2, 0xC001, 4]
    desktop.api.sent.clear()
    desktop.api.window_bounds = lambda hwnd: (1, 2, 101, 102)
    with pytest.raises(RuntimeError, match="moved"):
        desktop.send(stroke, lambda: False)
    assert desktop.api.sent == []


def test_cancel_before_dispatch_and_held_modifiers(desktop):
    with pytest.raises(RuntimeError):
        desktop.send(CLICK, lambda: True)
    desktop.api.held.return_value = True
    with pytest.raises(RuntimeError):
        desktop.send(CLICK, lambda: False)
    assert desktop.api.sent == []


def test_target_changes_before_click(desktop):
    desktop.api.after_event = lambda: setattr(desktop.api, "target", {**WINDOW, "hwnd": 51})
    with pytest.raises(RuntimeError, match="target changed"):
        desktop.send(CLICK, lambda: False)
    assert len(desktop.api.sent) == 1


def test_typing_guards_focus_and_releases_on_interrupt(desktop):
    desktop.api.after_event = lambda: setattr(desktop.api, "focus", 21)
    with pytest.raises(RuntimeError, match="focus changed"):
        desktop.send({"op": "type", "text": "Aø"}, lambda: False)
    assert desktop.api.sent == [("key", 65, 4), ("key", 65, 6)]
    desktop.api.sent.clear()
    with pytest.raises(RuntimeError, match="canceled"):
        desktop.send({"op": "press", "key": "right"}, lambda: len(desktop.api.sent) == 1)
    assert desktop.api.sent == [("key", 39, 1), ("key", 39, 3)]


def test_unicode_and_unsafe_input(desktop):
    desktop.send({"op": "type", "text": "🙂"}, lambda: False)
    assert [v for _, v, flags in desktop.api.sent if flags == 4] == [0xD83D, 0xDE42]
    desktop.api.sent.clear()
    for command in (
        {"op": "type", "text": "two\nlines"},
        {"op": "press", "key": "ctrl+x"},
        {"op": "press", "key": "F8"},
        {**CLICK, "x": 1920},
        {**CLICK, "op": "scroll", "delta": 0},
    ):
        with pytest.raises(ValueError):
            desktop.send(command, lambda: False)
    assert not desktop.api.sent


@pytest.mark.skipif(sys.platform != "win32", reason="Windows types")
def test_native_packets_only_against_fake_windows(monkeypatch):
    from freefall import skydive_native_win32 as win

    user = SimpleNamespace(SendInput=Mock(return_value=1))
    monkeypatch.setattr(win, "_u", user)
    win.dispatch(42, "mouse", -120, native._WHEEL)
    count, pointer, size = user.SendInput.call_args.args
    assert count == 1 and size == (40 if sys.maxsize > 2**32 else 28)
    assert pointer._obj.mouse.data == 2**32 - 120 and pointer._obj.mouse.tag == 42
    win.dispatch(11, "key", 123, 4)
    _, pointer, _ = user.SendInput.call_args.args
    assert pointer._obj.key.key == 0 and pointer._obj.key.scan == 123
    user.SendInput.return_value = 0
    with pytest.raises(RuntimeError):
        win.dispatch(11, "key", 123, 6)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows types")
def test_secure_desktop_fails_closed(monkeypatch):
    from freefall import skydive_native_win32 as win

    user = SimpleNamespace(OpenInputDesktop=Mock(return_value=None))
    monkeypatch.setattr(win, "_u", user)
    with pytest.raises(RuntimeError, match="unavailable"):
        win.ensure_active()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows types")
def test_foreground_tracks_focused_child_and_rejects_password(monkeypatch):
    from freefall import skydive_native_win32 as win

    def focus(_thread, info):
        info._obj.focus = 7
        return True

    user = SimpleNamespace(
        GetForegroundWindow=lambda: 123,
        GetAncestor=lambda *_: 123,
        IsWindowVisible=lambda _: True,
        GetGUIThreadInfo=focus,
        GetWindowTextW=Mock(return_value=0),
        GetClassNameW=Mock(),
        GetWindowLongW=Mock(return_value=0),
    )

    def identify(hwnd, buffer, _):
        buffer.value = "Edit" if hwnd == 7 else "Frame"
        return len(buffer.value)

    user.GetClassNameW.side_effect = identify
    monkeypatch.setattr(win, "_u", user)
    monkeypatch.setattr(win, "_process", lambda _: "Fixture.exe")
    monkeypatch.setattr(win, "_identity", lambda _: 54)
    identity, leaf, control = win.window(None, require_focus=True)
    assert identity == dict(WINDOW, focus_hwnd=7) and leaf == 7
    assert control["title"] == "" and [call.args[0] for call in user.GetWindowTextW.call_args_list] == [123]
    user.GetWindowLongW.return_value = 0x20
    with pytest.raises(RuntimeError, match="password"):
        win.window(None, require_focus=True)
    user.GetWindowLongW.return_value = 0
    monkeypatch.setattr(win, "_process", lambda _: "consent.exe")
    with pytest.raises(RuntimeError, match="manual"):
        win.window()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows types")
def test_physical_rgb_source_with_mock_camera(monkeypatch):
    from freefall import skydive_native_win32 as win
    import mss

    camera = Mock()
    camera.grab.return_value = SimpleNamespace(width=1, height=1, bgra=bytes([1, 3, 5, 0]))
    monkeypatch.setattr(mss, "MSS", lambda: nullcontext(camera))
    monkeypatch.setattr(native, "_platform", lambda: VirtualWindows())
    d = native.WindowsDesktop()
    d.watch(Mock(), Mock())
    display = dict(D, width=1, height=1)
    d.api.layout = [display]
    d.api.capture = win.capture
    try:
        assert d.grab(display).getpixel((0, 0)) == (5, 3, 1)
        camera.grab.assert_called_once_with(dict(left=-1920, top=0, width=1, height=1))
    finally:
        d.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows callback declarations")
def test_raw_watcher_consumes_physical_approval_only(monkeypatch):
    from freefall import skydive_native_win32 as win

    callbacks = {}

    def attach(kind, callback, _instance, _):
        callbacks[kind] = callback
        return kind

    pause, stop, approve = Mock(), Mock(), Mock(return_value=True)
    listener = native._Listener(pause, stop, approve)
    monitor = win.Watch(listener)

    def simulate(*_):
        key = callbacks[13]
        f8 = win._KeyEvent(vk=native._F8)
        ptr = win.c.addressof(f8)
        for bits in (0, 0, 0, 0x80):
            f8.flags = bits
            assert key(0, 0, ptr) == 1
        f8.flags = 0x10
        assert key(0, 0, ptr) == 0
        mouse = win.Mouse(flags=1, tag=listener.tag)
        assert callbacks[14](0, 0, win.c.addressof(mouse)) == 0
        mouse.flags = 0
        assert callbacks[14](0, 0, win.c.addressof(mouse)) == 0
        monitor.closing.set()
        return 0

    user = SimpleNamespace(
        PeekMessageW=Mock(),
        SetWindowsHookExW=attach,
        GetMessageW=simulate,
        GetAsyncKeyState=lambda _: 0,
        CallNextHookEx=Mock(return_value=0),
        UnhookWindowsHookEx=Mock(),
    )
    monkeypatch.setattr(win, "_u", user)
    monkeypatch.setattr(win, "_k", SimpleNamespace(GetModuleHandleW=lambda _: 123, GetCurrentThreadId=lambda: 77))
    monkeypatch.setattr(win, "_process", lambda _: "Fixture.exe")
    monitor._run()
    assert monitor.started
    assert user.UnhookWindowsHookEx.call_count == 2
    assert user.CallNextHookEx.call_count == 3
    assert pause.call_count == 2
    stop.assert_not_called()
    approve.assert_called_once()
