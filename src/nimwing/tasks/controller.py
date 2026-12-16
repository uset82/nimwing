"""One foreground task. The local controller, never the IDE, owns dispatch."""

from __future__ import annotations

import threading
import time

from .metrics import Metrics
from .windows import Blocked, Moved

_TERMINAL = {"done", "stopped", "interrupted", "declined", "failed"}


class Halt(Exception):
    pass


class Controller:
    def __init__(self, task_id, plan, journal, recovering=False):
        self.task_id = task_id
        self.plan = plan
        self.steps = plan.steps
        self.journal = journal
        self.recovering = recovering
        self.metrics = Metrics()
        self.terminated = threading.Event()
        self.paused = threading.Event()
        self.resume_requested = threading.Event()
        self.stop_requested = False
        self.state = "review"
        self.reason = "Review the exact task on Windows."
        self.input = self.bar = self.adapter = None
        self.step = 0
        self.approved = False
        self.dispatched = False
        self.guard = threading.RLock()
        self.approved_at = 0
        self.heartbeat = time.monotonic()

    def status(self):
        with self.guard:
            return dict(
                task_id=self.task_id,
                revision=self.plan.revision,
                last_verified=self.step,
                state=self.state,
                step=self.step,
                total=len(self.steps),
                connected=self.state not in _TERMINAL,
                ok=self.state == "done",
                reason=self.reason,
                metrics=self.metrics.snapshot(),
            )

    def command(self, msg):
        if msg == {"op": "stop"}:
            self.stop()
        elif msg != {"op": "status"}:
            raise ValueError("Unknown task command.")
        return self.status()

    def cancelled(self):
        return self.paused.is_set() or self.terminated.is_set()

    def pause(self):
        with self.guard:
            if self.terminated.is_set() or not self.approved or self.paused.is_set():
                return
            self.paused.set()
            self.state = "pausing"
        if self.input:
            self.input.cancel()

    def resume(self):
        if self.state == "paused" and not self.terminated.is_set():
            self.resume_requested.set()

    def stop(self):
        with self.guard:
            if self.state in _TERMINAL:
                return
            self.stop_requested = True
        self.lost()

    def lost(self):
        self.terminated.set()
        if self.input:
            self.input.cancel()

    def display(self, state, detail, point=None, path=None):
        self.heartbeat = time.monotonic()
        if self.terminated.is_set():
            raise Halt()
        if state != "paused" and self.paused.is_set():
            raise Blocked("Paused by user.")
        count = min(len(self.steps), self.step + 1)
        self.reason = detail
        self.state = state
        stamp = self.bar.update(state, f"{count}/{len(self.steps)}  ·  {detail}", point, task_update=True, path=path)
        if not stamp:
            raise Halt()
        return stamp

    def _wait_resume(self, reason):
        self.pause()
        self.resume_requested.clear()
        start = time.monotonic_ns()
        self.metrics.paused(self.display("paused", reason[:105]))
        while not self.resume_requested.wait(0.05):
            if self.terminated.is_set() or time.monotonic_ns() - start > 300_000_000_000:
                raise Halt()
        if self.terminated.is_set():
            raise Halt()
        self.metrics.exclude("user", start, time.monotonic_ns())
        self.heartbeat = time.monotonic()
        self.paused.clear()
        self.input.resume()
        self.display("checking", "Checking the current document")

    def dispatch(self, action):
        if self.cancelled():
            raise Blocked("Paused before input.")
        op = action["op"]
        point = (action["x"], action["y"]) if "x" in action else None
        path = action.get("points") or ([point] if point else None)
        self.display(
            "running",
            {
                "stroke": "Drawing in Paint",
                "click": "Selecting the verified control",
                "type": "Writing the approved note",
            }[op],
            point,
            path,
        )
        if self.cancelled():
            raise Blocked("Paused before input.")
        if not self.dispatched:
            self.metrics.ready(self.step + 1)
        self.dispatched = True
        self.input.send(action)
        if self.cancelled():
            raise Blocked("Paused during input.")
        self.display("checking", "Verifying the result")

    def _bind(self, n):
        past = self.steps[:n]
        app = next(s["app"] for s in reversed(past) if s["op"] == "open")
        paths = [s["points"] for s in past if s["op"] == "stroke"]
        self.adapter.bind(app, self.journal.record["bindings"][app], paths)

    def _execute(self, index, step, check_first, rebind):
        self.dispatched = False
        n = index + 1
        if step["op"] == "open":
            if check_first and self.journal.record["pending"] == n:
                fp = self.adapter.inspect_launch(step["app"])
            else:
                self.display("running", "Opening " + step["app"].title())
                self.journal.pending(n)
                if self.cancelled():
                    raise Halt() if self.terminated.is_set() else Blocked("Check the app launch.")
                self.metrics.ready(n)
                self.dispatched = True
                fp = self.adapter.open(step["app"])
            self.metrics.verifying(n)
            self.journal.verify(n, step["app"], fp)
        else:
            if rebind:
                self._bind(index)
            if check_first:
                verdict = self.adapter.inspect(step)
                if verdict == "complete":
                    self.metrics.verifying(n)
                    self.journal.verify(n)
                    self.adapter.commit(step)
                    return
                if verdict != "absent":
                    raise Blocked("Check the unfinished step. Nimwing will not repeat uncertain input.")
            self.journal.pending(n)
            self.adapter.perform(step, lambda: self.metrics.verifying(n))
            if self.cancelled():
                raise Blocked("Paused during verification.")
            self.journal.verify(n)
            self.adapter.commit(step)

    def _run_steps(self):
        row = self.journal.record
        self.step = row["verified"]
        rebind = self.recovering
        check_first = bool(row["pending"])
        retries = 0
        while self.step < len(self.steps):
            if self.terminated.is_set():
                raise Halt()
            if self.paused.is_set():
                self._wait_resume("Paused by user. Resume here to check the task.")
                rebind = True
            index = self.step
            step = self.steps[index]
            n = index + 1
            self.metrics.started(n)
            self.heartbeat = time.monotonic()
            try:
                self._execute(index, step, check_first, rebind)
            except Halt:
                raise
            except Exception as exc:
                self.metrics.interrupted(n)
                if self.terminated.is_set():
                    raise Halt() from None
                # Only re-locate before dispatch. Anything sent must be checked against the actual document.
                check_first = row["pending"] == n and (check_first or self.dispatched)
                rebind = True
                if not self.paused.is_set() and retries < 2 and (isinstance(exc, Moved) or check_first):
                    retries += 1
                    self.display("checking", "Checking the target again")
                    time.sleep(0.09 * retries)
                    continue
                reason = (
                    str(exc)
                    if isinstance(exc, Blocked)
                    else "Cannot verify this step. Check the app and resume locally."
                )
                self._wait_resume(reason)
                retries = 0
                continue
            self.metrics.verified(n)
            self.step = n
            retries = 0
            check_first = rebind = False

    def run(self, ask):
        state, reason = "failed", "Controller unavailable."
        try:
            if self.recovering:
                try:
                    self.step = self.journal.load()["verified"]
                except (ValueError, KeyError, OSError):
                    reason = "Recovery unavailable. Supply the original plan and a current recovery ID."
                    return
            self.input.start()
            self.bar.start()
            self.bar.update("checking", "Waiting for local task approval")
            if not self.bar.capture_excluded:
                raise Halt()
            approved = ask()
            if not approved:
                state, reason = "declined", "Task declined or expired."
                return
            self.approved = True
            self.approved_at = approved
            self.metrics.approved(approved)
            self.metrics.presented(self.display("running", "Starting the approved task"))
            if not self.recovering:
                self.journal.begin()
            self.input.arm()
            self._run_steps()
            if self.terminated.is_set():
                raise Halt()
            state, reason = "done", "All steps verified."
            self.bar.update("done", "All steps verified", task_update=True)
            self.terminated.wait(0.9)
        except Exception:
            state, reason = "interrupted", "Control ended. Check task status and the last result before recovery."
        finally:
            self.terminated.set()
            self.input.cancel()
            try:
                self.input.close()
            finally:
                self.bar.close()
            if self.stop_requested:
                state, reason = "stopped", "Stopped locally or by the initiating IDE."
            if state in ("done", "stopped"):
                self.journal.clear()
            self.state, self.reason = state, reason
