"""No hooks, visible windows, desktop data or real input in these tests."""

import asyncio
import json
from unittest.mock import AsyncMock, Mock

from mcp.shared.memory import create_connected_server_and_client_session
import pytest
from PIL import Image

from freefall.skydive import build
from freefall.skydive_session import Desktop
import freefall.skydive_screen as screen


class Windows:
    def __init__(self):
        self.frames = [Image.new("RGB", (800, 600), "blue"), Image.new("RGB", (640, 480), "white")]
        self.sends = []
        self.grabs = 0
        self.layout = [
            dict(id="DISPLAY1", width=800, height=600, x=0, y=0, scale=1),
            dict(id="DISPLAY2", width=640, height=480, x=-640, y=-10, scale=1.5),
        ]
        self.focus = 1
        self.closed = False

    def displays(self):
        return list(self.layout)

    def grab(self, d):
        self.grabs += 1
        return self.frames[self.layout.index(d)].copy()

    def watch(self, pause, stop, approve):
        self.pause = pause
        self.stop = stop
        self.approve = approve

    def target(self, x, y):
        return dict(hwnd=2 if x < 0 else 1, pid=77, app="Chart.exe")

    def foreground(self):
        return dict(hwnd=self.focus, pid=77, app="Chart.exe")

    def control(self, x, y):
        return {"role": "button", "title": "Export"}

    def send(self, action, cancelled):
        assert not cancelled()
        self.sends.append(action)
        self.focus = action["_target"]["hwnd"]

    def close(self):
        self.closed = True


class Bar:
    pid = 987
    capture_excluded = True

    def __init__(self, client, task, pause, resume, stop):
        self.task = task
        self.client = client
        self.pause = pause
        self.resume = resume
        self.stop = stop
        self.closed = False
        self.updates = []

    def start(self):
        pass

    def update(self, *args):
        self.updates.append(args)

    def contains(self, x, y):
        return y < 20 and x > 10

    def close(self):
        self.closed = True


@pytest.fixture
def d(monkeypatch):
    import freefall.skydive_native as native
    import freefall.skydive_overlay as overlay

    monkeypatch.setattr(native, "WindowsDesktop", Windows)
    monkeypatch.setattr(overlay, "Overlay", Bar)
    monkeypatch.setattr(screen, "_WATCH_INTERVAL", 0.01)
    desktop = Desktop(from_ide=True)
    desktop.owner = Mock()
    desktop._prompt = AsyncMock()
    return desktop


async def wait_for(fn):
    async with asyncio.timeout(3):
        while not fn():
            await asyncio.sleep(0.01)


def test_preview_two_windows_mcp(d):
    async def run():
        async with create_connected_server_and_client_session(build(d)) as c:

            async def call(name, **kwargs):
                r = await c.call_tool("nimwing_" + name, kwargs)
                assert not r.isError, str(r.content)[:180]
                return r.structuredContent or json.loads(r.content[0].text)

            status = await call("connect", scope="desktop", task="Preview an export")
            s = d.screen
            assert s.sid == status["session_id"] and s.sid in s.bar.client
            assert (await call("status"))["state"] == "preview"
            view = await call("observe", image=True, display="DISPLAY2")
            assert view["width"] == 640
            await wait_for(lambda: s.frames >= 4)
            r = await call("act", observation=view["observation"], command="click 10 100")
            assert r["preview"] and r["ok"]
            assert s.bar.updates[-1][2] == (-630, 90)
            assert not s.native.sends
            await call("stop")
            assert s.native.closed and s.bar.closed
            d.owner.release.assert_called_once()
            assert not (await call("status"))["connected"]

    asyncio.run(run())


