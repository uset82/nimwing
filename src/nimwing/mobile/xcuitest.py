"""A private Appium session on Windows, using a preinstalled signed WDA over RemoteXPC."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, replace

import httpx
from PIL import Image

from .contract import Action, Control, Frame

_ACTIONS = ("tap", "double", "swipe", "drag", "type", "home", "open")
_FIELDS = {"TextField", "TextView", "SearchField"}
_ELEMENT = "element-6066-11e4-a52e-4f735466cecf"
_SETUP = "Check local Appium XCUITest, the USB device, signed WDA and the running RemoteXPC tunnel."
_INVALID = "Could not verify the iPhone screen. Observe again."
_UNCERTAIN = "Unconfirmed iPhone action. Check the phone before continuing."


def _bundle(value: str) -> str:
    if not isinstance(value, str) or len(value) > 255 or not re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", value):
        raise ValueError("Expected an iOS bundle identifier.")
    return value


def _token(value: str) -> str:
    # Only opaque IDs issued by our session may be used as URL path components.
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", value):
        raise RuntimeError(_INVALID)
    return value


def _configuration(udid: str) -> tuple[str, dict]:
    if not re.fullmatch(r"[a-fA-F0-9]{8}-[a-fA-F0-9]{16}|[a-fA-F0-9]{40}", udid):
        raise ValueError("Specify the paired iPhone's physical UDID.")
    version = os.getenv("NIMWING_IOS_VERSION", "")
    if not re.fullmatch(r"[1-9][0-9](?:\.[0-9]{1,3}){0,2}", version) or int(version[:2]) < 18:
        raise ValueError("Set NIMWING_IOS_VERSION to the phone's iOS version (18 or later).")
    port = os.getenv("NIMWING_APPIUM_PORT", "4723")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", port) or int(port) > 65535:
        raise ValueError("Invalid NIMWING_APPIUM_PORT.")
    runner = _bundle(os.getenv("NIMWING_WDA_BUNDLE_ID", "com.facebook.WebDriverAgentRunner.xctrunner"))
    return f"http://127.0.0.1:{port}", {
        "platformName": "iOS",
        "appium:automationName": "XCUITest",
        "appium:udid": udid,
        "appium:platformVersion": version,
        "appium:usePreinstalledWDA": True,
        "appium:updatedWDABundleId": runner,
        "appium:updatedWDABundleIdSuffix": "",
        "appium:autoLaunch": False,
        "appium:noReset": True,
        "appium:shouldTerminateApp": False,
        "appium:disableAutomaticScreenshots": True,
        "appium:skipLogCapture": True,
        "appium:screenshotQuality": 0,  # lossless PNG
        "appium:wdaLaunchTimeout": 45000,
        "appium:newCommandTimeout": 330,  # beyond the host's five-minute idle deadline
    }


@dataclass(frozen=True)
class _Window:
    app: str
    pid: int
    w: int
    h: int

    def point(self, size: tuple[int, int], x: int, y: int) -> tuple[int, int]:
        width, height = size
        if type(x) is not int or type(y) is not int or not (0 <= x < width and 0 <= y < height):
            raise ValueError("Point outside the iPhone screen.")
        return x * self.w // width, y * self.h // height

    def pixels(self, control: Control, size: tuple[int, int]) -> Control:
        # Round the two edges independently, keeping clipped rectangles inside the screenshot.
        width, height = size
        x, y = round(control.x * width / self.w), round(control.y * height / self.h)
        right, bottom = (
            round((control.x + control.w) * width / self.w),
            round((control.y + control.h) * height / self.h),
        )
        return replace(control, x=x, y=y, w=right - x, h=bottom - y)


def _screenshot(encoded: str, window: _Window) -> Image.Image:
    raw = base64.b64decode(encoded, validate=True)
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
        width, height = image.size
        if (
            width < window.w
            or height < window.h
            or width * height > 16_000_000
            or abs(width * window.h - height * window.w) > max(window.w, window.h)
        ):
            raise ValueError
        return image.convert("RGB")


def _controls(source: str, window: _Window) -> list[Control] | None:
    """Return visible controls in XCTest points. None means a protected screen."""
    if not isinstance(source, str) or "<!" in source or "\x00" in source:
        raise ValueError
    root = ET.fromstring(source)
    controls = []
    app_found = False
    for index, node in enumerate(root.iter()):
        if index >= 20000:
            raise ValueError
        role = node.get("type", node.tag).removeprefix("XCUIElementType")
        if role == "Application":
            if node.get("bundleId", window.app) != window.app:
                raise ValueError
            app_found = True
            continue
        if node.get("visible") == "false":
            continue
        if role == "SecureTextField" or node.tag == "XCUIElementTypeSecureTextField":
            return None
        if role in ("AppiumAUT", "Window", "Keyboard"):
            continue
        editable = role in _FIELDS
        identifier = node.get("name") or ""
        label = node.get("label") or identifier or node.get("placeholderValue") or ""
        if not editable:
            label = label or node.get("value", "")
        if not label and not editable and role in ("Other", "StaticText", "Image"):
            continue
        x, y, w, h = (int(node.attrib[k]) for k in ("x", "y", "width", "height"))
        right, bottom = min(window.w, x + w), min(window.h, y + h)
        x, y = max(x, 0), max(y, 0)
        if right > x and bottom > y:
            controls.append(
                Control(
                    role,
                    label,
                    x,
                    y,
                    right - x,
                    bottom - y,
                    id=identifier,
                    enabled=node.get("enabled") == "true",
                    editable=editable,
                )
            )
    if not app_found:
        raise ValueError
    return controls


def _gesture(start: tuple[int, int], end: tuple[int, int], drag: bool) -> dict:
    if start == end:
        raise ValueError("Gesture endpoints must differ in iPhone points.")
    steps = [
        {"type": "pointerMove", "origin": "viewport", "duration": 0, "x": start[0], "y": start[1]},
        {"type": "pointerDown", "button": 0},
        {"type": "pause", "duration": 550 if drag else 20},
        {"type": "pointerMove", "origin": "viewport", "duration": 400 if drag else 220, "x": end[0], "y": end[1]},
        {"type": "pointerUp", "button": 0},
    ]
    return {"actions": [{"type": "pointer", "id": "finger", "parameters": {"pointerType": "touch"}, "actions": steps}]}


def _mobile_body(command: str, **args) -> dict:
    return {"script": "mobile: " + command, "args": [args]}


@dataclass(frozen=True)
class _Observation:
    window: _Window
    size: tuple[int, int]
    focus: str | None

    def command(self, action: Action) -> tuple[str, dict]:
        if action.kind not in _ACTIONS:
            raise ValueError("Unsupported iPhone action.")
        if action.kind == "type":
            if not self.focus or not 0 < len(action.text) <= 40 or not action.text.isprintable():
                raise ValueError("Typing requires a focused field and up to 40 printable characters.")
            return f"/element/{self.focus}/value", {"text": action.text}
        if action.kind == "open":
            target = "com.apple.calculator" if action.text == "calculator" else _bundle(action.text)
            return "/execute/sync", _mobile_body("launchApp", bundleId=target)
        if action.kind == "home":
            return "/execute/sync", _mobile_body("pressButton", name="home")
        start = self.window.point(self.size, action.x, action.y)
        if action.kind in ("swipe", "drag"):
            end = self.window.point(self.size, action.to_x, action.to_y)
            return "/actions", _gesture(start, end, action.kind == "drag")
        return "/execute/sync", _mobile_body("tap" if action.kind == "tap" else "doubleTap", x=start[0], y=start[1])


class XCUITestAdapter:
    def __init__(self, device_id: str, on_pause: Callable[[], None], on_stop: Callable[[], None]):
        # WDA has no physical takeover events. The host supplies Pause and Stop.
        self.before_input: Callable[[], None] = lambda: None
        self._udid = device_id
        self._transport: httpx.AsyncHTTPTransport | None = None
        self._base = ""
        self._session = ""
        self._observed: _Observation | None = None

    async def _request(self, method: str, path: str, data=None, *, timeout=10):
        transport = self._transport
        if transport is None:
            raise RuntimeError("No active iPhone connection.")
        limit = {"/source": 4 << 20, "/screenshot": 24 << 20}.get(path, 128 << 10)
        # Direct transport avoids client-level session URL logging, redirects, proxies and replay.
        request = httpx.Request(
            method, self._base + self._session + path, headers={"Accept-Encoding": "identity"}, json=data
        )
        try:
            async with asyncio.timeout(timeout):
                response = await transport.handle_async_request(request)
                try:
                    if response.headers.get("content-encoding", "identity") != "identity":
                        raise ValueError
                    raw = bytearray()
                    async for chunk in response.aiter_raw():
                        if len(raw) + len(chunk) > limit:
                            raise ValueError
                        raw.extend(chunk)
                finally:
                    await response.aclose()
            packet = json.loads(raw)
            value = packet["value"]
            if path == "/element/active" and response.status_code == 404 and value.get("error") == "no such element":
                return None
            if (
                not response.is_success
                or packet.get("status", 0) != 0
                or (isinstance(value, dict) and "error" in value)
                or self._transport is not transport
            ):
                raise ValueError
            return value
        except (
            httpx.HTTPError,
            OSError,
            TimeoutError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
        ):
            # Never include Appium errors, URLs or request data in a host response.
            raise RuntimeError("Local Appium request failed.") from None

    async def _mobile(self, command: str, **args):
        return await self._request("POST", "/execute/sync", _mobile_body(command, **args))

    async def start(self) -> dict:
        if self._transport is not None:
            raise RuntimeError("iPhone session already active.")
        self._base, caps = _configuration(self._udid)
        self._transport = httpx.AsyncHTTPTransport(trust_env=False, retries=0)
        try:
            result = await self._request("POST", "/session", {"capabilities": {"alwaysMatch": caps}}, timeout=75)
            self._session = "/session/" + _token(result["sessionId"])
            actual = result["capabilities"]
            if (
                actual.get("appium:udid", actual.get("udid")) != self._udid
                or actual.get("platformName", "").lower() != "ios"
            ):
                raise ValueError
        except asyncio.CancelledError:
            await self.close()
            raise
        except Exception:
            await self.close()
            raise RuntimeError(_SETUP) from None
        return {"actions": list(_ACTIONS), "controls": "XCUITest", "open": "Use calculator or an installed bundle ID."}

    async def _window(self) -> _Window | None:
        if await self._mobile("isLocked") is not False:
            return None
        rect = await self._request("GET", "/window/rect")
        app = await self._mobile("activeAppInfo")
        try:
            w, h, pid = rect["width"], rect["height"], app["pid"]
            if (
                rect["x"] != 0
                or rect["y"] != 0
                or not all(type(v) is int and 0 < v <= 8192 for v in (w, h))
                or type(pid) is not int
                or pid <= 0
            ):
                raise ValueError
            return _Window(_bundle(app["bundleId"]), pid, w, h)
        except (KeyError, TypeError, ValueError):
            raise RuntimeError(_INVALID) from None

    async def _active(self) -> str | None:
        active = await self._request("GET", "/element/active")
        return None if active is None else _token(active.get(_ELEMENT) if isinstance(active, dict) else None)

    async def _hierarchy(self, window: _Window) -> tuple[list[Control] | None, str | None]:
        controls = _controls(await self._request("GET", "/source"), window)
        if controls is None or not any(c.editable for c in controls):
            return controls, None
        # iOS XML lacks keyboard focus. Identify the W3C active element by both type and rectangle.
        element = await self._active()
        if not element:
            return controls, None
        role = (await self._request("GET", f"/element/{element}/name")).removeprefix("XCUIElementType")
        if role == "SecureTextField":
            return None, None
        rect = await self._request("GET", f"/element/{element}/rect")
        bounds = tuple(rect[k] for k in ("x", "y", "width", "height"))
        matches = [
            i
            for i, c in enumerate(controls)
            if c.editable and c.enabled and c.role == role and (c.x, c.y, c.w, c.h) == bounds
        ]
        if len(matches) != 1:
            return controls, None
        i = matches[0]
        controls[i] = replace(controls[i], focused=True)
        return controls, element

    async def capture(self) -> Frame:
        self._observed = None
        protected = Frame(Image.new("RGB", (1, 1)), [], "", protected=True)
        window = await self._window()
        if window is None:
            return protected
        try:
            controls, focus = await self._hierarchy(window)
            if controls is None:
                return protected
            image = _screenshot(await self._request("GET", "/screenshot"), window)
            after, current_focus = await self._hierarchy(window)
            if after is None:
                return protected
            if after != controls or current_focus != focus or await self._window() != window:
                raise ValueError
            controls = [window.pixels(c, image.size) for c in controls]
        except (ET.ParseError, ValueError, KeyError, TypeError, AttributeError, OSError, Image.DecompressionBombError):
            raise RuntimeError(_INVALID) from None
        self._observed = _Observation(window, image.size, focus)
        return Frame(image, controls, window.app, "portrait" if window.h >= window.w else "landscape")

    def validate(self, action: Action, frame: Frame) -> None:
        observed = self._observed
        if not observed or frame.protected or frame.app != observed.window.app or frame.image.size != observed.size:
            raise ValueError(_INVALID)
        if action.kind == "type":
            focus = [c for c in frame.controls if c.focused]
            if len(focus) != 1 or not focus[0].editable or not focus[0].enabled or focus[0].sensitive:
                raise ValueError("Typing requires a verified focused field.")
        observed.command(action)

    async def send(self, action: Action) -> None:
        observed, self._observed = self._observed, None
        if observed is None:
            raise RuntimeError("Capture the iPhone screen before acting.")
        path, body = observed.command(action)
        if await self._window() != observed.window:
            raise RuntimeError(_INVALID)
        if action.kind == "type" and await self._active() != observed.focus:
            raise RuntimeError(_INVALID)
        self.before_input()
        try:
            result = await self._request("POST", path, body)
            if result is not None and result is not True:
                raise RuntimeError
            if (
                action.kind == "open"
                and (await self._mobile("activeAppInfo")).get("bundleId") != body["args"][0]["bundleId"]
            ):
                raise RuntimeError
        except Exception:
            raise RuntimeError(_UNCERTAIN) from None

    async def close(self) -> None:
        self._observed = None
        transport = self._transport
        if transport is None:
            return
        try:
            if self._session:
                await self._request("DELETE", "", timeout=3)
        finally:
            self._transport = None
            self._session = ""
            await transport.aclose()
