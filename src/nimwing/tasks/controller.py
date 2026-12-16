"""One foreground task. The local controller, never the IDE, owns dispatch."""

from __future__ import annotations

import threading
import time

from .metrics import Metrics
from .windows import Blocked, LaunchCancelled, Moved

_TERMINAL = {"done", "stopped", "interrupted", "declined", "failed"}


class Halt(Exception):
    pass


class LaunchInterrupted(Exception):
    """The remaining launch cannot be safely verified by pressing Resume."""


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
        self.reason_code = "review"
        self.input = self.bar = self.adapter = None
        self.step = 0
        self.approved = False
        self.dispatched = False
        self.guard = threading.RLock()
        self.approved_at = 0
        self.heartbeat = time.monotonic()

    def _phase(self):
        row = self.journal.record
        n = row["pending"] if row else None
        if n is None:
            return None
        if self.steps[n - 1]["op"] == "open":
            # Older checkpoints did not distinguish preparation from a launch.
            return row.get("launch_phase", "launch_possible")
        return "input_pending"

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
                reason_code=self.reason_code,
                pending_phase=self._phase(),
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
            self.reason_code = "user_pause"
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

    def display(self, state, detail, point=None, path=None, *, code=None):
        self.heartbeat = time.monotonic()
        if self.terminated.is_set():
            raise Halt()
        if state != "paused" and self.paused.is_set():
            raise Blocked("Paused by user.")
        self.reason = detail
        self.reason_code = code or state
        self.state = state
        title = f"{self.step}/{len(self.steps)} verified"
        if phase := self._phase():
            title += " · " + phase.replace("_", " ")
        if code:
            title += " · " + code
        stamp = self.bar.update(state, f"{title} · {detail}"[:180], point, task_update=True, path=path)
        if not stamp:
            raise Halt()
        return stamp

    def _wait_resume(self, reason, code="user_pause"):
        self.pause()
        self.resume_requested.clear()
        start = time.monotonic_ns()
        stamp = self.display("paused", reason[:105], code=code)
        self.metrics.presented(stamp)  # A takeover can precede the very first scheduled frame.
        self.metrics.paused(stamp)
        while not self.resume_requested.wait(0.05):
            if self.terminated.is_set() or time.monotonic_ns() - start > 300_000_000_000:
                raise Halt()
        if self.terminated.is_set():
            raise Halt()
        self.metrics.exclude("user", start, time.monotonic_ns())
        self.metrics.resumed(self.step + 1)
        self.heartbeat = time.monotonic()
        self.paused.clear()
        bar_rect = getattr(self.bar, "rect", None)
        if isinstance(bar_rect, (tuple, list)) and len(bar_rect) == 4 and all(type(v) is int for v in bar_rect):
            self.input.resume(tuple(bar_rect))
        else:
            self.input.resume()
        if not self.cancelled():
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
        if op == "click" and action.get("_control"):
            self.adapter.recheck_click(action)
            if action["_control"] == "AddButton":
                self.journal.launch_phase(self.step + 1, "tab_possible")
            if self.cancelled():
                raise Blocked("Paused before input.")
        if op == "stroke":
            action = dict(action, _step=self.step + 1)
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
            if self._phase() in ("launch_possible", "tab_possible"):
                self.display("checking", "Checking the original launch")
                fp = self.adapter.inspect_launch(step["app"])
            else:
                self.journal.pending(n, preparing=True)
                self.display("running", "Opening " + step["app"].title())
                self.adapter._prepare_launch(step["app"])
                if self.cancelled():
                    raise Blocked("Paused before launch.")
                self.journal.launch_phase(n, "launch_possible")
                self.metrics.ready(n)
                self.dispatched = True
                try:
                    fp = self.adapter.open(step["app"], lambda stamp: self.metrics.launch_attempt(n, stamp))
                except LaunchCancelled:
                    # We still own the call site. A crash *before* this rollback
                    # leaves the sealed record uncertain, never safe to repeat.
                    self.dispatched = False
                    self.journal.launch_phase(n, "preparing")
                    raise
            if self.cancelled():
                raise Blocked("Paused while checking the original launch.")
            self.metrics.bound(n)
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
                continue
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
                if step["op"] == "open":
                    possible = self._phase() in ("launch_possible", "tab_possible")
                    if possible:
                        if retries >= 2:
                            raise LaunchInterrupted("launch_unconfirmed") from None
                        retries += 1
                    if self.paused.is_set():
                        # An actual takeover always needs local Resume. Prepare
                        # again only if the durable marker says no call was made.
                        continue
                    if not possible:
                        raise LaunchInterrupted("launch_prepare_failed") from None
                    self.terminated.wait(0.09 * retries)
                    continue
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
                self._wait_resume(reason, "user_pause" if self.paused.is_set() else "check_required")
                retries = 0
                continue
            self.metrics.verified(n)
            self.step = n
            retries = 0
            check_first = rebind = False

    def run(self, ask):
        state, reason = "failed", "Controller unavailable."
        code = None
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
            # Arm immediately after local consent, ahead of rendering or disk writes.
            self.input.arm()
            try:
                self.metrics.presented(self.display("running", "Starting the approved task"))
            except Blocked:
                if not self.paused.is_set():
                    raise
            if not self.recovering:
                self.journal.begin()
            self._run_steps()
            if self.terminated.is_set():
                raise Halt()
            state, reason = "done", "All steps verified."
            self.bar.update("done", "All steps verified", task_update=True)
            self.terminated.wait(0.9)
        except LaunchInterrupted as exc:
            code = str(exc)
            state = "interrupted"
            reason = (
                "App launch uncertain. Inspect the window before starting a new task."
                if code == "launch_unconfirmed"
                else "Launch preparation failed. Check the app and recover with fresh approval."
            )
            self.reason, self.reason_code = reason, code
            try:
                self.bar.update(
                    "stopped",
                    f"{self.step}/{len(self.steps)} verified · {self._phase() or 'preparing'} · {code} · {reason}",
                    task_update=True,
                )
                self.terminated.wait(0.9)
            except (OSError, RuntimeError):
                pass  # A lost bar must not prevent the interrupted task receipt.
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
            self.reason_code = state if self.stop_requested else code or state
