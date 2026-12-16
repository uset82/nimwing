"""Isolated desktop dispatcher. No task planning or approval path in the child."""

import json
import os
import queue
import subprocess
import sys
import threading
import time


def _write(stream, msg):
    stream.write(json.dumps(msg, allow_nan=False).encode("ascii") + b"\n")
    stream.flush()


def _child():
    from ..native import InputReleaseError, WindowsDesktop

    desktop = WindowsDesktop()
    messages = queue.Queue()
    abort = threading.Event()
    closed = threading.Event()
    results = queue.SimpleQueue()
    dispatch = threading.Lock()
    pause_at = []
    resume_bar = [None]

    def should_pause(kind, msg, point, _vk):
        box = resume_bar[0]
        if box is None or dispatch.locked():
            resume_bar[0] = None
            return True
        # Only the trailing left-button release of Resume may be consumed.
        # A physical move anywhere, including across the bar, always pauses.
        resume_bar[0] = None
        if kind == "mouse" and msg == 0x0202 and point is not None:
            return not (box[0] <= point[0] < box[2] and box[1] <= point[1] < box[3])
        return True

    def pause():
        if not abort.is_set():
            abort.set()
            event_ns = getattr(desktop._watch.listener, "event_ns", None)
            if event_ns is not None:
                pause_at.append(event_ns)
            results.put({"event": "pause"})
            if dispatch.acquire(False):
                try:
                    released()
                finally:
                    dispatch.release()

    def released(confirmed=True):
        if pause_at:
            results.put(
                {"event": "released", "start": pause_at.pop(), "end": time.monotonic_ns() if confirmed else None}
            )

    def stop():
        abort.set()
        results.put({"event": "stop"})

    def receive():
        try:
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb") as stream:
                for line in stream:
                    cmd = json.loads(line)
                    if cmd["op"] == "close":
                        break
                    if cmd["op"] == "cancel":
                        abort.set()
                    else:
                        messages.put(cmd)
        finally:
            closed.set()
            abort.set()
            messages.put(None)

    def output():
        try:
            while True:
                msg = results.get()
                if msg is None:
                    return
                _write(sys.stdout.buffer, msg)
        except OSError:
            closed.set()
            abort.set()
            messages.put(None)

    threading.Thread(target=receive, daemon=True).start()
    writer = threading.Thread(target=output, daemon=True)
    writer.start()
    results.put({"event": "ready"})
    try:
        while not closed.is_set():
            try:
                cmd = messages.get(timeout=0.25)
            except queue.Empty:
                if desktop._watch:
                    desktop._active()
                continue
            if cmd is None:
                break
            op = cmd["op"]
            if op in ("arm", "resume"):
                if op == "arm":
                    desktop.watch(pause, stop, should_pause=should_pause)
                    desktop._watch.listener.event_ns = None
                elif not closed.is_set():
                    box = cmd.get("bar_rect")
                    if isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box):
                        resume_bar[0] = tuple(box)
                    else:
                        resume_bar[0] = None
                    abort.clear()
                results.put({"event": "ok"})
            elif op == "send":
                resume_bar[0] = None
                a = cmd["action"]
                allowed = {
                    "stroke": ("mspaint.exe",),
                    "click": ("notepad.exe",)
                    if a.get("_control") == "AddButton"
                    else ("mspaint.exe", "calculatorapp.exe", "calculator.exe"),
                    "type": ("notepad.exe",),
                }
                if a["_target"]["app"].lower() not in allowed.get(a["op"], ()):
                    break
                step = a.get("_step")
                if a["op"] == "stroke" and (type(step) is not int or step < 1):
                    break

                def motion(at_ns, number=step):
                    results.put({"event": "motion", "step": number, "at": at_ns})

                ok = False
                release_confirmed = True
                with dispatch:
                    try:
                        if not abort.is_set() and not closed.is_set():
                            desktop.send(a, lambda: abort.is_set() or closed.is_set(), on_motion=motion)
                            ok = True
                    except InputReleaseError:
                        # A failed release must never be reported as a clean helper exit.
                        release_confirmed = False
                        raise
                    except (OSError, ValueError, RuntimeError):
                        pass
                    finally:
                        released(release_confirmed)
                results.put({"event": "ok" if ok else "uncertain"})
    finally:
        desktop.close()
        results.put(None)
        writer.join(0.4)


class InputHelper:
    def __init__(self, pause, stop, metrics, lost):
        self.pause, self.stop, self.metrics, self.lost = pause, stop, metrics, lost
        self.proc = None
        self.replies = queue.Queue()
        self.lock = threading.Lock()
        self.closing = False
        self.on_started = None
        self._forced_exit = False

    @property
    def released(self):
        """The isolated dispatcher exited normally after unwinding any held input."""
        return self.proc is not None and not self._forced_exit and self.proc.poll() == 0

    def start(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-m", "nimwing.tasks.input"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self._read, daemon=True).start()
        if self.on_started is not None:
            self.on_started(self.proc.pid)
        self._wait("ready")

    def _read(self):
        try:
            for line in self.proc.stdout:
                m = json.loads(line)
                match m["event"]:
                    case "pause":
                        self.pause()
                    case "stop":
                        self.stop()
                    case "released":
                        self.metrics.takeover(m["start"], m["end"])
                    case "motion":
                        self.metrics.motion(m["step"], m["at"])
                    case other:
                        self.replies.put(other)
        finally:
            self.replies.put("lost")
            if not self.closing:
                self.lost()

    def _wait(self, event="ok"):
        if self.replies.get(timeout=15) != event:
            raise RuntimeError("Input interrupted. Check the result.")

    def _request(self, cmd):
        with self.lock:
            if not self.proc or self.proc.poll() is not None:
                raise RuntimeError("The input helper is unavailable.")
            _write(self.proc.stdin, cmd)

    def arm(self):
        self._request({"op": "arm"})
        self._wait()

    def resume(self, bar_rect=None):
        payload = {"op": "resume"}
        if bar_rect is not None:
            payload["bar_rect"] = list(bar_rect)
        self._request(payload)
        self._wait()

    def send(self, action):
        self._request({"op": "send", "action": action})
        self._wait()

    def cancel(self):
        if self.proc and not self.closing:
            try:
                self._request({"op": "cancel"})
            except (OSError, RuntimeError, ValueError):
                pass

    def close(self):
        self.closing = True
        if self.proc:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._forced_exit = True
                self.proc.terminate()
                self.proc.wait(timeout=2)
            self.proc.stdout.close()


if __name__ == "__main__":
    _child()
