"""One local command channel per interactive logon. JSON only, no arbitrary operations."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time

from .journal import folder, read, write

LIMIT = 196608


class Busy(RuntimeError):
    pass


class SeparateHostRequired(RuntimeError):
    pass


class HandoffUnconfirmed(RuntimeError):
    """The client must inspect status rather than repeat a possibly delivered request."""


@contextmanager
def _handle(h):
    try:
        yield h
    finally:
        h.Close()


def logon():
    import win32api
    import win32security as sec

    mask = sec.SE_GROUP_LOGON_ID
    with _handle(sec.OpenProcessToken(win32api.GetCurrentProcess(), 8)) as token:
        groups = sec.GetTokenInformation(token, sec.TokenGroups)
    return next(sid for sid, flags in groups if flags & mask == mask)


def _locator():
    import win32security

    sid = win32security.ConvertSidToStringSid(logon())
    return folder() / (sid + ".channel")


def _client(pid):
    """Bind a reconnect to the actual IDE process ancestry, never a client-supplied label."""
    from .. import native_win32 as w
    import win32api
    import win32process

    snap = w._k.CreateToolhelp32Snapshot(2, 0)
    parents = {}
    try:
        e = w._ProcessEntry(size=ctypes.sizeof(w._ProcessEntry))
        ok = w._k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            parents[e.pid] = (e.parent_pid, e.exe.casefold())
            ok = w._k.Process32NextW(snap, ctypes.byref(e))
    finally:
        if snap:
            w._k.CloseHandle(snap)
    first = pid
    for _ in range(14):
        parent, exe = parents.get(pid, (0, ""))
        if exe in (
            "antigravity ide.exe",
            "antigravity.exe",
            "agy.exe",
            "workbuddyai-app.exe",
            "codex.exe",
            "claude.exe",
            "claude code.exe",
            "dsh.exe",
            "deepseek.exe",
        ):
            with _handle(win32api.OpenProcess(0x1000, False, pid)) as h:
                path = ctypes.create_unicode_buffer(32768)
                size = ctypes.c_ulong(len(path))
                if not w._k.QueryFullProcessImageNameW(int(h), 0, path, ctypes.byref(size)):
                    raise Busy("Unknown IDE.")
                return hashlib.sha256(path.value.casefold().encode()).hexdigest()
        if not parent or exe in w._ANCESTOR_STOP_EXES:
            break
        pid = parent
    # An unrecognized IDE can supervise its own task until it exits.
    with _handle(win32api.OpenProcess(0x1000, False, first)) as h:
        return f"{first}-{win32process.GetProcessTimes(h)['CreationTime']}"


def _name(nonce):
    return r"\\.\pipe\NimwingTask-" + nonce


def _receive(handle, timeout):
    import win32pipe
    import win32file

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if win32pipe.PeekNamedPipe(handle, 0)[1]:
            err, data = win32file.ReadFile(handle, LIMIT)
            if err:
                break
            return data
        time.sleep(0.012)
    raise TimeoutError("Windows task channel timed out.")


def _packet(key, nonce, data):
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    if len(payload) + 32 > LIMIT:
        raise ValueError("Task message too large.")
    return hmac.digest(key, nonce + payload, "sha256") + payload


def _verify(key, nonce, data):
    if not hmac.compare_digest(data[:32], hmac.digest(key, nonce + data[32:], "sha256")):
        raise Busy("Wrong task owner.")
    return json.loads(data[32:])


def _running(pid):
    import win32api
    import win32process

    try:
        # Use the same limited process query as the executable identity check.
        with _handle(win32api.OpenProcess(0x1000, False, pid)) as h:
            return win32process.GetExitCodeProcess(h) == 259  # STILL_ACTIVE
    except Exception as exc:
        if getattr(exc, "winerror", None) == 87:  # PID no longer exists
            return False
        raise RuntimeError("Cannot verify the local task process.") from None


class Server:
    def __init__(self, bootstrap, callback, *, waiting=False, supervised=False):
        import win32pipe
        import win32security as sec
        import pywintypes

        self.callback = callback
        self.closing = threading.Event()
        self.waiting = waiting
        self.path = _locator().with_suffix(".waiting") if waiting else _locator()
        self.key = bytes.fromhex(bootstrap["key"])
        self.owner = None if waiting else _client(bootstrap["pid"])
        self.name = _name(secrets.token_hex(24))
        attrs = pywintypes.SECURITY_ATTRIBUTES()
        acl = sec.ACL()
        acl.AddAccessAllowedAce(2, 0x1F01FF, logon())
        attrs.SECURITY_DESCRIPTOR.SetSecurityDescriptorDacl(1, acl, 0)
        self.pipe = win32pipe.CreateNamedPipe(
            self.name,
            win32pipe.PIPE_ACCESS_DUPLEX | 0x80000,
            win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | win32pipe.PIPE_REJECT_REMOTE_CLIENTS,
            1,
            LIMIT,
            LIMIT,
            500,
            attrs,
        )
        self.record = dict(name=self.name, pid=os.getpid(), owner=self.owner, key=bootstrap["key"])
        if waiting:
            self.record["mode"] = "supervised" if supervised else "one_shot"
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def __enter__(self):
        write(self.path, self.record)
        self.thread.start()
        return self

    def _loop(self):
        import win32pipe
        import win32file

        h = self.pipe
        while not self.closing.is_set():
            try:
                try:
                    win32pipe.ConnectNamedPipe(h, None)
                except Exception as exc:
                    if getattr(exc, "winerror", 0) != 535:
                        raise
                if self.closing.is_set():
                    break
                pid = win32pipe.GetNamedPipeClientProcessId(h)
                if self.waiting:
                    if not _same_runtime(pid):
                        continue
                elif _client(pid) != self.owner:
                    continue
                nonce = secrets.token_bytes(32)
                win32file.WriteFile(h, nonce)
                cmd = _verify(self.key, nonce, _receive(h, 1))
                if type(cmd) is not dict or cmd.get("op") not in (
                    ("submit", "probe") if self.waiting else ("status", "stop")
                ):
                    continue
                reply = self.callback(cmd, pid) if self.waiting else self.callback(cmd)
                win32file.WriteFile(h, _packet(self.key, b"r" + nonce, reply))
                _receive(h, 1)
            except Exception:
                if self.closing.is_set():
                    break
            finally:
                try:
                    win32pipe.DisconnectNamedPipe(h)
                except Exception:
                    pass

    def receipt(self, result):
        # Only controller-created phase codes, counters and timings. No free-form reason or task text.
        fields = (
            "task_id",
            "state",
            "step",
            "total",
            "connected",
            "ok",
            "metrics",
            "last_verified",
            "pending_phase",
            "reason_code",
        )
        safe = {k: result[k] for k in fields if k in result}
        write(self.path, dict(receipt=safe, owner=self.owner, expires=time.time() + 60))

    def __exit__(self, *exc):
        self.closing.set()
        try:
            if read(self.path).get("name") == self.name:
                self.path.unlink(missing_ok=True)
        except (ValueError, OSError):
            pass
        # Closing a synchronous pipe with a pending ConnectNamedPipe can deadlock.
        import win32file

        try:
            h = win32file.CreateFile(self.name, 0xC0000000, 0, None, 3, 0, None)
            h.Close()
        except Exception:
            pass
        self.thread.join(1.5)
        if not self.thread.is_alive():
            self.pipe.Close()


def discover():
    if sys.platform != "win32":
        return None
    path = _locator()
    if not path.exists():
        return None
    try:
        row = read(path)
    except FileNotFoundError:
        return None
    if "receipt" in row:
        if row["expires"] < time.time() or row["owner"] != _client(os.getpid()):
            return None
    elif not _running(row["pid"]):
        return None
    if _client(os.getpid()) != row["owner"]:
        raise Busy("Another IDE owns the Windows task.")
    return Client(row)


class Client:
    def __init__(self, row):
        self.row = row
        self.receipt_only = "receipt" in row

    def call(self, cmd, timeout=3):
        import win32file
        import win32pipe

        if self.receipt_only:
            return self.row["receipt"]
        key = bytes.fromhex(self.row["key"])
        name = self.row["name"]
        win32pipe.WaitNamedPipe(name, int(timeout * 1000))
        with _handle(win32file.CreateFile(name, 0xC0000000, 0, None, 3, 0, None)) as h:
            if win32pipe.GetNamedPipeServerProcessId(h) != self.row["pid"]:
                raise Busy("Task channel changed.")
            nonce = _receive(h, timeout)
            win32file.WriteFile(h, _packet(key, nonce, cmd))
            result = _verify(key, b"r" + nonce, _receive(h, timeout))
            win32file.WriteFile(h, b"ok")
            return result


def _spawn(args):
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    kwargs = dict(stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return subprocess.Popen(args, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
    except PermissionError:
        # Do not promise independent operation inside a job that may kill the helper on IDE exit.
        import win32api
        import win32job

        if win32job.IsProcessInJob(win32api.GetCurrentProcess(), None):
            raise SeparateHostRequired(
                "This IDE restricts child processes. Open Nimwing Task Host from Start, or run "
                "nimwing task-host --wait-seconds 900 separately. Check nimwing_status.task_host before retrying."
            ) from None
        return subprocess.Popen(args, creationflags=flags, **kwargs)


def _same_runtime(pid, *, tray=False):
    from .. import native_win32 as w
    import win32api

    with _handle(win32api.OpenProcess(0x1000, False, pid)) as h:
        path = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_ulong(len(path))
        if not w._k.QueryFullProcessImageNameW(int(h), 0, path, ctypes.byref(size)):
            return False
        expected = Path(getattr(sys, "_base_executable", sys.executable))
        if tray and Path(path.value).name.casefold() == "pythonw.exe":
            expected = expected.with_name("pythonw.exe")
        return os.path.samefile(path.value, expected)


def _birth(pid):
    import win32api
    import win32process

    with _handle(win32api.OpenProcess(0x1000, False, pid)) as h:
        return win32process.GetProcessTimes(h)["CreationTime"].timestamp()


def _supervisor():
    """Read only the tray's advisory state. Readiness always requires a live pipe probe."""
    from .. import VERSION

    if sys.platform != "win32":
        return "inactive", None
    try:
        row = read(_locator().with_suffix(".supervisor"))
        pid = row["pid"]
        if not _running(pid) or row["birth"] != _birth(pid):
            return "inactive", None
        if not _same_runtime(pid, tray=True):
            return "different_runtime", None
        if row["version"] != VERSION:
            return "different_version", None
        if row["state"] in ("starting", "waiting", "busy", "stopping", "stopped", "fault"):
            tag = row["host_session"]
            if type(tag) is str and len(tag) == 16 and all(c in "0123456789abcdef" for c in tag):
                return row["state"], tag
    except FileNotFoundError:
        return "inactive", None
    except Exception:
        pass
    return "unreadable", None


