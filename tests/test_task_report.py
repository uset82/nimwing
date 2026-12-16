"""Synthetic evidence only. These tests cannot certify a real IDE."""

from pathlib import Path
import sys

import pytest

from nimwing.tasks.metrics import Metrics

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import nimwing_task_report as gate
finally:
    sys.path.pop(0)


def test_blank_or_partial_reports_are_blocked():
    result = gate.report(gate.template())
    assert result["verdict"] == "blocked" and len(result["clients"]) == 5
    assert all(v["verdict"] == "blocked" for v in result["clients"].values())
    assert gate.report([])["verdict"] == "blocked"
    with pytest.raises(ValueError):
        gate.report([{"client": "unknown"}])


def fake_run(start, delta):
    m = Metrics()
    m.approved(start)
    t = start + delta
    m.presented(t)
    for i in range(1, 19):
        m.started(i, t + 1)
        m.ready(i, t + 2)
        m.verifying(i, t + 3)
        m.verified(i, t + 4)
        t += 10
    return m


def test_recalculates_worst_even_if_summary_says_pass():
    row = next(r for r in gate.template() if r["scenario"] == "warm")
    row.update(
        live=True,
        observed="test",
        checked_result=True,
        controls_released=True,
        no_duplicate_input=True,
        approvals=1,
        scale_percent=125,
        profile="sample",
        client_version="test",
        windows_build="test",
        run="1",
        metrics=fake_run(0, 100).snapshot(),
        first_stroke_ns=113,
        ended_ns=999,
        step=18,
        notes=1,
        strokes=15,
        verdict="pass",
    )
    result = gate.report([row])
    assert result["verdict"] == "blocked"
    assert result["clients"][row["client"]]["scenarios"]["warm"] == "pass"
    slow = fake_run(0, 500_000_000).snapshot()
    slow.update(worst_ms={}, over_limit=[])
    failed = dict(row, metrics=slow, run="2", first_stroke_ns=500_000_013, ended_ns=500_000_333)
    result = gate.report([row, failed])
    assert result["verdict"] == "fail"
    assert gate.report([dict(failed, verdict="blocked")])["verdict"] == "fail"
    assert result["clients"][row["client"]]["worst_ms"]["feedback"] == 500
    with pytest.raises(ValueError, match="Duplicate"):
        gate.report([row, row])


def test_missing_release_cannot_certify_takeover():
    row = next(r for r in gate.template() if r["scenario"] == "takeover")
    m = fake_run(0, 100)
    m.takeover(310, None)
    m.paused(350)
    row.update(
        live=True,
        observed="demo",
        checked_result=True,
        controls_released=True,
        no_duplicate_input=True,
        approvals=1,
        scale_percent=100,
        profile="sample",
        client_version="test",
        windows_build="test",
        run="1",
        metrics=m.snapshot(),
        ended_ns=390,
        step=18,
        verdict="pass",
        local_resume=True,
    )
    assert gate.report([row])["clients"][row["client"]]["scenarios"]["takeover"] == "blocked"
