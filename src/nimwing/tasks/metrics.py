"""Task timing on a single Windows monotonic clock. No screen or typed data.

The controller supplies the local approval timestamp, the overlay acknowledges
actual presentation, and the input helper reports physical takeover and release.
Use the raw event log to recompute results at review time.
"""

from __future__ import annotations

import threading
import time


LIMITS_MS = {"feedback": 500, "gap": 300, "takeover": 100}
REASONS = ("app", "ide", "user")
_MS = 1_000_000


def _integer(value, minimum=0):
    if type(value) is not int or not minimum <= value < 2**63:
        raise ValueError("Invalid task timing value.")
    return value


def _now(at_ns):
    return time.monotonic_ns() if at_ns is None else _integer(at_ns)


def _interval(start, end):
    return _integer(end, _integer(start)) - start


def _ms(ns):
    return ns / _MS if ns is not None else None


def _idle(gaps, waits):
    """Subtract only the union of measured waits overlapping a ready interval."""
    ordered = sorted(waits)
    i = 0
    for start, end in gaps:
        idle = 0
        while i < len(ordered) and ordered[i][0] < end:
            left, right = ordered[i]
            idle += max(0, left - start)
            start = max(start, right)
            if right > end:
                break
            i += 1
        yield idle + max(0, end - start)


