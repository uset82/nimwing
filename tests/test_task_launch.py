"""Deterministic launch interruptions. The adapter never launches a real application."""

import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nimwing.tasks import journal, windows
from nimwing.tasks.bridge import expand
from nimwing.tasks.controller import Controller
from nimwing.tasks.metrics import replay
from nimwing.tasks.windows import Blocked, Moved, Windows


@pytest.fixture
def launch(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "protect", lambda b: b)
    monkeypatch.setattr(journal, "unprotect", lambda b: b)
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (1, hwnd)))
    monkeypatch.setattr(windows, "_identity", lambda pid, app: str(pid))
    monkeypatch.setattr(windows.os, "startfile", Mock(), raising=False)
    monkeypatch.setattr("nimwing.open._prepare_system_launch", lambda exe: Mock())

    def make(recover=False):
        plan = expand("cat-and-note")
        key = "b" * 32
        c = Controller(key, plan, journal.Journal(key, plan, tmp_path), recover)
        c.input = Mock()
        c.bar = Mock(capture_excluded=True)
        c.bar.update.side_effect = lambda *args, **kwargs: time.monotonic_ns()
        # No real-time waits for retry backoff or feedback display in these tests.
        c.terminated.wait = Mock(return_value=False)
        w = c.adapter = Windows.__new__(Windows)
        w.cancelled = c.cancelled
        w.gui = Mock()
        w.gui.GetForegroundWindow.return_value = 200
        w.gui.IsWindowVisible.return_value = True
        w.w = Mock()
        w.w._identity.side_effect = lambda hwnd: hwnd
        w.w._process.return_value = "mspaint.exe"
        w.launching = None
        w._attach = Mock()

        def attach(app, existing, *, launching):
            assert launching
            w.hwnd = w.pid = 200
            w.birth = "200"
            return "0" * 64

        w._attach.side_effect = attach

        def perform(step, verifying):
            c.dispatch(step)
            verifying()

        # Use the real Paint launch code and switch to inert doubles for the
        # remaining 17 steps, including the independent Notepad launch.
        w.perform = perform
        w.commit = Mock()
        w.bind = Mock()
        w.inspect = Mock(return_value="absent")
        real_open = w.open

        def opening(app, record_launch):
            if app == "paint":
                return real_open(app, record_launch)
            record_launch(time.monotonic_ns())
            return "1" * 64

        w.open = Mock(side_effect=opening)
        w.inspect_launch = Mock(wraps=w.inspect_launch)
        return c

    return make


def simulate_resume(c, expected):
    """Stand in for a physical Resume callback, and reject repeated prompts."""
    seen = []

    def bar(state, detail, *args, **kwargs):
        if state == "paused":
            seen.append(c.status()["pending_phase"])
            if len(seen) > len(expected):
                c.stop()
            else:
                assert "verified" in detail and "user_pause" in detail
                c.resume()
        return time.monotonic_ns()

    c.bar.update.side_effect = bar
    return seen


@pytest.mark.parametrize("boundary", ["enumerating", "sealed", "dispatch", "launched", "binding", "recheck"])
def test_first_launch_takeover_completes_once(launch, boundary):
    c = launch()
    w = c.adapter
    expected = ["preparing"] if boundary in ("enumerating", "sealed", "dispatch") else ["launch_possible"]
    if boundary == "recheck":
        expected.append("launch_possible")
    seen = simulate_resume(c, expected)
    phases = []

    def takeover():
        now = time.monotonic_ns()
        c.pause()
        c.metrics.takeover(now, time.monotonic_ns())

    def enumerate_windows(visit, ctx):
        visit(99, ctx)
        if windows.os.startfile.called:
            visit(200, ctx)
        elif boundary == "enumerating" and not seen:
            takeover()

    w.gui.EnumWindows.side_effect = enumerate_windows
    record_ready = c.metrics.ready

    def ready(n):
        record_ready(n)
        if n == 1 and boundary == "sealed" and not seen:
            assert journal.read(c.journal.path)["launch_phase"] == "launch_possible"
            takeover()

    c.metrics.ready = ready
    original = w.open.side_effect

    def entering(app, record_launch):
        if app == "paint" and boundary == "dispatch" and not seen:
            takeover()
        return original(app, record_launch)

    w.open.side_effect = entering

    def dispatch(*args):
        assert not c.cancelled()
        phases.append(journal.read(c.journal.path)["launch_phase"])
        if boundary in ("launched", "recheck"):
            takeover()

    windows.os.startfile.side_effect = dispatch
    attach = w._attach.side_effect

    def binding(app, existing, *, launching):
        assert 99 in existing
        if (boundary == "binding" and not seen) or (boundary == "recheck" and len(seen) == 1):
            takeover()
        return attach(app, existing, launching=launching)

    w._attach.side_effect = binding
    c.run(time.monotonic_ns)
    assert c.state == "done" and c.step == 18
    assert seen == expected and phases == ["launch_possible"]
    assert c.input.resume.call_count == len(expected)
    events = c.status()["metrics"]["events"]
    assert sum(e[:2] == ["launch_attempt", 1] for e in events) == 1
    assert sum(e[:2] == ["bound", 1] for e in events) == 1
    assert sum(e[:2] == ["resumed", 1] for e in events) == len(expected)
    assert [call.args[0]["op"] for call in c.input.send.call_args_list] == ["stroke"] * 15 + ["type"]
    assert replay(c.status()["metrics"]) == c.status()["metrics"]