def _waiting_host():
    try:
        row = read(_locator().with_suffix(".waiting"))
    except FileNotFoundError:
        return None, "missing"
    except Exception:
        return None, "unreadable"
    try:
        if not _running(row["pid"]):
            return None, "expired"
        if not _same_runtime(row["pid"]):
            return None, "different_runtime"
        return Client(row), "registered"
    except Exception:
        return None, "process_unverified"


def waiting_client():
    client, state = _waiting_host()
    if not client and state not in ("missing", "expired"):
        raise Busy(f"Task host registration is {state}. Check the Windows login and Nimwing runtime.")
    return client


def waiting_status():
    """Check the authenticated round trip. Never queue work or expose the locator."""
    from .. import VERSION

    supervisor, tag = _supervisor()
    result = {
        "ready": False,
        "mode": "supervised" if supervisor != "inactive" else "none",
        "supervisor_state": supervisor,
    }
    if tag:
        result["host_session"] = tag
    if sys.platform != "win32":
        return dict(result, state="unsupported")
    client, state = _waiting_host()
    if supervisor in ("different_runtime", "different_version", "unreadable", "busy", "stopped", "stopping", "fault"):
        return dict(result, state=supervisor)
    if client is None:
        return dict(result, state="starting" if supervisor == "starting" and state == "missing" else state)
    result["mode"] = "supervised" if client.row.get("mode") == "supervised" else "one_shot"
    try:
        reply = client.call({"op": "probe"}, timeout=0.8)
        if reply.get("version") != VERSION:
            return dict(result, state="different_version")
        remaining = reply.get("remaining_seconds")
        if reply.get("ready") is True and type(remaining) is int and 0 < remaining <= 1800:
            return dict(result, ready=True, state="ready", remaining_seconds=remaining)
        return dict(result, state="unavailable")
    except Exception:
        return dict(result, state="unreachable")


