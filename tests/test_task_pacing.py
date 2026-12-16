"""Synthetic dispatch and isolated helper tests. No live desktop input or capture."""

from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nimwing import native
from nimwing.tasks.input import InputHelper
from nimwing.tasks.metrics import Metrics, replay

MS = 1_000_000
TARGET = dict(hwnd=1, pid=2, app="mspaint.exe")
STROKE = dict(op="stroke", x=20, y=10, _target=TARGET, points=[(20, 10), (90, 10), (104, 10)])


class Clock:
    def __init__(self):
        self.now = 0
        self.waits = []

    def monotonic_ns(self):
        return self.now

    def monotonic(self):
        return self.now / 1e9

    def sleep(self, seconds):
        assert seconds > 0
        self.waits.append(round(seconds * 1e9))
        self.now += self.waits[-1]


class FakeWindows:
    physical = staticmethod(nullcontext)

    def __init__(self):
        self.clock = Clock()
        self.sent = []
        self.point = (0, 0)
        self.after_dispatch = lambda: None

    def ensure_active(self):
        pass

    def virtual_bounds(self):
        # Absolute coordinate conversion at this size is the identity.
        return 0, 0, 65536, 65536

    def cursor(self):
        return self.point

    def held(self):
        return False

    def foreground_pid(self):
        return TARGET["pid"]

    def window(self, point, **kwargs):
        return TARGET, 1, {}

    def dispatch(self, tag, kind, value, flags, x=0, y=0):
        self.sent.append((self.clock.now, flags, x, y))
        self.clock.now += 2 * MS
        if flags == native._MOUSE_MOVE:
            self.point = (x, y)
        self.after_dispatch()


@pytest.fixture
def desktop(monkeypatch):
    api = FakeWindows()
    monkeypatch.setattr(native, "_platform", lambda: api)
    monkeypatch.setattr(native, "time", api.clock)
    monkeypatch.delenv("NIMWING_EXPERIMENTAL_PACING", raising=False)
    desktop = native.WindowsDesktop()
    desktop._watch = SimpleNamespace(listener=native._Listener(Mock(), Mock(), None), alive=lambda: True, close=Mock())
    yield desktop
    desktop.close()


@pytest.mark.parametrize("mode,overhead", [(None, 0), ("true", 0), ("1", 2 * MS)])
def test_elapsed_pacing_preserves_every_point_and_first_motion(desktop, monkeypatch, mode, overhead):
    if mode:
        monkeypatch.setenv("NIMWING_EXPERIMENTAL_PACING", mode)
    motions = []
    desktop.send(STROKE, lambda: False, on_motion=motions.append)
    api = desktop.api
    assert api.clock.waits == [5 * MS - overhead] * 10 + [9 * MS - overhead] * 2
    assert [event[1] for event in api.sent] == [
        native._MOUSE_MOVE,
        native._LEFT_DOWN,
        *([native._MOUSE_MOVE] * 12),
        native._LEFT_UP,
    ]
    assert [event[2:] for event in api.sent[2:-1]] == [(x, 10) for x in range(27, 105, 7)]
    assert motions == [api.sent[2][0] + 2 * MS]


def test_oversleep_does_not_create_a_catch_up_burst(desktop, monkeypatch):
    monkeypatch.setenv("NIMWING_EXPERIMENTAL_PACING", "1")
    api = desktop.api

    def stall():
        if len(api.sent) == 4:
            api.clock.now += 70 * MS

    api.after_dispatch = stall
    desktop.send(STROKE, lambda: False)
    stamps = [event[0] for event in api.sent[1:-1]]
    assert [b - a for a, b in zip(stamps, stamps[1:])] == [
        5 * MS,
        5 * MS,
        72 * MS,
        *([5 * MS] * 7),
        9 * MS,
        9 * MS,
    ]


def test_rounded_start_does_not_count_as_first_motion(desktop):
    motions = []
    desktop.send(dict(STROKE, points=[(20, 10), (21, 10)]), lambda: False, on_motion=motions.append)
    assert desktop.api.sent[2][2:] == (20, 10)
    assert motions == [desktop.api.sent[3][0] + 2 * MS]


@pytest.mark.parametrize("when", ["before_motion", "after_motion"])
def test_paced_takeover_stops_and_releases(desktop, monkeypatch, when):
    monkeypatch.setenv("NIMWING_EXPERIMENTAL_PACING", "1")
    motions = []
    clock = desktop.api.clock
    sleep = clock.sleep

    def interrupt(seconds):
        sleep(seconds)
        if when == "before_motion" or motions:
            desktop._watch.listener.mouse(False, 0)

    clock.sleep = interrupt
    with pytest.raises(RuntimeError, match="canceled"):
        desktop.send(STROKE, lambda: False, on_motion=motions.append)
    assert len(motions) == int(when == "after_motion")
    assert len(desktop.api.sent) == 3 + len(motions)
    assert desktop.api.sent[-1][1] == native._LEFT_UP