def test_takeover_immediately_on_arming_has_no_grace_period(launch):
    c = launch()
    seen = simulate_resume(c, [None])

    def arm():
        assert c.approved and not c.journal.path.exists()
        c.pause()
        windows.os.startfile.assert_not_called()

    c.input.arm.side_effect = arm
    c.run(time.monotonic_ns)
    assert c.state == "done" and seen == [None]
    c.input.resume.assert_called_once()
    events = [row[0] for row in c.status()["metrics"]["events"]]
    assert events[:5] == ["approved", "presented", "paused", "exclude", "resumed"]


def test_stop_at_dispatch_never_calls_windows(launch):
    c = launch()
    original = c.adapter.open.side_effect

    def entering(app, record_launch):
        c.stop()
        return original(app, record_launch)

    c.adapter.open.side_effect = entering
    c.run(time.monotonic_ns)
    windows.os.startfile.assert_not_called()
    assert c.state == "stopped" and not c.journal.path.exists()
    assert not any(e[0] == "launch_attempt" for e in c.status()["metrics"]["events"])


def test_stop_during_preparation_discards_checkpoint(launch):
    c = launch()
    c.adapter.gui.EnumWindows.side_effect = lambda visit, ctx: c.stop()
    c.run(time.monotonic_ns)
    assert c.state == "stopped" and not c.journal.path.exists()
    windows.os.startfile.assert_not_called()
    c.input.resume.assert_not_called()


def test_failed_marker_write_never_dispatches(launch, monkeypatch):
    c = launch()
    write = journal.write

    def fail_closed(path, row):
        if row.get("launch_phase") == "launch_possible":
            raise OSError()
        write(path, row)

    monkeypatch.setattr(journal, "write", fail_closed)
    c.run(time.monotonic_ns)
    assert c.status()["reason_code"] == "launch_prepare_failed"
    assert journal.read(c.journal.path)["launch_phase"] == "preparing"
    c.adapter.open.assert_not_called()
    windows.os.startfile.assert_not_called()


def test_workbuddy_takeover_at_149ms(launch, monkeypatch):
    """Replay the timing of the 4.1.0 event without sleeping or moving the mouse."""
    c = launch()
    seen = simulate_resume(c, ["preparing"])
    ms = 1_000_000
    clock = {"now": 91 * ms}
    monkeypatch.setattr(time, "monotonic_ns", lambda: clock["now"])

    def enumerate_windows(visit, ctx):
        if not seen:
            clock["now"] = 149 * ms
            c.pause()
            c.metrics.takeover(clock["now"], clock["now"] + 20_000)
            clock["now"] = 206 * ms

    c.adapter.gui.EnumWindows.side_effect = enumerate_windows
    c.run(lambda: 1)
    assert c.state == "done" and c.step == 18 and seen == ["preparing"]
    windows.os.startfile.assert_called_once()
    metrics = c.status()["metrics"]
    assert metrics["takeovers"] == metrics["interrupted_attempts"] == 1
    assert metrics["pause_visible_ms"] == 57


@pytest.mark.parametrize("phase", ["preparing", "launch_possible", None])
def test_crash_after_seal_and_legacy_pending_never_relaunch(launch, phase):
    original = launch()
    j = original.journal
    j.begin()
    j.pending(1, preparing=phase is not None)
    if phase == "launch_possible":
        j.launch_phase(1, phase)
    declined = launch(True)
    declined.run(lambda: None)
    assert declined.state == "declined" and j.path.exists()
    c = launch(True)
    seen = simulate_resume(c, [])
    approval = Mock(side_effect=time.monotonic_ns)
    c.run(approval)
    approval.assert_called_once()
    assert not seen
    if phase == "preparing":
        assert c.state == "done" and not j.path.exists()
        windows.os.startfile.assert_called_once()
    else:
        c.adapter.open.assert_not_called()
        c.adapter._attach.assert_not_called()
        c.input.send.assert_not_called()
        assert c.state == "interrupted" and j.path.exists()
        assert c.status()["reason_code"] == "launch_unconfirmed"
        assert c.status()["pending_phase"] == "launch_possible"
        assert c.adapter.inspect_launch.call_count <= 3


def test_launch_lost_reply_is_bounded_and_read_only(launch):
    c = launch()
    w = c.adapter
    w.inspect_launch.side_effect = Blocked("Cannot identify the launched window.")
    seen = simulate_resume(c, [])
    c.run(time.monotonic_ns)
    assert not seen and c.state == "interrupted" and c.step == 0
    assert c.journal.path.exists()
    windows.os.startfile.assert_called_once()
    assert w.inspect_launch.call_count == 3
    assert [a.kwargs.get("read_only", True) for a in w.inspect_launch.call_args_list] == [False, True, True]
    assert c.status()["reason_code"] == "launch_unconfirmed"


