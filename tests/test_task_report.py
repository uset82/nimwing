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


def fake_run(start, delta, interrupt=None, stride=10, release=1, dispatched=False):
    m = Metrics()
    m.approved(start)
    t = start + delta
    m.presented(t)
    for i in range(1, 19):
        if i == interrupt:
            m.started(i, t + 1)
            if dispatched or i > 1:
                m.ready(i, t + 2)
                if i == 1:
                    m.launch_attempt(i, t + 3)
                else:
                    m.motion(i, t + 3)
            m.takeover(t + 4, t + 4 + release)
            m.interrupted(i, t + 5)
            m.paused(t + 7)
            m.resumed(i, t + 9)
            t += 10
        m.started(i, t + 1)
        if i != interrupt or not dispatched:
            m.ready(i, t + 2)
            if i in (1, 17):
                m.launch_attempt(i, t + 2)
            if 2 <= i <= 16:
                m.motion(i, t + 3)
        if i in (1, 17):
            m.bound(i, t + 3)
        m.verifying(i, t + 3)
        m.verified(i, t + 4)
        t += stride
    return m


def test_recalculates_worst_even_if_summary_says_pass():
    row = next(r for r in gate.template() if r["scenario"] == "warm" and r["client"] == "Codex")
    row.update(
        live=True,
        observed="test",
        checked_result=True,
        controls_released=True,
        no_duplicate_input=True,
        approvals=1,
        scale_percent=125,
        state="done",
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
        state="done",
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


def evidence(scenario, start=0, stride=10, release=1, dispatched=False):
    row = next(r for r in gate.template() if r["scenario"] == scenario and r["client"] == "WorkBuddy AI")
    interrupt = {"launch_takeover": 1, "takeover": 3}.get(scenario)
    m = fake_run(start, 100, interrupt, stride, release, dispatched).snapshot()
    row.update(
        live=True,
        observed="synthetic only",
        checked_result=True,
        controls_released=True,
        no_duplicate_input=True,
        approvals=1,
        scale_percent=100,
        state="done",
        client_version="test",
        windows_build="test",
        run=str(start),
        metrics=m,
        ended_ns=start + 999,
        local_resume=interrupt is not None,
        step=18,
        strokes=15,
        notes=1,
        verdict="pass",
    )
    return row


@pytest.mark.parametrize("dispatched", [False, True])
def test_launch_takeover_requires_real_resume_and_complete_trace(dispatched):
    row = evidence("launch_takeover", dispatched=dispatched)
    assert gate._row(row)[0] == "pass"
    for bad in [
        dict(state="stopped"),
        dict(local_resume=False),
        dict(step=0),
        dict(metrics=fake_run(0, 100).snapshot()),
        dict(metrics=fake_run(0, 100, interrupt=3).snapshot()),
    ]:
        assert gate._row({**row, **bad})[0] == "blocked"
    for name in ("resumed", "motion", "launch_attempt"):
        events = [e for e in row["metrics"]["events"] if e[0] != name]
        if name == "launch_attempt":
            events = [e for e in events if e[0] != "bound"]
        altered = dict(row, metrics=dict(row["metrics"], events=events))
        assert gate._row(altered)[0] == "blocked"
    events = row["metrics"]["events"]
    events[2:2] = [["started", 1, 100], ["ready", 1, 100], ["launch_attempt", 1, 100], ["interrupted", 1, 100]]
    assert gate._row(row)[0] == "blocked"


def test_antigravity_profiles_cannot_cover_each_other():
    rows = [
        dict(evidence("warm", i * 1000), client="Antigravity", profile=p)
        for i, p in enumerate(gate.PROFILES["Antigravity"])
    ]

    def result(matrix):
        return gate.report(matrix)["clients"]["Antigravity"]

    assert result(rows)["scenarios"]["warm"] == "pass"
    partial = result(rows[:1])
    assert partial["scenarios"]["warm"] == "blocked"
    assert partial["profiles"]["Antigravity"]["warm"] == "pass"
    assert partial["profiles"]["Antigravity Legacy"]["warm"] == "blocked"


def test_workbuddy_handoff_requires_same_host_and_distinct_consecutive_tasks():
    def host(s, t):
        return dict(evidence(s, t), host_session="trial", shared_registration=True, no_terminal=True)

    def outcome(rows):
        return gate.report(rows)["clients"]["WorkBuddy AI"]["scenarios"]["host_signin_next"]

    first, second = host("host_signin", 0), host("host_signin_next", 1000)
    assert outcome([first, second]) == "pass"
    assert outcome([first, dict(second, host_session="restarted")]) == "blocked"
    assert outcome([first, dict(second, no_terminal=False)]) == "blocked"
    assert outcome([first, host("host_signin_next", 20)]) == "blocked"
    assert outcome([second]) == "blocked"


def trials(stride=9, release=1):
    rows = []
    for i, scenario in enumerate(["warm"] * 5 + ["takeover"]):
        for j, variant in enumerate(["baseline", "pacing"]):
            row = evidence(scenario, (10 * i + j) * 1000, stride if j else 10, release if j else 1)
            rows.append(dict(row, pair=str(i), variant=variant, canvas_px=620))
    return rows


def test_experiment_requires_matched_runs_and_no_regression():
    rows = trials()
    assert gate.compare(rows)["eligible"]
    assert not gate.compare(rows[:-1])["eligible"]
    assert gate.compare(trials(stride=10))["verdict"] == "fail"
    assert gate.compare(trials(release=2))["verdict"] == "fail"
    for missing in [dict(canvas_px=250), dict(scale_percent=150), dict(live=False), dict(notes=2)]:
        assert gate.compare([{**rows[0], **missing}, *rows[1:]])["verdict"] == "blocked"
    assert gate.compare([*rows[:-1], dict(rows[-1], verdict="fail")])["verdict"] == "fail"
    rows[1]["metrics"] = fake_run(1000, 100, stride=12).snapshot()
    assert gate.compare(rows)["verdict"] == "fail"


def test_full_profile_matrix_requires_independent_runs():
    matrix = gate.template()
    for i, row in enumerate(matrix):
        scenario = row["scenario"]
        sample = evidence(scenario, i * 1000)
        sample.update(client=row["client"], profile=row["profile"])
        if scenario in gate.NO_INPUT:
            sample.update(step=0, approvals=0, metrics=Metrics().snapshot())
        if scenario in gate.HOST:
            sample.update(host_session=scenario.removesuffix("_next"), no_terminal=True, shared_registration=True)
        if scenario == "rescale":
            sample.update(scale_percent=150)
        row.update(sample)
    assert gate.report(matrix)["verdict"] == "pass"
    assert gate.report(matrix[:-1])["verdict"] == "blocked"
    warm = [row for row in matrix if row["scenario"] == "warm"]
    warm[-1]["metrics"] = warm[0]["metrics"]
    with pytest.raises(ValueError, match="reused"):
        gate.report(matrix)
