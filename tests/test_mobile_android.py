"""Synthetic Android fixtures. Never enumerate real devices, open a mirror or send real input."""

import asyncio
import io
from unittest.mock import AsyncMock, Mock, call

from PIL import Image
import pytest

from nimwing.mobile import android, companion
from nimwing.mobile.contract import Action, Control

_DEVICES = b"List of devices attached\r\nunit-11\tdevice\r\n"
_DISPLAY = b"""WINDOW MANAGER DISPLAY CONTENTS
  Display: mDisplayId=0 (organized)
    init=64x96 480dpi cur=64x96 app=64x84
  mCurrentFocus=Window{decaf u0 org.example.demo/.Main}
    DisplayRotation
      mRotation=0 mDeferredRotationPauseCount=0
  mTopFocusedDisplayId=0
WINDOW MANAGER WINDOWS
  Window #0 Window{abc u0 NavigationBar0}:
    mOwnerUid=1000 showForAllUsers=true package=com.android.systemui
    mAttrs={(0,0)(fillxfill) ty=NAVIGATION_BAR
        fl=NOT_FOCUSABLE}
  Window #1 Window{decaf u0 org.example.demo/.Main}:
    mDisplayId=0 taskId=78 mSession=Session{abc}
    mOwnerUid=11111 showForAllUsers=false package=org.example.demo appop=NONE
    mAttrs={(0,0)(fillxfill) ty=BASE_APPLICATION
        fl=LAYOUT_IN_SCREEN HARDWARE_ACCELERATED}
"""
_XML = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<hierarchy rotation="0">
  <node package="org.example.demo" class="android.widget.FrameLayout" enabled="true" bounds="[0,0][64,96]">
    <node text="A &amp; B" class="android.widget.Button" resource-id="org.example.demo:id/go"
          enabled="true" bounds="[-3,10][29,26]"/>
    <node text="" class="android.widget.EditText" content-desc="Find" focused="true" password="false"
          enabled="true" bounds="[8,38][72,100]"/>
    <node text="Invisible" bounds="[10,10][10,12]"/>
  </node>
</hierarchy>UI hierchary dumped to: /dev/tty
"""
_TOUCH = b"""add device 1: /dev/input/event1
  name: "Keys"
  KEY (0001): KEY_UP KEY_DOWN
add device 2: /dev/input/event3
  name: "Touch"
  KEY (0001): BTN_TOUCH
  ABS (0003): ABS_MT_POSITION_X
              ABS_MT_POSITION_Y
  input props: INPUT_PROP_DIRECT
