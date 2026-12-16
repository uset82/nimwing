"""Exercise one-shot host discovery across real Windows processes without desktop input."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

import pytest

from nimwing.tasks import ipc


@pytest.mark.skipif(sys.platform != "win32", reason="Windows local pipes and DPAPI")
def test_separate_process_can_probe_and_submit_once(monkeypatch, tmp_path):
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    request = {"plan": {"test": 1}, "key": secrets.token_hex(32)}
    child = """
import json, os, sys
from pathlib import Path
import pywintypes
from nimwing import VERSION
from nimwing.tasks import ipc

root = Path(sys.argv[1])
ipc.folder = lambda: root
for _ in range(3):
    status = ipc.waiting_status()
    assert status["state"] == "ready" and status["ready"] is True
    assert 0 < status["remaining_seconds"] <= 15

client = ipc.waiting_client()
assert client is not None
cmd = dict(op="submit", version=VERSION, **json.load(sys.stdin))
assert client.call(cmd) == {"queued": True}
assert ipc.waiting_status()["ready"] is False
try:
    reply = client.call(cmd)
except ipc.Busy:
    pass
except (pywintypes.error, OSError) as exc:
    # The one-shot server disconnects the pipe on a rejected request.
    assert exc.winerror in (109, 232, 233)
else:
    assert reply.get("queued") is False
print(os.getpid())
"""
    submitters = []

    def on_ready():
        # Keep the host alive through both calls so process exit cannot mask a duplicate.
        result = subprocess.run(
            [sys.executable, "-B", "-c", child, str(tmp_path)],
            env={**os.environ, "PYTHONPATH": str(Path(ipc.__file__).resolve().parents[2])},
            input=json.dumps(request),
            stdout=subprocess.PIPE,
            text=True,
            check=True,
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        submitters.append(int(result.stdout))

    received = ipc.wait_for_request(timeout=15, on_ready=on_ready)
    assert len(submitters) == 1
    assert received == dict(pid=submitters[0], **request)
    assert ipc.waiting_client() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows local pipes and DPAPI")
def test_restricted_client_handoff_to_inert_controller(monkeypatch, tmp_path):
    """Exercise the transition from a waiting pipe to an owned, queryable channel."""
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    child = """
from pathlib import Path
import os, sys
from nimwing.tasks import ipc

ipc.folder = lambda: Path(sys.argv[1])
def no_children(*args):
    raise ipc.SeparateHostRequired("No child process allowed in this test")
ipc._spawn = no_children
assert sys.stdin.buffer.read(1) == b""
assert ipc.waiting_status()["ready"] is True
controller = ipc.launch({"test": "handoff", "pid": os.getpid()})
assert controller.call({"op": "status"}) == {"verified": True}
assert ipc.waiting_status()["state"] == "missing"
"""
    env = {**os.environ, "PYTHONPATH": str(Path(ipc.__file__).resolve().parents[2])}
    env.pop("LOCALAPPDATA", None)
    with subprocess.Popen(
        [sys.executable, "-B", "-c", child, str(tmp_path)],
        env=env,
        stdin=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    ) as client:
        try:
            request = ipc.wait_for_request(timeout=12, on_ready=client.stdin.close)
            # A Windows venv may launch the actual pipe client via a redirector.
            assert request and request["plan"] == {"test": "handoff", "pid": request["pid"]}
            with ipc.Server(request, lambda cmd: {"verified": cmd == {"op": "status"}}):
                assert client.wait(timeout=15) == 0
        finally:
            if client.poll() is None:
                client.terminate()
