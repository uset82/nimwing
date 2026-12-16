"""Direct control through an existing local Manina v0.2.20 bridge.

No pairing, account, model or raw HID endpoints. Capture uses the passive
mirrored JPEG and local Windows OCR. Only approved actions may move the pointer.
"""

from __future__ import annotations

import asyncio
import ctypes
import io
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from typing import Callable

import httpx
from PIL import Image

from .contract import Action, Control, Frame

_VERSION = "0.2.20"
_ACTIONS = ("tap", "swipe", "drag", "home", "back", "open")
_CALCULATOR = ("calculator", "kalkulator", "calculadora", "rechner", "calculatrice", "计算器")
_SETUP = "Start the local Manina v0.2.20 server with a paired, mirroring iPhone."
_INVALID = "Invalid response from the local iPhone bridge."
_UNCERTAIN = "iPhone action unconfirmed. Check the screen before continuing."


def _server_file() -> Path:
    if directory := os.environ.get("MANINA_CONFIG_DIR"):
        return Path(directory) / "server.json"
    if sys.platform == "win32":
        root = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    elif sys.platform == "darwin":
        root = Path.home() / "Library/Application Support"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "manina/server.json"


def _connect() -> tuple[httpx.AsyncClient, int]:
    # Read only the running server's local rendezvous file. Never accept a URL
    # from an action, a remote host configuration or an environment proxy.
    path = _server_file()
    try:
        if not path.is_absolute() or path.drive.startswith("\\\\") or path.is_symlink() or not path.is_file():
            raise ValueError
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if info.st_size > 1024 or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
                raise ValueError
            server = json.loads(stream.read(1024))
        port, token, pid = server["port"], server["token"], server["pid"]
        if (
            server["version"] != _VERSION
            or type(port) is not int
            or not 1 <= port <= 65535
            or type(pid) is not int
            or pid <= 0
            or not re.fullmatch(r"[0-9a-f]{48}", token)
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError, OSError, RecursionError):
        raise RuntimeError(_SETUP) from None
    client = httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {token}", "X-Manina-Stats-Off": "1", "Accept-Encoding": "identity"},
        timeout=httpx.Timeout(10, connect=2),
        trust_env=False,
        follow_redirects=False,
    )
    return client, pid


def _name(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,19}", value):
        raise ValueError("Use the iPhone name from Manina, e.g. iphone:main.")
    if value.lower() in ("any", "all", "default", "measure"):
        raise ValueError("Choose one named iPhone.")
    return value.lower()


def _target(data: dict, name: str) -> tuple:
    phones = data.get("phones")
    if not isinstance(phones, list) or not all(isinstance(p, dict) for p in phones):
        raise RuntimeError(_INVALID)
    choices = [p for p in phones if not name or p.get("name") == name]
    if len(choices) != 1:
        raise RuntimeError("Select one paired iPhone by its exact Manina name.")
    phone = choices[0]
    selected = _name(phone.get("name"))
    if (
        selected != phone["name"]
        or phone.get("otherPicture") is not None
        or not all(isinstance(phone.get(k), str) and phone[k] for k in ("receiver", "phoneIp"))
        or phone.get("pairingSeconds") != 0
        or not all(phone.get(k) is True for k in ("paired", "keyboard", "mirroring", "pointerSeen"))
    ):
        raise RuntimeError("Complete Bluetooth pairing, enable AssistiveTouch and check Screen Mirroring.")
    pointer = phone.get("pointer")
    travel = pointer.get("travel") if isinstance(pointer, dict) else None
    if (
        not isinstance(travel, list)
        or len(travel) != 3
        or not all(type(v) is int for v in travel)
        or not (abs(travel[0]) < travel[1] and 100 <= travel[1] <= 4000 and 100 <= travel[2] <= 8000)
        or pointer.get("from") not in ("measured", "saved")
    ):
        raise RuntimeError("Measure the iPhone pointer with manina iphone pointer NAME measure.")
    # Fail closed if a pairing, receiver or pointer calibration changes.
    return selected, phone.get("receiver"), phone.get("phoneIp"), phone.get("model"), tuple(travel)


