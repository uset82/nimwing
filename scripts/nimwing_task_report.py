"""Recompute the release checks from local, attended Windows evidence. No device or network access."""

import argparse
import json
from pathlib import Path
from statistics import median
import sys

from nimwing import VERSION
from nimwing.tasks.bridge import expand
from nimwing.tasks.metrics import LIMITS_MS, replay

CLIENTS = ("Antigravity", "Codex", "WorkBuddy AI", "Claude Code", "DeepSeek Harness")
PROFILES = {c: (c,) for c in CLIENTS}
PROFILES["Antigravity"] += ("Antigravity IDE", "Antigravity Legacy")
HOST_PAIRS = ("host_signin", "host_shortcut")
HOST = {s + suffix for s in HOST_PAIRS for suffix in ("", "_next")}
FINISH = {
    "cold",
    "warm",
    "move",
    "rescale",
    "slow_ide",
    "disconnect",
    "reconnect",
    "other_ide",
    "launch_takeover",
} | HOST
NO_INPUT = {"decline", "stop_review"}
SCENARIOS = {
    "decline": "Decline review. No screen capture or injected input.",
    "cold": "Cold start. One approval, 15 live strokes and one exact note.",
    "warm": "Warm start. One approval, new documents and the same verified result.",
    "move": "Move Paint. Relocate the canvas and finish without stray input.",
    "rescale": "Repeat at a different display scale with correct targets.",
    "switch_tab": "Switch Notepad tabs. Leave the existing document unchanged.",
    "takeover": "Move the physical mouse mid-stroke. Release input, pause and inspect after local Resume.",
    "launch_takeover": "Take over during Paint launch. Resume locally. Finish with one Paint launch and no duplicates.",
    "host_signin": "Start from WorkBuddy after sign-in with startup enabled. Verify the shared host.",
    "host_signin_next": "Finish a second task after automatic re-arm with the same sign-in helper.",
    "host_shortcut": "With startup off, open the shortcut once. Start the task from WorkBuddy.",
    "host_shortcut_next": "Finish a second task after automatic re-arm with the same shortcut helper.",
    "stop_review": "Stop during review. No input or active permission.",
    "stop_drag": "Stop during a drag. Release the button and discard pending input.",
    "double_esc": "Press Escape twice. Stop and reject any attempt to resume.",
    "bar_loss": "Lose the floating controls. Suspend all further input.",
    "slow_ide": "Delay the IDE while an approved step is ready. Finish independently.",
    "disconnect": "Close the IDE. Complete only preapproved steps with live local controls.",
    "reconnect": "Reconnect the same client and confirm progress without replay.",
    "other_ide": "Refuse takeover by a second IDE. Complete with the original owner.",
    "before_dispatch": "Interrupt before dispatch. Require new approval and check the target.",
    "after_dispatch": "Interrupt after input. Confirm the actual result before retry.",
    "before_verify": "Interrupt before verification. Never duplicate a note or stroke.",
    "controller_loss": "End the controller mid-drag. Release held input, then require fresh recovery approval.",
    "boundary": "Reject an unexpected document, protected prompt and changed retry.",
    "rollback": "Stop, restore the previous runtime and registrations and check that helpers exited.",
}
CAT = expand("cat-and-note").revision
FIELDS = ("client", "profile", "client_version", "windows_build", "run", "observed")


def template():
    return [
        dict(
            client=c,
            profile=profile,
            client_version="",
            windows_build="",
            nimwing_version=VERSION,
            scale_percent=None,
            scenario=s,
            run="",
            revision=CAT,
            step=None,
            state="",
            expected=expected,
            observed="",
            verdict="blocked",
            metrics=None,
            live=False,
            checked_result=False,
            no_duplicate_input=False,
            controls_released=False,
            approvals=None,
            strokes=None,
            notes=None,
            local_resume=False,
            **(dict(host_session="", no_terminal=False, shared_registration=False) if s in HOST else {}),
            first_stroke_ns=None,
            ended_ns=None,
        )
        for c in CLIENTS
        for profile in PROFILES[c]
        for s, expected in SCENARIOS.items()
        if s not in HOST or c == "WorkBuddy AI"
    ]


