"""Recompute the release checks from local, attended Windows evidence. No device or network access."""

import argparse
import json
from pathlib import Path
import sys

from nimwing import VERSION
from nimwing.tasks.bridge import expand
from nimwing.tasks.metrics import LIMITS_MS, replay

CLIENTS = ("Antigravity", "Codex", "WorkBuddy AI", "Claude Code", "DeepSeek Harness")
FINISH = {"cold", "warm", "move", "rescale", "slow_ide", "disconnect", "reconnect", "other_ide"}
NO_INPUT = {"decline", "stop_review"}
SCENARIOS = {
    "decline": "Decline review. No screen capture or injected input.",
    "cold": "Cold start. One approval, 15 live strokes and one exact note.",
    "warm": "Warm start. One approval, new documents and the same verified result.",
    "move": "Move Paint. Relocate the canvas and finish without stray input.",
    "rescale": "Repeat at a different display scale with correct targets.",
    "switch_tab": "Switch Notepad tabs. Leave the existing document unchanged.",
    "takeover": "Move the physical mouse mid-stroke. Release input, pause and inspect after local Resume.",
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
            profile="",
            client_version="",
            windows_build="",
            nimwing_version=VERSION,
            scale_percent=None,
            scenario=s,
            run="",
            revision=CAT,
            step=None,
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
            first_stroke_ns=None,
            ended_ns=None,
        )
        for c in CLIENTS
        for s, expected in SCENARIOS.items()
    ]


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
        required = required and row["step"] == 0 and row.get("approvals") == 0 and m is not None and not m["events"]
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
            if s == "takeover":
                required = required and m["takeovers"] > 0 and row.get("local_resume") is True
            if s in FINISH:
                strokes = row.get("first_stroke_ns")
                verified = [e[1] for e in events if e[0] == "verified"]
                ready_to_draw = next((e[2] for e in events if e[:2] == ["ready", 2]), None)
                first_checked = next((e[2] for e in events if e[:2] == ["verified", 2]), None)
                required = required and (
                    row.get("approvals") == 1
                    and row["step"] == 18
                    and m["gaps"] == 17
                    and not m["active_step"]
                    and verified == list(range(1, 19))
                    and type(strokes) is int
                    and ready_to_draw is not None
                    and first_checked is not None
                    and start <= ready_to_draw <= strokes <= first_checked <= end
                    and row.get("strokes") == 15
                    and row.get("notes") == 1
                )
                if required:
                    m["first_stroke_ms"] = (strokes - start) / 1_000_000
    return ("fail" if failed else "pass" if required else "blocked"), m


def report(rows):
    if not isinstance(rows, list):
        raise ValueError("Use an array of evidence rows.")
    clients = {c: dict(worst_ms=dict.fromkeys(LIMITS_MS), scenarios={}, runs=[]) for c in CLIENTS}
    scales = {c: {} for c in CLIENTS}
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("client") not in clients or row.get("scenario") not in SCENARIOS:
            raise ValueError("Unknown client or scenario.")
        c, s = row["client"], row["scenario"]
        key = (c, s, row.get("run"))
        if key in seen:
            raise ValueError("Duplicate run ID.")
        seen.add(key)
        client = clients[c]
        verdict, m = _row(row)
        if verdict == "pass":
            scales[c].setdefault(s, set()).add(row["scale_percent"])
        run = dict(scenario=s, run=row.get("run"), profile=row.get("profile"), verdict=verdict)
        if m:
            for k, v in m["worst_ms"].items():
                if v is not None:
                    client["worst_ms"][k] = max(v, client["worst_ms"][k] or 0)
            run.update(
                {
                    k: m.get(k)
                    for k in (
                        "wait_ms",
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
        previous = client["scenarios"].get(s, "pass")
        order = ["pass", "blocked", "fail"]
        client["scenarios"][s] = max(previous, verdict, key=order.index)
    for name, c in clients.items():
        for s in SCENARIOS:
            c["scenarios"].setdefault(s, "blocked")
        if c["scenarios"]["rescale"] == "pass" and not any(
            x != y for x in scales[name].get("cold", ()) for y in scales[name].get("rescale", ())
        ):
            c["scenarios"]["rescale"] = "blocked"
        outcomes = set(c["scenarios"].values())
        c["verdict"] = "fail" if "fail" in outcomes else "blocked" if "blocked" in outcomes else "pass"
    verdicts = {r["verdict"] for r in clients.values()}
    return dict(
        verdict="fail" if "fail" in verdicts else "blocked" if "blocked" in verdicts else "pass", clients=clients
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", nargs="?", type=Path)
    parser.add_argument("--template", action="store_true", help="Write a blank JSON matrix to stdout")
    args = parser.parse_args()
    if args.template:
        print(json.dumps(template(), indent=2))
        return 0
    try:
        results = report(json.loads(args.evidence.read_text(encoding="utf-8-sig")) if args.evidence else [])
    except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
        parser.error("Invalid or unreadable evidence (" + type(e).__name__ + ").")
    print(json.dumps(results, indent=2))
    return {"pass": 0, "fail": 1, "blocked": 2}[results["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
