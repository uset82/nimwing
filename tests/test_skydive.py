"""The MCP lifecycle and command policy on a synthetic private desktop."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from freefall.elements import ElementTable
from freefall.skydive import Desktop, build
from freefall.skydive_actions import prepare
from freefall.skydive_session import worker_path


@pytest.fixture
def table():
    return ElementTable(
        "t1",
        1,
        300,
        200,
        {
            n: dict(role="field" if n == 1 else "button", title=label, x=20, y=20 * n, w=60, h=18)
            for n, label in enumerate(("Name", "Apply", "Send", "2", "More", "More"), 1)
        },
    )


@pytest.mark.parametrize(
    "line,wire,verdict",
    [
        ("click Apply", "press #2", "allow"),
        ("show me Apply", "show #2", "allow"),
        ("show #2", "show #2", "allow"),
        ("Point to Apply", "show #2", "allow"),
        ("point to #3", "show #3", "allow"),
        ('point to "2"', "show #4", "allow"),
        ("focus Name", "focus #1", "allow"),
        ("Click two", "press #2", "allow"),
        ('click "2"', "press #4", "allow"),
        ('type "hello" into Name', 'type #1 "hello"', "allow"),
        ('type "walk into Name"', 'type "walk into Name"', "confirm"),
        ("type hello there into #1", 'type #1 "hello there"', "allow"),
        ("scroll down", "scroll 150 100 0 360", "allow"),
        ("click #3", "press #3", "confirm"),
        ("click 32 42", "click 32 42 left", "confirm"),
        ("press tab", "press tab", "allow"),
    ],
)
def test_actions(table, line, wire, verdict):
    action = asyncio.run(prepare(line, table))
    assert (action.line, action.verdict.action) == (wire, verdict)


@pytest.mark.parametrize(
    "line",
    [
        "click More",
        "click 2",
        "press ctrl",
        "press ctrl+s",
        "click #99",
        "show #99",
        "show #1 click #3",
        "show More",
        "point to More",
        "point to 2",
        "point to App",
        "point to #2 click #3",
        "click 900 20",
        "open notepad",
        "press enter\nclick #1",
        'type #1 "a\\nb"',
        "press tab more",
        "hold a",
    ],
)
def test_invalid_or_ambiguous(table, line):
    with pytest.raises(ValueError):
        asyncio.run(prepare(line, table))


def _require_worker():
    try:
        worker_path()
    except RuntimeError:
        pytest.skip("Build skydive-worker for native tests.")


@pytest.mark.parametrize("mode", ["dry-run", "background"])
def test_point_to_only_previews_in_both_app_modes(mode):
    _require_worker()

    async def test():
        desktop = Desktop(from_ide=True, simulated=True)
        try:
            await desktop.connect("Fixture", mode)
            token = (await desktop.observe())["observation"]
            result = await desktop.act(token, "point to Apply")
            assert result["simulated"] and result["preview"] and result["via"] == "dry-run"
            with pytest.raises(ValueError, match="already used"):
                await desktop.act(token, "click Apply")
        finally:
            await desktop.stop()

    asyncio.run(test())


def test_mcp_observation_tokens_and_shutdown():
    _require_worker()

    async def test():
        desktop = Desktop(from_ide=True, simulated=True)
        async with create_connected_server_and_client_session(build(desktop)) as client:
            names = {tool.name for tool in (await client.list_tools()).tools}
            assert (
                len(names) == 15
                and {
                    "nimwing_test_control",
                    "nimwing_open",
                    "nimwing_rea",
                    "nimwing_team",
                    "nimwing_voice",
                    "nimwing_create",
                    "nimwing_build",
                    "nimwing_verify",
                }
                <= names
            )
            assert not (await client.call_tool("nimwing_test_control")).structuredContent["ok"]
            assert (await client.call_tool("nimwing_open", {"app": "Notepad.exe"})).isError
            assert (await client.call_tool("nimwing_demo")).structuredContent["ok"]
            assert not (await client.call_tool("nimwing_status")).structuredContent["connected"]
            assert (await client.call_tool("nimwing_observe")).isError
            assert (await client.call_tool("nimwing_connect", {"app": ""})).isError
            assert (await client.call_tool("nimwing_connect", {"app": "Test", "mode": "drive"})).isError
            assert (await client.call_tool("nimwing_connect", {"app": "Test"})).structuredContent["mode"] == "dry-run"
            assert (await client.call_tool("nimwing_connect", {"app": "Other"})).isError
            old = (await client.call_tool("nimwing_observe")).content
            assert len(old) == 1
            new = (await client.call_tool("nimwing_observe", {"image": True})).content
            assert new[1].mimeType == "image/jpeg"
            assert "Password" not in new[0].text
            args = {"command": "click Apply", "observation": json.loads(old[0].text)["observation"]}
            assert (await client.call_tool("nimwing_act", args)).isError
            args["observation"] = json.loads(new[0].text)["observation"]
            assert (await client.call_tool("nimwing_act", args)).structuredContent["preview"]
            assert (await client.call_tool("nimwing_act", args)).isError
            with pytest.raises(ValueError, match="Refresh"):
                await desktop.command("click two")
            assert (await client.call_tool("nimwing_stop")).structuredContent["ok"]
            await client.call_tool("nimwing_connect", {"app": "Test"})
            last = desktop.proc
        assert last.returncode == 0 and desktop.proc is None

    asyncio.run(test())


def test_stop_invalidates_queued_connect():
    async def test():
        d = Desktop(simulated=True)
        async with d.lock:
            waiting = asyncio.create_task(d.connect("Test"))
            await asyncio.sleep(0)
            await d.stop()
        with pytest.raises(RuntimeError, match="queued"):
            await waiting

    asyncio.run(test())


def test_approval_refused_never_dispatches(table):
    async def test():
        d = Desktop()
        d.session = {"app": "Test", "mode": "background"}
        d.proc, d.table, d.observation = object(), table, "token"
        d._prompt = AsyncMock(side_effect=RuntimeError("declined"))
        d._request = AsyncMock()
        with pytest.raises(RuntimeError, match="declined"):
            await d.act("token", "click Send")
        d._prompt.assert_awaited_once()
        d._request.assert_not_awaited()

    asyncio.run(test())


def test_stop_invalidates_late_frame():
    async def test():
        d = Desktop(simulated=True)
        started = asyncio.Event()

        class Reader:
            async def readline(self):
                started.set()
                await asyncio.sleep(0.02)
                return b'{"ok":true}\n'

        class BusyWorker:
            stdout = Reader()
            returncode = None

        d.proc = BusyWorker()
        task = asyncio.create_task(d._request())
        await started.wait()
        d.epoch += 1
        d.proc.returncode = 0
        with pytest.raises(RuntimeError, match="stopped"):
            await task

    asyncio.run(test())