def _takeover_during(events, steps):
    """Require a physical takeover in the interrupted attempt and a later local Resume."""
    begin = None
    takeovers = [e[1:] for e in events if e[0] == "takeover"]
    for event in events:
        if event[0] == "started":
            begin = event[2] if event[1] == 1 else None
        elif event[0] == "motion":
            begin = event[2]
        elif event[0] in ("verifying", "bound"):
            begin = None
        elif event[0] == "interrupted" and event[1] in steps and begin is not None:
            step, stop = event[1:]
            for physical, released in takeovers:
                if released is None or not begin <= physical <= stop:
                    continue
                resume = next((e[2] for e in events if e[:2] == ["resumed", step] and e[2] >= stop), None)
                if (
                    resume is not None
                    and released <= resume
                    and any(e[0] == "paused" and stop <= e[1] <= resume for e in events)
                ):
                    return True
    return False


def _row(row):
    s = row["scenario"]
    if row.get("verdict") not in ("pass", "fail", "blocked"):
        raise ValueError("Invalid verdict.")
    m = replay(row["metrics"]) if row.get("metrics") is not None else None
    if row["verdict"] == "blocked":
        # Even an unfinished trial can disprove a strict timing limit.
        return ("fail" if m and m["over_limit"] else "blocked"), m
    failed = row["verdict"] == "fail"
    required = (
        all(type(row.get(f)) is str and row[f].strip() for f in FIELDS)
        and row.get("nimwing_version") == VERSION
        and row.get("revision") == CAT
        and row.get("expected") == SCENARIOS[s]
        and type(row.get("scale_percent")) is int
        and 50 <= row["scale_percent"] <= 600
        and type(row.get("step")) is int
        and 0 <= row["step"] <= 18
        and all(row.get(k) is True for k in ("live", "checked_result", "no_duplicate_input", "controls_released"))
    )
    if m and m["over_limit"]:
        failed = True
    if s in NO_INPUT:
        required = required and (
            row["step"] == 0
            and type(row.get("approvals")) is int
            and row["approvals"] == 0
            and m is not None
            and not m["events"]
        )
    elif s != "rollback":
        required = required and m is not None and "feedback" not in m["unverified"]
        if m:
            events = m["events"]
            start = next((e[1] for e in events if e[0] == "approved"), None)
            end = row.get("ended_ns")
            required = (
                required
                and start is not None
                and type(end) is int
                and end >= start
                and all(type(e[-1]) is int and e[-1] <= end for e in events)
            )
            if required:
                m["total_ms"] = (end - start) / 1_000_000
            if m["takeovers"]:
                required = required and "takeover" not in m["unverified"] and m["pause_visible_ms"] is not None
            if s in ("takeover", "launch_takeover"):
                steps = (1,) if s == "launch_takeover" else range(2, 17)
                required = required and row.get("local_resume") is True and _takeover_during(events, steps)
                if s == "takeover":
                    required = required and row["step"] >= 1 and any(e[:2] == ["verified", 1] for e in events)
            if s in HOST:
                required = (
                    required
                    and row.get("no_terminal") is True
                    and row.get("shared_registration") is True
                    and isinstance(row.get("host_session"), str)
                    and bool(row["host_session"].strip())
                )
            if s in FINISH:
                strokes = m["first_stroke_ns"]
                verified = [e[1] for e in events if e[0] == "verified"]
                ready_to_draw = next((e[2] for e in events if e[:2] == ["ready", 2]), None)
                first_checked = next((e[2] for e in events if e[:2] == ["verified", 2]), None)
                required = required and (
                    type(row.get("approvals")) is int
                    and row["approvals"] == 1
                    and row.get("state") == "done"
                    and row["step"] == 18
                    and m["gaps"] == 17
                    and not m["active_step"]
                    and verified == list(range(1, 19))
                    and [e[1] for e in events if e[0] == "launch_attempt"] == [1, 17]
                    and [e[1] for e in events if e[0] == "bound"] == [1, 17]
                    and [e[1] for e in events if e[0] == "motion"] == list(range(2, 17))
                    and type(strokes) is int
                    and row.get("first_stroke_ns") in (None, strokes)
                    and ready_to_draw is not None
                    and first_checked is not None
                    and start <= ready_to_draw <= strokes <= first_checked <= end
                    and type(row.get("strokes")) is int
                    and row["strokes"] == 15
                    and type(row.get("notes")) is int
                    and row["notes"] == 1
                )
                if required:
                    checked = {e[1]: e[2] for e in events if e[0] == "verified"}
                    m["drawing_ms"] = (checked[16] - checked[1]) / 1_000_000
    return ("fail" if failed else "pass" if required else "blocked"), m


