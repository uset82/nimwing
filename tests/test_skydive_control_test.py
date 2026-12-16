"""Control-test lifecycle tests without launching a desktop process."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from freefall import skydive_test as test_app
from freefall.skydive_session import Desktop, Ownership


@pytest.fixture
def rig(monkeypatch, tmp_path):
    host = Desktop(from_ide=True)
    host._prompt = AsyncMock()
    test = Desktop()
    fixture = tmp_path / "nimwing-fixture.exe"
    fixture.touch()
    monkeypatch.setattr(test_app, "fixture_path", lambda: fixture if fixture.is_file() else (_ for _ in ()).throw(RuntimeError("missing")))
    monkeypatch.setattr(test_app, "Desktop", lambda: test)
    monkeypatch.setattr(Ownership, "take", lambda self: setattr(self, "handle", 1))
    monkeypatch.setattr(Ownership, "release", lambda self: setattr(self, "handle", None))
    target = SimpleNamespace(pid=27, returncode=None, stdout=Mock(), wait=AsyncMock())
    target.stdout.readline = AsyncMock(side_effect=[b"ready pid=27\n", b"pressed name=Nimwing\n"])
    target.kill = Mock(side_effect=lambda: setattr(target, "returncode", -1))
    launch = AsyncMock(return_value=target)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    async def connect(name, mode):
        test.owner.take()
        test.session = dict(app=name, mode=mode, pid=target.pid)
        return test.session

    test.connect = AsyncMock(side_effect=connect)
    test.observe = AsyncMock(
        side_effect=[
            dict(observation=str(i), elements=[dict(n=i, role="field", value=value)])
            for i, value in enumerate(("", "", "", "Nimwing"), 1)
        ]
    )
    test.act = AsyncMock(side_effect=[dict(via=via) for via in ("dry-run", "ax-value", "ax-press")])
    return SimpleNamespace(host=host, controller=test, fixture=fixture, target=target, launch=launch)


def test_verified_control(rig):
    result = asyncio.run(test_app.run_control_test(rig.host))
    assert result == dict(
        ok=True, simulated=False, preview_verified=True, typing_verified=True, click_verified=True, closed=True
    )
    rig.host._prompt.assert_awaited_once()
    assert rig.launch.await_args.args == (str(rig.fixture),)
    assert [call.args for call in rig.controller.act.await_args_list] == [
        ("1", 'type #1 "Nimwing"'),
        ("3", 'type #3 "Nimwing"'),
        ("4", "click Press me"),
    ]
    assert all(call.kwargs == {"image": False} for call in rig.controller.observe.await_args_list)
    assert not rig.controller.session and not rig.controller.owner.handle
    rig.target.kill.assert_called_once()


@pytest.mark.parametrize("block", ["missing", "decline", "busy", "simulated", "another_ide"])
def test_refuse_before_launch(rig, block, monkeypatch):
    if block == "missing":
        rig.fixture.unlink()
    if block == "decline":
        rig.host._prompt.side_effect = RuntimeError("declined")
    if block == "busy":
        rig.host.session = {"pid": 123}
    if block == "simulated":
        rig.host.simulated = True
    if block == "another_ide":
        monkeypatch.setattr(Ownership, "take", Mock(side_effect=RuntimeError("busy")))
    result = asyncio.run(test_app.run_control_test(rig.host))
    assert not result["ok"] and result["error"]
    rig.launch.assert_not_awaited()
    if block == "busy":
        assert rig.host.session == {"pid": 123}


def test_mismatched_process_never_observed(rig):
    rig.controller.connect.side_effect = [dict(mode="dry-run", pid=999)]
    result = asyncio.run(test_app.run_control_test(rig.host))
    assert not result["ok"] and result["closed"]
    rig.controller.observe.assert_not_awaited()
    rig.controller.act.assert_not_awaited()


def test_stop_between_read_and_action(rig):
    async def stop(image):
        await rig.host.stop()
        return dict(observation="test", elements=[dict(n=1, role="field")])

    rig.controller.observe.side_effect = stop
    result = asyncio.run(test_app.run_control_test(rig.host))
    assert not result["ok"] and result["closed"]
    rig.controller.act.assert_not_awaited()


@pytest.mark.parametrize("reply", [b"pressed name=unexpected private text\n", TimeoutError()])
def test_no_success_without_verified_press(rig, reply):
    rig.target.stdout.readline.side_effect = [b"ready pid=27\n", reply]
    result = asyncio.run(test_app.run_control_test(rig.host))
    assert result["typing_verified"] and not result["click_verified"]
    assert not result["ok"] and result["closed"]
    assert "private text" not in str(result)


def test_cleanup_on_cancel(rig):
    rig.controller.observe.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(test_app.run_control_test(rig.host))
    assert not rig.controller.session and not rig.controller.owner.handle
    rig.target.kill.assert_called_once()