def test_recovered_notepad_tab_request_never_repeated(launch):
    c = launch()
    j = c.journal
    j.begin()
    for n in range(1, 17):
        j.pending(n)
        if n == 1:
            j.verify(n, "paint", "0" * 64)
        else:
            j.verify(n)
    j.pending(17, preparing=True)
    j.launch_phase(17, "launch_possible")
    j.launch_phase(17, "tab_possible")
    c = launch(True)
    c.run(time.monotonic_ns)
    assert c.state == "interrupted" and c.step == 16
    assert c.status()["pending_phase"] == "tab_possible"
    c.adapter.open.assert_not_called()
    c.adapter._attach.assert_not_called()
    c.input.send.assert_not_called()


def test_no_tab_click_replay_after_uncertain_delivery(launch):
    c = launch()
    w = c.adapter
    w.recheck_click = Mock()
    original = w.open.side_effect

    def opening(app, record_launch):
        if app == "paint":
            return original(app, record_launch)
        record_launch(time.monotonic_ns())
        c.dispatch({"op": "click", "_control": "AddButton"})

    def send(action):
        if action["op"] == "click":
            assert journal.read(c.journal.path)["launch_phase"] == "tab_possible"
            raise TimeoutError()

    c.input.send.side_effect = send
    w.open.side_effect = opening
    w.inspect_launch.side_effect = lambda app, **kwargs: "0" * 64
    c.run(time.monotonic_ns)
    assert c.state == "done"
    assert sum(e.args[0]["op"] == "click" for e in c.input.send.call_args_list) == 1
    w.recheck_click.assert_called_once()
    assert w.inspect_launch.call_args.args == ("notepad",)
    assert w.inspect_launch.call_args.kwargs == {}


def test_overlapping_candidates_and_window_identity_change(launch):
    w = launch().adapter
    w._prepare_launch("paint")
    w.launch_read_only = True
    w.prior_windows.add(99)
    w.gui.EnumWindows.side_effect = lambda visit, ctx: [visit(i, ctx) for i in (99, 200, 201)]
    assert not w._launch_candidate("paint")
    w.gui.EnumWindows.side_effect = lambda visit, ctx: [visit(i, ctx) for i in (99, 200)]
    assert w._launch_candidate("paint")
    w.gui.GetForegroundWindow.return_value = 201
    assert not w._launch_candidate("paint")


def test_changed_window_cannot_request_tab_during_attachment(launch):
    w = launch().adapter
    w.w._process.return_value = "notepad.exe"
    w.launch_target = (201, 201, "201")
    w._blank_tab = Mock()
    with pytest.raises(Moved):
        Windows._attach(w, "notepad", set(), launching=True)
    w._blank_tab.assert_not_called()


def test_inspection_uses_one_shared_ten_second_budget(launch, monkeypatch):
    w = launch().adapter
    w._prepare_launch("paint")
    clock = iter([1, 4, 31, 37, 40, 41])
    monkeypatch.setattr(windows, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    wait = Mock(side_effect=Blocked("Still waiting."))
    monkeypatch.setattr(windows, "_wait", wait)
    for _ in range(3):
        with pytest.raises(Blocked):
            w.inspect_launch("paint")
    assert [e.args[2] for e in wait.call_args_list] == [10, 7, 1]
    assert w.launch_remaining == 0


def test_resume_waits_for_unique_foreground_window_and_passes_bar_rect(launch):
    c = launch()
    c.bar.rect = (680, 1025, 1240, 1116)
    w = c.adapter
    seen = simulate_resume(c, ["launch_possible"])
    fg = {"hwnd": 999}  # WorkBuddy is foreground while Paint opens behind it.
    w.gui.IsIconic.return_value = False

    # The user brings Paint forward independently while Nimwing checks.
    def foreground():
        previous = fg["hwnd"]
        if seen:
            fg["hwnd"] = 200
        return previous

    w.gui.GetForegroundWindow.side_effect = foreground
    w.gui.EnumWindows.side_effect = lambda visit, ctx: [
        visit(99, ctx),
        *([visit(200, ctx)] if windows.os.startfile.called else []),
    ]

    def dispatch(*_args):
        c.pause()

    windows.os.startfile.side_effect = dispatch

    def fast_settle_inspect(app, **kw):
        w.settle = 0
        return Windows.inspect_launch(w, app, **kw)

    w.inspect_launch.side_effect = fast_settle_inspect
    c.run(time.monotonic_ns)
    assert c.state == "done" and c.step == 18 and seen == ["launch_possible"]
    w.gui.SetForegroundWindow.assert_not_called()
    w.gui.ShowWindow.assert_not_called()
    c.input.resume.assert_called_once_with((680, 1025, 1240, 1116))
