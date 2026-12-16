"""Local Android transport. Every operation after discovery targets one authorized serial."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
import io
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

from PIL import Image

from .contract import Action, Control, Frame

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_ACTIONS = ("tap", "double", "drag", "swipe", "type", "home", "back", "open")
_PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
_BOUNDS = re.compile(r"\[(-?\d{1,7}),(-?\d{1,7})\]\[(-?\d{1,7}),(-?\d{1,7})\]")
_SECRET = re.compile(
    r"password|passcode|passwd|one.time|verification.code|(?:^|\W|_)(?:pin|otp|cvv|cvc)(?:$|\W|_)", re.I
)
_WINDOWS = "dumpsys window displays && dumpsys window -a visible"
_TIMEOUT = 12


def _executable(name: str) -> str:
    path = shutil.which(name + ".exe" if os.name == "nt" else name)
    if not path:
        raise RuntimeError(f"Install {name} and add it to PATH before starting Android control.")
    return path


def _select_device(raw: bytes, requested: str) -> str:
    _, header, lines = raw.decode("utf-8", "replace").partition("List of devices attached")
    devices = [line.split() for line in lines.splitlines() if line.strip()]
    matches = [parts for parts in devices if not requested or parts[0] == requested]
    if not header or not matches:
        raise RuntimeError("No matching Android device. Check USB debugging and adb devices.")
    if len(matches) != 1:
        raise RuntimeError("Ambiguous Android device. Specify the exact serial from adb devices.")
    parts = matches[0]
    if (
        len(parts) < 2
        or parts[1] != "device"
        or not re.fullmatch(r"[A-Za-z0-9_\[][A-Za-z0-9_.:\[\]-]{0,255}", parts[0])
    ):
        raise RuntimeError("Android device unavailable. Unlock it and authorize this computer for USB debugging.")
    return parts[0]


@dataclass(frozen=True)
class _Window:
    token: str
    app: str
    size: tuple[int, int]
    rotation: str
    protected: bool


def _window(raw: bytes) -> _Window:
    """Fail closed if the default display, focused window or its attributes cannot be verified."""
    dump = raw.decode("utf-8", "replace")
    displays = re.split(r"(?m)^\s*Display: mDisplayId=", dump)
    display = next((part for part in displays[1:] if re.match(r"0\b", part)), "")
    size = re.search(r"\bcur=(\d{1,5})x(\d{1,5})\b", display)
    rotation = re.search(r"(?m)^\s*mRotation=([0-3]|ROTATION_(?:0|90|180|270))\b", display)
    if not size or not rotation or re.search(r"mTopFocusedDisplayId=(?!0\b)", dump):
        raise RuntimeError("Cannot verify Android's active display and rotation.")
    w, h = map(int, size.groups())
    if not w or not h or w * h > 24_000_000:
        raise RuntimeError("Invalid Android display size.")
    turns = rotation[1]
    if turns.startswith("ROTATION_"):
        turns = str(int(turns[9:]) // 90)

    focus = re.search(r"(?m)^\s*mCurrentFocus=Window\{([0-9a-fA-F]+)\s", display)
    token = focus[1] if focus else ""
    app = ""
    protected = bool(re.search(r"\b(?:mShowingLockscreen|mKeyguardShowing|keyguardShowing)=true\b", dump))
    # Only visible windows were requested. A secure dialog/overlay also blocks capture.
    for window in re.split(r"(?m)^\s*Window #\d+ Window\{", dump)[1:]:
        flags = re.search(r"\bfl=([^\n}]*)", window)
        if flags:
            numeric = re.match(r"(?:#|0x)?([0-9a-fA-F]{1,8})\b", flags[1])
            if re.search(r"\b(?:FLAG_)?SECURE\b", flags[1]) or (numeric and int(numeric[1], 16) & 0x2000):
                protected = True
        if token and window.split(None, 1)[0] == token and flags:
            owner = re.search(r"\bpackage=([\w.]+)\b", window)
            if owner and _PACKAGE.fullmatch(owner[1]):
                app = owner[1]
    return _Window(token, app, (w, h), turns, protected or not app)


def _controls(raw: bytes, window: _Window) -> list[Control]:
    # exec-out merges the status line with stdout. Parse only the hierarchy itself.
    start, end = raw.find(b"<hierarchy"), raw.rfind(b"</hierarchy>")
    if start < 0 or end <= start or end - start > 8_000_000 or b"<!" in raw:
        raise RuntimeError("Android UI hierarchy unavailable. Wait for the screen to settle.")
    try:
        root = ET.fromstring(raw[start : end + len(b"</hierarchy>")])
    except ET.ParseError:
        raise RuntimeError("Invalid Android UI hierarchy.") from None
    active = root.find("node")
    if root.get("rotation") != window.rotation or active is None:
        raise RuntimeError("Android UI hierarchy changed or has no active window.")
    if active.get("package") != window.app:
        raise RuntimeError("Android foreground app changed during capture.")

    width, height = window.size
    controls = []
    for node in root.iter("node"):
        a = node.attrib
        role = a.get("class", "").rsplit(".", 1)[-1]
        editable = a.get("editable") == "true" or role.endswith(("EditText", "AutoCompleteTextView"))
        name = a.get("text") or a.get("content-desc", "")
        resource = a.get("resource-id", "")
        sensitive = a.get("password") == "true" or bool(
            editable and _SECRET.search(" ".join((resource, a.get("content-desc", ""), a.get("hint", ""))))
        )
        rect = _BOUNDS.fullmatch(a.get("bounds", ""))
        if not rect:
            if sensitive:
                raise RuntimeError("Android has a protected field without valid bounds.")
            continue
        left, top, right, bottom = map(int, rect.groups())
        x, y = max(0, left), max(0, top)
        w, h = min(width, right) - x, min(height, bottom) - y
        if w <= 0 or h <= 0:
            if sensitive:
                raise RuntimeError("Android has a protected field without valid bounds.")
            continue
        controls.append(
            Control(
                role=role,
                name="" if sensitive else name,
                id="" if sensitive else resource,
                x=x,
                y=y,
                w=w,
                h=h,
                focused=a.get("focused") == "true",
                editable=editable,
                sensitive=sensitive,
                enabled=a.get("enabled") == "true",
            )
        )
    return controls


def _image(png: bytes, expected: tuple[int, int]) -> Image.Image:
    try:
        with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
            if image.size != expected:
                raise RuntimeError("Android display size changed. Observe the screen again.")
            return image.convert("RGB")
    except (OSError, ValueError, Image.DecompressionBombError):
        raise RuntimeError("Invalid Android screenshot.") from None


def _launch(name: str) -> list[str]:
    args = ["shell", "am", "start", "-W", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER"]
    if name.casefold() == "calculator":
        return [*args, "--selector", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.APP_CALCULATOR"]
    if len(name) <= 255 and _PACKAGE.fullmatch(name):
        return [*args, "-p", name]
    raise ValueError("Use an Android package ID or calculator.")


def _editable(controls: list[Control]) -> bool:
    focused = [c for c in controls if c.focused]
    return len(focused) == 1 and focused[0].editable and focused[0].enabled and not focused[0].sensitive


def _command(action: Action, size: tuple[int, int], editable: bool) -> tuple[list[str], bytes | None]:
    """Build the same command for local preflight and for final dispatch."""
    kind = action.kind
    if kind == "open":
        return _launch(action.text), None
    if kind in ("home", "back"):
        return ["shell", "input", "keyevent", "KEYCODE_" + kind.upper()], None
    if kind == "type":
        if not editable:
            raise ValueError("Focus one enabled text field before typing.")
        if not re.fullmatch(r"[ -~]{1,40}", action.text) or "%s" in action.text:
            raise ValueError("Android accepts 1–40 printable ASCII characters without the literal %s sequence.")
        # adb joins shell argv with spaces. Supply text as data via stdin, never as shell source.
        args = ["shell", "-T", 'IFS= read -r text && exec input text "$text"']
        return args, action.text.encode("ascii") + b"\n"
    if kind not in ("tap", "double", "drag", "swipe"):
        raise ValueError("Unsupported Android action.")
    points = [(action.x, action.y)]
    if kind in ("drag", "swipe"):
        points.append((action.to_x, action.to_y))
    for x, y in points:
        if type(x) is not int or type(y) is not int or not (0 <= x < size[0] and 0 <= y < size[1]):
            raise ValueError("Android action lies outside the current screen.")
    args = ["shell", "input", {"swipe": "swipe", "drag": "draganddrop"}.get(kind, "tap")]
    args.extend(str(v) for point in points for v in point)
    if len(points) == 2:
        args.append("650" if kind == "drag" else "320")
    return args, None


def _touch_command(capabilities: bytes) -> str | None:
    """Only a direct touchscreen can produce a pause. Keep raw events on the phone."""
    paths = []
    for info in re.split(rb"(?m)^add device \d+: ", capabilities)[1:]:
        path = info.partition(b"\n")[0].strip()
        if re.fullmatch(rb"/dev/input/event[0-9]+", path) and all(
            field in info for field in (b"INPUT_PROP_DIRECT", b"ABS_MT_POSITION_X", b"ABS_MT_POSITION_Y", b"BTN_TOUCH")
        ):
            paths.append(path.decode("ascii"))
    if len(paths) != 1:
        return None
    # getevent verbosity mask 3 reports whether the requested event device opened.
    return (
        f"getevent -lv3 {paths[0]} | while read -r kind code value rest; do "
        'if [ "$kind" = add ]; then echo ready; '
        'elif [ "$kind $code $value" = "EV_KEY BTN_TOUCH DOWN" ]; then echo down; fi; done'
    )


async def _terminate(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()
    with suppress(TimeoutError, OSError):
        await asyncio.wait_for(proc.communicate(), 2)


class AndroidAdapter:
    def __init__(self, device_id: str, on_pause: Callable[[], None], on_stop: Callable[[], None]):
        self._requested = device_id
        self.before_input: Callable[[], None] = lambda: None
        self._on_pause = on_pause
        self._on_stop = on_stop
        self._serial = ""
        self._adb_path = ""
        self._state = "starting"
        self._target: tuple[_Window, bool] | None = None
        self._companion = None
        self._mirror: asyncio.subprocess.Process | None = None
        self._watch: asyncio.Task | None = None
        self._epoch = 0

    def set_state(self, state: str) -> None:
        self._state = state
        if state in ("paused", "stopped"):
            self._target = None
            self._epoch += 1
            if self._mirror and self._mirror.returncode is None:
                # Stop local viewing immediately. close() reaps it. Resume never restarts it.
                with suppress(ProcessLookupError):
                    self._mirror.kill()
        if self._companion:
            self._companion.set_state(state)

    def _pause(self) -> None:
        if self._state not in ("paused", "stopped"):
            self.set_state("paused")
            self._on_pause()

    def _stop(self) -> None:
        if self._state != "stopped":
            self.set_state("stopped")
            self._on_stop()

    def _check(self, epoch: int) -> None:
        if not self._serial or self._state in ("paused", "stopped") or epoch != self._epoch:
            raise RuntimeError("Android control interrupted.")

    async def _spawn(self, args: list[str], *, pipe_input: bool = False) -> asyncio.subprocess.Process:
        if not self._serial and args != ["devices"]:
            raise RuntimeError("No authorized Android device.")
        selection = ["-s", self._serial] if self._serial else []
        return await asyncio.create_subprocess_exec(
            self._adb_path,
            *selection,
            *args,
            stdin=asyncio.subprocess.PIPE if pipe_input else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            creationflags=_FLAGS,
        )

    async def _adb(self, args: list[str], *, data: bytes | None = None) -> bytes:
        # Never include argv, device output, serials or typing payloads in errors.
        try:
            async with asyncio.timeout(_TIMEOUT):
                proc = await self._spawn(args, pipe_input=data is not None)
                try:
                    output, _ = await proc.communicate(data)
                except BaseException:
                    await _terminate(proc)
                    raise
        except TimeoutError:
            raise RuntimeError("Android command timed out. Check the device before retrying.") from None
        except OSError:
            raise RuntimeError("Unable to communicate with adb.") from None
        if proc.returncode != 0:
            raise RuntimeError("Android command failed. Check the device connection and authorization.")
        return output

    async def _watch_touch(self, proc: asyncio.subprocess.Process) -> None:
        try:
            async for line in proc.stdout:
                if line.strip() == b"down":
                    self._pause()
        except (OSError, ValueError):
            pass
        finally:
            if self._watch is asyncio.current_task():
                self._stop()  # Never silently drop a live session's takeover control.
            await _terminate(proc)

    async def _start_touch(self) -> None:
        proc = None
        try:
            command = _touch_command(await self._adb(["shell", "getevent", "-lp"]))
            if command:
                proc = await self._spawn(["shell", command])
                if (await asyncio.wait_for(proc.stdout.readline(), 2)).strip() == b"ready":
                    self._watch = asyncio.create_task(self._watch_touch(proc))
                    await asyncio.sleep(0)  # Let the watcher take ownership before close can cancel it.
        except (RuntimeError, OSError, ValueError):
            pass  # Some Android builds restrict shell access to touchscreen events.
        finally:
            if proc and not self._watch:
                await _terminate(proc)

    async def start(self) -> dict:
        if self._serial:
            raise RuntimeError("Android adapter already started.")
        self._state = "starting"
        self._adb_path = _executable("adb")
        self._serial = _select_device(await self._adb(["devices"]), self._requested)
        try:
            if os.getenv("NIMWING_ANDROID_COMPANION") == "1":
                from .companion import Companion

                self._companion = Companion(self._adb, self._pause, self._stop)
                await self._companion.start()
            if os.getenv("NIMWING_ANDROID_MIRROR") == "1":
                self._mirror = await asyncio.create_subprocess_exec(
                    _executable("scrcpy"),
                    f"--serial={self._serial}",
                    "--no-control",
                    "--no-audio",
                    "--no-power-on",
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                    creationflags=_FLAGS,
                )
            await self._start_touch()
            return {
                "actions": list(_ACTIONS),
                "touch_pause": self._watch is not None,
                "companion": self._companion is not None,
                "mirror": self._mirror is not None and self._mirror.returncode is None,
            }
        except BaseException:
            await self.close()
            raise

    async def _current(self) -> _Window:
        return _window(await self._adb(["shell", _WINDOWS]))

    async def _hierarchy(self, window: _Window) -> list[Control]:
        return _controls(await self._adb(["exec-out", "uiautomator", "dump", "/dev/tty"]), window)

    async def capture(self) -> Frame:
        self._target = None
        epoch = self._epoch
        self._check(epoch)
        window = await self._current()

        def protected() -> Frame:
            return Frame(Image.new("RGB", window.size), [], window.app, window.rotation, protected=True)

        if window.protected:
            return protected()
        self._check(epoch)
        controls = await self._hierarchy(window)
        if any(c.sensitive for c in controls):
            return protected()
        self._check(epoch)
        image = _image(await self._adb(["exec-out", "screencap", "-p"]), window.size)
        self._check(epoch)
        if image.getbbox() is None:
            return protected()
        # XML and screenshots are separate operations. Never pair an earlier, safe
        # hierarchy with an image captured after a password field gained focus.
        after = await self._hierarchy(window)
        if any(c.sensitive for c in after):
            return protected()
        if controls != after:
            raise RuntimeError("Android controls changed during capture. Observe the screen again.")
        if await self._current() != window:
            raise RuntimeError("Android foreground window changed. Observe the screen again.")
        self._check(epoch)
        self._target = (window, _editable(controls))
        return Frame(image, controls, window.app, window.rotation)

    def validate(self, action: Action, frame: Frame) -> None:
        if frame.protected or any(c.sensitive for c in frame.controls):
            raise ValueError("Cannot control a protected Android screen.")
        _command(action, frame.image.size, _editable(frame.controls))

    async def send(self, action: Action) -> None:
        epoch = self._epoch
        self._check(epoch)
        target, self._target = self._target, None
        if not target:
            raise RuntimeError("Observe the Android screen before acting.")
        window, editable = target
        kind = action.kind
        args, data = _command(action, window.size, editable)
        if await self._current() != window:
            raise RuntimeError("Android foreground window changed. Observe the screen again.")
        for _ in range(2 if kind == "double" else 1):
            self._check(epoch)
            self.before_input()
            output = await self._adb(args, data=data)
            if kind == "open":
                if not re.search(rb"(?m)^Status:\s*ok\s*$", output) or b"Error:" in output:
                    raise RuntimeError("Cannot confirm Android application launch.")
            elif output.strip():
                raise RuntimeError("Cannot confirm Android input delivery.")

    async def close(self) -> None:
        self.set_state("stopped")
        watch, self._watch = self._watch, None
        if watch:
            watch.cancel()
            with suppress(asyncio.CancelledError):
                await watch
        if self._mirror:
            await _terminate(self._mirror)
            self._mirror = None
        if self._companion:
            await self._companion.close()
            self._companion = None
        self._serial = ""