def wait_for_request(timeout=120, *, on_ready=None, cancelled=None):
    """An explicitly started, one-shot review host. The waiting endpoint cannot control input."""
    import win32api
    import win32event

    # Two launches must not race while checking and replacing the same waiting locator.
    scope = hashlib.sha256(str(_locator()).casefold().encode()).hexdigest()
    with _handle(win32event.CreateMutex(None, False, "Local\\Nimwing.Waiting." + scope)):
        if win32api.GetLastError() == 183 or waiting_client():
            raise Busy("A task host is already waiting.")
        if cancelled is None and _supervisor()[0] != "inactive":
            raise Busy("Use the existing Nimwing Task Host on the Windows tray, or exit it first.")
        return _wait(timeout, on_ready, cancelled)


def _wait(timeout, on_ready, cancelled):
    import queue
    from .. import VERSION

    if not 0 < timeout <= 1800:
        raise ValueError("Choose a wait of up to 1800 seconds.")
    pending = queue.Queue(maxsize=1)
    delivered = threading.Event()
    deadline = time.monotonic() + timeout

    def submit(cmd, pid):
        if cancelled and cancelled():
            raise Busy("Task host is stopping.")
        if cmd == {"op": "probe"}:
            return dict(
                version=VERSION,
                ready=not delivered.is_set(),
                remaining_seconds=max(0, int(deadline - time.monotonic())),
            )
        if cmd.get("version") != VERSION:
            return {"queued": False, "state": "different_version"}
        if delivered.is_set():
            return {"queued": False, "state": "busy"}
        if cmd.get("op") != "submit" or time.monotonic() >= deadline:
            raise Busy("Task host unavailable.")
        request = dict(pid=pid, key=cmd["key"], plan=cmd["plan"])
        delivered.set()
        pending.put_nowait(request)
        return {"queued": True}

    with Server(dict(key=secrets.token_hex(32)), submit, waiting=True, supervised=cancelled is not None):
        if on_ready is not None:
            on_ready()
        while time.monotonic() < deadline and not (cancelled and cancelled()):
            try:
                return pending.get(timeout=min(0.1, max(0, deadline - time.monotonic())))
            except queue.Empty:
                pass
    # If cancellation raced with a successful submit, finish processing that
    # one request. Acknowledged work cannot be discarded or silently retried.
    return pending.get_nowait() if delivered.is_set() else None