@pytest.mark.parametrize("action", [STROKE, dict(op="type", text="a")])
def test_release_error_has_an_explicit_failure_path(desktop, action):
    def deny_release():
        release = native._LEFT_UP if action["op"] == "stroke" else native._UNICODE | native._UP
        if desktop.api.sent[-1][1] == release:
            raise RuntimeError("release denied")

    desktop.api.after_dispatch = deny_release
    with pytest.raises(native.InputReleaseError):
        desktop.send(action, lambda: False)


@pytest.mark.parametrize("release_fails", [False, True])
def test_stroke_helper_reports_motion_before_ack_and_proves_exit(monkeypatch, release_fails):
    # Run the real JSON pipes and child loop with a replacement desktop.
    child = """
from nimwing import native
from nimwing.tasks.input import _child
import time
class Desktop:
    _watch = None
    def send(self, action, cancelled, *, on_motion):
        assert not cancelled()
        on_motion(time.monotonic_ns())
        if action.get("fail"):
            raise native.InputReleaseError()
    def close(self):
        pass
native.WindowsDesktop = Desktop
_child()
"""
    popen = subprocess.Popen
    if sys.platform != "win32":
        monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)

    def spawn(args, **kwargs):
        assert args[-1] == "nimwing.tasks.input"
        env = {**os.environ, "PYTHONPATH": str(Path(native.__file__).resolve().parents[1])}
        return popen([sys.executable, "-B", "-c", child], env=env, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spawn)
    metrics = Metrics()
    helper = InputHelper(Mock(), Mock(), metrics, Mock())
    helper.on_started = Mock()
    try:
        helper.start()
        helper.on_started.assert_called_once_with(helper.proc.pid)
        assert not helper.released
        metrics.approved(0)
        metrics.started(2)
        metrics.ready(2)
        action = dict(STROKE, _step=2, fail=release_fails)
        if release_fails:
            with pytest.raises(RuntimeError, match="interrupted"):
                helper.send(action)
            metrics.interrupted(2)
        else:
            helper.send(action)
            metrics.verifying(2)
            metrics.verified(2)
    finally:
        helper.close()
    assert helper.released == (not release_fails)
    snapshot = metrics.snapshot()
    assert snapshot["first_stroke_ns"] > 0 and replay(snapshot) == snapshot
    assert [event[0] for event in snapshot["events"]][2:4] == ["ready", "motion"]


def test_paced_notepad_typing_holds_and_cancels_with_keyup(desktop):
    api = desktop.api
    desktop.send(dict(op="type", text="Cat", _target=TARGET, _focus=1, _paced=True), lambda: False)
    assert api.clock.waits == [1 * MS, 3_500_000, 1 * MS, 3_500_000, 1 * MS]
    assert [e[1] for e in api.sent] == [native._UNICODE, native._UNICODE | native._UP] * 3

    api.sent.clear()
    api.clock.waits.clear()
    sleep = api.clock.sleep

    def interrupt_on_hold(seconds):
        sleep(seconds)
        desktop._watch.listener.mouse(False, 0)

    api.clock.sleep = interrupt_on_hold
    with pytest.raises(RuntimeError, match="canceled"):
        desktop.send(dict(op="type", text="Cat", _target=TARGET, _focus=1, _paced=True), lambda: False)
    assert [e[1] for e in api.sent] == [native._UNICODE, native._UNICODE | native._UP]


@pytest.mark.parametrize("during_input", [True, False])
def test_resume_pauses_on_any_physical_movement_inside_bar(monkeypatch, during_input):
    child = """
from types import SimpleNamespace
from nimwing import native
from nimwing.tasks.input import _child

holder = {}
class Desktop:
    def __init__(self):
        self._watch = None
    def watch(self, pause, stop, *, should_pause=None):
        listener = native._Listener(pause, stop, None, should_pause=should_pause)
        listener.event_ns = None
        self._watch = SimpleNamespace(listener=listener)
        holder["listener"] = listener
    def _active(self):
        if not during_input:
            holder["listener"].mouse(False, 0, 0x0200, (700, 1050))
    def send(self, action, cancelled, *, on_motion=None):
        if action.get("probe") == "inside_move":
            holder["listener"].mouse(False, 0, 0x0200, (700, 1050))
        elif action.get("probe") == "outside_move":
            holder["listener"].mouse(False, 0, 0x0200, (300, 300))
    def close(self):
        pass

native.WindowsDesktop = Desktop
_child()
"""
    popen = subprocess.Popen
    if sys.platform != "win32":
        monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0, raising=False)

    def spawn(args, **kwargs):
        env = {**os.environ, "PYTHONPATH": str(Path(native.__file__).resolve().parents[1])}
        return popen([sys.executable, "-B", "-c", f"during_input = {during_input}\n" + child], env=env, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spawn)
    pauses = []
    helper = InputHelper(lambda: pauses.append(1), Mock(), Metrics(), Mock())
    try:
        helper.start()
        helper.arm()
        helper.resume((680, 1025, 1240, 1116))
        if during_input:
            helper.send(dict(op="type", text="x", _target=dict(hwnd=1, pid=2, app="notepad.exe"), probe="inside_move"))
        deadline = __import__("time").monotonic() + 2
        while not pauses and __import__("time").monotonic() < deadline:
            __import__("time").sleep(0.01)
        assert len(pauses) == 1
    finally:
        helper.close()
