"""App visibility, restore and launch must be separate from observing or typing."""

import asyncio
import json
import subprocess
from unittest.mock import AsyncMock, Mock

import pytest

from freefall import skydive_open, skydive_session
from freefall.skydive_session import Desktop


@pytest.fixture
def host(monkeypatch):
    d = Desktop(from_ide=True)
    d.owner = Mock()
    d._prompt = AsyncMock()
    d._utility = AsyncMock(return_value={"state": "missing"})
    d.apps = AsyncMock(return_value=[])
    monkeypatch.setattr(skydive_open, "_launch", Mock())
    return d


@pytest.mark.parametrize(
    "bad",
    [
        "",
        ".exe",
        "--fake",
        "https://test",
        r"C:\app.exe",
        "foo/../bar",
        'notepad.exe "file"',
        "calc & foo",
        "calc|echo",
        "a\nb",
        "a;b",
    ],
)
def test_no_paths_arguments_or_shell(host, bad):
    with pytest.raises(ValueError):
        asyncio.run(skydive_open.open_app(host, bad))
    host._prompt.assert_not_awaited()
    skydive_open._launch.assert_not_called()


def test_visible_has_no_side_effects(host):
    host.apps.return_value = ["Notepad.exe"]
    assert asyncio.run(skydive_open.open_app(host, "notisblokk")) == dict(
        ok=True, app="Notepad.exe", state="visible", connected=False
    )
    host._prompt.assert_not_awaited()
    host._utility.assert_not_awaited()
    skydive_open._launch.assert_not_called()


def test_restore_existing_app(host):
    host.apps.side_effect = [[], ["Example.App.exe"]]
    host._utility.return_value = {"state": "restoring"}
    result = asyncio.run(skydive_open.open_app(host, "Example.App"))
    assert result == dict(ok=True, state="restored", app="Example.App.exe", connected=False)
    host._prompt.assert_awaited_once()
    host._utility.assert_awaited_once_with("--restore", "example.app.exe")
    skydive_open._launch.assert_not_called()
    host.owner.release.assert_called_once()


@pytest.mark.parametrize(
    "request_name,launcher,window",
    [("Notepad.exe", "notepad.exe", "Notepad.exe"), ("Calculator", "calc.exe", "CalculatorApp.exe")],
)
def test_launch_waits_for_actual_window(host, request_name, launcher, window):
    host.apps.side_effect = [[], [], [window]]
    result = asyncio.run(skydive_open.open_app(host, request_name))
    assert result == dict(ok=True, state="launched", app=window, connected=False)
    host._prompt.assert_awaited_once()
    skydive_open._launch.assert_called_once_with(launcher)
    host.owner.release.assert_called_once()


@pytest.mark.parametrize("case", ["refuse", "unsupported", "stop", "multiple", "occupied", "simulated"])
def test_no_launch_without_permission_and_unambiguous_target(host, case):
    app = "notepad"
    if case == "refuse":
        host._prompt.side_effect = RuntimeError("declined")
    if case == "unsupported":
        app = "some-other.exe"
    if case == "stop":
        host._prompt.side_effect = lambda *_: setattr(host, "epoch", 1)
    if case == "multiple":
        host._utility.side_effect = RuntimeError("multiple minimized windows")
    if case == "occupied":
        host.session = {"pid": 1}
    if case == "simulated":
        host.simulated = True
    with pytest.raises(RuntimeError):
        asyncio.run(skydive_open.open_app(host, app))
    skydive_open._launch.assert_not_called()
    if case in ("refuse", "stop", "occupied", "simulated"):
        host._utility.assert_not_awaited()
    if host.owner.take.called:
        host.owner.release.assert_called_once()


_PIN = {"ok": True, "hwnd": 481, "pid": 173, "start_time": 133724068989547872}
_FRONT = ("Notepad.exe", _PIN["hwnd"], _PIN["pid"], _PIN["start_time"])


