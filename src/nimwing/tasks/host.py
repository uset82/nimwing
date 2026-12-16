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


def supervise(job):
    # A blocked UI Automation provider must not keep the task and input alive.
    while not job.terminated.wait(0.25):
        if job.approved and job.state != "paused" and time.monotonic() - job.heartbeat > 30:
            job.lost()
            break


def main(*, wait=False):
    from .. import native_win32
    import os

    native_win32.prepare()
    if wait:
        print("Nimwing is waiting up to two minutes for one IDE task. Review it locally before it starts.", flush=True)
        req = ipc.wait_for_request()
        if req is None:
            return
    else:
        raw = sys.stdin.buffer.read(ipc.LIMIT + 1)
        if len(raw) > ipc.LIMIT:
            return
        req = json.loads(raw)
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
                    server.receipt(job.status())
                finally:
                    finished.set()
    finally:
        owner.release()


if __name__ == "__main__":
    main()
