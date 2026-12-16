"""Exercise the phone-to-Studio handoff with real session locks and no device or Windows prompts."""

import asyncio
import json
from pathlib import Path
import time
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.fastmcp.server import Settings
from PIL import Image

from nimwing import studio, studio_mcp
from nimwing.mobile.contract import Control, Frame
from nimwing.mobile.session import Observation, PhoneSession
from nimwing.session import Desktop

PROJECT = {"title": "Planner", "brief": "Show upcoming events"}
CREATE = {**PROJECT, "observation": "one-use"}
LAYOUT = {
    "width": 720,
    "height": 1280,
    "truncated": False,
    "elements": [
        {"role": "button", "x": 20, "y": 30, "w": 60, "h": 40},
        {"role": "group", "x": 20, "y": 80, "w": 60, "h": 40},
    ],
}


class Phone(PhoneSession):
    """Exercise real observation validation and layout filtering without opening device adapters."""

    def __init__(self, desktop):
        self.d = desktop
        self.ready = True
        self.stopped = self.paused = False
        self.pending = None
        self.generation = 0
        controls = [
            Control("button", "Private title", 20, 30, 60, 40, id="private-id"),
            Control("private-role", "Private value", 20, 80, 60, 40),
        ]
        frame = Frame(Image.new("RGB", (720, 1280)), controls, "private.app")
        self.view = Observation(CREATE["observation"], self.generation, frame, time.monotonic())
        self.stop = lambda: setattr(self, "stopped", True)
        self.close = AsyncMock()


@pytest.fixture
def connected(monkeypatch, tmp_path):
    monkeypatch.setattr(studio, "projects_dir", lambda: tmp_path / "projects")
    d = Desktop(from_ide=True)
    d.screen = Phone(d)
    d.session = {"scope": "phone", "device": "android", "mode": "dry-run"}
    d._prompt = AsyncMock()
    Settings.model_rebuild()
    server = FastMCP("test-mobile-studio")
    studio_mcp.register_studio(server, d)
    return d, d.screen, server.call_tool


@pytest.mark.parametrize("with_reference", [False, True])
def test_phone_stops_before_approval_and_saves_only_layout(connected, tmp_path, monkeypatch, with_reference):
    d, phone, call = connected
    report = {"evidence_id": "ev_" + "b" * 64}
    analyze = AsyncMock(return_value=report)
    monkeypatch.setattr(studio, "analyze_reference", analyze)
    request = {**CREATE, "reference": str(tmp_path)} if with_reference else CREATE

    def approve(title, body, accept, action):
        assert "phone" in body
        if with_reference:
            assert "REA" in body and str(tmp_path) in action
        analyze.assert_not_awaited()
        assert d.lock.locked() and not d.closing.locked()
        assert d.screen is None and not d.session and d.epoch == 1
        phone.close.assert_awaited_once()
        assert phone.view is None

    d._prompt.side_effect = approve

    async def check():
        _, project = await call("nimwing_create", request)
        assert project["layout_saved"]
        evidence = Path(project["folder"]) / "evidence"
        assert json.loads((evidence / "layout.json").read_bytes()) == LAYOUT
        if with_reference:
            analyze.assert_awaited_once_with(tmp_path)
            assert json.loads((evidence / "rea.json").read_bytes()) == report
        else:
            analyze.assert_not_awaited()
        with pytest.raises(ToolError, match="Observe"):
            await call("nimwing_create", CREATE)
        d._prompt.assert_awaited_once()

    asyncio.run(check())


def test_only_explicit_fresh_phone_layout_can_end_control(connected, tmp_path, monkeypatch):
    d, phone, call = connected
    analyze = AsyncMock()
    monkeypatch.setattr(studio_mcp, "analyze_reference", analyze)

    async def check():
        with pytest.raises(ToolError, match="expired"):
            await call("nimwing_create", {**PROJECT, "observation": "old"})
        with pytest.raises(ToolError, match="brief"):
            await call("nimwing_create", {**CREATE, "brief": ""})
        with pytest.raises(ToolError, match="Stop"):
            await call("nimwing_create", PROJECT)
        with pytest.raises(ToolError, match="Stop"):
            await call("nimwing_rea", {"reference": str(tmp_path)})
        with pytest.raises(ToolError, match="Stop"):
            await call("nimwing_build", {"project_id": "nimw-test-0123456789", "files": {"index.html": "x"}})
        d.simulated = True
        with pytest.raises(ToolError, match="simulated"):
            await call("nimwing_create", CREATE)
        d.simulated = False
        phone.mobile = False
        with pytest.raises(ToolError, match="Stop"):
            await call("nimwing_create", CREATE)

    asyncio.run(check())
    assert d.screen is phone and phone.view.token == CREATE["observation"]
    phone.close.assert_not_awaited()
    d._prompt.assert_not_awaited()
    analyze.assert_not_awaited()
    assert not studio.projects_dir().exists()


@pytest.mark.parametrize("cancel", ["decline", "stop"])
def test_phone_approval_required_before_reference_read_or_project_write(connected, tmp_path, monkeypatch, cancel):
    d, phone, call = connected
    analyze = AsyncMock()
    monkeypatch.setattr(studio, "analyze_reference", analyze)

    async def prompt(*args):
        if cancel == "decline":
            raise RuntimeError("Declined")
        await d.stop()

    d.from_ide = False
    d._prompt.side_effect = prompt
    with pytest.raises(ToolError, match="Declined" if cancel == "decline" else "Session stopped"):
        asyncio.run(call("nimwing_create", {**CREATE, "reference": str(tmp_path)}))
    assert d.screen is None and phone.view is None
    d._prompt.assert_awaited_once()
    analyze.assert_not_awaited()
    assert not studio.projects_dir().exists()


def test_second_stop_queued_while_closing_cancels_handoff(connected):
    d, phone, call = connected

    async def check():
        async with asyncio.TaskGroup() as tasks:

            async def close():
                assert d.lock.locked() and d.closing.locked()
                tasks.create_task(d.stop())
                await asyncio.sleep(0)

            phone.close.side_effect = close
            with pytest.raises(ToolError, match="Session stopped"):
                await call("nimwing_create", CREATE)

    asyncio.run(check())
    assert d.epoch == 2
    d._prompt.assert_not_awaited()
    assert not studio.projects_dir().exists()


def test_failed_phone_close_prevents_approval(connected):
    d, phone, call = connected
    phone.close.side_effect = RuntimeError("Phone close failed")
    with pytest.raises(ToolError, match="Phone close failed"):
        asyncio.run(call("nimwing_create", CREATE))
    assert phone.view is None
    d._prompt.assert_not_awaited()
    assert not studio.projects_dir().exists()


def test_no_approval_during_external_stop_after_screen_detaches(connected):
    d, phone, call = connected

    async def close():
        assert d.screen is None and d.closing.locked()
        with pytest.raises(ToolError, match="Session stopped"):
            await call("nimwing_create", PROJECT)

    phone.close.side_effect = close
    asyncio.run(d.stop())
    d._prompt.assert_not_awaited()
    assert not studio.projects_dir().exists()
