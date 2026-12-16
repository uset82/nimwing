"""Nimwing sessions. A single foreground owner per Windows login, no network listener."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import ctypes
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

from freefall.elements import ElementTable, parse_table
from .actions import prepare

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FRAME_LIMIT = 24 * 1024 * 1024


def app_name(app: str) -> str:
    app = app.strip()
    if (
        not app
        or not app.isprintable()
        or len(app) > 255
        or app.startswith(("-", "."))
        or any(c in app for c in '<>:"/\\|?*')
    ):
        raise ValueError("Use an application's executable name, e.g. notepad.exe.")
    return app


def worker_path() -> Path:
    names = ("nimwing-worker.exe", "skydive-worker.exe") if os.name == "nt" else ("nimwing-worker", "skydive-worker")
    exe_dir = Path(sys.executable).resolve().parent
    prefix = Path(sys.prefix).resolve()
    # Search installed locations (venv Scripts/, MSI runtime/python -> ../../bin, prefix root) before checkout targets.
    search_dirs = [
        exe_dir,
        exe_dir.parent / "bin",
        prefix / "bin",
        prefix / "Scripts",
        prefix.parent / "bin",
    ]
    if len(exe_dir.parents) > 1:
        search_dirs.append(exe_dir.parents[1] / "bin")
    if len(prefix.parents) > 1:
        search_dirs.append(prefix.parents[1] / "bin")
    source = Path(__file__).resolve().parents[2]
    search_dirs.extend([source / "clients/target/release", source / "clients/target/debug"])
    for exe in names:
        for folder in search_dirs:
            candidate = folder / exe
            if candidate.is_file():
                return candidate
    raise RuntimeError("Nimwing's native worker is missing. Run the Windows installer again.")


def fixture_path() -> Path:
    worker = worker_path()
    for name in ("nimwing-fixture.exe", "freefall-fixture.exe"):
        candidate = worker.with_name(name)
        if candidate.is_file():
            return candidate
    raise RuntimeError("The Nimwing test window is missing. Run the Windows installer again.")


class Ownership:
    """A named kernel object expires even if the owner crashes. No PID files to clean up."""

    def __init__(self):
        self.handle = None

    def take(self):
        if os.name != "nt":
            raise RuntimeError("Nimwing requires Windows.")
        from ctypes import wintypes

        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.CreateMutexW.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        ctypes.set_last_error(0)
        handle = self.kernel.CreateMutexW(None, False, r"Local\Nimwing.Windows.Active.v1")
        err = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(err)
        if err == 183:
            self.kernel.CloseHandle(handle)
            raise RuntimeError("Another Nimwing session is active. Stop it in that IDE or press Esc twice.")
        self.handle = handle

    def release(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


async def _terminate(proc):
    if proc and proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()


class Desktop:
    """Routes one client's requests over private pipes to one bound app instance."""

    def __init__(self, *, from_ide=False, simulated=False):
        self.from_ide = from_ide
        self.simulated = simulated
        self.owner = Ownership()
        self.lock = asyncio.Lock()
        self.proc = None
        self.dialog = None
        self.watch = None
        self.session = {}
        self.table: ElementTable | None = None
        self.observation = ""
        self.epoch = 0
        self.reason = ""
        self.screen = None
        self.closing = asyncio.Lock()

    def _clear(self):
        self.proc = None
        self.session = {}
        self.observation = ""
        self.table = None
        self.owner.release()

    async def _watch_exit(self, proc):
        await proc.wait()
        if self.proc is proc:
            self.epoch += 1
            self.reason = "Session ended. The app may have closed, timed out, or received Esc twice."
            self._clear()
            await _terminate(self.dialog)

    @asynccontextmanager
    async def _serial(self):
        epoch = self.epoch
        async with self.lock:
            if epoch != self.epoch:
                raise RuntimeError("Session stopped while the request was queued.")
            yield epoch

    async def _prompt(
        self, title: str, body: str, accept: str, action: str = "", *, front: tuple[str, int, int, int] | None = None
    ):
        epoch = self.epoch
        data = json.dumps(dict(title=title, body=body, accept=accept, action=action, front=front)).encode() + b"\n"
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-I",
            "-m",
            "nimwing.prompt",
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=_FLAGS,
        )
        self.dialog = proc
        try:
            if self.epoch != epoch:
                raise RuntimeError("Session stopped.")
            out, _ = await asyncio.wait_for(proc.communicate(data), timeout=55 if front else 50)
            if self.epoch != epoch:
                raise RuntimeError("Session stopped.")
            if front and out.startswith(b"front-error:"):
                raise RuntimeError(out.split(b":", 1)[1].decode("utf-8", "replace").strip())
            if proc.returncode or out.strip() != (b"foreground" if front else b"yes"):
                raise RuntimeError("The user did not approve this request.")
        finally:
            self.dialog = None
            await _terminate(proc)

    async def _utility(self, *args: str) -> dict:
        proc = await asyncio.create_subprocess_exec(
            str(worker_path()),
            *args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=_FLAGS,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 10)
            result = json.loads(out)
            if not result.get("ok"):
                raise RuntimeError(result.get("error", "Windows could not complete this request."))
            return result
        finally:
            await _terminate(proc)

    async def apps(self) -> list[str]:
        if getattr(self.screen, "mobile", False):
            return self.screen.apps()
        if self.screen and self.screen.state in ("paused", "stopped"):
            raise RuntimeError("Resume locally or stop before listing apps.")
        if self.simulated:
            return ["Fixture.exe"]
        return (await self._utility("--apps"))["apps"]

    async def status(self) -> dict:
        if self.screen:
            return self.screen.status()
        return {
            "connected": bool(self.session and self.proc and self.proc.returncode is None),
            "simulated": self.simulated,
            "reason": self.reason,
            **self.session,
        }

    async def _request(self, request=None) -> dict:
        epoch = self.epoch
        proc = self.proc
        if proc is None or proc.returncode is not None or (request and not self.session):
            raise RuntimeError("No active session. Connect to a visible app first.")
        try:
            async with asyncio.timeout(20):
                if request:
                    proc.stdin.write(json.dumps(request, ensure_ascii=False).encode() + b"\n")
                    await proc.stdin.drain()
                packet = await proc.stdout.readline()
                if not packet:
                    raise RuntimeError("Nimwing stopped. Reconnect to a visible app.")
                response = json.loads(packet)
                if self.proc is not proc or epoch != self.epoch:
                    raise RuntimeError("Session stopped.")
        except BaseException:
            await self.stop()
            raise
        if not response.get("ok"):
            problem = str(response.get("error", "Windows could not complete this request."))
            if "stale" in problem:
                problem += " Observe the app again."
            raise RuntimeError(problem)
        return response

    async def connect_phone(self, device, transport, device_id, mode, task, client) -> dict:
        from .mobile.routing import resolve
        from .mobile.session import PhoneSession

        route = resolve(device, transport, device_id)
        if route == "usb" and not device_id:
            # A phone identifier may be kept local instead of pasting it into an IDE chat.
            device_id = os.environ.get("NIMWING_IOS_UDID", "")
            if not device_id:
                raise ValueError("Choose a physical iPhone with NIMWING_IOS_UDID or device_id.")
            resolve(device, route, device_id)
        if self.simulated or mode not in ("dry-run", "drive"):
            raise ValueError("Use dry-run or drive for a phone.")
        if not task.strip() or len(task) > 90 or not task.isprintable():
            raise ValueError("Describe the requested phone task in 1–90 printable characters.")
        async with self._serial() as epoch:
            if self.proc or self.screen or self.closing.locked():
                raise RuntimeError("Stop the current session before switching devices.")
            self.owner.take()
            try:
                self.reason = ""
                phone = PhoneSession(self, device, route, device_id, mode, task, client)
                self.screen = phone
                self.session = {"scope": "phone", "device": device, "mode": mode}
                result = await phone.start()
                if self.epoch != epoch or self.screen is not phone:
                    raise RuntimeError("Session stopped.")
                return result
            except BaseException:
                await self.stop()
                raise

    async def open_phone_app(self, app: str) -> dict:
        phone = self.screen
        generation = getattr(phone, "generation", None)
        async with self._serial():
            if phone is not self.screen or not getattr(phone, "mobile", False):
                raise RuntimeError("Phone session ended.")
            phone._alive(generation)
            view = await phone.observe(None, False, 0)
            return await phone.act(view["observation"], f"open {app}", None, False)

    async def connect_screen(self, mode: str, task: str, client: str) -> dict:
        from .screen import Screen

        if mode not in ("dry-run", "drive") or self.simulated:
            raise ValueError("Desktop sessions require dry-run or drive on a real Windows desktop.")
        if not task.strip() or len(task) > 90 or not task.isprintable():
            raise ValueError("Describe the task in 1–90 printable characters.")
        async with self._serial() as epoch:
            if self.proc or self.screen or self.closing.locked():
                raise RuntimeError("Stop the active session before switching scope.")
            self.owner.take()
            try:
                self.reason = ""
                self.screen = Screen(self, mode, task, client)
                self.session = {"scope": "desktop", "mode": mode}
                status = await self.screen.start()
                if self.epoch != epoch or not self.screen:
                    raise RuntimeError("Desktop session stopped.")
                return status
            except BaseException:
                await self.stop()
                raise

    async def connect(self, app: str, mode: str = "dry-run", *, single_window: bool = False) -> dict:
        async with self._serial() as epoch:
            if self.proc or self.screen or self.closing.locked():
                raise RuntimeError("Stop the current session before connecting again.")
            app = app_name(app)
            if mode not in ("dry-run", "background"):
                raise ValueError("Choose dry-run or background.")
            if not self.simulated:
                self.owner.take()
            try:
                self.reason = ""
                args = ["--private", app, "--mode", mode]
                if single_window:
                    args.append("--single-window")
                if self.simulated:
                    args.append("--fake")
                self.proc = await asyncio.create_subprocess_exec(
                    str(worker_path()),
                    *args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=_FLAGS,
                    limit=_FRAME_LIMIT,
                )
                if self.epoch != epoch:
                    raise RuntimeError("Session stopped.")
                proc = self.proc
                self.watch = asyncio.create_task(self._watch_exit(proc))
                ready = await self._request()
                if ready["mode"] != mode:
                    raise RuntimeError("Windows worker reported a different input mode.")
                count = ready["windows_at_connect"]
                if single_window and count != 1:
                    raise RuntimeError("Keep only one window of this app visible and reconnect.")
                if self.from_ide and not self.simulated:
                    intent = "read controls and preview actions in" if mode == "dry-run" else "read and control"
                    scope = (
                        "Keep only this window visible. Switching tabs can change the document."
                        if single_window
                        else "All visible windows of this process are in scope."
                    )
                    await self._prompt(
                        f"Allow your IDE to {intent} {app}?",
                        f"Nimwing will share this app's controls and, on request, window images with your IDE. "
                        f"Your IDE may send them to its AI provider. Process {ready['pid']} has {count} visible "
                        f"window(s). {scope} Press Esc twice to stop. The session ends after five idle minutes.",
                        "Allow preview" if mode == "dry-run" else "Allow control",
                    )
                if self.proc is not proc or self.epoch != epoch:
                    raise RuntimeError("Session stopped.")
                self.session = dict(
                    app=app, mode=mode, pid=ready["pid"], windows_at_connect=count, single_window=single_window
                )
                return await self.status()
            except BaseException:
                await self.stop()
                raise

    async def _observe(self, image: bool) -> dict:
        self.observation = ""
        raw = await self._request(dict(op="observe", image=image))
        t = parse_table(
            dict(
                frame=[raw["width"], raw["height"]],
                frame_seq=raw["seq"],
                table=raw["table"],
                elements=raw["elements"],
                truncated=raw.get("truncated", False),
            )
        )
        self.table = t
        self.observation = secrets.token_hex(8)
        result = dict(
            **self.session,
            width=t.width,
            height=t.height,
            observation=self.observation,
            elements=[dict(n=n, **el) for n, el in t.elements.items()],
            truncated=t.truncated,
        )
        if image:
            result["jpeg"] = raw["jpeg"]
        return result

    async def observe(self, image: bool = False, *, display=None, wait_for_change_ms=0) -> dict:
        generation = self.screen.generation if self.screen else None
        async with self._serial():
            if self.screen:
                self.screen._alive(generation)
                return await self.screen.observe(display, image, wait_for_change_ms)
            if display is not None or wait_for_change_ms:
                raise ValueError("Display selection and change detection require desktop scope.")
            return await self._observe(image)

    async def _act(self, observation: str, text: str) -> dict:
        if not observation or self.observation != observation or self.table is None:
            raise ValueError("Observation expired or already used. Observe the app again.")
        table = self.table
        self.observation = ""
        proc = self.proc
        epoch = self.epoch
        action = await prepare(text, table)
        if epoch != self.epoch or self.proc is not proc or not self.session:
            raise RuntimeError("Session stopped.")
        preview = self.session.get("mode") == "dry-run" or action.line.startswith("show #")
        review = action.verdict.action == "confirm"
        if review and not preview and not self.simulated:
            await self._prompt(
                f"Allow this action in {self.session['app']}?", action.verdict.reason, "Allow once", action.description
            )
        if not proc or self.proc is not proc or epoch != self.epoch:
            raise RuntimeError("Session stopped.")
        report = await self._request(dict(op="act", seq=table.frame_seq, table=table.table, line=action.line))
        result = "Preview only" if preview else "Sent"
        if report.get("via") == "highlight":
            result = "Highlighted"
        elif report.get("via") == "highlight-preview":
            result = "Covered control highlighted in a temporary local window preview"
        if review and preview:
            result += " (approval required in Background)"
        return dict(
            ok=True,
            message=f"{result} · {action.description}",
            preview=preview,
            via=report.get("via"),
            simulated=self.simulated,
        )

    async def act(self, observation: str, command: str, *, operation_id=None, defer=False) -> dict:
        generation = self.screen.generation if self.screen else None
        async with self._serial():
            if self.screen:
                self.screen._alive(generation)
                return await self.screen.act(observation, command, operation_id, defer)
            if operation_id or defer:
                raise ValueError("Deferred actions and operation IDs require desktop scope.")
            return await self._act(observation, command)

    async def command(self, text: str) -> dict:
        """The command bar acts on the controls it last displayed."""
        if text.strip().lower() in {"stop", "disconnect"}:
            return await self.stop()
        async with self._serial():
            if text.strip().lower() in {"show controls", "refresh", "observe"}:
                view = await self._observe(False)
                return {"ok": True, "message": f"{len(view['elements'])} controls"}
            if not self.observation:
                if self.table is not None:
                    raise ValueError("Refresh controls before sending another action.")
                await self._observe(False)
            return await self._act(self.observation, text)

    async def stop(self) -> dict:
        """Bypass the action queue so a stop can interrupt an approval or stuck app."""
        async with self.closing:
            if getattr(self.screen, "mobile", False):
                # Keep ownership until the phone has really detached, even if MCP cancels this request.
                self.screen.stop()
                shutdown = asyncio.create_task(self._shutdown())
                try:
                    return await asyncio.shield(shutdown)
                except asyncio.CancelledError:
                    await asyncio.shield(shutdown)
                    raise
            return await self._shutdown()

    async def _shutdown(self):
        self.epoch += 1
        if self.screen:
            screen, self.screen = self.screen, None
            try:
                await screen.close()
            finally:
                await _terminate(self.dialog)
                self._clear()
            return {"ok": True, "connected": False, "message": "Stopped"}
        proc = self.proc
        self.session = {}
        self.observation = ""
        await _terminate(self.dialog)
        if proc and proc.returncode is None:
            try:
                proc.stdin.close()
                await asyncio.wait_for(proc.wait(), timeout=0.8)
            except (TimeoutError, OSError):
                await _terminate(proc)
        if self.proc is proc:
            self._clear()
        self.reason = ""
        return {"ok": True, "connected": False, "message": "Stopped"}