class Metrics:
    """Per-run recorder. Times are monotonic nanoseconds, steps are one-based.

    Allow a recovered task to start at any step. Finish each attempt by calling
    verified or interrupted. Only interrupted attempts can restart a step.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._events = []
        self._approval = self._presented = self._last = None
        self._current = self._next = self._verifying = self._ready = None
        self._pause = self._phase = None

    def approved(self, at_ns: int) -> None:
        with self._lock:
            if self._approval is not None:
                raise ValueError("Approval was already recorded.")
            self._approval = self._last = _integer(at_ns)
            self._events.append(("approved", at_ns))

    def presented(self, at_ns: int) -> None:
        """First confirmed on-screen status after approval. Never time queueing."""
        with self._lock:
            _interval(self._approval, at_ns)
            if self._presented is None:
                self._presented = at_ns
                self._events.append(("presented", at_ns))

    def _action(self, name, step, at_ns):
        with self._lock:
            at_ns = _now(at_ns)
            _integer(step, 1)
            _interval(self._last, at_ns)
            if name == "started":
                if self._current is not None or self._next not in (None, step):
                    raise ValueError("Unexpected task step.")
                self._current = step
            elif self._current != step:
                raise ValueError("No matching active step.")
            elif name == "ready":
                if self._ready is not None or self._verifying is not None or self._phase is not None:
                    raise ValueError("Step already dispatched or verifying.")
                self._ready = at_ns
            elif name in ("launch_attempt", "motion", "bound"):
                # A resumed inspection may bind directly or first click New tab.
                if name == "bound":
                    allowed = self._phase in (None, "launch_attempt")
                else:
                    allowed = self._phase is None and self._ready is not None
                if not allowed or self._verifying is not None:
                    raise ValueError("Unexpected task phase.")
                self._phase = name
            elif name == "verifying":
                if self._verifying is not None:
                    raise ValueError("Verification already started.")
                self._verifying = at_ns
            else:
                self._next = step + 1 if name == "verified" else step
                if name == "verified" and self._verifying is None:
                    raise ValueError("Missing verification.")
                self._current = self._verifying = self._ready = self._phase = None
            self._last = at_ns
            self._events.append((name, step, at_ns))

    def started(self, step: int, at_ns: int | None = None) -> None:
        self._action("started", step, at_ns)

    def ready(self, step: int, at_ns: int | None = None) -> None:
        """Target checks, journal and overlay are complete. Dispatch is next."""
        self._action("ready", step, at_ns)

    def launch_attempt(self, step: int, at_ns: int | None = None) -> None:
        """About to call Windows. Binding is separate proof of the result."""
        self._action("launch_attempt", step, at_ns)

    def bound(self, step: int, at_ns: int | None = None) -> None:
        self._action("bound", step, at_ns)

    def motion(self, step: int, at_ns: int) -> None:
        """First actual stroke movement observed by the input helper."""
        self._action("motion", step, _integer(at_ns))

    def verifying(self, step: int, at_ns: int | None = None) -> None:
        self._action("verifying", step, at_ns)

    def verified(self, step: int, at_ns: int | None = None) -> None:
        self._action("verified", step, at_ns)

    def interrupted(self, step: int, at_ns: int | None = None) -> None:
        self._action("interrupted", step, at_ns)

    def exclude(self, reason: str, start_ns: int, end_ns: int) -> None:
        """Only for a measured app condition, missing IDE decision or user action."""
        if reason not in REASONS:
            raise ValueError("Unknown wait reason.")
        _interval(start_ns, end_ns)
        with self._lock:
            _interval(self._approval, start_ns)
            self._events.append(("exclude", reason, start_ns, end_ns))

    def takeover(self, event_ns: int, released_ns: int | None) -> None:
        """Record the physical event and confirmed halt/release, including unknown cleanup."""
        _integer(event_ns)
        if released_ns is not None:
            _interval(event_ns, released_ns)
        with self._lock:
            self._events.append(("takeover", event_ns, released_ns))

    def paused(self, at_ns: int) -> None:
        with self._lock:
            self._pause = _integer(at_ns)
            self._events.append(("paused", at_ns))

    def resumed(self, step: int, at_ns: int | None = None) -> None:
        with self._lock:
            _integer(step, 1)
            if self._pause is None or self._current is not None or self._next not in (None, step):
                raise ValueError("Resume requires an idle, paused task.")
            at_ns = _now(at_ns)
            _interval(self._last, at_ns)
            _interval(self._pause, at_ns)
            self._pause = None
            self._last = at_ns
            self._events.append(("resumed", step, at_ns))

    def snapshot(self) -> dict:
        with self._lock:
            events = tuple(self._events)
            approval, presented = self._approval, self._presented
            active = self._current is not None

        latest = approval
        last_verified = first = verifying = None
        first_motion = ready = launch = paused = None
        inputs, launches, resumed = [], [], []
        steps = interruptions = 0
        verification, gaps, releases, pauses, takeovers = [], [], [], [], []
        waits = {key: [] for key in REASONS}
        for name, *args in events:
            stamp = args[-1] if args[-1] is not None else args[0]
            if latest is not None:
                latest = max(latest, stamp)
            if name == "ready":
                ready = stamp
                if first is None:
                    first = stamp
                if last_verified is not None:
                    gaps.append((last_verified, stamp))
                last_verified = None
            elif name == "motion" and first_motion is None:
                first_motion = stamp
            elif name == "launch_attempt":
                launch, ready = stamp, None
            elif name == "bound":
                ready = None
                if launch is not None:
                    launches.append(stamp - launch)
                    launch = None
            elif name == "verifying":
                if ready is not None:
                    inputs.append(stamp - ready)
                verifying = stamp
            elif name in ("verified", "interrupted"):
                ready = None
                if verifying is not None:
                    verification.append(stamp - verifying)
                    verifying = None
                if name == "verified":
                    launch = None
                    steps += 1
                    last_verified = stamp
                else:
                    interruptions += 1
            elif name == "takeover":
                takeovers.append(args[0])
                if args[1] is not None:
                    releases.append(args[1] - args[0])
            elif name == "paused":
                paused = stamp
                pauses.append(stamp)
            elif name == "resumed":
                resumed.append(stamp - paused)
                paused = None
            elif name == "exclude":
                waits[args[0]].append((args[1], args[2]))

        worst = {
            "feedback": presented - approval if presented is not None else None,
            "gap": max(_idle(gaps, (pair for intervals in waits.values() for pair in intervals)), default=None),
            "takeover": max(releases, default=None),
        }
        missing = [k for k, v in worst.items() if v is None]
        if releases and len(releases) != len(takeovers):
            missing.append("takeover")
        # Takeover and presentation events can arrive on different threads.
        pause_delays = []
        pending = sorted(takeovers, reverse=True)
        for stamp in sorted(pauses):
            if pending and pending[-1] <= stamp:
                pause_delays.append(stamp - pending.pop())

        return {
            "clock": "monotonic_ns",
            "events": [list(event) for event in events],
            "worst_ms": {k: _ms(v) for k, v in worst.items()},
            "over_limit": [k for k, v in worst.items() if v is not None and v >= LIMITS_MS[k] * _MS],
            "unverified": missing,
            "elapsed_ms": _ms(latest - approval) if approval is not None else None,
            "first_step_ms": _ms(first - approval) if first is not None else None,
            "first_stroke_ns": first_motion,
            "first_stroke_ms": _ms(first_motion - approval) if first_motion is not None else None,
            "launch_ms": _ms(sum(launches)) if launches else None,
            "input_ms": _ms(sum(inputs)) if inputs else None,
            "pause_ms": _ms(sum(resumed)) if resumed else None,
            "wait_ms": {reason: _ms(sum(b - a for a, b in spans)) for reason, spans in waits.items()},
            "verification_ms": _ms(sum(verification)) if verification else None,
            "pause_visible_ms": _ms(max(pause_delays, default=None)),
            "verified_steps": steps,
            "interrupted_attempts": interruptions,
            "active_step": active,
            "takeovers": len(takeovers),
            "gaps": len(gaps),
        }


def replay(snapshot: dict) -> dict:
    """Validate raw events and recompute every interval, ignoring submitted summaries."""
    if not isinstance(snapshot, dict) or snapshot.get("clock") != "monotonic_ns":
        raise ValueError("Expected monotonic task timings.")
    events = snapshot.get("events")
    if not isinstance(events, list) or len(events) > 20_000:
        raise ValueError("Expected one task event list.")
    run = Metrics()
    sizes = {
        "approved": 2,
        "presented": 2,
        "started": 3,
        "ready": 3,
        "motion": 3,
        "launch_attempt": 3,
        "bound": 3,
        "resumed": 3,
        "verifying": 3,
        "verified": 3,
        "interrupted": 3,
        "takeover": 3,
        "paused": 2,
        "exclude": 4,
    }
    for event in events:
        if not isinstance(event, list) or not event or type(event[0]) is not str or sizes.get(event[0]) != len(event):
            raise ValueError("Invalid task timing event.")
        if event[-1] is None and event[0] != "takeover":
            raise ValueError("Missing event timestamp.")
        getattr(run, event[0])(*event[1:])
    return run.snapshot()
