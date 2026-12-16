"""Host-to-transport integration with disposable screens and in-process MCP. No phone, hooks or UI."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image
from mcp.shared.memory import create_connected_server_and_client_session

from nimwing.cli import build
from nimwing.mobile import session, preview
from nimwing.mobile.contract import Action, Control, Frame
from nimwing.session import Desktop


class Phone:
    def __init__(self):
        self.frame = Frame(
            Image.new("RGB", (200, 400), "white"), [Control("Button", "Five", 10, 20, 40, 60)], "org.fixture"
        )
        self.start = AsyncMock(
            return_value={"actions": ["tap", "type", "double", "drag", "swipe", "open", "home", "back"]}
        )
        self.close = AsyncMock()
        self.send = AsyncMock()
        self.validate = Mock()
        self.capture = AsyncMock(side_effect=lambda: self.frame)


@pytest.fixture
def host(monkeypatch):
    desktop = Desktop(from_ide=True)
    desktop.owner = Mock()
    desktop._prompt = AsyncMock()
    bridge = Phone()
    panel = Mock()
    panel.wait_visible.return_value = True
    monkeypatch.setattr(session, "WindowsDesktop", Mock(return_value=Mock()))
    monkeypatch.setattr(preview, "Preview", Mock(return_value=panel))
    monkeypatch.setattr(session, "create_adapter", Mock(return_value=bridge))
    return desktop, bridge, panel


async def connect(desktop, mode="drive"):
    await desktop.connect_phone("android", "auto", "", mode, "Check Calculator", "Nimwing tests")
    return desktop.screen


async def until(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(0.005)


@pytest.mark.parametrize(
    "device,transport,route", [("android", "auto", "adb"), ("iphone", "auto", "usb"), ("iphone", "airplay", "airplay")]
)
def test_shared_15_tools(host, device, transport, route):
    d, bridge, panel = host

    async def run():
        async with create_connected_server_and_client_session(build(d)) as client:
            tools = (await client.list_tools()).tools
            assert len(tools) == 15
            assert not any("resume" in t.name or "approve" in t.name for t in tools)
            status = (await client.call_tool("nimwing_status")).structuredContent
            assert "android" in status["mobile"] and not status["connected"]
            bridge.start.assert_not_called()
            for opts in (
                dict(device="iphone", transport="adb"),
                dict(device="android", mode="background"),
                dict(scope="phone"),
                dict(device="iphone", scope="desktop"),
                dict(device="android", app="explorer"),
            ):
                assert (await client.call_tool("nimwing_connect", opts)).isError
            d._prompt.assert_not_called()
            args = dict(
                device=device,
                mode="dry-run",
                transport=transport,
                task="Observe a calculator",
                device_id="local-test-phone-123",
            )
            reply = (await client.call_tool("nimwing_connect", args)).structuredContent
            assert reply["scope"] == "phone" and reply["transport"] == route
            assert reply["connected"] and reply["device"] == device
            assert args["device_id"] not in json.dumps(reply)
            assert (await client.call_tool("nimwing_connect", args)).isError
            assert (await client.call_tool("nimwing_observe", dict(display="DISPLAY1"))).isError
            observed = (await client.call_tool("nimwing_observe", {"image": True})).content
            data = json.loads(observed[0].text)
            assert observed[1].mimeType == "image/jpeg" and data["elements"][0]["n"] == 1
            assert data["app"] in str((await client.call_tool("nimwing_apps")).content)
            act = {"command": "click #1", "observation": data["observation"], "operation_id": "A1"}
            assert (await client.call_tool("nimwing_act", act)).structuredContent["preview"]
            assert (await client.call_tool("nimwing_act", act)).structuredContent["duplicate"]
            assert (await client.call_tool("nimwing_act", {**act, "operation_id": "A2"})).isError
            assert (await client.call_tool("nimwing_open", {"app": "Calculator"})).structuredContent["preview"]
            assert not (await client.call_tool("nimwing_stop")).structuredContent["connected"]
        bridge.send.assert_not_called()
        bridge.close.assert_awaited_once()
        panel.close.assert_called_once()

    asyncio.run(run())


def test_preflight_and_review_then_verify_once(host):
    d, bridge, panel = host

    async def run():
        phone = await connect(d)
        try:
            view = await d.observe()
            assert "jpeg" not in view
            assert not phone.approve()
            result = await d.act(view["observation"], "tap #1", operation_id="click1", defer=True)
            assert result["state"] == "pending"
            await until(lambda: phone.approval is not None)
            bridge.send.assert_not_called()
            assert phone.state == "reviewing" and phone.approve() and not phone.approve()
            await phone.pending
            result = (await d.status())["operation"]
            assert result["state"] == "sent" and result["visual_change"] == "unchanged"
            assert bridge.capture.await_count == 3
            assert bridge.validate.call_count == 2
            bridge.send.assert_awaited_once_with(Action("tap", 30, 50))
            repeat = await d.act(view["observation"], "click #1", operation_id="click1")
            assert repeat["duplicate"] and not repeat["replayed"]
            bridge.send.assert_awaited_once()
        finally:
            await d.stop()

    asyncio.run(run())


@pytest.mark.parametrize(
    "change", ["rotation", "app", "pixels", "target", "protected", "blocked", "timeout", "pause", "stop"]
)
def test_refuse_stale_or_unapproved_input(host, change, monkeypatch):
    d, bridge, panel = host

    async def run():
        if change == "timeout":
            monkeypatch.setattr(session, "REVIEW_SECONDS", 0.03)
        phone = await connect(d)
        try:
            view = await d.observe()
            if change == "blocked":
                bridge.validate.side_effect = ValueError("Not supported")
            await d.act(view["observation"], "tap #1", defer=True)
            if change not in ("blocked", "timeout"):
                await until(lambda: phone.approval is not None)
                if change == "pause":
                    phone.pause()
                elif change == "stop":
                    await d.stop()
                else:
                    f = bridge.frame
                    bridge.frame = Frame(f.image.copy(), list(f.controls), f.app)
                    if change == "rotation":
                        bridge.frame.orientation = "landscape"
                    if change == "app":
                        bridge.frame.app = "com.other"
                    if change == "target":
                        bridge.frame.controls[0] = Control("button", "Other", 10, 20, 40, 60)
                    if change == "protected":
                        bridge.frame.protected = True
                    if change == "pixels":
                        bridge.frame.image.paste("blue", (25, 45, 35, 55))
                    assert phone.approve()
            await phone.pending
            assert phone.results[phone.latest]["state"] in ("interrupted", "refused")
            assert not phone.approve()
            bridge.send.assert_not_called()
            if change == "pause":
                with pytest.raises(RuntimeError):
                    await d.observe()
                phone.resume()
                await until(lambda: phone.state == "ready")
                with pytest.raises(ValueError):
                    await d.act(view["observation"], "click #1", operation_id="B")
                assert (await d.observe())["observation"] != view["observation"]
        finally:
            await d.stop()

    asyncio.run(run())


def test_pause_interrupts_pending_wire_request_and_requires_inspection(host):
    d, bridge, panel = host

    async def run():
        phone = await connect(d)
        try:
            began = asyncio.Event()

            async def send(action):
                began.set()
                await asyncio.Event().wait()

            bridge.send.side_effect = send
            view = await d.observe()
            await d.act(view["observation"], "click #1", defer=True)
            await until(lambda: phone.approval is not None)
            assert phone.approve()
            await asyncio.wait_for(began.wait(), 2)
            phone.pause()
            await asyncio.wait_for(phone.pending, 2)
            assert phone.status()["operation"]["state"] == "uncertain"
            bridge.send.assert_awaited_once()
            assert phone.state == "paused"
        finally:
            await d.stop()

    asyncio.run(run())


def test_layout_and_sensitive_screen_handling(host):
    d, bridge, panel = host

    async def run():
        phone = await connect(d)
        try:
            view = await d.observe()
            layout = phone.take_layout(view["observation"])
            assert layout["elements"] == [dict(role="button", x=10, y=20, w=40, h=60)]
            with pytest.raises(ValueError):
                phone.take_layout(view["observation"])
            bridge.frame.controls = [Control("field", "private", 12, 12, 80, 20, sensitive=True)]
            with pytest.raises(ValueError):
                await d.observe(image=True)
            assert phone.state == "paused" and not phone.view
        finally:
            await d.stop()

    asyncio.run(run())


def test_local_denial_releases_lease_without_starting_adapter(host):
    d, bridge, panel = host
    d._prompt.side_effect = RuntimeError("Denied")
    with pytest.raises(RuntimeError, match="Denied"):
        asyncio.run(connect(d))
    bridge.start.assert_not_called()
    panel.start.assert_not_called()
    bridge.send.assert_not_called()
    d.owner.release.assert_called_once()
    assert not d.screen


def test_no_frame_delivery_if_user_pauses_during_preview(host):
    d, bridge, panel = host

    async def run():
        phone = await connect(d)
        try:
            panel.update.side_effect = lambda state, *a, **kw: phone.pause() if state == "ready" else None
            with pytest.raises(RuntimeError, match="paused"):
                await d.observe(image=True)
            assert phone.view is None
        finally:
            await d.stop()

    asyncio.run(run())


def test_pause_during_adapter_preflight_blocks_dispatch_synchronously(host):
    d, bridge, panel = host

    async def run():
        phone = await connect(d)
        effects = []

        async def send(action):
            phone.pause()
            bridge.before_input()
            effects.append(action)

        bridge.send.side_effect = send
        try:
            token = (await d.observe())["observation"]
            await d.act(token, "click #1", defer=True)
            await until(lambda: phone.approval is not None)
            assert phone.approve()
            await phone.pending
            assert phone.state == "paused" and not effects
        finally:
            await d.stop()

    asyncio.run(run())


def test_cancelled_stop_retains_lease_through_cleanup(host):
    d, bridge, panel = host

    async def run():
        await connect(d)
        closing, release = asyncio.Event(), asyncio.Event()

        async def close():
            closing.set()
            await release.wait()

        bridge.close.side_effect = close
        task = asyncio.create_task(d.stop())
        await asyncio.wait_for(closing.wait(), 2)
        task.cancel()
        await asyncio.sleep(0)
        assert d.closing.locked()
        d.owner.release.assert_not_called()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        d.owner.release.assert_called_once()
        assert not d.session and not d.closing.locked()

    asyncio.run(run())


def test_ios_configured_udid_stays_local(host, monkeypatch):
    d, bridge, panel = host
    udid = "00000000-0011223344556677"
    monkeypatch.setenv("NIMWING_IOS_UDID", udid)

    async def run():
        try:
            connected = await d.connect_phone("iphone", "auto", "", "dry-run", "Observe calculator", "Codex")
            assert session.create_adapter.call_args.args[:2] == ("usb", udid)
            assert udid not in json.dumps(connected)
        finally:
            await d.stop()

    asyncio.run(run())


@pytest.mark.parametrize("device,transport", [("android", "adb"), ("iphone", "usb"), ("iphone", "airplay")])
def test_calculator_exercise_through_mcp(host, monkeypatch, device, transport):
    """Exercise the benchmark and MCP tool boundary with a fake phone and local operator."""
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import nimwing_mobile_check as check

    d, bridge, panel = host
    ocr = transport == "airplay"
    app = {"android": "com.android.calculator2", "iphone": "com.apple.calculator"}[device]
    keys = []
    positions = {(30 + 45 * (i % 4), 120 + 50 * (i // 4)): key for i, key in enumerate("789×456+123=0C")}

    def keypad(value):
        controls = [Control("text", value, 10, 30, 170, 35)]
        for (x, y), name in positions.items():
            controls.append(Control("text" if ocr else "Button", name, x - 15, y - 15, 30, 30))
        return Frame(bridge.frame.image, controls, "" if ocr else app)

    def send(action):
        bridge.before_input()
        if action.kind == "home":
            assert ocr
        elif action.kind == "open":
            assert action.text == "calculator"
            bridge.frame = keypad("0")
        else:
            assert action.kind == "tap"
            keys.append(positions[action.x, action.y])
            expr = "".join(keys).lstrip("C")
            if expr.endswith("="):
                a, b = expr[:-1].split("×")
                expr = str(int(a) * int(b))
            bridge.frame = keypad(expr or "0")

    bridge.send.side_effect = send
    expected_count = 10 if ocr else 9
    paused = asyncio.Event()
    status = session.PhoneSession.status

    def record_status(phone):
        result = status(phone)
        if result["state"] == "paused":
            paused.set()
        return result

    monkeypatch.setattr(session.PhoneSession, "status", record_status)

    async def operator():
        for _ in range(expected_count):
            await until(lambda: d.screen is not None and d.screen.approval is not None)
            assert d.screen.approve()
            await d.screen.pending
            if bridge.send.call_args.args[0].kind == "open":
                d.screen.pause()
                await until(paused.is_set)
                d.screen.resume()

    async def run():
        async with create_connected_server_and_client_session(build(d)) as client:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(operator())
                report = await check.exercise(client, device, device_id="fake", transport=transport)
                assert report["status"] == "pass", report
                assert report["actions_sent"] == expected_count
                assert report["verified"] and report["paused_and_resumed"] and report["stopped"]
        assert "".join(keys) == "C125×48="
        assert panel.wait_visible.call_count == expected_count
        bridge.close.assert_awaited_once()
        assert d.screen is None

    asyncio.run(run())