"""


def _png(size=(64, 96), color="green"):
    stream = io.BytesIO()
    Image.new("RGBA", size, color).save(stream, format="PNG")
    return stream.getvalue()


class _Process:
    def __init__(self, output, status=0):
        self.returncode = None
        self.output = output
        self.status = status
        self.killed = False
        self.data = None
        self.stdout = asyncio.StreamReader()

    async def communicate(self, data=None):
        self.data = data
        if self.output is None and not self.killed:
            await asyncio.Future()
        self.returncode = -1 if self.killed else self.status
        return self.output, None

    def kill(self):
        self.killed = True


class _Phone:
    devices = _DEVICES
    window = _DISPLAY
    hierarchy = _XML
    screenshot = _png()
    capabilities = b""
    response = b""
    status = 0
    touch = None
    mirror = None

    def __init__(self):
        self.calls = []
        self.inputs = []
        self.pause = Mock()
        self.stop = Mock()
        self.adapter = android.AndroidAdapter("", self.pause, self.stop)

    async def spawn(self, program, *args, **kwargs):
        self.calls.append((program, *args))
        assert not kwargs.get("shell")
        if program == "scrcpy":
            self.mirror = _Process(None)
            return self.mirror
        assert program == "adb"
        if args == ("devices",):
            return _Process(self.devices)
        assert args[:2] == ("-s", "unit-11")
        command = args[2:]
        if command == ("shell", "getevent", "-lp"):
            return _Process(self.capabilities)
        if command[1].startswith("getevent -lv3"):
            self.touch = _Process(None)
            self.touch.stdout.feed_data(b"ready\n")
            return self.touch
        if command == ("shell", android._WINDOWS):
            return _Process(self.window)
        if command == ("exec-out", "uiautomator", "dump", "/dev/tty"):
            return _Process(self.hierarchy)
        if command == ("exec-out", "screencap", "-p"):
            return _Process(self.screenshot)
        assert command[0] == "shell" and command[1] in {"input", "am", "-T"}
        proc = _Process(self.response, self.status)
        self.inputs.append((command, proc))
        return proc


@pytest.fixture
def phone(monkeypatch):
    device = _Phone()
    monkeypatch.delenv("NIMWING_ANDROID_MIRROR", raising=False)
    monkeypatch.delenv("NIMWING_ANDROID_COMPANION", raising=False)
    monkeypatch.setattr(android, "_executable", lambda name: name)
    monkeypatch.setattr(android.asyncio, "create_subprocess_exec", device.spawn)
    return device


@pytest.mark.parametrize(
    "listing,requested",
    [
        (b"", ""),
        (b"List of devices attached\n", ""),
        (_DEVICES, "wrong"),
        (_DEVICES + b"other\tdevice\n", ""),
        (_DEVICES + b"other\toffline\n", ""),
        (_DEVICES + b"unit-11\tdevice\n", "unit-11"),
        (_DEVICES.replace(b"\tdevice", b"\tunauthorized"), "unit-11"),
        (_DEVICES.replace(b"unit-11", b"-s"), "-s"),
        (_DEVICES.replace(b"unit-11", b"a;cmd"), "a;cmd"),
    ],
)
def test_no_implicit_authorization_or_ambiguous_selection(phone, listing, requested):
    phone.devices = listing
    with pytest.raises(RuntimeError):
        asyncio.run(android.AndroidAdapter(requested, phone.pause, phone.stop).start())
    assert phone.calls == [("adb", "devices")]


def test_explicit_device_metadata_and_native_pixels(phone):
    async def run():
        phone.devices += b"unit-12\tdevice\n"
        adapter = android.AndroidAdapter("unit-11", phone.pause, phone.stop)
        metadata = await adapter.start()
        assert "unit-11" not in repr(metadata)
        assert not any(metadata[k] for k in ("touch_pause", "mirror", "companion"))
        assert set(metadata["actions"]) == {"tap", "double", "drag", "swipe", "type", "home", "back", "open"}
        frame = await adapter.capture()
        assert ("adb", "-s", "unit-11", "exec-out", "uiautomator", "dump", "/dev/tty") in phone.calls
        assert ("adb", "-s", "unit-11", "exec-out", "screencap", "-p") in phone.calls
        assert frame.app == "org.example.demo" and frame.orientation == "0"
        assert frame.image.mode == "RGB" and frame.image.size == (64, 96)
        assert frame.controls[1:] == [
            Control("Button", "A & B", 0, 10, 29, 16, id="org.example.demo:id/go"),
            Control("EditText", "Find", 8, 38, 56, 58, focused=True, editable=True),
        ]
        assert not frame.protected
        await adapter.close()
        with pytest.raises(RuntimeError):
            await adapter.send(Action("back"))

    asyncio.run(run())


@pytest.mark.parametrize(
    "action,expected",
    [
        (Action("tap", 5, 7), [("tap", "5", "7")]),
        (Action("double", 0, 95), [("tap", "0", "95")] * 2),
        (Action("swipe", 4, 5, 6, 7), [("swipe", "4", "5", "6", "7", "320")]),
        (Action("drag", 4, 5, 6, 7), [("draganddrop", "4", "5", "6", "7", "650")]),
        (Action("home"), [("keyevent", "KEYCODE_HOME")]),
        (Action("back"), [("keyevent", "KEYCODE_BACK")]),
    ],
)
def test_gestures_require_fresh_observation(phone, action, expected):
    async def run():
        await phone.adapter.start()
        with pytest.raises(RuntimeError):
            await phone.adapter.send(action)
        await phone.adapter.capture()
        await phone.adapter.send(action)
        with pytest.raises(RuntimeError):
            await phone.adapter.send(action)
        assert [cmd for cmd, _ in phone.inputs] == [("shell", "input", *part) for part in expected]

    asyncio.run(run())


@pytest.mark.parametrize(
    "action",
    [
        Action("type", text="in\nput"),
        Action("type", text="høi"),
        Action("type", text="%s"),
        Action("open", text="org.example; exit"),
        Action("open", text="https://example.org"),
        Action("open", text="-p"),
        Action("tap", -1, 16),
        Action("swipe", 0, 0, 64, 1),
        Action("tap", "3; id", 2),
        Action("shell"),
    ],
)
def test_invalid_actions_send_no_input(phone, action):
    async def run():
        await phone.adapter.start()
        frame = await phone.adapter.capture()
        before = list(phone.calls)
        with pytest.raises(ValueError):
            phone.adapter.validate(action, frame)
        assert phone.calls == before
        with pytest.raises(ValueError):
            await phone.adapter.send(action)
        assert not phone.inputs

    asyncio.run(run())


def test_type_treats_shell_metacharacters_as_data_and_requires_focus(phone):
    async def run():
        payload = """test '$() ; & | " > < \\ end """
        await phone.adapter.start()
        await phone.adapter.capture()
        await phone.adapter.send(Action("type", text=payload))
        ((args, proc),) = phone.inputs
        assert args == ("shell", "-T", 'IFS= read -r text && exec input text "$text"')
        assert proc.data == payload.encode() + b"\n" and payload not in repr(phone.calls)
        phone.hierarchy = _XML.replace(b'focused="true"', b'focused="false"')
        await phone.adapter.capture()
        with pytest.raises(ValueError):
            await phone.adapter.send(Action("type", text=payload))
        assert len(phone.inputs) == 1

    asyncio.run(run())