@pytest.mark.parametrize("state", ["visible", "restored", "launched"])
def test_bring_to_front_has_separate_pinned_approval(host, state):
    before = state == "visible"
    host.apps.side_effect = [["Notepad.exe"]] if before else [[], ["Notepad.exe"]]
    discovery = {"state": "restoring" if state == "restored" else "missing"}
    host._utility.side_effect = [_PIN] if before else [discovery, _PIN]
    result = asyncio.run(skydive_open.open_app(host, "Notepad", bring_to_front=True))
    assert result == dict(ok=True, app="Notepad.exe", state=state, connected=False, foreground=True, pid=173)
    assert host._utility.await_args.args == ("--front-target", "Notepad.exe")
    assert host._prompt.await_count == (1 if before else 2)
    assert host._prompt.await_args.kwargs == {"front": _FRONT}
    assert host._prompt.await_args.args[2] == "Bring to front"
    host.owner.take.assert_called_once()
    host.owner.release.assert_called_once()
    assert not host.session


@pytest.mark.parametrize("case", ["multiple", "malformed", "stopped", "declined", "cancelled"])
def test_front_discovery_and_approval_fail_closed(host, case):
    host.apps.return_value = ["Notepad.exe"]
    host._utility.return_value = _PIN
    if case == "multiple":
        host._utility.side_effect = RuntimeError("ambiguous target")
    elif case == "malformed":
        host._utility.return_value = {**_PIN, "hwnd": None}
    elif case == "stopped":

        async def interrupt(*args):
            host.epoch += 1
            return _PIN

        host._utility.side_effect = interrupt
    elif case == "declined":
        host._prompt.side_effect = RuntimeError("denied")
    else:
        host._prompt.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError if case == "cancelled" else RuntimeError):
        asyncio.run(skydive_open.open_app(host, "Notepad", bring_to_front=True))
    host._utility.assert_awaited_once_with("--front-target", "Notepad.exe")
    if case in ("multiple", "malformed", "stopped"):
        host._prompt.assert_not_awaited()
    host.owner.release.assert_called_once()
    skydive_open._launch.assert_not_called()


@pytest.mark.parametrize("ack", [b"foreground", b"yes", b"", b"front-error:Select the intended window"])
def test_prompt_requires_foreground_ack(monkeypatch, ack):
    child = Mock(returncode=0, communicate=AsyncMock(return_value=(ack, b"")))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", AsyncMock(return_value=child))
    d = Desktop()
    request = d._prompt("Reveal?", "Test", "Reveal", front=_FRONT)
    if ack == b"foreground":
        asyncio.run(request)
    else:
        reason = "Select the intended window" if ack.startswith(b"front-error:") else "did not approve"
        with pytest.raises(RuntimeError, match=reason):
            asyncio.run(request)
    assert json.loads(child.communicate.await_args.args[0])["front"] == list(_FRONT)
    assert d.dialog is None


@pytest.mark.parametrize(
    "out,code,success",
    [
        (b'{"ok":true,"foreground":true,"pid":173}', 0, True),
        (b'{"ok":true,"foreground":true,"pid":173}', 1, False),
        (b'{"ok":true,"foreground":true,"pid":123}', 0, False),
        (b'{"ok":true}', 0, False),
        (b'{"ok":false,"error":"Window changed"}', 1, False),
        (b"unreadable", 0, False),
        (None, None, False),
    ],
)
def test_approved_callback_uses_exact_identity_and_checks_result(monkeypatch, out, code, success):
    dialog = pytest.importorskip("freefall.skydive_prompt")
    monkeypatch.setattr(skydive_session, "worker_path", lambda: "our worker.exe")
    run = Mock(return_value=Mock(stdout=out, returncode=code))
    if out is None:
        run.side_effect = subprocess.TimeoutExpired("our worker.exe", 3)
    monkeypatch.setattr(subprocess, "run", run)
    response = dialog._bring_to_front(*_FRONT)
    assert (response == b"foreground") == success
    if not success:
        assert response.startswith(b"front-error:")
    assert run.call_args.args == (["our worker.exe", "--front", *map(str, _FRONT)],)
    assert run.call_args.kwargs["timeout"] == 3 and not run.call_args.kwargs.get("shell")