def test_pause_between_plan_and_click(d):
    async def run():
        await d.connect_screen("drive", "Test takeover", "WorkBuddy")
        s = d.screen
        v = await d.observe(True)
        req = await d.act(v["observation"], "click 200 150", operation_id="before", defer=True)
        assert req["state"] == "pending"
        await wait_for(lambda: s.approval)
        s.native.pause()
        assert not s.native.approve()
        await s.pending
        await asyncio.sleep(0.04)
        n = s.native.grabs
        assert (await d.status())["state"] == "paused"
        assert (await d.status())["operation"]["state"] == "interrupted"
        with pytest.raises(RuntimeError, match="paused"):
            await d.observe(True)
        await asyncio.sleep(0.06)
        assert s.native.grabs == n and not s.native.sends
        s.native.focus = 2
        s.bar.resume()
        await wait_for(lambda: s.state == "active")
        with pytest.raises(ValueError, match="expired"):
            await d.act(v["observation"], "click 200 150")
        v = await d.observe(True, display="DISPLAY2")
        await d.act(v["observation"], "click 200 150", operation_id="after", defer=True)
        await wait_for(lambda: s.approval)
        assert s.native.approve()
        await s.pending
        assert (await d.status())["operation"]["ok"]
        assert len(s.native.sends) == 1
        dup = await d.act(v["observation"], "click 200 150", operation_id="after")
        assert dup["duplicate"] and len(s.native.sends) == 1
        with pytest.raises(ValueError, match="Operation ID"):
            await d.act(v["observation"], "click 201 150", operation_id="after")
        assert len(s.native.sends) == 1
        await d.stop()
        assert s.native.closed and s.bar.closed

    asyncio.run(run())


@pytest.mark.parametrize("change", ["dialog", "pixels", "layout", "stop", "timeout"])
def test_no_dispatch_after_changes(d, change, monkeypatch):
    async def run():
        await d.connect_screen("drive", "Export chart", "Claude")
        s = d.screen
        v = await d.observe(True)
        await d.act(v["observation"], "click 302 221", defer=True)
        await wait_for(lambda: s.approval)
        if change == "pixels":
            s.native.frames[0].putpixel((300, 220), (100, 50, 20))
        if change == "dialog":
            s.native.focus = 2
        if change == "layout":
            s.native.layout.pop()
        if change == "timeout":
            monkeypatch.setattr(screen, "IDLE_SECONDS", 0.001)
            await wait_for(lambda: s.stopped)
        if change == "stop":
            s.bar.stop()
        s.native.approve()
        await s.pending
        assert not s.native.sends and not s.results[s.latest]["ok"]
        if change in ("stop", "layout", "timeout"):
            await wait_for(lambda: s.native.closed)
        else:
            await d.stop()

    asyncio.run(run())


def test_consent_or_overlay_failure_is_closed(d, monkeypatch):
    async def run():
        d._prompt.side_effect = RuntimeError("Denied")
        with pytest.raises(RuntimeError, match="Denied"):
            await d.connect_screen("drive", "Test", "Codex")
        assert d.screen is None and not d.session
        d._prompt.side_effect = None
        monkeypatch.setattr(Bar, "start", Mock(side_effect=RuntimeError("Overlay failed")))
        with pytest.raises(RuntimeError, match="Overlay failed"):
            await d.connect_screen("drive", "Test", "Codex")
        assert d.screen is None and not d.session

    asyncio.run(run())


def test_point_to_is_visual_only_in_drive_mode(d):
    async def run():
        await d.connect_screen("drive", "Point to the chart", "Codex")
        s = d.screen
        v = await d.observe(display="DISPLAY2")
        result = await d.act(v["observation"], "Point to 300 100")
        assert result["preview"] and "visual_change" not in result
        assert s.bar.updates[-1][2] == (-340, 90)
        assert not s.native.sends and not s.approval
        await d.stop()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("response", "expected", "samples"),
    [
        ("immediate", "changed", 1),
        ("delayed", "changed", 2),
        ("unrelated", "unchanged", 2),
        ("unavailable", "unknown", 1),
        ("takeover", "unknown", 1),
        ("after-send", "unknown", 0),
    ],
)
def test_input_feedback(d, monkeypatch, response, expected, samples):
    # Count only the post-input reads. The monitor has its own cadence.
    async def run():
        await d.connect_screen("drive", "Export chart", "Codex")
        s = d.screen
        v = await d.observe(display="DISPLAY2")
        original_frame = s._frame
        reads = []

        async def frame(display, generation):
            if asyncio.current_task() is s.pending and s.native.sends:
                reads.append(display["id"])
                if response == "unavailable":
                    raise OSError("Capture unavailable")
                if response == "takeover":
                    s.native.pause()
                if response == "immediate" or (response == "delayed" and len(reads) == 2):
                    s.native.frames[1].putpixel((300, 101), (255, 0, 0))
                if response == "unrelated":
                    s.native.frames[0].paste("red", (0, 0, 800, 600))
            return await original_frame(display, generation)

        original_send = s.native.send

        def send(action, cancelled):
            assert s.bar.updates[-1][0] == "checking"
            original_send(action, cancelled)
            if response == "after-send":
                s.native.pause()

        monkeypatch.setattr(s, "_frame", frame)
        monkeypatch.setattr(s.native, "send", send)
        await d.act(v["observation"], "click 300 100", defer=True, operation_id="export")
        await wait_for(lambda: s.approval)
        # Clock changed while awaiting review, well outside the target.
        s.native.frames[1].putpixel((1, 1), (10, 10, 10))
        assert s.native.approve()
        await s.pending
        result = (await d.status())["operation"]
        assert result["state"] == "sent" and result["ok"]
        assert result["visual_change"] == expected and result["display"] == "DISPLAY2"
        assert reads == ["DISPLAY2"] * samples and "jpeg" not in json.dumps(result)
        assert s.view is None
        if response in ("takeover", "after-send"):
            assert s.state == "paused"
        else:
            duplicate = await d.act(v["observation"], "click 300 100", operation_id="export")
            assert duplicate["duplicate"] and duplicate["visual_change"] == expected
        assert len(s.native.sends) == 1
        await d.stop()

    asyncio.run(run())


