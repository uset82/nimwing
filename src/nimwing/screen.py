"""One IDE-owned desktop session. Only selected observations cross the MCP pipe.

A native input monitor can set the cancellation event even while the IDE is
busy. Sampling, the bar and one action writer share this session. Neither the
bar nor the sampler can issue or consume the IDE's single-use observations.
"""

from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass
import hashlib
import io
import re
import secrets
import threading
import time

from PIL import Image, ImageChops

from freefall import commands
from freefall.safety.gate import SafetyGate

IDLE_SECONDS = 300
REVIEW_SECONDS = 35
_WATCH_INTERVAL = 0.30
_START_SETTLE_SECONDS = 1.5
_RESUME_SETTLE_SECONDS = 2.0
_IDLE_MOUSE_DEADZONE = 12
_WM_MOUSEMOVE = 0x0200
_MOUSE_BUTTON_DOWN = frozenset({0x0201, 0x0204, 0x0207, 0x020B})
_MOUSE_BUTTON_UP = frozenset({0x0202, 0x0205, 0x0208, 0x020C})
_VK_ESCAPE = 0x1B
_NAV = {"tab", "up", "down", "left", "right", "home", "end", "pageup", "pagedown", "escape"}
_KEYS = _NAV | {"return", "space", "backspace", "delete"}
_OPS = {"click", "double", "drag", "type", "press", "scroll"}


@dataclass
class View:
    token: str
    generation: int
    display: dict
    image: Image.Image
    focus: dict
    sampled: float


def _jpeg(image):
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=85)
    if out.tell() > 12 * 1024 * 1024:
        raise ValueError("Display image is too large. Choose a smaller display.")
    return base64.b64encode(out.getvalue()).decode("ascii")


def _difference(a, b):
    return ImageChops.difference(a, b).getbbox() is not None


def _parse(line, display):
    if not line or not line.isprintable() or len(line) > 500:
        raise ValueError("Provide one printable desktop command.")
    line = re.sub(r"^point\s+to\s+", "show ", line.strip(), flags=re.I)
    head = line.split()
    if not head or head[0] not in _OPS | {"show"}:
        raise ValueError("Use show X Y, click X Y, double X Y, drag X Y X Y, scroll X Y 0 DY, type or press.")
    op = head[0]
    line = "click " + " ".join(head[1:]) if op == "show" else line
    cmd = commands.parse_line(line, width=display["width"], height=display["height"])
    if not isinstance(cmd, commands.Command) or cmd.verb not in _OPS:
        raise ValueError("Invalid command or coordinates outside the observed display.")
    a = cmd.args
    raw = {"op": op}
    expected = {"click": 3, "show": 3, "double": 3, "drag": 5, "scroll": 5, "press": 2}
    if op in expected and len(head) != expected[op]:
        raise ValueError("Use a single action with no extra arguments.")
    if op == "type":
        s = a.get("text", "")
        if not 0 < len(s) <= 40 or not s.isprintable() or len(s.encode("utf-16-le")) > 80:
            raise ValueError("Use 1–40 printable characters per reviewed typing action.")
        raw["text"] = s
    elif op == "press":
        if len(a["keys"]) != 1 or a["keys"][0] not in _KEYS:
            raise ValueError("Use one navigation key, return, space, backspace or delete.")
        raw["key"] = a["keys"][0]
    else:
        x, y = (a["x1"], a["y1"]) if op == "drag" else (a["x"], a["y"])
        raw.update(x=x + display["x"], y=y + display["y"])
        if op == "drag":
            raw.update(to_x=a["x2"] + display["x"], to_y=a["y2"] + display["y"])
        if op == "scroll":
            if a["dx"] or not 0 < abs(a["dy"]) <= 2400:
                raise ValueError("Use vertical scroll X Y 0 DY, with 1–2400 units. Positive moves down.")
            raw["delta"] = -a["dy"]
    return cmd, raw


