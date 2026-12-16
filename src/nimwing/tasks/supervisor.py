"""User-launched tray supervisor. Each worker accepts one request and owns its own review."""

from __future__ import annotations

from contextlib import suppress
import os
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import threading
import time

from .. import VERSION
from . import ipc


class _Worker:
    def __init__(self):
        # A pythonw.exe tray must start the exact console interpreter used by MCP.
        python = Path(sys.executable).resolve().with_name("python.exe")
        self.proc = subprocess.Popen(
            [str(python), "-I", "-B", "-m", "nimwing.tasks.host", "--supervised"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.events = queue.SimpleQueue()
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        with self.proc.stdout as stream:
            for line in stream:
                self.events.put(line.strip().decode("ascii", "replace"))

    def withdraw(self):
        # EOF only withdraws an unclaimed request slot. Never terminate a task.
        self.proc.stdin.close()

    def poll(self):
        return None if self.reader.is_alive() else self.proc.poll()


class Supervisor:
    """Called by the native tray's single message loop. Never waits for a child to exit."""

    def __init__(self):
        self.state = "stopped"
        self.accepting = False
        self.worker = None
        self.failures = []
        self.retry_at = 0
        self.helper = None
        self.release_unconfirmed = False
        self._path = ipc._locator().with_suffix(".supervisor")
        # Public correlation tag for consecutive attended runs, never a credential.
        self._identity = dict(
            pid=os.getpid(), birth=ipc._birth(os.getpid()), version=VERSION, host_session=secrets.token_hex(8)
        )

    def _state(self, state):
        if state != self.state:
            ipc.write(self._path, dict(self._identity, state=state))
            self.state = state

    def start(self):
        if self.accepting or self.worker or self.helper or self.release_unconfirmed:
            return
        self.accepting = True
        self.failures.clear()
        self.retry_at = 0
        self._state("starting")
        self.tick()

    def stop_accepting(self):
        self.accepting = False
        if self.worker:
            self.worker.withdraw()
            if self.state != "busy":
                self._state("stopping")
        elif not self.helper and not self.release_unconfirmed:
            self._state("stopped")

    def exit_ready(self):
        self.stop_accepting()
        return not self.worker and not self.helper and not self.release_unconfirmed

    def confirm_release(self):
        """A local check after abnormal cleanup, never a command to resume or approve work."""
        if self.state == "fault" and not self.worker and not self.helper:
            self.release_unconfirmed = False

    def close(self):
        self.stop_accepting()
        with suppress(OSError, ValueError):
            if ipc.read(self._path).get("pid") == os.getpid():
                self._path.unlink(missing_ok=True)

    def _failure(self):
        now = time.monotonic()
        self.failures = [at for at in self.failures if now - at < 60] + [now]
        if len(self.failures) >= 3 or self.release_unconfirmed:
            self.accepting = False
            self._state("fault")
        elif self.accepting:
            self.retry_at = now + len(self.failures)
            self._state("starting")
        else:
            self._state("stopped")

    def _event(self, event):
        if event == "waiting" and self.accepting:
            self._state("waiting")
        elif event == "busy":
            self._state("busy")
        elif event.startswith("input "):
            import win32api

            # Retain a read-only reference so an unexpected controller exit
            # cannot cause a second worker to start while input is unwinding.
            self.release_unconfirmed = True
            with suppress(win32api.error, ValueError):
                self.helper = win32api.OpenProcess(0x1000, False, int(event[6:]))
        elif event == "released":
            self.release_unconfirmed = False
            if self.helper:
                self.helper.Close()
                self.helper = None

    def tick(self):
        if self.worker:
            code = self.worker.poll()
            while not self.worker.events.empty():
                self._event(self.worker.events.get_nowait())
            if code is None:
                return
            if self.helper:
                import win32process

                status = win32process.GetExitCodeProcess(self.helper)
                if status == 259:  # STILL_ACTIVE
                    return
                self.helper.Close()
                self.helper = None
                self.release_unconfirmed = status != 0
            self.worker.withdraw()
            self.worker = None
            if code or self.release_unconfirmed:
                self._failure()
                return
            if not self.accepting:
                self._state("stopped")
        if self.accepting and time.monotonic() >= self.retry_at:
            self._state("starting")
            try:
                self.worker = _Worker()
            except OSError:
                self._failure()
