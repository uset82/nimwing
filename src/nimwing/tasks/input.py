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
    from ..native import WindowsDesktop

    desktop = WindowsDesktop()
    messages = queue.Queue()
    abort = threading.Event()
    closed = threading.Event()
    results = queue.SimpleQueue()
    dispatch = threading.Lock()
    pause_at = []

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

    def released():
        if pause_at:
            results.put({"event": "released", "start": pause_at.pop(), "end": time.monotonic_ns()})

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
                    desktop.watch(pause, stop)
                    desktop._watch.listener.event_ns = None
                elif not closed.is_set():
                    abort.clear()
                results.put({"event": "ok"})
            elif op == "send":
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
                ok = False
                with dispatch:
                    try:
                        if not abort.is_set() and not closed.is_set():
                            desktop.send(a, lambda: abort.is_set() or closed.is_set())
                            ok = True
                    except (OSError, ValueError, RuntimeError):
                        pass
                    finally:
                        released()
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

    def start(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-B", "-m", "nimwing.tasks.input"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self._read, daemon=True).start()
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

    def resume(self):
        self._request({"op": "resume"})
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
                self.proc.terminate()
                self.proc.wait(timeout=2)
            self.proc.stdout.close()


if __name__ == "__main__":
    _child()