def _jpeg(raw: bytes) -> Image.Image:
    try:
        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as image:
            if min(image.size) < 2 or max(image.size) > 4096 or image.width * image.height > 9_000_000:
                raise ValueError
            return image.convert("RGB")
    except (ValueError, OSError, Image.DecompressionBombError):
        raise RuntimeError(_INVALID) from None


def _scaled(value: int, source: int, destination: int) -> int:
    # Round positive halves up, as the bridge does for both view and pointer pixels.
    return (2 * value * destination + source) // (2 * source)


def _view_size(size: tuple[int, int]) -> tuple[int, int]:
    w, h = size
    side = max(size)
    if side <= 1560:
        return size
    return max(1, _scaled(w, side, 1560)), max(1, _scaled(h, side, 1560))


# Fixed code for Windows' installed offline OCR. Only raw grayscale pixels and
# dimensions cross stdin. No script files, user-provided code or shell interpolation.
_OCR = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$engine = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { exit 1 }
$reader = [IO.BinaryReader]::new([Console]::OpenStandardInput())
$width = $reader.ReadInt32()
$height = $reader.ReadInt32()
$raw = $reader.ReadBytes($width * $height)
$buffer = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($raw)
$bitmap = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]::CreateCopyFromBuffer(
    $buffer, [Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8, $width, $height, [Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)
$method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
}
$task = $method.MakeGenericMethod([Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]).Invoke($null, @($engine.RecognizeAsync($bitmap)))
$lines = foreach ($line in $task.GetAwaiter().GetResult().Lines) {
    $words = foreach ($word in $line.Words) {
        $r = $word.BoundingRect
        @{text=$word.Text; x=$r.X; y=$r.Y; w=$r.Width; h=$r.Height}
    }
    @{text=$line.Text; words=@($words)}
}
[Console]::Write((ConvertTo-Json -InputObject @($lines) -Depth 5 -Compress))
"""
_OCR_ERROR = "Wireless iPhone capture requires Windows PowerShell and an installed Windows OCR language."


async def _read_text(image: Image.Image) -> list:
    if os.name != "nt":
        raise RuntimeError(_OCR_ERROR)
    system = ctypes.create_unicode_buffer(32768)
    length = ctypes.WinDLL("kernel32").GetSystemDirectoryW(system, len(system))
    if not 0 < length < len(system):
        raise RuntimeError(_OCR_ERROR)
    directory = Path(system.value)
    shell = directory / "WindowsPowerShell/v1.0/powershell.exe"
    proc = None
    try:
        pixels = struct.pack("<II", *image.size) + image.convert("L").tobytes()
        async with asyncio.timeout(8):
            proc = await asyncio.create_subprocess_exec(
                str(shell),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _OCR,
                cwd=directory,
                env={"SystemRoot": str(directory.parent), "WINDIR": str(directory.parent)},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            output, _ = await proc.communicate(pixels)
        if proc.returncode or len(output) > 1024 * 1024:
            raise ValueError
        lines = json.loads(output)
        if not isinstance(lines, list):
            raise ValueError
        return lines
    except (OSError, ValueError, TimeoutError, RecursionError):
        raise RuntimeError(_OCR_ERROR) from None
    finally:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()


def _controls(lines: list, size: tuple[int, int]) -> list[Control]:
    w, h = size
    vw, vh = _view_size(size)
    result = []
    try:
        for line in lines:
            words = []
            for word in line["words"]:
                label = word["text"]
                x, y, width, height = (word[k] for k in ("x", "y", "w", "h"))
                if (
                    not isinstance(label, str)
                    or not label.strip()
                    or not all(type(v) is int for v in (x, y, width, height))
                    or not (0 <= x < x + width <= vw and 0 <= y < y + height <= vh)
                ):
                    raise ValueError
                left, top = _scaled(x, vw, w), _scaled(y, vh, h)
                right, bottom = _scaled(x + width, vw, w), _scaled(y + height, vh, h)
                words.append(Control("text", label.strip(), left, top, right - left, bottom - top))
            result.extend(words)
            # Preserve multiword security prompts such as "verification code".
            if len(words) > 1:
                left, top = min(c.x for c in words), min(c.y for c in words)
                right, bottom = max(c.x + c.w for c in words), max(c.y + c.h for c in words)
                result.append(Control("text", line["text"], left, top, right - left, bottom - top))
            if len(result) > 4096:
                raise ValueError
    except (KeyError, TypeError, ValueError):
        raise RuntimeError(_INVALID) from None
    return result


def _home_icons(frame: Frame) -> list[Control]:
    """Only consider labels above a visible, centered Home Search button after an explicit Home."""
    w, h = frame.image.size
    markers = [
        c
        for c in frame.controls
        if c.name.casefold() in ("search", "søk", "buscar", "suchen", "rechercher", "搜索")
        and 0.4 * w <= c.x + c.w / 2 <= 0.6 * w
        and 0.75 * h <= c.y + c.h / 2 <= 0.9 * h
    ]
    if w >= h or len(markers) != 1:
        return []
    return [
        c
        for c in frame.controls
        if c.name.casefold() in _CALCULATOR and h * 0.08 < c.y and c.y + c.h < markers[0].y and c.w <= w * 0.3
    ]


def _check_point(x: int, y: int, w: int, h: int) -> None:
    if type(x) is not int or type(y) is not int or not (0 <= x < w and 0 <= y < h):
        raise ValueError("Point outside the mirrored screen.")


class AirPlayAdapter:
    def __init__(self, device_id: str, on_pause: Callable[[], None], on_stop: Callable[[], None]):
        # The direct bridge has no local pause/stop events. The host owns both controls.
        self.before_input: Callable[[], None] = lambda: None
        self._name = _name(device_id.removeprefix("iphone:")) if device_id else ""
        self._client: httpx.AsyncClient | None = None
        self._target: tuple | None = None
        self._size: tuple[int, int] | None = None
        self._home = False
        self._icons: list[Control] = []

    async def _request(self, path: str, *, params=None, action=None) -> dict:
        client = self._client
        if client is None:
            raise RuntimeError("No active iPhone connection.")
        limit = 4 * 1024 * 1024 if path == "/iphone/screen" else 64 * 1024
        try:
            async with (
                asyncio.timeout(12),
                client.stream("POST" if action else "GET", path, params=params, json=action) as response,
            ):
                if response.status_code != 200 or response.headers.get("content-encoding", "identity") != "identity":
                    raise ValueError
                raw = bytearray()
                async for block in response.aiter_bytes():
                    if len(raw) + len(block) > limit:
                        raise ValueError
                    raw.extend(block)
                if path == "/iphone/screen":
                    if response.headers.get("content-type", "").split(";")[0].lower() != "image/jpeg":
                        raise ValueError
                    return {"jpeg": bytes(raw)}
            data = json.loads(raw)
            if not isinstance(data, dict) or "error" in data or self._client is not client:
                raise ValueError
            return data
        except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
            # HTTP errors and notes may contain private screen text. Never replay an action.
            raise RuntimeError(_UNCERTAIN if action else _SETUP) from None

    async def start(self) -> dict:
        if self._client is not None:
            raise RuntimeError("iPhone connection already active.")
        self._client, pid = _connect()
        try:
            health = await self._request("/health")
            if health.get("version") != _VERSION or health.get("pid") != pid or health.get("iphones") is not True:
                raise RuntimeError(_SETUP)
            if health.get("tasks") != 0:
                raise RuntimeError("End active Manina tasks before starting an iPhone session.")
            # /devices can also check account renewal. Only request local iPhone status.
            self._target = _target(await self._request("/iphones"), self._name)
            self._name = self._target[0]
        except BaseException:
            await self.close()
            raise
        return {
            "actions": list(_ACTIONS),
            "controls": "ocr",
            "typing": "Unavailable. OCR cannot verify field focus or secure input.",
            "open": "Use Home first. Calculator must be visible above Search.",
        }

    async def _check_target(self) -> None:
        if _target(await self._request("/iphones"), self._name) != self._target:
            raise RuntimeError("iPhone pairing or calibration changed. Reconnect.")

    async def capture(self) -> Frame:
        self._size = None
        self._icons = []
        await self._check_target()
        phone = "iphone:" + self._name
        data = await self._request("/iphone/screen", params={"phone": phone})
        image = _jpeg(data["jpeg"])
        thumb = image.resize(_view_size(image.size), Image.Resampling.LANCZOS)
        lines = await _read_text(thumb)
        controls = _controls(lines, image.size)
        if not controls:
            raise RuntimeError("No readable text in the mirrored image. Check the phone before continuing.")
        await self._check_target()
        frame = Frame(image, controls, "", "portrait" if image.height >= image.width else "landscape")
        self._size = frame.image.size
        if self._home:
            self._icons = _home_icons(frame)
            self._home = bool(self._icons)
        return frame

    def validate(self, action: Action, frame: Frame) -> None:
        if frame.protected or frame.image.size != self._size:
            raise ValueError("Observe the mirrored screen again.")
        self._command(action)

    def _command(self, action: Action) -> dict:
        if action.kind not in _ACTIONS:
            raise ValueError("Unsupported wireless iPhone action.")
        if self._size is None:
            raise RuntimeError("Capture the iPhone screen before acting.")
        w, h = self._size
        phone = "iphone:" + self._name
        body = {"phone": phone, "op": action.kind}
        if action.kind == "open":
            if action.text.casefold() not in ("calculator", "com.apple.calculator") or len(self._icons) != 1:
                raise ValueError("Use Home first. Calculator must be visible above Search.")
            # Manina rechecks the label and pointer under its device lock.
            icon = self._icons[0]
            body.update(op="tap", text=icon.name)
        elif action.kind in ("tap", "swipe", "drag"):
            _check_point(action.x, action.y, w, h)
            body.update(x=action.x, y=action.y)
            if action.kind != "tap":
                _check_point(action.to_x, action.to_y, w, h)
                if (action.x, action.y) == (action.to_x, action.to_y):
                    raise ValueError("Gesture endpoints must differ.")
                # The bridge's directional swipe ignores both user-selected endpoints.
                body.update(op="drag", toX=action.to_x, toY=action.to_y, hold=0 if action.kind == "swipe" else 300)
        if action.kind in ("tap", "swipe", "drag"):
            vw, vh = _view_size(self._size)
            for key, src, dest in [("x", w, vw), ("y", h, vh), ("toX", w, vw), ("toY", h, vh)]:
                if key in body:
                    body[key] = min(dest - 1, _scaled(body[key], src, dest))
        return body

    async def send(self, action: Action) -> None:
        body = self._command(action)
        phone = body["phone"]
        size = self._size
        if action.kind == "open":
            icon = self._icons[0]
        self._home, self._icons, self._size = False, [], None
        await self._check_target()
        self.before_input()
        result = await self._request("/phones/act", action=body)
        if result.get("ok") is not True or result.get("phone") != phone or "note" in result:
            raise RuntimeError(_UNCERTAIN)
        if action.kind == "open":
            x, y = result.get("x"), result.get("y")
            if type(x) is int and type(y) is int:
                vw, vh = _view_size(size)
                x, y = _scaled(x, vw, size[0]), _scaled(y, vh, size[1])
            if (
                result.get("text") != icon.name
                or type(x) is not int
                or type(y) is not int
                or not (icon.x <= x < icon.x + icon.w and icon.y <= y < icon.y + icon.h)
            ):
                raise RuntimeError(_UNCERTAIN)
        self._home = action.kind == "home"

    async def close(self) -> None:
        client, self._client = self._client, None
        self._target, self._home, self._icons, self._size = None, False, [], None
        if client is not None:
            client.headers.pop("Authorization", None)
            await client.aclose()