def test_open_package_or_calculator_checks_launch_status(phone):
    async def run():
        await phone.adapter.start()
        phone.response = b"Starting: Intent { ... }\r\nStatus: ok\r\n"
        await phone.adapter.capture()
        await phone.adapter.send(Action("open", text="com.example.app"))
        assert phone.inputs[-1][0][-2:] == ("-p", "com.example.app")
        phone.response = b"Error: Activity not started"
        await phone.adapter.capture()
        with pytest.raises(RuntimeError):
            await phone.adapter.send(Action("open", text="calculator"))
        assert phone.inputs[-1][0][-1] == "android.intent.category.APP_CALCULATOR"
        assert len(phone.inputs) == 2

    asyncio.run(run())


@pytest.mark.parametrize(
    "window",
    [
        _DISPLAY.replace(b"LAYOUT_IN_SCREEN", b"FLAG_SECURE"),
        _DISPLAY.replace(b"NOT_FOCUSABLE", b"SECURE"),
        _DISPLAY.replace(b"LAYOUT_IN_SCREEN", b"0x2000"),
        _DISPLAY.replace(b"mCurrentFocus=", b"mCurrentFocus=null "),
        _DISPLAY + b"\n  mShowingLockscreen=true",
        _DISPLAY.replace(b"fl=", b"unknown="),
    ],
)
def test_protected_window_never_reads_image_or_hierarchy(phone, window):
    async def run():
        phone.window = window
        await phone.adapter.start()
        frame = await phone.adapter.capture()
        assert frame.protected and frame.image.getbbox() is None and not frame.controls
        assert not any("exec-out" in args for args in phone.calls)
        with pytest.raises(RuntimeError):
            await phone.adapter.send(Action("home"))

    asyncio.run(run())


def test_password_blocks_image_and_masks_xml_even_with_visible_text(phone):
    async def run():
        phone.hierarchy = _XML.replace(b'password="false"', b'password="true"').replace(b"Find", b"fixture-secret")
        controls = android._controls(phone.hierarchy, android._window(_DISPLAY))
        assert controls[-1].sensitive and "fixture-secret" not in repr(controls)
        await phone.adapter.start()
        frame = await phone.adapter.capture()
        assert frame.protected and not frame.controls
        assert not any("screencap" in args for args in phone.calls)

    asyncio.run(run())


