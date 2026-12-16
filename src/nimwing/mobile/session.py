"""A phone shares the Windows session lease, local input monitor and single-use observation semantics."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
import re
import secrets
import threading
import time

from PIL import ImageChops

from ..native import WindowsDesktop
from ..screen import IDLE_SECONDS, REVIEW_SECONDS, _jpeg
from .contract import Action, Frame
from .policy import MAX_CONTROLS, check_frame, prepare
from .routing import create_adapter

MAX_AGE = 60
_LAYOUT_ROLES = frozenset(
    "button field document link tab menuitem cell row checkbox radio combobox slider text image window group".split()
)


def _deny_input():
    raise RuntimeError("No authorized phone command.")


def _layout_role(control):
    role = control.role.rsplit(".", 1)[-1].casefold().removeprefix("xcuielementtype")
    if control.editable:
        return "field"
    aliases = {
        "edittext": "field",
        "textfield": "field",
        "statictext": "text",
        "textview": "text",
        "imageview": "image",
        "imagebutton": "button",
        "radiobutton": "radio",
        "switch": "checkbox",
    }
    return aliases.get(role, role if role in _LAYOUT_ROLES else "group")


@dataclass
class Observation:
    token: str
    generation: int
    frame: Frame
    sampled: float


def _same_scene(before: Frame, after: Frame, action: Action | None = None) -> bool:
    """Compare in *screenshot* coordinates. Ignore minor video noise and a moving clock."""
    if (before.app, before.orientation, before.image.size) != (after.app, after.orientation, after.image.size):
        return False
    w, h = before.image.size
    areas = [((0, 0, w, h), 0.012)]
    if action and action.kind in {"tap", "double", "drag", "swipe"}:
        points = [(action.x, action.y)]
        if action.kind in {"drag", "swipe"}:
            points.append((action.to_x, action.to_y))
        for x, y in points:
            areas.append(((max(0, x - 42), max(0, y - 42), min(w, x + 43), min(h, y + 43)), 0.004))
    for area, tolerance in areas:
        a, b = before.image.crop(area), after.image.crop(area)
        if a.width > 256 or a.height > 256:
            a.thumbnail((256, 256))
            b.thumbnail((256, 256))
        diff = ImageChops.difference(a, b)
        if any(sum(band.histogram()[26:]) > tolerance * a.width * a.height for band in diff.split()):
            return False
    return True


def _description(action: Action) -> str:
    if action.kind in {"open", "type"}:
        return f'{action.kind.title()} "{action.text}"'
    if action.kind in {"swipe", "drag"}:
        return f"{action.kind.title()} ({action.x}, {action.y}) to ({action.to_x}, {action.to_y})"
    if action.kind in {"home", "back"}:
        return action.kind.title()
    return f"{action.kind.title()} at ({action.x}, {action.y})"


class PhoneSession:
    mobile = True

    def __init__(self, desktop, device, transport, device_id, mode, task, client):
        from .preview import Preview

        self.d = desktop
        self.device, self.transport, self.mode = device, transport, mode
        self.task, self.client = task, client
        self.sid = secrets.token_hex(4)
        self.loop = asyncio.get_running_loop()
        self.guard = threading.Lock()
        self.generation = 0
        self.ready = self.paused = self.stopped = self.closed = False
        self.stage = "starting"
        self.approval: asyncio.Event | None = None
        self.view: Observation | None = None
        self.watch = self.pending = self.io = None
        self.latest = ""
        self.last_seen = time.monotonic()
        self.results = {}
        self.info = {}
        self.native = WindowsDesktop()
        self.preview = Preview(device, task, self.pause, self.resume, self.stop)
        self.adapter = create_adapter(transport, device_id, self.pause, self.stop)
        self.selection = f"…{device_id[-6:]}" if device_id else "single authorized device"

    @property
    def state(self):
        return "stopped" if self.stopped else "paused" if self.paused else self.stage

    def status(self):
        return dict(
            connected=self.ready and not self.stopped,
            device=self.device,
            scope="phone",
            transport=self.transport,
            mode=self.mode,
            session_id=self.sid,
            state=self.state,
            simulated=False,
            client=self.client,
            device_capabilities=self.info,
            operation=dict(self.results[self.latest]) if self.latest else None,
            reason="Resume locally in the phone preview." if self.paused and not self.stopped else "",
        )

    def apps(self):
        self._alive(self.generation)
        return [self.view.frame.app] if self.view and self.view.frame.app else []

    def _alive(self, generation):
        if not self.ready or self.stopped or self.paused or self.generation != generation or self.d.screen is not self:
            raise RuntimeError("Phone paused or stopped. Resume locally and observe again.")

    def _display(self, state, detail, *, frame=None, action=None, control=None):
        if self.stopped or (self.paused and state != "paused"):
            return
        if state != "paused":
            self.stage = state
        point = bounds = None
        if action and action.kind in ("show", "tap", "double", "drag", "swipe"):
            point = (action.x, action.y)
        if control:
            bounds = (control.x, control.y, control.x + control.w, control.y + control.h)
        try:
            self.preview.update(state, detail, image=frame.image if frame else None, point=point, bounds=bounds)
            notify = getattr(self.adapter, "set_state", None)
            if notify:
                notify(state)
        except Exception:
            self.stop()
            raise RuntimeError("The phone preview became unavailable.") from None

    def _post(self, fn, *args):
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(fn, *args)

    # Windows input callbacks run off-loop. Invalidate permission immediately, before scheduling cleanup.
    def pause(self):
        with self.guard:
            if self.stopped or self.paused:
                return
            self.generation += 1
            self.paused = True
            self.approval = None
        self._post(self._interrupt)

    def stop(self):
        with self.guard:
            if self.stopped:
                return
            self.stopped = True
            self.generation += 1
            self.approval = None
        self._post(self._interrupt)

    def _interrupt(self):
        self.view = None
        if self.io and not self.io.done():
            self.io.cancel()
        if self.pending and not self.pending.done():
            result = self.results[self.latest]
            if result["state"] == "pending":
                result.update(state="interrupted", ok=False, message="Phone session interrupted.")
            self.pending.cancel()
        if self.stopped:
            if self.d.screen is self:
                self.loop.create_task(self._finish())
        elif self.paused:
            self._display("paused", "Capture off. Resume here when ready.")

    async def _finish(self):
        if self.d.screen is self:
            await self.d.stop()

    def resume(self):
        self._post(self._resume, self.generation)

    def _resume(self, generation):
        with self.guard:
            if self.stopped or not self.ready or not self.paused or generation != self.generation:
                return
            if any(t and not t.done() for t in (self.pending, self.io)):
                return
            self.generation += 1
            self.paused = False
            self.view = None
        self.last_seen = time.monotonic()
        self._display("ready", "Resumed. Waiting for a fresh observation.")

    def approve(self):
        with self.guard:
            event = self.approval
            if not event or self.stopped or self.paused:
                return False
            self.approval = None
        self._post(event.set)
        return True

    async def _call(self, fn, *args, timeout=25):
        # Only one wire operation can run. Pause cancels that operation even during adapter preflight.
        op = self.io = asyncio.create_task(fn(*args))
        try:
            return await asyncio.wait_for(op, timeout=timeout)
        except asyncio.CancelledError:
            if self.paused or self.stopped:
                raise RuntimeError("Phone operation interrupted.") from None
            raise
        except TimeoutError:
            self.stop()
            raise RuntimeError("Phone timed out. Stop and reconnect.") from None
        finally:
            if self.io is op:
                self.io = None

    async def start(self):
        drive = self.mode == "drive"
        await self.d._prompt(
            f"Allow {self.device.title()} {'control' if drive else 'preview'}?",
            f"{self.client} requests the visible phone screen via {self.transport} ({self.selection}). "
            "The IDE and its AI provider may receive app text and images. "
            + ("Press F8 for each input. Move the PC mouse to pause. " if drive else "No input will be sent. ")
            + "Use the preview to pause or stop, or press Esc twice. Idle sessions end after five minutes.",
            "Allow control" if drive else "Allow preview",
            self.task,
        )
        if self.stopped or self.d.screen is not self:
            raise RuntimeError("Session stopped.")
        self.native.watch(self.pause if drive else lambda: None, self.stop, self.approve)
        await asyncio.to_thread(self.preview.start)
        if self.stopped or self.paused:
            raise RuntimeError("Phone startup interrupted. Reconnect when ready.")
        self._display("starting", "Connecting to the selected phone…")
        self.info = await self._call(self.adapter.start, timeout=80)
        if self.stopped or self.paused or self.d.screen is not self:
            raise RuntimeError("Session stopped.")
        self.ready = True
        self.last_seen = time.monotonic()
        self._display("ready", "Waiting for the IDE")
        self.watch = asyncio.create_task(self._monitor())
        return self.status()

    async def _monitor(self):
        try:
            while not self.stopped:
                await asyncio.sleep(0.35)
                if time.monotonic() - self.last_seen >= IDLE_SECONDS:
                    self.stop()
                    return
                self.native._active()
        except Exception:
            self.stop()

    async def _capture(self, generation):
        self._alive(generation)
        self.native._active()
        try:
            frame = await self._call(self.adapter.capture)
            self._alive(generation)
            check_frame(frame)
            return frame
        except (ValueError, RuntimeError, OSError):
            self.pause()
            raise
        except Exception:
            self.stop()
            raise RuntimeError("Could not read the phone safely. Reconnect.") from None

    def _require_idle(self):
        if self.pending and not self.pending.done():
            raise RuntimeError("A phone action is in progress. Check nimwing_status.")

    async def observe(self, display, image, wait_for_change_ms=0):
        if display is not None or not 0 <= wait_for_change_ms <= 10000:
            raise ValueError("Omit display on phones and choose a wait of 0–10000 ms.")
        self._require_idle()
        g = self.generation
        prior, self.view = self.view, None
        deadline = time.monotonic() + wait_for_change_ms / 1000
        frame = await self._capture(g)
        while prior and time.monotonic() < deadline and _same_scene(prior.frame, frame):
            await asyncio.sleep(0.15)
            frame = await self._capture(g)
        sampled = time.monotonic()
        elements = []
        for n, control in enumerate(frame.controls[:MAX_CONTROLS], 1):
            item = asdict(control)
            if control.sensitive:
                item.update(name="", id="")
            elements.append(dict(n=n, **item))
        result = dict(
            **self.status(),
            app=frame.app,
            width=frame.image.width,
            height=frame.image.height,
            elements=elements,
            truncated=len(frame.controls) > MAX_CONTROLS,
        )
        if image:
            result["jpeg"] = await asyncio.to_thread(_jpeg, frame.image)
        self._alive(g)
        self._display("ready", "Preview only" if self.mode == "dry-run" else "Waiting for the IDE", frame=frame)
        with self.guard:
            self._alive(g)
            self.last_seen = sampled
            self.view = Observation(secrets.token_hex(16), g, frame, sampled)
            return {**result, "observation": self.view.token}

    def _consume(self, observation):
        self._require_idle()
        view = self.view
        if not view or not observation or view.token != observation:
            raise ValueError("Observation expired. Observe the phone again.")
        self.view = None
        self._fresh(view)
        return view

    def _fresh(self, view):
        self._alive(view.generation)
        if time.monotonic() - view.sampled > MAX_AGE:
            raise ValueError("Old observation. Observe the phone again.")

    def take_layout(self, observation):
        frame = self._consume(observation).frame
        return {
            "width": frame.image.width,
            "height": frame.image.height,
            "truncated": len(frame.controls) > MAX_CONTROLS,
            "elements": [dict(role=_layout_role(c), x=c.x, y=c.y, w=c.w, h=c.h) for c in frame.controls[:MAX_CONTROLS]],
        }

    async def _review(self, view, action, control):
        detail = _description(action)
        if len(detail) > 90:
            raise ValueError("Action is too long to review safely.")
        self._display("reviewing", detail, frame=view.frame, action=action, control=control)
        if not await asyncio.to_thread(self.preview.wait_visible):
            self.stop()
            raise RuntimeError("Review was not visible. Phone stopped.")
        self._fresh(view)
        event = asyncio.Event()
        with self.guard:
            self._alive(view.generation)
            self.approval = event
        try:
            await asyncio.wait_for(event.wait(), timeout=REVIEW_SECONDS)
        except TimeoutError:
            raise RuntimeError("Physical F8 approval expired. No input sent.") from None
        finally:
            with self.guard:
                self.approval = None

    async def _perform(self, view: Observation, command: str, result: dict):
        started = time.monotonic()
        dispatching = False
        try:
            self._fresh(view)
            action, control = prepare(command, view.frame)
            if action.kind != "show" and action.kind not in self.info["actions"]:
                raise ValueError("Unsupported by this phone connection. Check device_capabilities.")
            if action.kind != "show":
                self.adapter.validate(action, view.frame)
            if self.mode == "dry-run" or action.kind == "show":
                self._display(
                    "ready", f"Preview · {_description(action)}", frame=view.frame, action=action, control=control
                )
                if not await asyncio.to_thread(self.preview.wait_visible):
                    self.stop()
                    raise RuntimeError("Phone preview unavailable.")
                self._fresh(view)
                result.update(ok=True, state="preview", preview=True, via="phone-preview")
                return
            await self._review(view, action, control)
            self._fresh(view)
            fresh = await self._capture(view.generation)
            if prepare(command, fresh) != (action, control) or not _same_scene(view.frame, fresh, action):
                raise ValueError("Phone screen or control changed. Observe again.")
            self.adapter.validate(action, fresh)
            self._display("acting", "Checking result", frame=fresh, action=action, control=control)
            self._fresh(view)

            def before_input():
                self._fresh(view)
                self.native._active()

            self.adapter.before_input = before_input
            before_input()
            dispatching = True
            try:
                await self._call(self.adapter.send, action)
            finally:
                self.adapter.before_input = _deny_input
            await asyncio.sleep(0.2)
            after = await self._capture(view.generation)
            self._alive(view.generation)
            changed = not _same_scene(fresh, after) or fresh.controls != after.controls
            self._display("ready", "Input sent. Observe to verify.", frame=after)
            result.update(
                ok=True,
                state="sent",
                preview=False,
                via=self.transport,
                visual_change="changed" if changed else "unchanged",
            )
        except (asyncio.CancelledError, Exception) as error:
            interrupted = self.generation != view.generation or isinstance(error, asyncio.CancelledError)
            if dispatching:
                result.update(
                    ok=False,
                    state="uncertain",
                    visual_change="unknown",
                    message="Input may have been sent. Check the phone. Never automatically retry.",
                )
                self.pause()
            else:
                message = (
                    "Observe again after local Resume."
                    if interrupted
                    else (
                        str(error) if isinstance(error, (ValueError, RuntimeError)) else "Action could not be verified."
                    )
                )
                result.update(ok=False, state="interrupted" if interrupted else "refused", message=message)
                if not self.paused and not self.stopped:
                    self._display("ready", "No input sent. Observe again.")
        finally:
            result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            self.last_seen = time.monotonic()

    async def act(self, observation, line, operation_id, defer):
        op_id = operation_id or observation
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", op_id):
            raise ValueError("Invalid operation ID.")
        if op_id in self.results:
            return dict(self.results[op_id], duplicate=True, replayed=False)
        if len(self.results) >= 2048:
            raise RuntimeError("Session limit reached. Stop and reconnect.")
        view = self._consume(observation)
        result = {"operation_id": op_id, "state": "pending", "simulated": False}
        self.latest = op_id
        self.results[op_id] = result
        self.last_seen = time.monotonic()
        self.pending = asyncio.create_task(self._perform(view, line, result))
        if not defer:
            try:
                await asyncio.shield(self.pending)
            except asyncio.CancelledError:
                self.pause()
                raise
        return dict(result)

    async def close(self):
        if self.closed:
            return
        self.closed = True
        self.stop()
        self.adapter.before_input = _deny_input
        self.ready = False
        self.view = None
        preview_close = asyncio.create_task(asyncio.to_thread(self.preview.close))
        for task in (self.watch, self.pending, self.io):
            if task and not task.done():
                task.cancel()
        try:
            tasks = [t for t in (self.watch, self.pending, self.io) if t]
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            await asyncio.wait_for(self.adapter.close(), timeout=6)
        except Exception:
            raise RuntimeError("Host access stopped. Check the phone for an unfinished bridge session.") from None
        finally:
            await asyncio.gather(preview_close, asyncio.to_thread(self.native.close))
