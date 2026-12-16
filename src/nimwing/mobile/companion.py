"""Optional, session-scoped Android controls. The host owns all state transitions."""

from __future__ import annotations

import asyncio
import hashlib
import secrets
from collections.abc import Awaitable, Callable
from contextlib import suppress

_SERVICE = "io.nimwing.controls/.ControlsService"
_STATES = {"starting": b"S", "ready": b"R", "paused": b"P", "reviewing": b"V", "acting": b"A", "stopped": b"X"}
_INTERVAL = 1.0
_DEADLINE = 5.0
_SETUP_ERROR = (
    "Nimwing Controls unavailable. Open the companion on Android, allow display over other apps, "
    "then retry with this computer authorized for ADB."
)


class Companion:
    """Use only the adapter's serial-scoped ADB runner. Call methods on its event loop."""

    def __init__(
        self,
        adb: Callable[[list[str]], Awaitable[bytes]],
        on_pause: Callable[[], None],
        on_stop: Callable[[], None],
    ):
        self._adb = adb
        self._pause = on_pause
        self._stop = on_stop
        self._forward: str | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._task: asyncio.Task | None = None
        self._state = b"S"

    async def start(self) -> None:
        if self._forward:
            raise RuntimeError("Nimwing Controls is already running")
        name = "nimwing_" + secrets.token_hex(16)
        secret = secrets.token_hex(32)
        try:
            port = int(await self._adb(["forward", "tcp:0", "localabstract:" + name]))
            if not 0 < port < 65536:
                raise ValueError
            self._forward = f"tcp:{port}"
            result = await self._adb(
                [
                    "shell",
                    "am",
                    "start-foreground-service",
                    "--user",
                    "current",
                    "-n",
                    _SERVICE,
                    "--es",
                    "socket",
                    name,
                    "--es",
                    "token",
                    secret,
                ]
            )
            if b"Error" in result or b"Exception" in result:
                raise RuntimeError
            async with asyncio.timeout(8):
                reader = await self._connect(port, secret)
            self._task = asyncio.create_task(self._watch(reader))
        except asyncio.CancelledError:
            await self.close()
            raise
        except Exception:
            await self.close()
            # Never interpolate an exception containing the ADB command or handshake.
            raise RuntimeError(_SETUP_ERROR) from None

    async def _connect(self, port: int, secret: str) -> asyncio.StreamReader:
        # ADB can accept a forwarded connection before Android has bound its socket.
        # Both ends prove knowledge of the fresh secret, using different digests.
        hello = hashlib.sha256(("host/" + secret).encode()).digest()
        expected = hashlib.sha256(("phone/" + secret).encode()).digest()
        while True:
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                self._writer = writer
                writer.write(hello)
                response = await reader.readexactly(len(expected))
                if not secrets.compare_digest(response, expected):
                    raise ValueError
                writer.write(self._state)
                return reader
            except (OSError, asyncio.IncompleteReadError):
                if self._writer:
                    self._writer.close()
                    self._writer = None
                await asyncio.sleep(0.1)

    def set_state(self, state: str) -> None:
        self._state = _STATES.get(state, b"S")
        if self._task and not self._task.done() and self._writer:
            self._writer.write(self._state)

    async def _watch(self, reader: asyncio.StreamReader) -> None:
        writer = self._writer
        assert writer is not None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _DEADLINE
        next_ping = loop.time()
        try:
            while True:
                async with asyncio.timeout_at(deadline):
                    if loop.time() >= next_ping:
                        writer.write(b".")
                        next_ping = loop.time() + _INTERVAL
                        await writer.drain()
                    try:
                        command = await asyncio.wait_for(reader.read(1), next_ping - loop.time())
                    except TimeoutError:
                        continue
                if command == b".":
                    deadline = loop.time() + _DEADLINE
                elif command == b"P":
                    self._pause()
                else:  # X, EOF, or any protocol violation all stop automation.
                    break
        except (OSError, TimeoutError):
            pass
        finally:
            writer.close()
            if self._writer is writer:
                self._writer = None
                self._stop()

    async def close(self) -> None:
        """Detach intentionally without triggering an extra user Stop event."""
        writer, self._writer = self._writer, None
        task, self._task = self._task, None
        forward, self._forward = self._forward, None
        if writer:
            writer.close()
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if forward:
            with suppress(Exception):
                await self._adb(["forward", "--remove", forward])