@pytest.mark.parametrize(
    "invalid",
    [
        b"ERROR: could not get idle state.",
        b"<!DOCTYPE foo>" + _XML,
        _XML.replace(b'rotation="0"', b'rotation="2"'),
        _XML.replace(b"org.example.demo", b"org.example.other"),
        _XML.replace(b"</node>", b""),
    ],
)
def test_incomplete_or_mismatched_tree_blocks_observation(phone, invalid):
    async def run():
        phone.hierarchy = invalid
        await phone.adapter.start()
        with pytest.raises(RuntimeError):
            await phone.adapter.capture()
        assert not any("screencap" in args for args in phone.calls)

    asyncio.run(run())


def test_black_or_wrong_size_image_cannot_authorize_input(phone):
    async def run():
        await phone.adapter.start()
        phone.screenshot = _png(color="black")
        assert (await phone.adapter.capture()).protected
        for image in (_png((96, 64)), b"error"):
            phone.screenshot = image
            with pytest.raises(RuntimeError):
                await phone.adapter.capture()
            with pytest.raises(RuntimeError):
                await phone.adapter.send(Action("home"))

    asyncio.run(run())


@pytest.mark.parametrize(
    "changed",
    [
        _DISPLAY.replace(b"decaf", b"beef"),
        _DISPLAY.replace(b"org.example.demo", b"org.example.other"),
        _DISPLAY.replace(b"mRotation=0", b"mRotation=ROTATION_180"),
        _DISPLAY.replace(b"LAYOUT_IN_SCREEN", b"SECURE"),
        _DISPLAY.replace(b"mTopFocusedDisplayId=0", b"mTopFocusedDisplayId=1"),
    ],
)
def test_recheck_before_input_detects_changes(phone, changed):
    async def run():
        await phone.adapter.start()
        await phone.adapter.capture()
        phone.window = changed
        with pytest.raises(RuntimeError):
            await phone.adapter.send(Action("tap", 6, 7))
        assert not phone.inputs

    asyncio.run(run())


def test_touch_filter_takeover_resume_and_cleanup(phone):
    async def run():
        phone.capabilities = _TOUCH
        assert (await phone.adapter.start())["touch_pause"]
        command = phone.calls[-1][-1]
        assert "/dev/input/event3" in command and "/dev/input/event1" not in command
        assert "EV_KEY BTN_TOUCH DOWN" in command
        await phone.adapter.capture()
        phone.touch.stdout.feed_data(b"up\ndown\ndown\n")
        await asyncio.sleep(0)
        phone.pause.assert_called_once_with()
        with pytest.raises(RuntimeError):
            await phone.adapter.send(Action("back"))
        phone.adapter.set_state("ready")
        with pytest.raises(RuntimeError):
            await phone.adapter.send(Action("back"))
        await phone.adapter.close()
        assert phone.touch.killed and not phone.stop.called

    asyncio.run(run())


def test_touch_unsupported_or_multiple_inputs_never_guess():
    assert android._touch_command(_TOUCH.replace(b"INPUT_PROP_DIRECT", b"INPUT_PROP_POINTER")) is None
    assert android._touch_command(_TOUCH + _TOUCH) is None
    assert android._touch_command(_TOUCH.replace(b"event3", b"event3; whoami")) is None


def test_companion_and_read_only_mirror_are_opt_in_and_closed(phone, monkeypatch):
    async def run():
        overlay = Mock(start=AsyncMock(), close=AsyncMock())
        factory = Mock(return_value=overlay)
        monkeypatch.setattr(companion, "Companion", factory)
        monkeypatch.setenv("NIMWING_ANDROID_MIRROR", "1")
        monkeypatch.setenv("NIMWING_ANDROID_COMPANION", "1")
        metadata = await phone.adapter.start()
        assert metadata["companion"] and metadata["mirror"]
        assert ("scrcpy", "--serial=unit-11", "--no-control", "--no-audio", "--no-power-on") in phone.calls
        phone.adapter.set_state("ready")
        factory.call_args.args[1]()
        assert phone.mirror.killed
        phone.adapter.set_state("ready")
        assert sum(args[0] == "scrcpy" for args in phone.calls) == 1
        factory.call_args.args[2]()
        phone.pause.assert_called_once_with()
        phone.stop.assert_called_once_with()
        overlay.set_state.assert_has_calls([call("ready"), call("paused"), call("ready"), call("stopped")])
        await phone.adapter.close()
        await phone.adapter.close()
        assert phone.mirror.killed
        overlay.close.assert_awaited_once()

    asyncio.run(run())


