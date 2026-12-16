"""Opt-in Calculator check against a local Nimwing MCP server.

Use --device android|iphone|windows --real on a disposable Calculator session.
The check clears the current calculation. Review all local prompts yourself.
Only counters, timings and fixed outcomes reach the JSON report.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import time
import unicodedata


_APPS = {
    "windows": {"calculatorapp.exe", "calculator.exe", "calc.exe"},
    "iphone": {"com.apple.calculator"},
    "android": {
        "com.android.calculator2",
        "com.google.android.calculator",
        "com.sec.android.app.popupcalculator",
        "com.miui.calculator",
    },
}
_KEYS = {
    "+": {"+"},
    "C": {
        "c",
        "ac",
        "clear",
        "all clear",
        "clear all",
        "clearbutton",
        "clr",
        "borrar",
        "borrar todo",
        "fjern",
        "slett",
    },
    "×": {
        "×",
        "*",
        "x",
        "multiply",
        "multiply by",
        "multiplybutton",
        "op_mul",
        "times",
        "por",
        "multiplicar",
        "gange",
        "gang",
        "mal",
        "fois",
    },
    "=": {"=", "equals", "equal", "equalbutton", "eq", "igual", "lik", "er lik", "gleich", "égal"},
}
for _n, _words in enumerate(
    zip(
        "zero one two three four five six seven eight nine".split(),
        "cero uno dos tres cuatro cinco seis siete ocho nueve".split(),
        "null en to tre fire fem seks sju åtte ni".split(),
    )
):
    _KEYS[str(_n)] = {str(_n), f"num{_n}button", f"digit_{_n}", *_words}
_DISPLAY_IDS = {"calculatorresults", "display", "result", "result_final", "formula", "calc_edt_formula"}


class Incomplete(Exception):
    """Fixed reason codes only. Never include a tool's message or device data."""


def _normalize(value):
    value = unicodedata.normalize("NFKC", value or "").strip().casefold()
    return "".join(
        str(unicodedata.decimal(c)) if c.isdecimal() else c for c in value if unicodedata.category(c) != "Cf"
    )


def _button(elements, key):
    matches = []
    for el in elements:
        if _normalize(el.get("role")) not in {"button", "imagebutton"} or el.get("enabled", True) is not True:
            continue
        label = _normalize(el.get("name") or el.get("title") or el.get("label"))
        identifier = _normalize(el.get("id")).split(":id/")[-1]
        keys = {k for k, labels in _KEYS.items() if label in labels or identifier in labels}
        if key in keys:
            if len(keys) != 1 or el.get("editable") or el.get("sensitive"):
                raise Incomplete("unsafe_control")
            matches.append(el.get("n"))
    if len(matches) != 1 or type(matches[0]) is not int or not 1 <= matches[0] <= 999999:
        raise Incomplete("missing_or_ambiguous_control")
    return matches[0]


def _ocr_layout(elements):
    """AirPlay has no app ID. Require a complete, unambiguous keypad on every frame.

    A single digit in the upper readout can also appear on a key. Use the observed
    multiplication row to separate these, never a guessed screen coordinate.
    """
    labels = [el for el in elements if el.get("role") == "text"]
    multiply = [el for el in labels if _normalize(el["name"]) in {"×", "x", "*"}]
    if len(multiply) != 1:
        raise Incomplete("unverified_ocr_layout")
    row = multiply[0]["y"]
    layout = []
    for el in labels:
        if el["y"] + el["h"] >= row or _normalize(el["name"]) in {"c", "ac"}:
            layout.append({**el, "role": "button"})
        else:
            layout.append(el)
    for key in "0123456789+×=":
        _button(layout, key)
    return layout


def _display(elements):
    """Prefer the result field over formula text. Ignore history and button labels."""
    numbers = [[], [], []]
    for el in elements:
        role = _normalize(el.get("role"))
        identifier = _normalize(el.get("id")).split(":id/")[-1]
        if role in {"button", "imagebutton"} or el.get("sensitive"):
            continue
        value = _normalize(el.get("value") or el.get("name") or el.get("title") or el.get("label"))
        if identifier in _DISPLAY_IDS:
            rank = 1 if "formula" in identifier else 0
            # Windows UI Automation names the field e.g. "Display is 6,000".
            value = re.sub(r"^[^\W\d_][^\d+\-×=]*[ :]", "", value)
        elif role in {"statictext", "text", "textview"} and identifier in {"", value}:
            rank = 2
        else:
            continue
        if re.fullmatch(r"\d+|\d[., '’٬]\d{3}", value):
            numbers[rank].append(re.sub(r"\D", "", value))
        elif rank < 2 and value:
            numbers[rank].append(None)
    for group in numbers:
        if group:
            return group[0] if len(group) == 1 else None
    return None


