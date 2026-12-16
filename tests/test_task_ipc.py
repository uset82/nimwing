"""Exercise the real Windows transport without opening apps, arming input or reading a screen."""

import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import threading

import pytest

from nimwing.tasks import ipc

windows = pytest.mark.skipif(sys.platform != "win32", reason="Windows local pipes and DPAPI")


def test_packet_rejects_tampering_and_nonce_reuse():
    key = secrets.token_bytes(32)
    pkt = ipc._packet(key, b"one", {"op": "status"})
    assert ipc._verify(key, b"one", pkt) == {"op": "status"}
    for nonce, data in [(b"two", pkt), (b"one", pkt[:-1])]:
        with pytest.raises(ipc.Busy):
            ipc._verify(key, nonce, data)


@windows
def test_host_discovery_ignores_missing_environment_and_reports_expiry(monkeypatch, tmp_path):
    from win32com.shell import shell, shellcon

    expected = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROFILE, 0, 0)) / ".nimwing" / "Tasks"
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert ipc.folder() == expected
    assert ipc._locator().parent == expected
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    path = ipc._locator().with_suffix(".waiting")
    assert ipc.waiting_status() == {"ready": False, "state": "missing", "mode": "none", "supervisor_state": "inactive"}
    path.write_bytes(b"invalid")
    assert ipc.waiting_status()["state"] == "unreadable"
    ipc.write(path, dict(pid=os.getpid()))
    monkeypatch.setattr(ipc, "_same_runtime", lambda pid: False)
    assert ipc.waiting_status()["state"] == "different_runtime"
    with pytest.raises(ipc.Busy):
        ipc.waiting_client()
    monkeypatch.setattr(ipc, "_running", lambda pid: False)
    assert ipc.waiting_status()["state"] == "expired"
    assert ipc.wait_for_request(timeout=0.05) is None
    assert not path.exists()


def test_delayed_host_and_lost_ack_never_repeat_submission(monkeypatch):
    from unittest.mock import Mock

    channel = Mock(row={})

    def submit(cmd, timeout):
        channel.row["key"] = cmd["key"]
        raise TimeoutError()

    waiting = Mock()
    monkeypatch.setattr(ipc, "_supervisor", lambda: ("inactive", None))
    waiting.call.side_effect = submit
    spawn = Mock(side_effect=ipc.SeparateHostRequired())
    monkeypatch.setattr(ipc, "_spawn", spawn)
    monkeypatch.setattr(ipc, "waiting_client", Mock(side_effect=[None, waiting]))
    monkeypatch.setattr(ipc, "discover", lambda: channel)
    assert ipc.launch({"test": True}) is channel
    waiting.call.assert_called_once()
    spawn.assert_called_once()


def test_cancel_during_startup_never_submits(monkeypatch):
    from unittest.mock import Mock

    waiting = Mock()
    monkeypatch.setattr(ipc, "_supervisor", lambda: ("inactive", None))
    monkeypatch.setattr(ipc, "waiting_client", lambda: waiting)
    with pytest.raises(RuntimeError, match="stopped before submission"):
        ipc.launch({"test": True}, cancelled=lambda: True)
    waiting.call.assert_not_called()


@windows
def test_channel_ownership_and_receipt(monkeypatch, tmp_path):
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    req = dict(pid=os.getpid(), key=secrets.token_hex(32))
    with ipc.Server(req, lambda cmd: {"reply": cmd["op"]}) as server:
        assert ipc.discover().call({"op": "status"}) == {"reply": "status"}
        with monkeypatch.context() as ctx:
            ctx.setattr(ipc, "_client", lambda pid: "other")
            with pytest.raises(ipc.Busy):
                ipc.discover()
        server.receipt({"state": "done", "text": "private", "key": "private", "revision": "private"})
    assert not server.thread.is_alive()
    assert ipc.discover().call({"op": "status"}) == {"state": "done"}


@windows
@pytest.mark.parametrize("abrupt", [False, True])
def test_harmless_controller_survives_requester_exit(tmp_path, abrupt):
    # The parent uses the same creation flags and inherits no open stdio handles from the child.
    child = """
from nimwing.tasks import ipc
from pathlib import Path
import json, sys, time
root = Path(sys.argv[1])
ipc.folder = lambda: root
req = json.load(sys.stdin)
with ipc.Server(req, lambda cmd: {"state":"waiting"}) as server:
    deadline = time.monotonic() + 12
    while ipc._running(req["pid"]) and time.monotonic() < deadline:
        time.sleep(0.02)
    if not ipc._running(req["pid"]):
        server.receipt({"state":"done"})
    else:
        raise TimeoutError
(root / "finished").touch()
"""
    parent = """
from nimwing.tasks import ipc
from pathlib import Path
import os, sys, json, secrets, time
root = Path(sys.argv[1])
ipc.folder = lambda: root
proc = ipc._spawn([sys.executable, "-B", "-c", sys.stdin.read(), str(root)])
with proc.stdin as pipe:
    pipe.write(json.dumps(dict(pid=os.getpid(), key=secrets.token_hex(32))).encode())
deadline = time.monotonic() + 10
while not ipc.discover() and proc.poll() is None and time.monotonic() < deadline:
    time.sleep(0.04)
assert ipc.discover().call({"op":"status"}) == {"state":"waiting"}
if sys.argv[2] == 'True':
    os._exit(42)
"""
    env = {**os.environ, "PYTHONPATH": str(ipc.__file__.rsplit(os.sep, 3)[0])}
    result = subprocess.run(
        [sys.executable, "-B", "-c", parent, str(tmp_path), str(abrupt)],
        input=child,
        env=env,
        text=True,
        timeout=18,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == (42 if abrupt else 0)
    deadline = time.monotonic() + 6
    while not (tmp_path / "finished").exists() and time.monotonic() < deadline:
        time.sleep(0.025)
    assert (tmp_path / "finished").exists()
    assert ipc.read(next(tmp_path.glob("*.channel")))["receipt"] == {"state": "done"}


@windows
def test_one_shot_host(monkeypatch, tmp_path):
    from nimwing import VERSION

    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    result = []
    host = threading.Thread(target=lambda: result.append(ipc.wait_for_request(timeout=5)))
    host.start()
    deadline = time.monotonic() + 4
    while not ipc.waiting_client() and time.monotonic() < deadline:
        time.sleep(0.05)
    client = ipc.waiting_client()
    assert client is not None
    req = dict(plan={"test": 1}, key=secrets.token_hex(32))
    assert client.call(dict(op="submit", version=VERSION, **req)) == {"queued": True}
    host.join(6)
    assert result == [dict(pid=os.getpid(), **req)] and not ipc.waiting_client()


@windows
def test_dormant_input_child():
    from nimwing.tasks.input import InputHelper
    from nimwing.tasks.metrics import Metrics

    events = []
    helper = InputHelper(
        lambda: events.append("pause"), lambda: events.append("stop"), Metrics(), lambda: events.append("lost")
    )
    try:
        helper.start()
    finally:
        helper.close()
    assert helper.proc.returncode == 0 and not events
