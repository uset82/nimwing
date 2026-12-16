"""Replay phase boundaries without any input, GUI, or IDE."""

import json
from pathlib import Path

import pytest

from nimwing.tasks.metrics import Metrics, replay


def test_launch_restart_binds_original_and_times_motion_independently():
    ms = 1_000_000
    m = Metrics()
    m.approved(0)
    m.presented(90 * ms)
    m.started(1, 100 * ms)
    m.ready(1, 128 * ms)
    m.launch_attempt(1, 130 * ms)
    m.takeover(149 * ms, 150 * ms)
    m.interrupted(1, 178 * ms)
    m.paused(200 * ms)
    m.exclude("user", 185 * ms, 2010 * ms)
    m.resumed(1, 2010 * ms)
    m.started(1, 2020 * ms)
    m.bound(1, 2100 * ms)
    m.verifying(1, 2102 * ms)
    m.verified(1, 2104 * ms)
    m.started(2, 2105 * ms)
    m.ready(2, 2110 * ms)
    m.motion(2, 2120 * ms)
    m.verifying(2, 2450 * ms)
    m.verified(2, 2470 * ms)
    snap = m.snapshot()
    assert snap["launch_ms"] == 1970
    assert snap["input_ms"] == 340
    assert snap["first_stroke_ns"] == 2120 * ms
    assert snap["first_stroke_ms"] == 2120
    assert snap["pause_ms"] == 1810
    assert snap["pause_visible_ms"] == 51
    assert snap["verification_ms"] == 22
    assert snap["elapsed_ms"] == 2470
    assert snap["worst_ms"] == {"feedback": 90, "gap": 6, "takeover": 1}
    assert replay(dict(snap, first_stroke_ns=1, input_ms=0, launch_ms=0)) == snap


def test_new_tab_click_may_be_first_ready_event_after_recovery():
    m = Metrics()
    m.approved(1)
    m.started(17, 2)
    m.ready(17, 3)
    m.bound(17, 4)
    m.verifying(17, 5)
    m.verified(17, 6)
    assert replay(m.snapshot())["launch_ms"] is None


def test_invalid_resume_and_motion_cannot_become_timings():
    m = Metrics()
    m.approved(1)
    with pytest.raises(ValueError):
        m.resumed(1, 2)
    m.started(1, 2)
    with pytest.raises(ValueError):
        m.motion(1, 2)
    m.interrupted(1, 3)
    m.paused(5)
    with pytest.raises(ValueError):
        m.resumed(2, 6)
    with pytest.raises(ValueError):
        m.resumed(1, 4)
    m.resumed(1, 6)
    m.started(1, 7)
    m.ready(1, 8)
    m.motion(1, 9)
    with pytest.raises(ValueError):
        m.motion(1, 10)
    with pytest.raises(ValueError):
        m.launch_attempt(1, 10)
    with pytest.raises(ValueError):
        m.bound(1, 10)


def test_legacy_pilot_still_replays_without_inventing_motion():
    path = Path(__file__).resolve().parents[1] / "docs/verification/nimwing-4.1-pilot.json"
    pilot = json.loads(path.read_text(encoding="utf-8"))["metrics"]
    result = replay(pilot)
    assert result["worst_ms"] == pilot["worst_ms"]
    assert result["verified_steps"] == 16
    assert result["first_stroke_ns"] is result["launch_ms"] is None
