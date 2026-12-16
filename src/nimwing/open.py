"""Open a small set of Windows apps, or restore a single minimized window."""

from __future__ import annotations

import asyncio
import ctypes
from functools import partial
from pathlib import Path
import re
import subprocess

from .session import Desktop, app_name


def _resolve(app: str) -> tuple[tuple[str, ...], str | None]:
    # Arguments are never passed to the OS launcher. Its only input is a
    # constant selected here. Other names are only used to match windows.
    name = app_name(app).lower().removesuffix(".exe")
    if not re.fullmatch(r"[\w][\w. -]*", name):
        raise ValueError("Supply an app name only, without a path, URL or arguments.")
    if name in {"calculator", "calculatorapp", "calc"}:
        return ("CalculatorApp.exe", "Calculator.exe", "calc.exe"), "calc.exe"
    if name in {"notepad", "notisblokk", "bloc de notas"}:
        return ("Notepad.exe",), "notepad.exe"
    return (name + ".exe",), None


def _prepare_system_launch(exe: str):
    if exe not in ("notepad.exe", "calc.exe"):
        raise ValueError("Unsupported Windows launcher.")
    directory = ctypes.create_unicode_buffer(32768)
    size = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW(directory, len(directory))
    if not 0 < size < len(directory):
        raise RuntimeError("Windows system directory unavailable.")
    path = Path(directory.value) / exe
    if not path.is_file():
        raise RuntimeError(f"{exe} is unavailable. Open the app manually.")
    # The user owns this GUI app after launch. Never close it on disconnect.
    return partial(
        subprocess.Popen,
        [str(path)],
        cwd=directory.value,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def _launch(exe: str):
    _prepare_system_launch(exe)()


async def open_app(desktop: Desktop, app: str, *, bring_to_front: bool = False) -> dict:
    candidates, launcher = _resolve(app)

    async def visible():
        apps = {x.lower(): x for x in await desktop.apps()}
        return next((apps[x.lower()] for x in candidates if x.lower() in apps), None)

    async with desktop._serial() as epoch:

        def check():
            if desktop.epoch != epoch:
                raise RuntimeError("Open request stopped.")

        async def open_or_restore():
            intent = "Open or restore" if launcher else "Restore"
            await desktop._prompt(
                f"{intent} {candidates[0]}?",
                "This can bring a window to the front and reveal previous documents. "
                "It does not grant permission to read or control the app.",
                intent,
            )
            check()
            for candidate in candidates:
                state = (await desktop._utility("--restore", candidate))["state"]
                check()
                if state != "missing":
                    break
            if state == "missing":
                if not launcher:
                    raise RuntimeError("No window to restore. Start this app on the current desktop, then connect.")
                _launch(launcher)
                state = "launched"
            elif state == "restoring":
                state = "restored"
            elif state != "visible":
                raise RuntimeError("Unexpected response from the window helper.")
            deadline = asyncio.get_running_loop().time() + 10
            while True:
                name = await visible()
                check()
                if name:
                    return name, state
                if asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError(
                        "No visible window appeared within ten seconds. Check the taskbar before retrying."
                    )
                await asyncio.sleep(0.25)

        if desktop.simulated or desktop.proc or desktop.session:
            raise RuntimeError("Stop any current session before opening an app on the real desktop.")
        name = await visible()
        check()
        state = "visible"
        if name and not bring_to_front:
            return dict(ok=True, app=name, state=state, connected=False)
        desktop.owner.take()
        try:
            if not name:
                name, state = await open_or_restore()
            result = dict(ok=True, app=name, state=state, connected=False)
            if bring_to_front:
                target = await desktop._utility("--front-target", name)
                check()
                hwnd, pid, start = (target.get(k) for k in ("hwnd", "pid", "start_time"))
                if any(type(value) is not int or value <= 0 for value in (hwnd, pid, start)):
                    raise RuntimeError("Could not verify the app window. Leave one window visible and retry.")
                await desktop._prompt(
                    f"Bring {name} to the front?",
                    f"This reveals the window of process {pid} and shifts keyboard focus to it. "
                    "Your IDE still needs separate permission to read or control it.",
                    "Bring to front",
                    front=(name, hwnd, pid, start),
                )
                check()
                result.update(foreground=True, pid=pid)
            return result
        finally:
            desktop.owner.release()
