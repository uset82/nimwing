"""Isolated task-host tests. No notification icon, real task, IDE profile or startup change."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from unittest.mock import Mock

import pytest

from nimwing import VERSION
from nimwing.tasks import bridge, ipc, supervisor


class Worker:
    def __init__(self):
        self.events = queue.SimpleQueue()
        self.withdrawn = False
        self.code = None

    def withdraw(self):
        self.withdrawn = True

    def poll(self):
        return self.code


@pytest.fixture
def host(monkeypatch, tmp_path):
    monkeypatch.setattr(ipc, "_locator", lambda: tmp_path / "fixture.channel")
    monkeypatch.setattr(ipc, "_birth", lambda pid: 1.0)
    monkeypatch.setattr(ipc, "write", Mock())
    monkeypatch.setattr(supervisor, "_Worker", Worker)
    return supervisor.Supervisor()


def test_listener_rearms_after_every_normal_exit(host):
    host.start()
    for outcome in ("timeout", "decline", "completion", "stop"):
        worker = host.worker
        worker.events.put("waiting")
        host.tick()
        assert host.state == "waiting"
        if outcome != "timeout":
            worker.events.put("busy")
            host.tick()
            assert host.state == "busy"
        worker.code = 0
        host.tick()
        assert worker.withdrawn and host.worker is not worker and host.state == "starting"
    assert not host.failures
    assert not host.exit_ready()
    assert host.state == "stopping" and host.worker.withdrawn
    host.worker.code = 0
    host.tick()
    assert host.state == "stopped" and host.exit_ready()


def test_withdrawal_cannot_kill_or_replay_work(host):
    host.start()
    worker = host.worker
    worker.events.put("busy")
    host.tick()
    assert not host.exit_ready() and not host.accepting
    assert worker.withdrawn and host.state == "busy"
    host.start()
    host.tick()
    assert host.worker is worker and not host.accepting
    worker.code = 0
    host.tick()
    assert host.worker is None and host.exit_ready()


def test_unconfirmed_release_never_rearms_or_exits(host):
    host.start()
    host.release_unconfirmed = True
    host.confirm_release()  # cannot confirm while a worker is running
    host.worker.code = 2
    host.tick()
    assert host.state == "fault" and not host.exit_ready()
    host.start()
    assert host.worker is None and not host.accepting
    host.confirm_release()
    assert host.exit_ready()


def test_crash_loop_requires_explicit_restart(host, monkeypatch):
    now = [0]
    monkeypatch.setattr(supervisor, "time", Mock(monotonic=lambda: now[0]))
    host.start()
    for instant in (0, 61, 64, 67):
        now[0] = instant
        host.tick()
        assert host.worker is not None
        host.worker.code = 2
        host.tick()
        assert host.worker is None
    assert host.state == "fault" and not host.accepting
    now[0] += 90
    host.tick()
    assert host.worker is None
    host.start()
    assert host.worker is not None and not host.failures


def test_process_start_failures_are_throttled(host, monkeypatch):
    spawn = Mock(side_effect=OSError())
    monkeypatch.setattr(supervisor, "_Worker", spawn)
    host.start()
    for _ in range(10):
        host.tick()
    spawn.assert_called_once()
    assert host.state == "starting" and host.worker is None and len(host.failures) == 1


def test_unknown_submission_is_not_replayed_until_exact_status(monkeypatch):
    submit = Mock(side_effect=ipc.HandoffUnconfirmed())
    query = Mock(return_value=None)
    monkeypatch.setattr(bridge, "os", Mock(name="Windows"))
    monkeypatch.setattr(bridge.os, "name", "nt")
    monkeypatch.setattr(bridge, "_query", query)
    monkeypatch.setattr(ipc, "launch", submit)

    async def check():
        client = bridge.Bridge()
        with pytest.raises(ipc.HandoffUnconfirmed):
            await client.start("Draw a cat", "IDE", "cat", "")
        assert (await client.status())["handoff_unconfirmed"] is True
        query.return_value = {"connected": False, "task_id": "earlier"}
        with pytest.raises(ipc.HandoffUnconfirmed):
            await client.start("Draw a cat", "IDE", "cat", "")
        submit.assert_called_once()
        query.return_value = {"connected": True, "task_id": submit.call_args.args[0]["task_id"]}
        assert await client.status() == query.return_value
        assert client.unconfirmed is None

    asyncio.run(check())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows local pipes")
def test_supervisor_status_cannot_fake_a_ready_host(tmp_path, monkeypatch):
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    tray = supervisor.Supervisor()
    tray._state("waiting")
    try:
        assert ipc.waiting_status()["ready"] is False
        ipc.write(tray._path, dict(tray._identity, state="waiting", version="old"))
        assert ipc.waiting_status()["state"] == "different_version"
        ipc.write(tray._path, dict(tray._identity, state="waiting", birth=0))
        assert ipc.waiting_status()["supervisor_state"] == "inactive"
    finally:
        tray.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows process handles and user-sealed state")
def test_isolated_real_supervisor_rearms_and_withdraws(monkeypatch, tmp_path):
    """Use a private directory for both processes and an inert worker after receipt."""
    child = """
