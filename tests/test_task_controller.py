"""Noninteractive task lifecycle, action verification and privacy regression tests."""

import json
import time
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw

from nimwing.tasks import journal
from nimwing.tasks.bridge import expand
from nimwing.tasks.controller import Controller
from nimwing.tasks.metrics import Metrics, replay
from nimwing.tasks.plan import cat_plan, parse_plan
from nimwing.tasks.windows import Blocked, Moved, Windows, _untitled, compare, fitted


@pytest.fixture
def job(tmp_path, monkeypatch):
    # Run the same journal assertions on non-Windows CI. The pipe tests use real Windows DPAPI.
    monkeypatch.setattr(journal, "protect", lambda b: b)
    monkeypatch.setattr(journal, "unprotect", lambda b: b)

    def create(recover=False, raw="cat-and-note"):
        plan = expand(raw)
        key = "a" * 32
        c = Controller(key, plan, journal.Journal(key, plan, tmp_path), recover)
        c.input = Mock()
        c.bar = Mock(capture_excluded=True)
        c.bar.update.side_effect = lambda *args, **kwargs: time.monotonic_ns()
        c.adapter = Mock()
        c.adapter.open.return_value = "0" * 64
        c.adapter.inspect_launch.return_value = "0" * 64

        def perform(step, verifying):
            c.dispatch(step)
            verifying()

        c.adapter.perform.side_effect = perform
        return c

    return create


def test_checkpoint_compatibility_across_profile_change(job, monkeypatch, tmp_path):
    legacy, shared = tmp_path / "old", tmp_path / "profile"
    monkeypatch.setattr(journal, "folder", lambda: shared)
    monkeypatch.setattr(journal, "_legacy_folder", lambda: legacy)
    plan = expand("cat")
    task_id = "a" * 32
    old = journal.Journal(task_id, plan, legacy)
    old.begin()
    old.pending(1)
    assert journal.pending_tasks() == [dict(task_id=task_id, verified=0, pending=1)]
    assert journal.Journal(task_id, plan).load()["pending"] == 1
    assert not journal.pending_tasks(shared)
    with pytest.raises(FileNotFoundError):
        journal.Journal(task_id, plan, shared).load()
    new = journal.Journal(task_id, plan)
    new.begin()
    assert new.path.parent == shared
    assert journal.pending_tasks() == [dict(task_id=task_id, verified=0, pending=None)]
    assert journal.Journal(task_id, plan).load()["pending"] is None
    new.path.write_bytes(b"corrupt")
    assert not journal.pending_tasks()
    with pytest.raises(ValueError):
        journal.Journal(task_id, plan).load()
    assert old.path.is_file()


def test_one_decision_and_no_chat_between_strokes(job):
    c = job()
    approve = Mock(side_effect=time.monotonic_ns)
    c.run(approve)
    approve.assert_called_once()
    assert c.state == "done" and c.step == 18
    assert [e.args[0] for e in c.adapter.open.call_args_list] == ["paint", "notepad"]
    assert [e.args[0]["op"] for e in c.input.send.call_args_list] == ["stroke"] * 15 + ["type"]
    status = c.status()
    measured = replay(status["metrics"])
    assert measured == status["metrics"] and measured["gaps"] == 17
    assert measured["verified_steps"] == 18 and not measured["active_step"]
    assert "smiling" not in json.dumps(status)
    assert not c.journal.path.exists()
    c.input.close.assert_called_once()
    c.bar.close.assert_called_once()


def test_decline_stop_and_unknown_commands(job):
    c = job()
    with pytest.raises(ValueError):
        c.command({"op": "resume"})
    with pytest.raises(ValueError):
        c.command({"op": "stop", "extra": 1})
    c.run(lambda: None)
    assert c.state == "declined"
    c.input.arm.assert_not_called()
    c.adapter.open.assert_not_called()
    assert not c.journal.path.exists()
    c = job()
    c.run(lambda: c.stop())
    assert c.state == "stopped"
    c.adapter.open.assert_not_called()
    assert c.command({"op": "stop"})["state"] == "stopped"