async def _call(client, tool, **args):
    async with asyncio.timeout(180 if tool != "stop" else 10):
        result = await client.call_tool("nimwing_" + tool, args)
    if result.isError:
        raise Incomplete("connection_unavailable" if tool == "connect" else "tool_error")
    data = result.structuredContent
    if data is None and len(result.content) == 1 and result.content[0].type == "text":
        # nimwing_observe returns a JSON text block, even with image=False.
        data = json.loads(result.content[0].text)
    if not isinstance(data, dict):
        raise Incomplete("invalid_response")
    return data


async def _pause(client, active):
    for expected, current, button in (("paused", active, "Pause"), (active, "paused", "Resume")):
        print(f"Press {button} locally on Nimwing's controls within 60 seconds.", file=sys.stderr, flush=True)
        deadline = time.monotonic() + 60
        while True:
            status = await _call(client, "status")
            if status.get("connected") is not True or status.get("state") not in {expected, current}:
                raise Incomplete("session_interrupted")
            if status["state"] == expected:
                break
            if time.monotonic() >= deadline:
                raise Incomplete("pause_or_resume_timeout")
            await asyncio.sleep(0.35)


async def exercise(client, device, *, device_id="", transport="auto", desktop_pause=False):
    """Run the same task through an initialized MCP client. Never retry an action."""
    started = time.monotonic()
    mobile = device != "windows"
    ocr = device == "iphone" and transport == "airplay"
    report = dict(
        device=device,
        status="partial",
        stage="status",
        observations=0,
        actions_sent=0,
        controls="ocr" if ocr else "accessibility",
        verified=False,
        paused_and_resumed=False if mobile or desktop_pause else None,
        stopped=False,
    )

    async def observe():
        view = await _call(client, "observe", image=False)
        if not view.get("observation") or view.get("simulated") or view.get("state") in {"paused", "stopped"}:
            raise Incomplete("invalid_observation")
        report["observations"] += 1
        return view

    async def act(view, command):
        if mobile:
            print("Review the phone action. Press F8 locally only if correct.", file=sys.stderr, flush=True)
        result = await _call(client, "act", observation=view["observation"], command=command)
        if result.get("state") == "uncertain":
            report.update(status="fail")
            raise Incomplete("uncertain_delivery")
        if result.get("ok") is not True or result.get("preview") or result.get("simulated") or result.get("duplicate"):
            raise Incomplete("action_not_sent")
        if mobile and result.get("state") != "sent":
            raise Incomplete("action_not_sent")
        report["actions_sent"] += 1

    async def calculator():
        view = await observe()
        if view.get("truncated"):
            raise Incomplete("truncated_controls")
        elements = view.get("elements", [])
        if ocr and not view.get("app"):
            return view, _ocr_layout(elements)
        if view.get("app", "").casefold() not in _APPS[device]:
            raise Incomplete("wrong_foreground_app")
        return view, elements

    async def stop():
        result = await _call(client, "stop")
        if result.get("ok") is not True or result.get("connected") is not False:
            raise Incomplete("stop_failed")

    if (await _call(client, "status")).get("connected") is not False:
        return {**report, "reason": "session_busy"}
    try:
        if mobile:
            report["stage"] = "connect"
            session = await _call(
                client,
                "connect",
                device=device,
                mode="drive",
                device_id=device_id,
                transport=transport,
                task=("Go Home, open" if ocr else "Open")
                + " Calculator, clear it, compute 125 x 48 and test Pause and Resume",
            )
            if (
                session.get("connected") is not True
                or session.get("device") != device
                or session.get("mode") != "drive"
                or session.get("state") != "ready"
                or session.get("transport")
                != ({"android": "adb", "iphone": "usb"}[device] if transport == "auto" else transport)
                or session.get("simulated")
            ):
                raise Incomplete("phone_unavailable")
            required = {"home", "open", "tap"} if ocr else {"open", "tap"}
            if not required.issubset(session.get("device_capabilities", {}).get("actions", [])):
                raise Incomplete("unsupported_controls")
            report["stage"] = "open"
            if ocr:
                print("AirPlay uses OCR. Verify the app and each marked target yourself.", file=sys.stderr)
                await act(await observe(), "home")
            await act(await observe(), "open calculator")
            report["stage"] = "pause"
            await _pause(client, "ready")
            report["paused_and_resumed"] = True
        else:
            report["stage"] = "open"
            opened = await _call(client, "open", app="Calculator")
            app = opened.get("app", "").casefold()
            if opened.get("ok") is not True or app not in _APPS[device]:
                raise Incomplete("calculator_unavailable")
            report["stage"] = "connect"
            session = await _call(
                client, "connect", app=opened["app"], scope="app", single_window=True, mode="background"
            )
            if (
                session.get("connected") is not True
                or session.get("app", "").casefold() != app
                or session.get("mode") != "background"
                or session.get("single_window") is not True
                or session.get("simulated")
            ):
                raise Incomplete("calculator_unavailable")

        report["stage"] = "calculate"
        for key in "C125×48=":
            view, elements = await calculator()
            if key == "×" and _display(elements) != "125":
                raise Incomplete("first_operand_unverified")
            number = _button(elements, key)
            await act(view, f"{'tap' if mobile else 'click'} #{number}")
        report["stage"] = "readback"
        _, elements = await calculator()
        value = _display(elements)
        if value is None:
            raise Incomplete("display_unavailable")
        if value != "6000":
            report.update(status="fail")
            raise Incomplete("wrong_result")
        report["verified"] = True

        if desktop_pause and not mobile:
            report["stage"] = "desktop_pause"
            await stop()
            preview = await _call(
                client, "connect", scope="desktop", mode="dry-run", task="Test manual Pause and Resume"
            )
            if preview.get("scope") != "desktop" or preview.get("state") != "preview":
                raise Incomplete("preview_unavailable")
            await _pause(client, "preview")
            await observe()
            report["paused_and_resumed"] = True
        report.update(status="pass", stage="complete")
    except Incomplete as error:
        report["reason"] = str(error)
    finally:
        try:
            await stop()
            report["stopped"] = True
        except Exception:
            report.update(status="fail", reason="stop_failed")
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return report