def test_possible_partial_send_is_not_reported_as_refused(d, monkeypatch):
    async def run():
        await d.connect_screen("drive", "Export", "Codex")
        s = d.screen
        v = await d.observe()
        send = Mock(side_effect=RuntimeError("Lost target during dispatch"))
        monkeypatch.setattr(s.native, "send", send)
        await d.act(v["observation"], "double 300 100", defer=True)
        await wait_for(lambda: s.approval)
        assert s.native.approve()
        await s.pending
        result = (await d.status())["operation"]
        assert not result["ok"] and result["state"] == "uncertain"
        assert "repeat" in result["message"].lower() and send.call_count == 1
        await d.stop()

    asyncio.run(run())


@pytest.mark.parametrize(
    "command",
    [
        "point to -1 10",
        "point to 30 40 click 30 40",
        "point to Export",
        "click -1 20",
        "click 800 400",
        "type " + ("a" * 41),
        "press ctrl+a",
        "press F8",
        "drag 1 1 999 2",
        "click 30 80 right",
        "click #2",
        "type a\nclick 3 4",
        "scroll 3 4 1 40",
    ],
)
def test_invalid_actions(command):
    with pytest.raises(ValueError):
        screen._parse(command, Windows().displays()[0])


@pytest.mark.parametrize(
    "command",
    ["press tab", "press return", 'type "Chart"', "scroll 200 160 0 120", "double 80 90", "drag 40 90 90 120"],
)
def test_reviewed_actions(d, command):
    async def run():
        await d.connect_screen("drive", "Test", "WorkBuddy")
        s = d.screen
        v = await d.observe(True)
        await d.act(v["observation"], command, defer=True)
        await wait_for(lambda: s.approval or s.pending.done())
        if s.approval:
            s.native.approve()
        await s.pending
        assert len(s.native.sends) == 1, s.results
        await d.stop()

    asyncio.run(run())


def test_expired_review_never_accepts_late_f8(d, monkeypatch):
    monkeypatch.setattr(screen, "REVIEW_SECONDS", 0.01)

    async def run():
        await d.connect_screen("drive", "Export chart", "Codex")
        s = d.screen
        v = await d.observe(True)
        result = await d.act(v["observation"], "click 300 100")
        assert result["state"] == "refused"
        assert not s.native.approve() and not s.native.sends
        await d.stop()

    asyncio.run(run())


def test_capture_exclusion_required(d, monkeypatch):
    monkeypatch.setattr(Bar, "capture_excluded", False)

    async def run():
        with pytest.raises(RuntimeError, match="exclude"):
            await d.connect_screen("dry-run", "Check controls", "Codex")
        assert d.screen is None and not d.session
        d.owner.release.assert_called_once()

    asyncio.run(run())


def test_switching_static_displays_is_not_a_screen_change(d):
    async def run():
        await d.connect_screen("dry-run", "Watch two displays", "Codex")
        s = d.screen
        try:
            await wait_for(lambda: s.stamp is not None)
            before = s.changes
            view = await d.observe(display="DISPLAY2", wait_for_change_ms=100)
            await wait_for(lambda: s.stamp is not None and s.stamp.getpixel((0, 0)) == 255)
            assert not view["changed"] and s.changes == before
            s.native.frames[1].paste("red", (0, 0, 640, 480))
            await wait_for(lambda: s.changes > before)
        finally:
            await d.stop()

    asyncio.run(run())
