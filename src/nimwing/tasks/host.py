"""Entry point for one supervised Windows task. Controlled only through its inherited request."""

import json
import sys
import threading
import time

from ..session import Ownership
from ..overlay import Overlay
from . import ipc
from .consent import ask
from .controller import Controller
from .input import InputHelper
from .journal import Journal
from .plan import parse_plan
from .windows import Windows


def _notify(event):
    """Private, inherited tray pipe. No user input, IDE payloads or approval path."""
    try:
        print(event, flush=True)
    except (OSError, ValueError):
        # The tray may have exited. Approved work still has independent local controls.
        pass


def _stopping():
    """The tray closes this pipe to withdraw an idle listener. It cannot stop an active task."""
    import msvcrt
    import win32pipe

    try:
        return bool(win32pipe.PeekNamedPipe(msvcrt.get_osfhandle(sys.stdin.fileno()), 0)[1])
    except Exception:
        return True


def supervise(job):
    # A blocked UI Automation provider must not keep the task and input alive.
    while not job.terminated.wait(0.25):
        if job.approved and job.state != "paused" and time.monotonic() - job.heartbeat > 30:
            job.lost()
            break


def main(*, wait=False, timeout=120, supervised=False):
    from .. import native_win32
    import os

    if wait:

        def ready():
            if supervised:
                _notify("waiting")
                return
            print(
                f"Nimwing is listening for one IDE task for up to {timeout} seconds. Review it locally before it starts.",
                flush=True,
            )

        req = ipc.wait_for_request(timeout=timeout, on_ready=ready, cancelled=_stopping if supervised else None)
        if req is None:
            if not supervised:
                print("Task host expired without receiving a task.", flush=True)
            return
        if supervised:
            _notify("busy")
    else:
        raw = sys.stdin.buffer.read(ipc.LIMIT + 1)
        if len(raw) > ipc.LIMIT:
            return
        req = json.loads(raw)
    native_win32.prepare()
    data = req["plan"]
    plan = parse_plan(data["plan"])
    task_id = data["task_id"]
    if not data["goal"].isprintable() or len(data["goal"]) > 130:
        return
    client = data["client"][:32]
    owner = Ownership()
    owner.take()
    try:
        job = Controller(task_id, plan, Journal(task_id, plan), data["recovery"])
        job.bar = Overlay(client + " · " + task_id[:8], data["goal"], job.pause, job.resume, job.lost)
        job.bar.on_user_stop = job.stop
        job.input = InputHelper(job.pause, job.stop, job.metrics, job.lost)
        if supervised:
            job.input.on_started = lambda pid: _notify(f"input {pid}")
        with ipc.Server(req, job.command) as server:
            with native_win32.physical():
                job.adapter = Windows(job.dispatch, job.cancelled)

                # A rapid Stop must still be effective if a UIA provider hangs.
                def watchdog():
                    supervise(job)
                    if not finished.wait(6):
                        os._exit(2)

                finished = threading.Event()
                threading.Thread(target=watchdog, daemon=True).start()
                try:
                    job.run(lambda: ask(plan, data["goal"], client, job.recovering, job.terminated.is_set, job.step))
                    if supervised and job.input.released:
                        _notify("released")
                    server.receipt(job.status())
                finally:
                    finished.set()
    finally:
        owner.release()


if __name__ == "__main__":
    if sys.argv[1:] == ["--supervised"]:
        main(wait=True, timeout=1800, supervised=True)
    else:
        main()