def report(rows):
    if not isinstance(rows, list):
        raise ValueError("Use an array of evidence rows.")
    clients = {
        c: dict(worst_ms=dict.fromkeys(LIMITS_MS), scenarios={}, runs=[], profiles={p: {} for p in PROFILES[c]})
        for c in CLIENTS
    }
    scales = {p: {} for profiles in PROFILES.values() for p in profiles}
    host_sessions = {}
    order = ["pass", "blocked", "fail"]
    seen = set()
    approvals = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("client") not in clients or row.get("scenario") not in SCENARIOS:
            raise ValueError("Unknown client or scenario.")
        c, s = row["client"], row["scenario"]
        p = row.get("profile")
        if p not in PROFILES[c] or (s in HOST and c != "WorkBuddy AI"):
            raise ValueError("Unknown client profile or incompatible scenario.")
        key = (c, p, s, row.get("run"))
        if key in seen:
            raise ValueError("Duplicate run ID.")
        seen.add(key)
        client = clients[c]
        verdict, m = _row(row)
        if verdict == "pass":
            scales[p].setdefault(s, set()).add(row["scale_percent"])
            if m and m["events"]:
                approval = next((e[1] for e in m["events"] if e[0] == "approved"), None)
                if approval is None or approval in approvals:
                    raise ValueError("Missing or reused approved task.")
                approvals.add(approval)
            if s in HOST:
                pair = host_sessions.setdefault((s.removesuffix("_next"), row["host_session"]), {})
                if s in pair:
                    raise ValueError("Duplicate task in host session.")
                pair[s] = (approval, row["ended_ns"])
        run = dict(scenario=s, run=row.get("run"), profile=p, verdict=verdict)
        if m:
            for k, v in m["worst_ms"].items():
                if v is not None:
                    client["worst_ms"][k] = max(v, client["worst_ms"][k] or 0)
            run.update(
                {
                    k: m.get(k)
                    for k in (
                        "wait_ms",
                        "launch_ms",
                        "input_ms",
                        "drawing_ms",
                        "pause_ms",
                        "verification_ms",
                        "pause_visible_ms",
                        "first_stroke_ms",
                        "total_ms",
                        "over_limit",
                        "unverified",
                    )
                }
            )
        client["runs"].append(run)
        profile = client["profiles"][p]
        profile[s] = max(profile.get(s, "pass"), verdict, key=order.index)
    host = clients["WorkBuddy AI"]["profiles"]["WorkBuddy AI"]
    for (s, _), times in host_sessions.items():
        second = s + "_next"
        if len(times) != 2 or times[s][1] >= times[second][0]:
            host[second] = max(host.get(second, "blocked"), "blocked", key=order.index)
    for name, c in clients.items():
        for p, profile in c["profiles"].items():
            if profile.get("rescale") == "pass" and not any(
                x != y for x in scales[p].get("cold", ()) for y in scales[p].get("rescale", ())
            ):
                profile["rescale"] = "blocked"
            for s in SCENARIOS:
                if s in HOST and name != "WorkBuddy AI":
                    continue
                profile.setdefault(s, "blocked")
                c["scenarios"][s] = max(c["scenarios"].get(s, "pass"), profile[s], key=order.index)
        outcomes = set(c["scenarios"].values())
        c["verdict"] = "fail" if "fail" in outcomes else "blocked" if "blocked" in outcomes else "pass"
    verdicts = {r["verdict"] for r in clients.values()}
    return dict(
        verdict="fail" if "fail" in verdicts else "blocked" if "blocked" in verdicts else "pass", clients=clients
    )