def launch(payload, cancelled=lambda: False):
    """Inherited stdin carries the approval request. No secrets or task text in argv."""
    from .. import VERSION

    end = time.monotonic() + 12
    key = secrets.token_hex(32)
    waiting = waiting_client()
    proc = None
    state, _ = _supervisor()
    if state not in ("inactive", "starting", "waiting"):
        raise Busy(f"Nimwing Task Host is {state}. Check the Windows tray and nimwing_status before requesting work.")
    if not waiting:
        if state != "inactive":
            raise Busy("Nimwing Task Host is re-arming. Wait for task_host.ready before requesting work.")
        try:
            proc = _spawn([sys.executable, "-I", "-B", "-m", "nimwing.tasks.host"])
        except SeparateHostRequired:
            # A terminal may still be starting. Only retry discovery, never submit twice.
            until = min(end, time.monotonic() + 1.5)
            while not waiting and not cancelled() and time.monotonic() < until:
                time.sleep(0.075)
                waiting = waiting_client()
            if not waiting:
                raise
    if waiting:
        if cancelled():
            raise RuntimeError("Task stopped before submission.")
        try:
            reply = waiting.call(dict(op="submit", version=VERSION, plan=payload, key=key), timeout=1.5)
        except Exception:
            # The request may have arrived even if the reply was lost. Look for
            # the channel associated with this exact key, without resubmitting.
            end = min(end, time.monotonic() + 6)
        else:
            if reply.get("queued") is False:
                if reply.get("state") == "different_version":
                    raise Busy(
                        "The task host version differs. Reload the host and IDE server from the same installation."
                    )
                raise Busy("A Windows task is already starting. Check nimwing_status.")
    else:
        with proc.stdin as pipe:
            pipe.write(json.dumps(dict(plan=payload, pid=os.getpid(), key=key)).encode())
    while time.monotonic() < end:
        if proc and proc.poll() is not None:
            break
        client = discover()
        if client and client.row.get("key") == key:
            if proc:
                threading.Thread(target=proc.wait, daemon=True).start()
            return client
        time.sleep(0.05)
    if proc and proc.poll() is None:
        proc.terminate()
    if waiting:
        raise HandoffUnconfirmed(
            "Task handoff unconfirmed. Check nimwing_status and the local bar. Do not repeat the task."
        )
    raise RuntimeError("Task controller unavailable. Check the active version and desktop ownership.")