def test_stop_mid_dispatch_prevents_next_action(job):
    c = job()
    c.input.send.side_effect = lambda action: c.stop()
    c.run(time.monotonic_ns)
    assert c.state == "stopped" and c.step == 1
    c.input.send.assert_called_once()
    assert not c.journal.path.exists()


def test_check_after_lost_reply_and_no_duplicate(job):
    c = job()
    c.input.send.side_effect = [TimeoutError()] + [None] * 15
    c.adapter.inspect.return_value = "complete"
    c.run(time.monotonic_ns)
    c.adapter.inspect.assert_called_once()
    assert c.state == "done" and c.input.send.call_count == 16


def test_retry_when_absence_confirmed(job):
    c = job()
    c.input.send.side_effect = [TimeoutError()] + [None] * 16
    c.adapter.inspect.return_value = "absent"
    c.run(time.monotonic_ns)
    assert c.state == "done" and c.input.send.call_count == 17
    assert c.input.send.call_args_list[0] == c.input.send.call_args_list[1]


def test_uncertain_launch_never_opens_two_copies(job):
    c = job()
    c.adapter.open.side_effect = [Moved(), "1" * 64]
    c.run(time.monotonic_ns)
    assert c.state == "done" and c.adapter.open.call_count == 2
    c.adapter.inspect_launch.assert_called_once_with("paint")


def test_partial_stroke_waits_for_local_decision(job):
    c = job()
    c.adapter.inspect.return_value = "uncertain"
    c.input.send.side_effect = lambda step: c.pause()

    def display(state, *args, **kw):
        if state == "paused":
            if not c.input.resume.called:
                c.resume()
            else:
                c.stop()
        return time.monotonic_ns()

    c.bar.update.side_effect = display
    c.run(time.monotonic_ns)
    assert c.state == "stopped" and c.step == 1
    c.input.resume.assert_called_once()
    c.input.send.assert_called_once()
    assert c.adapter.inspect.called


def test_recovery_rechecks_text_and_requires_exact_plan(job, tmp_path):
    c = job()

    def disconnected(action):
        if action["op"] == "type":
            c.lost()

    c.input.send.side_effect = disconnected
    c.run(time.monotonic_ns)
    assert c.state == "interrupted"
    data = journal.read(c.journal.path)
    assert set(data) == {"salt", "plan", "bindings", "pending", "verified", "expires"}
    assert "smiling" not in str(data) and "steps" not in str(data)
    assert journal.pending_tasks(tmp_path) == [dict(task_id=c.task_id, verified=17, pending=18)]
    changed = cat_plan()
    changed["steps"][-1]["text"] = "A different note."
    invalid = job(True, changed)
    invalid.run(Mock(side_effect=AssertionError("must not request approval for an unrelated plan")))
    assert invalid.state == "failed" and c.journal.path.exists()
    declined = job(True)
    declined.run(lambda: None)
    assert declined.state == "declined" and c.journal.path.exists()
    ok = job(True)
    ok.adapter.inspect.return_value = "complete"
    decision = Mock(side_effect=time.monotonic_ns)
    ok.run(decision)
    assert ok.state == "done" and ok.step == 18
    ok.adapter.bind.assert_called_once()
    ok.adapter.inspect.assert_called_once()
    ok.input.send.assert_not_called()
    decision.assert_called_once()
    assert not c.journal.path.exists()


def test_expiry_and_corrupt_checkpoint(job, tmp_path, monkeypatch):
    c = job()
    c.journal.begin()
    monkeypatch.setattr(journal.time, "time", lambda: c.journal.record["expires"] + 1)
    assert not journal.pending_tasks(tmp_path) and not c.journal.path.exists()
    c.journal.path.write_bytes(b"bad")
    assert not journal.pending_tasks(tmp_path)


def test_lost_controls_abort_before_approval(job):
    c = job()
    c.bar.capture_excluded = False
    approve = Mock()
    c.run(approve)
    assert c.state == "interrupted"
    approve.assert_not_called()
    c.input.arm.assert_not_called()