def compare(rows):
    """Five matched warm trials and a separate matched mid-stroke takeover for one experiment."""
    if not isinstance(rows, list):
        raise ValueError("Expected trial rows.")
    pairs, setups, variants, runs, approvals = {}, set(), set(), set(), set()
    incomplete = failed = False
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid trial row.")
        variant, pair, scenario = row.get("variant"), row.get("pair"), row.get("scenario")
        if (
            row.get("profile") not in PROFILES.get(row.get("client"), ())
            or scenario not in ("warm", "takeover")
            or variant not in ("baseline", "pacing", "prefetch")
            or not isinstance(pair, str)
            or not pair.strip()
        ):
            raise ValueError("Unknown matched trial.")
        if variant != "baseline":
            variants.add(variant)
        trial = pairs.setdefault((scenario, pair), {})
        if variant in trial or row.get("run") in runs:
            raise ValueError("Duplicate paired trial.")
        runs.add(row.get("run"))
        verdict, m = _row(row)
        failed |= verdict == "fail"
        size = row.get("canvas_px")
        if verdict != "pass" or type(size) is not int or not 145 <= size <= 620:
            incomplete = True
            continue
        setups.add(
            tuple(
                row[k] for k in ("client", "profile", "client_version", "windows_build", "scale_percent", "canvas_px")
            )
        )
        approved = next(e[1] for e in m["events"] if e[0] == "approved")
        if approved in approvals:
            raise ValueError("Reused approval in speed trials.")
        approvals.add(approved)
        if scenario == "warm" and (m["takeovers"] or m["interrupted_attempts"] or m["wait_ms"]["user"]):
            incomplete = True
        trial[variant] = m

    trials = [pair for (s, _), pair in pairs.items() if s == "warm"]
    takeovers = [pair for (s, _), pair in pairs.items() if s == "takeover"]
    if (
        failed
        or incomplete
        or len(variants) != 1
        or len(setups) != 1
        or len(trials) != 5
        or len(takeovers) != 1
        or any(len(pair) != 2 for pair in pairs.values())
    ):
        return {"verdict": "fail" if failed else "blocked", "eligible": False}

    def summary(label):
        timings = [pair[label]["drawing_ms"] for pair in trials]
        return dict(
            median_ms=median(timings),
            slowest_ms=max(timings),
            takeover_ms=takeovers[0][label]["worst_ms"]["takeover"],
            trials=[
                {k: pair[label][k] for k in ("first_stroke_ms", "drawing_ms", "total_ms", "wait_ms")} for pair in trials
            ],
        )

    name = variants.pop()
    base, candidate = summary("baseline"), summary(name)
    eligible = (
        candidate["median_ms"] < base["median_ms"]
        and candidate["slowest_ms"] <= base["slowest_ms"]
        and candidate["takeover_ms"] <= base["takeover_ms"]
    )
    return dict(
        verdict="pass" if eligible else "fail",
        eligible=eligible,
        variant=name,
        baseline=base,
        candidate=candidate,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", nargs="?", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--template", action="store_true", help="Write a blank JSON matrix to stdout")
    modes.add_argument("--compare", action="store_true", help="Compare matched 4.2 warm and takeover trials")
    args = parser.parse_args()
    if args.template:
        print(json.dumps(template(), indent=2))
        return 0
    try:
        evaluate = compare if args.compare else report
        results = evaluate(json.loads(args.evidence.read_text(encoding="utf-8-sig")) if args.evidence else [])
    except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
        parser.error("Invalid or unreadable evidence (" + type(e).__name__ + ").")
    print(json.dumps(results, indent=2))
    return {"pass": 0, "fail": 1, "blocked": 2}[results["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
