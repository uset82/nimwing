"""Use a real loopback stream and an in-process ADB double. No phone is contacted."""

import asyncio
import hashlib
import re
from contextlib import asynccontextmanager

import pytest

from nimwing.mobile import companion


class Phone:
    def __init__(self):
        self.accepted = asyncio.Queue()
        self.commands = []
        self.token = ""
        self.paused = asyncio.Event()
        self.stops = 0
        self.stopped = asyncio.Event()
        self.link = companion.Companion(self.adb, self.paused.set, self.stop)

    def stop(self):
        self.stops += 1
        self.stopped.set()

    async def adb(self, args):
        self.commands.append(args)
        if args[:2] == ["forward", "tcp:0"]:
            return f"{self.port}\r\n".encode()
        if args[:2] == ["shell", "am"]:
            self.token = args[args.index("token") + 1]
        return b""

    async def connect(self, retry=False):
        client = asyncio.create_task(self.link.start())
        if retry:
            _, first = await self.accepted.get()
            first.close()
        self.reader, self.writer = await self.accepted.get()
        assert await self.reader.readexactly(32) == hashlib.sha256(("host/" + self.token).encode()).digest()
        self.writer.write(hashlib.sha256(("phone/" + self.token).encode()).digest())
        await client
        assert await self.reader.readexactly(2) == b"S."

    def check_removed(self):
        assert self.commands[-1] == ["forward", "--remove", f"tcp:{self.port}"]
        assert len(self.commands) == 3


@asynccontextmanager
async def fake_phone():
    phone = Phone()
    server = await asyncio.start_server(lambda r, w: phone.accepted.put_nowait((r, w)), "127.0.0.1", 0)
    phone.port = server.sockets[0].getsockname()[1]
    async with server, asyncio.timeout(4):
        try:
            yield phone
        finally:
            await phone.link.close()
            if hasattr(phone, "writer"):
                phone.writer.close()
                await phone.writer.wait_closed()


def test_companion_commands_and_scoped_cleanup():
    async def run():
        async with fake_phone() as phone:
            await phone.connect(retry=True)
            forward, start = phone.commands
            name = forward[-1].removeprefix("localabstract:")
            assert re.fullmatch("nimwing_[0-9a-f]{32}", name)
            assert re.fullmatch("[0-9a-f]{64}", phone.token)
            assert start[:3] == ["shell", "am", "start-foreground-service"]
            assert start[start.index("socket") + 1] == name
            assert phone.token not in forward[-1]
            phone.link.set_state("ready")
            phone.link.set_state("reviewing")
            phone.link.set_state("acting")
            assert await phone.reader.readexactly(3) == b"RVA"
            phone.writer.write(b".P")
            await phone.paused.wait()
            phone.link.set_state("paused")
            assert await phone.reader.readexactly(1) == b"P"
            phone.writer.write(b"X")
            await phone.stopped.wait()
            assert phone.stops == 1
        phone.check_removed()

    asyncio.run(run())


@pytest.mark.parametrize("loss", ["eof", "invalid", "timeout"])
def test_companion_link_loss_fails_closed(monkeypatch, loss):
    async def run():
        async with fake_phone() as phone:
            await phone.connect()
            if loss == "eof":
                phone.writer.close()
            if loss == "invalid":
                phone.writer.write(b"R")  # No phone-side resume command.
            await phone.stopped.wait()
            assert phone.stops == 1
            assert not phone.paused.is_set()
        phone.check_removed()

    monkeypatch.setattr(companion, "_INTERVAL", 0.05)
    monkeypatch.setattr(companion, "_DEADLINE", 0.3)
    asyncio.run(run())


def test_companion_rejects_reflected_host_authentication():
    async def run():
        async with fake_phone() as phone:
            client = asyncio.create_task(phone.link.start())
            reader, phone.writer = await phone.accepted.get()
            phone.writer.write(await reader.readexactly(32))
            with pytest.raises(RuntimeError, match="Nimwing Controls unavailable") as exc:
                await client
            assert phone.token not in str(exc.value)
            assert not phone.stopped.is_set()
        phone.check_removed()

    asyncio.run(run())


def test_companion_close_is_idempotent_and_removes_forward_on_cancel():
    async def run():
        async with fake_phone() as phone:
            client = asyncio.create_task(phone.link.start())
            reader, phone.writer = await phone.accepted.get()
            await reader.readexactly(32)
            client.cancel()
            with pytest.raises(asyncio.CancelledError):
                await client
            await phone.link.close()
            assert not phone.stopped.is_set()
        phone.check_removed()

    asyncio.run(run())


def test_companion_host_close_does_not_report_user_stop():
    async def run():
        async with fake_phone() as phone:
            await phone.connect()
            await phone.link.close()
            assert await phone.reader.read() == b""
            assert not phone.stopped.is_set()
        phone.check_removed()

    asyncio.run(run())