def test_plan_is_detached_and_ids_bind_all_steps():
    original = cat_plan()
    p = parse_plan(original)
    original["steps"][1]["points"][0] = [0, 0]
    p.steps[0].clear()
    assert p.payload() == cat_plan() and p.apps == ("paint", "notepad")
    assert len({p.step_id(i) for i in range(18)}) == 18
    assert p.step_id(2) != parse_plan(original).step_id(2)
    assert expand("cat").apps == ("paint",)


@pytest.mark.parametrize(
    "value", ["password: hunter", "https://example.com", "D:\\My.txt", "cmd.exe", "x\nz", "a" * 161, ""]
)
def test_untrusted_note_rejected(value):
    raw = cat_plan()
    raw["steps"][-1]["text"] = value
    with pytest.raises(ValueError):
        parse_plan(raw)


@pytest.mark.parametrize(
    "change",
    [
        {"op": "open", "app": "powershell"},
        {"op": "click", "x": 1, "y": 2},
        {"op": "stroke", "points": [[0, 0], [float("nan"), 1]]},
        {"op": "stroke", "points": [[0, 0], [True, 1]]},
        {"op": "stroke", "points": [[0, 0], [0, 0]]},
        {"op": "stroke", "points": [[0, 0], [1, 1]], "more": 1},
        {"op": "type", "text": "abc"},
    ],
)
def test_only_valid_steps(change):
    with pytest.raises(ValueError):
        parse_plan({"version": 1, "steps": [{"op": "open", "app": "paint"}, change]})


def test_canvas_verification_and_captions():
    assert _untitled("*Uten navn – Paint") and _untitled("Untitled - Notepad")
    assert not _untitled("Untitled real.txt - Notepad")
    image = Image.new("RGB", (620, 620), "white")
    draw = ImageDraw.Draw(image)
    paths = [s["points"] for s in expand("cat").steps[1:]]
    assert compare(image, [])
    for i, path in enumerate(paths):
        assert not compare(image, paths[: i + 1])
        draw.line(fitted(path, image.size), fill="black", width=1)
        assert compare(image, paths[: i + 1])
    draw.point((2, 2), fill="black")
    assert not compare(image, paths)
    with pytest.raises(Blocked):
        fitted(paths[0], (100, 100))


def test_new_tab_never_reads_or_types_in_restored_document():
    w = Windows.__new__(Windows)
    w.gui = Mock()
    w.hwnd = 11
    w.editor = 12
    w.tab_window = None
    w.settle = 0
    w._length = Mock(return_value=0)
    w._click = Mock()
    w.gui.GetWindowText.return_value = "Restored file - Notepad"
    existing = set()
    assert not w._blank_tab(existing)
    assert not w._blank_tab(existing)
    w._length.assert_not_called()
    w._click.assert_called_once_with("AddButton")
    w.gui.GetWindowText.return_value = "Uten navn - Notepad"
    assert not w._blank_tab(existing)
    w.editor = 13
    assert w._blank_tab(existing)
    w._length.return_value = 17
    assert not w._blank_tab(existing)
    w.hwnd = 99
    with pytest.raises(Blocked):
        w._blank_tab(existing)


def test_exact_limits_fail_and_excluded_waits_count_once():
    m = Metrics()
    ms = 1_000_000
    m.approved(0)
    m.presented(500 * ms)
    m.started(1, 510 * ms)
    m.ready(1, 512 * ms)
    m.verifying(1, 520 * ms)
    m.verified(1, 530 * ms)
    m.started(2, 531 * ms)
    m.exclude("app", 550 * ms, 680 * ms)
    m.exclude("user", 610 * ms, 700 * ms)
    m.ready(2, 980 * ms)
    m.takeover(981 * ms, 1081 * ms)
    m.paused(1111 * ms)
    m.interrupted(2, 1112 * ms)
    snap = m.snapshot()
    assert snap["worst_ms"] == dict(feedback=500, gap=300, takeover=100)
    assert set(snap["over_limit"]) == set(snap["worst_ms"])
    assert snap["pause_visible_ms"] == 130
    assert replay(dict(snap, worst_ms={})) == snap
    with pytest.raises(ValueError):
        m.exclude("planning", 500 * ms, 700 * ms)