class Screen:
    def __init__(self, desktop, mode, task, client, *, native=None, overlay_factory=None):
        if native is None:
            from .native import WindowsDesktop

            native = WindowsDesktop()
        if overlay_factory is None:
            from .overlay import Overlay

            overlay_factory = Overlay
        self.d = desktop
        self.native = native
        self.loop = asyncio.get_running_loop()
        self.mode = mode
        self.sid = secrets.token_hex(4)
        self.client = client
        self.task = task
        self.guard = threading.Lock()
        self.cancel = threading.Event()
        self.stopped = False
        self.generation = 0
        self.approval = None
        self.view = None
        self.watch = None
        self.pending = None
        self.results = {}
        self.requests = {}
        self.latest = None
        self.last_seen = time.monotonic()
        self.focus_display = None
        self.frames = 0
        self.changes = 0
        self.stamp = None
        self.displays = []
        self.ready = False
        self.bar = overlay_factory(f"{client[:17]} · {self.sid}", task, self.pause, self.resume, self.stop)
        self.closed = False
        self.reason = ""
        self.sampling = asyncio.Lock()
        self._client_pids: frozenset[int] = frozenset()
        self._settle_until = 0.0
        self._anchor: tuple[int, int] | None = None

    def _busy(self) -> bool:
        return bool(self.approval or (self.pending and not self.pending.done()))

    def _should_pause(self, kind: str, msg: int | None, point: tuple[int, int] | None, vk: int | None) -> bool:
        """Keep instant takeover during actions while avoiding self-pause after Allow/Resume or IDE chat typing."""
        if self.stopped or self.cancel.is_set():
            return False
        if self._busy():
            return True
        if kind == "key":
            if vk == _VK_ESCAPE:
                return True
            if self._client_pids:
                try:
                    if self.native.foreground_pid() in self._client_pids:
                        return False
                except Exception:
                    pass
            return True
        if kind == "mouse":
            if msg is None:
                return True
            if time.monotonic() < self._settle_until:
                if msg == _WM_MOUSEMOVE or msg in _MOUSE_BUTTON_UP:
                    if point is not None:
                        self._anchor = point
                    return False
                if msg in _MOUSE_BUTTON_DOWN and point is not None and self._client_pids:
                    try:
                        if self.native.window_pid(*point) in self._client_pids:
                            self._anchor = point
                            return False
                    except Exception:
                        pass
                return True
            if msg == _WM_MOUSEMOVE and point is not None:
                if self._anchor is None:
                    self._anchor = point
                    return False
                if abs(point[0] - self._anchor[0]) + abs(point[1] - self._anchor[1]) < _IDLE_MOUSE_DEADZONE:
                    return False
            return True
        return True

    def _alive(self, g):
        if self.stopped or self.cancel.is_set() or g != self.generation:
            raise RuntimeError("Nimwing paused or stopped. Only you can resume on the floating bar. Observe again.")

    def _post(self, fn, *args):
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(fn, *args)

    def pause(self):
        with self.guard:
            if self.stopped or self.cancel.is_set():
                return
            self.cancel.set()
            self.generation += 1
            self.approval = None
            self._settle_until = 0.0
            self._anchor = None
        self._post(self._paused)

    def _paused(self):
        self.view = None
        self.stamp = None
        if not self.stopped and self.cancel.is_set():
            self._update("paused", "Capture off · Resume here to continue")

    def resume(self):
        self._post(self._resume, self.generation)

    def _resume(self, g):
        if self.stopped or not self.ready or not self.cancel.is_set() or g != self.generation:
            return
        if self.pending and not self.pending.done():
            self._update("paused", "Canceling the last action · Try Resume again")
            return
        self.pending = None
        self.last_seen = time.monotonic()
        self.view = None
        self.stamp = None
        with self.guard:
            if self.stopped:
                return
            self._settle_until = time.monotonic() + _RESUME_SETTLE_SECONDS
            self._anchor = None
            self.generation += 1
            self.cancel = threading.Event()
        self._update("checking", "Checking the current screen")

    def approve(self):
        with self.guard:
            pending = self.approval
            if not pending or self.stopped or self.cancel.is_set() or pending[0] != self.generation:
                return False
            self.approval = None
        self._post(pending[1].set)
        return True

    def stop(self, reason="Desktop session stopped."):
        with self.guard:
            if self.stopped:
                return
            self.stopped = True
            self.generation += 1
            self.cancel.set()
            self.approval = None
            self.reason = reason
        self._post(lambda: self.loop.create_task(self._finish()))

    async def _finish(self):
        if self.d.screen is self:
            await self.d.stop()
            if not self.d.session:
                self.d.reason = self.reason

    def _update(self, state, detail="", point=None, clicked=False):
        if self.stopped:
            return
        try:
            self.bar.update(state, detail, point, clicked)
        except Exception:
            self.stop("Floating controls became unavailable.")
            raise RuntimeError("The floating controls stopped.") from None

    @property
    def state(self):
        if self.stopped:
            return "stopped"
        if self.cancel.is_set():
            return "paused"
        if self.approval:
            return "review"
        return "active" if self.mode == "drive" else "preview"

    def status(self):
        return dict(
            connected=self.ready and not self.stopped,
            scope="desktop",
            session_id=self.sid,
            client=self.client,
            mode=self.mode,
            state=self.state,
            displays=self.displays,
            display=self.focus_display,
            samples=self.frames,
            changes=self.changes,
            capture_excluded=getattr(self.bar, "capture_excluded", False),
            operation=self.results.get(self.latest),
            simulated=False,
            reason=self.reason,
        )

    async def start(self):
        self.displays = self.native.displays()
        if not self.displays:
            raise RuntimeError("No active Windows displays.")
        self.focus_display = self.displays[0]["id"]
        drive = self.mode == "drive"
        await self.d._prompt(
            "Allow desktop control?" if drive else "Allow desktop preview?",
            f"{self.client} requests all {len(self.displays)} visible displays. Nimwing watches locally. "
            "Screenshots sent to the IDE may reach its AI provider and include unrelated windows. "
            + (
                "The IDE can move your mouse, click, drag and type. Move the mouse to pause. "
                if drive
                else "No input will be sent. "
            )
            + "Use the floating controls or double Esc to stop. Five idle minutes ends access.",
            "Allow desktop control" if drive else "Allow preview",
            self.task,
        )
        if self.stopped or self.d.screen is not self:
            raise RuntimeError("Session stopped.")
        self.bar.start()
        if not self.bar.capture_excluded:
            raise RuntimeError("Windows cannot exclude Nimwing controls from captures. Use app-only mode.")
        if self.stopped or self.native.displays() != self.displays:
            raise RuntimeError("Desktop changed. Connect again.")
        if hasattr(self.native, "client_pids"):
            try:
                self._client_pids = self.native.client_pids()
            except Exception:
                self._client_pids = frozenset()
        self._settle_until = time.monotonic() + _START_SETTLE_SECONDS
        self._anchor = None
        if drive and getattr(self.native, "supports_pause_filter", False):
            self.native.watch(self.pause, self.stop, self.approve, should_pause=self._should_pause)
        else:
            self.native.watch(self.pause if drive else lambda: None, self.stop, self.approve)
        self.ready = True
        self.last_seen = time.monotonic()
        self._update(self.state, "Waiting for the IDE")
        self.watch = asyncio.create_task(self._monitor())
        return self.status()

    def _read(self, display, g):
        self._alive(g)
        if self.native.displays() != self.displays:
            self.stop("Display configuration changed. Reconnect to approve it.")
            raise RuntimeError("Display configuration changed.")
        self._alive(g)
        frame = self.native.grab(display)
        self._alive(g)
        if frame.size != (display["width"], display["height"]):
            self.stop("Windows returned an unexpected display size.")
            raise RuntimeError("Display size mismatch.")
        return frame

    async def _frame(self, display, g):
        async with self.sampling:
            return await asyncio.to_thread(self._read, display, g)

    async def _monitor(self):
        try:
            while not self.stopped:
                if time.monotonic() - self.last_seen >= IDLE_SECONDS:
                    self.stop("Five-minute timeout. Reconnect for a fresh view.")
                    return
                if not self.cancel.is_set():
                    g = self.generation
                    try:
                        for display in self.displays:
                            frame = await self._frame(display, g)
                            self._alive(g)
                            self.frames += 1
                            if display["id"] == self.focus_display:
                                sample = frame.resize((160, 90)).convert("L")
                                if self.stamp is None:
                                    # A late first frame must never erase a marker just shown by an action.
                                    if self.pending is None:
                                        self._update(self.state, "Observing · " + self.focus_display)
                                elif _difference(self.stamp, sample):
                                    self.changes += 1
                                self.stamp = sample
                            del frame
                    except Exception:
                        if g == self.generation and not self.cancel.is_set():
                            raise
                await asyncio.sleep(_WATCH_INTERVAL)
        except Exception:
            self.stop("Desktop monitoring ended. Check the display and reconnect.")

    async def observe(self, display, image, wait_for_change_ms=0):
        if not self.ready:
            raise RuntimeError("Wait for local approval.")
        g = self.generation
        self._alive(g)
        if self.pending and not self.pending.done():
            raise RuntimeError("An action is pending. Check nimwing_status first.")
        target = next((m for m in self.displays if m["id"] == (display or self.focus_display)), None)
        if not target or not 0 <= wait_for_change_ms <= 10000:
            raise ValueError("Choose a display ID from status and wait 0–10000 ms.")
        self.last_seen = time.monotonic()
        self.view = None
        if self.focus_display != target["id"]:
            self.stamp = None
            self.focus_display = target["id"]
        initial = self.changes
        until = time.monotonic() + wait_for_change_ms / 1000
        while time.monotonic() < until and initial == self.changes:
            await asyncio.sleep(0.05)
            self._alive(g)
        self._alive(g)
        frame = await self._frame(target, g)
        self._alive(g)
        try:
            focus = self.native.foreground()
        except (RuntimeError, ValueError, OSError):
            focus = {}
        result = {
            **self.status(),
            "width": frame.width,
            "height": frame.height,
            "app": focus.get("app"),
            "screen_generation": g,
            "sampled_at_ms": time.time_ns() // 1_000_000,
            "changed": initial != self.changes,
            "elements": [],
            "coordinates": "display image pixels, origin at top left",
        }
        if image:
            result["jpeg"] = await asyncio.to_thread(_jpeg, frame)
        self._alive(g)
        self.view = View(secrets.token_hex(12), g, target, frame, focus, time.monotonic())
        result["observation"] = self.view.token
        return result

    def _check(self, v, action):
        g = v.generation
        self._alive(g)
        if time.monotonic() - v.sampled > 60:
            raise RuntimeError("Old observation. Observe the desktop again.")
        fresh = self._read(v.display, g)
        self._alive(g)
        if v.focus:
            if self.native.foreground() != v.focus:
                raise RuntimeError("Foreground window changed. Observe again.")
        elif "x" not in action:
            raise RuntimeError("No safe foreground app.")
        if "x" not in action:
            before = v.image.resize((160, 90))
            diff = ImageChops.difference(before, fresh.resize((160, 90))).convert("L")
            if sum(diff.histogram()[6:]) > 12:
                raise RuntimeError("Screen changed. Observe the focused app again.")
            return v.focus, {}, fresh
        first = None
        destination = None
        control = {}
        for prefix in ("", "to_"):
            if prefix + "x" not in action:
                continue
            x, y = action[prefix + "x"], action[prefix + "y"]
            if self.bar.contains(x, y):
                raise RuntimeError("That point is covered by Nimwing. Move the bar and observe again.")
            win = self.native.target(x, y)
            if win["pid"] == getattr(self.bar, "pid", None):
                raise RuntimeError("Cannot control the Nimwing overlay.")
            ix, iy = x - v.display["x"], y - v.display["y"]
            box = (max(0, ix - 36), max(0, iy - 36), min(fresh.width, ix + 36), min(fresh.height, iy + 36))
            if _difference(fresh.crop(box), v.image.crop(box)):
                raise RuntimeError("Target pixels changed. Observe again.")
            if first is None:
                first = win
                control = self.native.control(x, y)
            else:
                destination = win
        if destination is not None:
            action.setdefault("_destination", destination)
            if action["_destination"] != destination:
                raise RuntimeError("Drag destination changed. Observe again.")
        return first, control, fresh

    async def _visual_change(self, v, before):
        for delay in (0, 0.12):
            self._alive(v.generation)
            if delay:
                await asyncio.sleep(delay)
                self._alive(v.generation)
            after = await self._frame(v.display, v.generation)
            self._alive(v.generation)
            changed = await asyncio.to_thread(_difference, before, after)
            self._alive(v.generation)
            if changed:
                return "changed"
            del after
        return "unchanged"

    async def _dispatch(self, v, action, before, result, point):
        g = v.generation
        cancelled = self.cancel
        self._alive(g)
        result.update(state="dispatching", display=v.display["id"], preview=False, via="windows-input")
        try:
            await asyncio.to_thread(self.native.send, action, cancelled.is_set)
        except Exception as error:
            result.update(
                ok=False,
                state="uncertain",
                message="Input may have been sent. Inspect the app before deciding whether to repeat.",
                visual_change="unknown",
            )
            if not isinstance(error, (RuntimeError, ValueError, OSError)):
                self.stop("Desktop input failed.")
            elif g == self.generation and not self.stopped:
                self._update(self.state, "Input uncertain · Check the app")
            return

        result["state"] = "checking"
        change = "unknown"
        try:
            change = await self._visual_change(v, before)
        except Exception as error:
            if not isinstance(error, (RuntimeError, ValueError, OSError)):
                self.stop("Desktop verification failed.")
        with self.guard:
            active = g == self.generation and not self.cancel.is_set() and not self.stopped
            if not active:
                change = "unknown"
            result.update(
                ok=True,
                state="sent",
                visual_change=change,
                message="Verify the result in the app. Do not automatically repeat input.",
            )
        if active:
            detail = {"changed": "Screen changed", "unchanged": "No visible change", "unknown": "Check the app"}
            self._update(self.state, "Sent · " + detail[change], point, True)

    async def _review(self, g, description, point):
        self._alive(g)
        self._update("review", "F8 to allow " + description, point)
        self._alive(g)
        event = asyncio.Event()
        with self.guard:
            self._alive(g)
            self.approval = (g, event)
        try:
            until = time.monotonic() + REVIEW_SECONDS
            while not event.is_set():
                self._alive(g)
                if time.monotonic() >= until:
                    raise RuntimeError("No local approval. Observe again.")
                await asyncio.sleep(0.04)
            self._alive(g)
        finally:
            self.approval = None

    async def _perform(self, v, line, result):
        g = v.generation
        point = None
        started = time.monotonic()
        try:
            self._alive(g)
            cmd, action = _parse(line, v.display)
            op = action["op"]
            if "x" in action:
                point = (action["x"], action["y"])
            target, control, initial = await asyncio.to_thread(self._check, v, action)
            del initial
            self._alive(g)
            decision = await SafetyGate(platform="windows").assess(
                cmd, context=target["app"], targets=[control] if control else []
            )
            self._alive(g)
            if decision.action == "deny":
                raise ValueError("Action refused. " + decision.reason)
            app = target["app"]
            desc = f"{op} in {app}"
            if op == "type":
                desc = f'type "{action["text"]}" in {app}'
            if op == "press":
                desc = f"press {action['key']} in {app}"
            if op == "drag":
                desc += f" to ({action['to_x']}, {action['to_y']})"
            self._update(self.state, desc, point)
            preview = self.mode == "dry-run" or op == "show"
            if not preview:
                review = decision.action == "confirm" or not (op == "scroll" or action.get("key") in _NAV)
                if review:
                    result["state"] = "review"
                    await self._review(g, desc, point)
                    result["state"] = "checking"
                    self._update("checking", "Checking the target", point)
                else:
                    await asyncio.sleep(0.18)
                self._alive(g)
                window, element, before = await asyncio.to_thread(self._check, v, action)
                if (target, control) != (window, element):
                    raise RuntimeError("Target changed. Observe again.")
                action["_target"] = target
                await self._dispatch(v, action, before, result, point)
                return
            self._update(self.state, "Preview only", point)
            result.update(ok=True, state="preview", preview=True, via="desktop-preview")
        except (RuntimeError, ValueError, OSError) as e:
            if result["state"] in ("sent", "uncertain"):
                return
            result.update(ok=False, state="interrupted" if g != self.generation else "refused", message=str(e))
            if g == self.generation and not self.stopped:
                self._update(self.state, "Action refused · Observe again")
        except Exception:
            result.update(ok=False, state="error", message="Windows could not verify the action.")
            self.stop("Desktop action failed.")
        finally:
            self._anchor = None
            result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            self.last_seen = time.monotonic()

    async def act(self, observation, line, operation_id, defer):
        op_id = operation_id or observation
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", op_id):
            raise ValueError("Invalid operation ID.")
        request = hashlib.sha256(repr((observation, line)).encode()).digest()
        if op_id in self.results:
            if self.requests[op_id] != request:
                raise ValueError("Operation ID already used for a different observation or action.")
            return {**self.results[op_id], "replayed": False, "duplicate": True}
        if self.pending and not self.pending.done():
            raise RuntimeError("One action at a time. Check nimwing_status.")
        v, self.view = self.view, None
        if not v or v.token != observation:
            raise ValueError("Observation expired. Observe the desktop again.")
        self._alive(v.generation)
        if len(self.results) >= 2048:
            raise RuntimeError("Session limit reached. Stop and reconnect.")
        self.last_seen = time.monotonic()
        self.latest = op_id
        result = {"operation_id": op_id, "state": "pending", "simulated": False}
        self.results[op_id] = result
        self.requests[op_id] = request
        self.pending = asyncio.create_task(self._perform(v, line, result))
        if not defer:
            await asyncio.shield(self.pending)
        return dict(result)

    async def close(self):
        if self.closed:
            return
        self.closed = True
        self.stop()
        try:
            if self.pending:
                await asyncio.shield(self.pending)
            if self.watch:
                await self.watch
        finally:
            self.view = None
            self.stamp = None
            try:
                self.native.close()
            finally:
                self.bar.close()