async def _run(args):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    settings = {
        "iphone": ("NIMWING_IOS_VERSION", "NIMWING_WDA_BUNDLE_ID", "NIMWING_APPIUM_PORT"),
        "android": ("NIMWING_ANDROID_MIRROR", "NIMWING_ANDROID_COMPANION"),
        "windows": (),
    }
    if args.transport == "airplay":
        settings["iphone"] = ("MANINA_CONFIG_DIR",)
    environment = {name: os.environ[name] for name in settings[args.device] if name in os.environ}
    server = StdioServerParameters(
        command=str(args.python.resolve(strict=True)), args=["-I", "-m", "nimwing", "mcp"], env=environment
    )
    with open(os.devnull, "w") as errlog:
        async with stdio_client(server, errlog=errlog) as streams, ClientSession(*streams) as client:
            async with asyncio.timeout(45):
                await client.initialize()
            return await exercise(
                client,
                args.device,
                device_id=args.device_id,
                transport=args.transport,
                desktop_pause=args.desktop_pause,
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--device", choices=tuple(_APPS), required=True)
    parser.add_argument("--real", action="store_true", required=True, help="Request real input with local approvals.")
    parser.add_argument(
        "--python", type=Path, default=Path(sys.executable), help="Installed Nimwing Python executable."
    )
    parser.add_argument("--device-id", default="", help="Phone identifier, required for iPhone USB.")
    parser.add_argument("--transport", choices=("auto", "adb", "usb", "airplay"), default="auto")
    parser.add_argument(
        "--desktop-pause",
        action="store_true",
        help="Separately approve a Windows preview of all displays to test Pause and Resume.",
    )
    args = parser.parse_args(argv)
    if args.device == "windows" and (args.device_id or args.transport != "auto"):
        parser.error("Phone settings require a phone target.")
    if args.device != "windows" and args.desktop_pause:
        parser.error("--desktop-pause requires --device windows.")
    if (
        args.transport not in {"auto", "adb"}
        and args.device == "android"
        or args.device == "iphone"
        and args.transport == "adb"
    ):
        parser.error("Choose a supported transport for that phone.")
    try:
        result = asyncio.run(_run(args))
    except (Exception, KeyboardInterrupt):
        result = dict(device=args.device, status="fail", reason="mcp_interrupted")
    print(json.dumps(result, indent=2))
    return {"pass": 0, "fail": 1, "partial": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