import sys, time
from pathlib import Path
from nimwing.tasks import host, ipc
ipc.folder = lambda: Path(sys.argv[1])
req = ipc.wait_for_request(timeout=15, on_ready=lambda:host._notify('waiting'), cancelled=host._stopping)
if req:
    assert req['plan'] == {'fixture':True}
    host._notify('busy')
    with ipc.Server(req, lambda cmd: {'test':'ok'}) as server:
        server.receipt(dict(state='declined',connected=False,pending_phase='none',
                            last_verified=0,reason_code='declined',reason='must not be exposed'))
"""
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    original = subprocess.Popen
    processes = []

    def spawn(args, **kwargs):
        assert Path(args[0]).name == "python.exe"
        assert args[1:] == ["-I", "-B", "-m", "nimwing.tasks.host", "--supervised"]
        process = original(
            [sys.executable, "-B", "-c", child, str(tmp_path)],
            env={**os.environ, "PYTHONPATH": str(Path(ipc.__file__).resolve().parents[2])},
            **kwargs,
        )
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", spawn)
    tray = supervisor.Supervisor()

    def until(predicate):
        end = time.monotonic() + 10
        while time.monotonic() < end:
            tray.tick()
            if predicate():
                return
            time.sleep(0.02)
        pytest.fail(f"Unexpected worker state {tray.state}")

    try:
        tray.start()
        keys = set()
        sessions = set()
        for i in (1, 2):
            until(lambda i=i: len(processes) == i and tray.state == "waiting")
            status = ipc.waiting_status()
            assert status["mode"] == "supervised" and status["ready"] and status["supervisor_state"] == "waiting"
            sessions.add(status["host_session"])
            assert len(sessions) == 1
            slot = ipc.waiting_client()
            assert slot.row["key"] not in keys
            keys.add(slot.row["key"])
            assert slot.call(dict(op="submit", version=VERSION, key="ab" * 32, plan={"fixture": True}))["queued"]
            until(lambda i=i: len(processes) == i + 1)
            assert ipc.discover().call({"op": "status"}) == dict(
                state="declined", connected=False, pending_phase="none", last_verified=0, reason_code="declined"
            )
        until(lambda: tray.state == "waiting")
        tray.stop_accepting()
        until(tray.exit_ready)
        assert all(p.poll() == 0 for p in processes)
        assert ipc.waiting_status()["state"] == "stopped"
        with pytest.raises(ipc.Busy):
            ipc.launch({"test": True})
    finally:
        tray.close()
        for proc in processes:
            proc.stdin.close()
            proc.wait(timeout=5)
    assert not (tmp_path / ipc._locator().with_suffix(".supervisor").name).exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows local pipes")
def test_concurrent_registrations_preserve_first_owner(monkeypatch, tmp_path):
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    cancel = threading.Event()
    ready = threading.Event()
    host = threading.Thread(target=lambda: ipc.wait_for_request(timeout=5, on_ready=ready.set, cancelled=cancel.is_set))
    host.start()
    try:
        assert ready.wait(3)
        first = ipc.waiting_client()
        with pytest.raises(ipc.Busy):
            ipc.wait_for_request(timeout=0.1)
        assert first.row == ipc.waiting_client().row and ipc.waiting_status()["ready"]
    finally:
        cancel.set()
        host.join(timeout=3)
    assert not host.is_alive() and ipc.waiting_client() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows local pipes")
def test_two_requesters_cannot_claim_the_same_listener(monkeypatch, tmp_path):
    monkeypatch.setattr(ipc, "folder", lambda: tmp_path)
    ready = threading.Event()
    cancel = threading.Event()
    received = []
    accepted = []
    gate = threading.Barrier(2, timeout=3)

    def worker():
        received.append(ipc.wait_for_request(timeout=6, on_ready=ready.set, cancelled=cancel.is_set))

    def submit(client, index):
        import pywintypes

        gate.wait()
        try:
            reply = client.call(dict(op="submit", version=VERSION, key="ca" * 32, plan={"fixture": index}))
        except (pywintypes.error, OSError, ipc.Busy):
            # The waiting pipe has already closed or is serving its sole owner.
            return
        if reply.get("queued"):
            accepted.append(index)

    listener = threading.Thread(target=worker)
    listener.start()
    try:
        assert ready.wait(3)
        client = ipc.waiting_client()
        assert client.call(dict(op="submit", version="old")) == {"queued": False, "state": "different_version"}
        assert ipc.waiting_status()["ready"]
        threads = [threading.Thread(target=submit, args=(client, index)) for index in (0, 1)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
            assert not thread.is_alive()
    finally:
        cancel.set()
        listener.join(3)
    assert len(accepted) == len(received) == 1
    assert received[0]["plan"]["fixture"] == accepted[0]