@pytest.mark.parametrize("status", [0, 1])
def test_uncertain_input_is_never_retried_or_echoed(phone, status):
    async def run():
        await phone.adapter.start()
        await phone.adapter.capture()
        phone.response = b"Error: fixture-private-text"
        phone.status = status
        with pytest.raises(RuntimeError) as error:
            await phone.adapter.send(Action("double", 3, 2))
        assert "fixture-private-text" not in str(error.value)
        assert len(phone.inputs) == 1

    asyncio.run(run())


def test_timeout_reaps_process_without_retry(phone, monkeypatch):
    async def run():
        await phone.adapter.start()
        await phone.adapter.capture()
        phone.response = None
        monkeypatch.setattr(android, "_TIMEOUT", 0.01)
        with pytest.raises(RuntimeError, match="timed out"):
            await phone.adapter.send(Action("double", 2, 2))
        assert len(phone.inputs) == 1 and phone.inputs[0][1].killed

    asyncio.run(run())


def test_window_changed_during_capture_discarded(phone, monkeypatch):
    async def run():
        await phone.adapter.start()
        windows = [_DISPLAY, _DISPLAY.replace(b"decaf", b"facade")]
        monkeypatch.setattr(phone.adapter, "_current", AsyncMock(side_effect=[android._window(x) for x in windows]))
        with pytest.raises(RuntimeError, match="foreground window changed"):
            await phone.adapter.capture()
        with pytest.raises(RuntimeError):
            await phone.adapter.send(Action("home"))
        assert not phone.inputs

    asyncio.run(run())


def test_pause_mid_double_cancels_second_tap(phone, monkeypatch):
    async def run():
        await phone.adapter.start()
        frame = await phone.adapter.capture()
        adb = phone.adapter._adb

        async def pause_after_first(args, **kwargs):
            output = await adb(args, **kwargs)
            if phone.inputs:
                phone.adapter.set_state("paused")
            return output

        monkeypatch.setattr(phone.adapter, "_adb", pause_after_first)
        action = Action("double", 2, 2)
        phone.adapter.validate(action, frame)
        with pytest.raises(RuntimeError, match="interrupted"):
            await phone.adapter.send(action)
        assert len(phone.inputs) == 1

    asyncio.run(run())


def test_optional_companion_failure_refuses_startup_and_cleans_up(phone, monkeypatch):
    async def run():
        overlay = Mock(start=AsyncMock(side_effect=RuntimeError("Unavailable")), close=AsyncMock())
        monkeypatch.setattr(companion, "Companion", Mock(return_value=overlay))
        monkeypatch.setenv("NIMWING_ANDROID_COMPANION", "1")
        monkeypatch.setenv("NIMWING_ANDROID_MIRROR", "1")
        with pytest.raises(RuntimeError, match="Unavailable"):
            await phone.adapter.start()
        overlay.close.assert_awaited_once()
        assert phone.mirror is None
        with pytest.raises(RuntimeError):
            await phone.adapter.capture()

    asyncio.run(run())


def test_touch_disconnect_stops_session(phone):
    async def run():
        phone.capabilities = _TOUCH
        await phone.adapter.start()
        phone.touch.stdout.feed_eof()
        await asyncio.sleep(0)
        phone.stop.assert_called_once_with()
        with pytest.raises(RuntimeError):
            await phone.adapter.capture()
        await phone.adapter.close()
        assert phone.touch.killed

    asyncio.run(run())
