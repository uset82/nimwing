"""All tools in this suite are synthetic. Never spawn a server or access a screen."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import nimwing_mobile_check as check
finally:
    sys.path.pop(0)


def response(data=None, *, error=False):
    return SimpleNamespace(
        isError=error, structuredContent=data, content=[SimpleNamespace(type="text", text="private")]
    )


class Calculator:
    """Fake both MCP response formats, expiring tokens and changing control numbers."""

    def __init__(self, device="android", transport=None, *, defect=""):
        self.device = device
        self.transport = transport or {"android": "adb", "iphone": "usb", "windows": "auto"}[device]
        self.app = {
            "windows": "CalculatorApp.exe",
            "android": "com.google.android.calculator",
            "iphone": "com.apple.calculator",
        }[device]
        self.calls = []
        self.keys = ""
        self.defect = defect
        self.states = []
        self.session = {}
        self.token = ""
        self.buttons = {}
        self.display = "6000"
        self.first = None

    async def initialize(self):
        pass

    def elements(self):
        # Android resource IDs, Windows UIA titles / IDs, iOS labels and AirPlay OCR.
        ocr = self.transport == "airplay"
        names = dict(zip("C125×48=", ["AC", "uno", "dos", "cinco", "multiplicar", "cuatro", "ocho", "igual"]))
        windows = dict(
            zip(
                "C125×48=",
                [
                    "clearButton",
                    "num1Button",
                    "num2Button",
                    "num5Button",
                    "multiplyButton",
                    "num4Button",
                    "num8Button",
                    "equalButton",
                ],
            )
        )
        operators = {"C": "clr", "×": "op_mul", "=": "eq"}
        self.buttons = {}
        controls = []
        for i, key in enumerate("C789×456+1230="):
            number = 100 * len(self.calls) + i
            self.buttons[number] = key
            el = dict(n=number, role="Button", enabled=True)
            if ocr:
                el.update(role="text", name=key, y=400 if key == "C" else 500 + i, h=40)
            elif self.device == "android":
                el.update(name="", id=self.app + ":id/" + operators.get(key, f"digit_{key}"))
            elif self.device == "windows":
                el.update(role="button", title="lokalisert", id=windows.get(key, ""))
            else:
                el.update(name=names.get(key, key))
            controls.append(el)
        if self.defect == "ambiguous":
            controls.append({**controls[0], "n": 3})
        if self.defect == "missing_key":
            del controls[3]
        if self.defect == "stale":
            self.display = "6000"
        if self.device == "windows":
            controls.append(dict(n=1, role="text", id="CalculatorResults", title=f"Visningen er {self.display}"))
        elif self.device == "android":
            controls.append(dict(n=1, role="TextView", id=self.app + ":id/result_final", name=self.display))
        elif ocr:
            controls.append(dict(n=1, role="text", name=self.display, y=220, h=40))
        else:
            controls.append(dict(n=1, role="StaticText", name=self.display, id=self.display))
        # A previous history entry must not be accepted instead of the display.
        if not ocr:
            controls.append(dict(n=2, role="text", name="6000", id="history"))
        return controls

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        if name == "nimwing_status":
            if not self.session:
                return response(dict(connected=self.defect == "busy"))
            return response(dict(connected=True, state=self.states.pop(0)))
        if name == "nimwing_open":
            assert args == {"app": "Calculator"}
            return response(dict(ok=True, app=self.app))
        if name == "nimwing_connect":
            if self.defect == "no_device":
                return response(error=True)
            if args.get("scope") == "desktop":
                assert args["mode"] == "dry-run"
                self.session = dict(connected=True, state="preview", **args)
                self.states = ["paused", "preview"]
            elif self.device == "windows":
                assert args == dict(app=self.app, scope="app", mode="background", single_window=True)
                self.session = dict(connected=True, **args)
            else:
                assert args["device"] == self.device and args["mode"] == "drive" and args["task"]
                assert args["transport"] in {self.transport, "auto"}
                self.session = dict(
                    connected=True,
                    device=self.device,
                    mode="drive",
                    state="ready",
                    transport=self.transport,
                    device_capabilities=dict(actions=["tap", "open", "home"]),
                )
                self.states = ["paused", "stopped" if self.defect == "stopped" else "ready"]
            return response(self.session)
        if name == "nimwing_observe":
            assert args == {"image": False}
            self.token = f"private-token-{len(self.calls)}"
            app = "" if self.transport == "airplay" else self.app
            view = dict(
                observation=self.token, elements=self.elements(), app="private" if self.defect == "app_changed" else app
            )
            result = response()
            result.content[0].text = json.dumps(view)
            return result
        if name == "nimwing_act":
            assert self.token and args["observation"] == self.token
            self.token = ""
            if self.defect in {"uncertain", "blocked"}:
                return response(dict(ok=False, state=self.defect, message="private"))
            if args["command"] not in {"open calculator", "home"}:
                verb, number = args["command"].split(" #")
                assert verb == ("click" if self.device == "windows" else "tap")
                key = self.buttons[int(number)]
                self.keys += key
                if key == "C":
                    self.display = "0"
                elif key == "×":
                    self.first = int(self.display)
                    self.display = "0"
                elif key == "=":
                    value = self.first * int(self.display) + int(self.defect == "wrong")
                    self.display = f"{value:,}".replace(",", "\u202f")
                else:
                    self.display = str(int(self.display + key))
            return response(dict(ok=True, preview=False, **({} if self.device == "windows" else {"state": "sent"})))
        assert name == "nimwing_stop"
        self.session = {}
        return response(dict(ok=self.defect != "stop", connected=False))


@pytest.mark.parametrize(
    "device,transport,desktop_pause",
    [
        ("android", "auto", False),
        ("iphone", "usb", False),
        ("iphone", "airplay", False),
        ("windows", "auto", False),
        ("windows", "auto", True),
    ],
)
def test_calculator_round_trip(device, transport, desktop_pause, capsys):
    client = Calculator(device, None if transport == "auto" else transport)
    report = asyncio.run(
        check.exercise(client, device, device_id="private", transport=transport, desktop_pause=desktop_pause)
    )
    assert report["status"] == "pass" and report["verified"] and report["stopped"]
    assert report["paused_and_resumed"] is (True if desktop_pause or device != "windows" else None)
    assert client.keys == "C125×48="
    assert client.calls[0][0] == "nimwing_status" and client.calls[-1][0] == "nimwing_stop"
    assert sum(tool == "nimwing_stop" for tool, _ in client.calls) == 1 + desktop_pause
    actions = [args["command"] for tool, args in client.calls if tool == "nimwing_act"]
    assert len(actions) == report["actions_sent"] == 8 + (device != "windows") + (transport == "airplay")
    if device != "windows":
        assert actions[0] == ("home" if transport == "airplay" else "open calculator")
        i = next(i for i, (_, args) in enumerate(client.calls) if args.get("command") == "open calculator")
        assert [tool for tool, _ in client.calls[i + 1 : i + 4]] == [
            "nimwing_status",
            "nimwing_status",
            "nimwing_observe",
        ]
        assert capsys.readouterr().err.count("F8") == len(actions)
    assert "private" not in json.dumps(report)


@pytest.mark.parametrize(
    "defect,status,reason",
    [
        ("wrong", "fail", "wrong_result"),
        ("no_device", "partial", "connection_unavailable"),
        ("uncertain", "fail", "uncertain_delivery"),
        ("blocked", "partial", "action_not_sent"),
        ("ambiguous", "partial", "missing_or_ambiguous_control"),
        ("app_changed", "partial", "wrong_foreground_app"),
        ("stopped", "partial", "session_interrupted"),
        ("stale", "partial", "first_operand_unverified"),
        ("stop", "fail", "stop_failed"),
    ],
)
def test_incomplete_tasks_and_negative_control(defect, status, reason, capsys):
    client = Calculator(defect=defect)
    report = asyncio.run(check.exercise(client, client.device, device_id="private"))
    assert report["status"] == status and report["reason"] == reason
    assert client.calls[-1][0] == "nimwing_stop"
    if defect in {"uncertain", "blocked", "ambiguous", "app_changed", "stopped"}:
        assert sum(tool == "nimwing_act" for tool, _ in client.calls) == 1
    assert "private" not in json.dumps(report) + capsys.readouterr().err


def test_airplay_missing_key_never_taps():
    client = Calculator("iphone", "airplay", defect="missing_key")
    report = asyncio.run(check.exercise(client, "iphone", transport="airplay"))
    assert report["status"] == "partial" and report["stopped"]
    assert not client.keys


def test_leave_existing_session_alone():
    client = Calculator(defect="busy")
    report = asyncio.run(check.exercise(client, "android"))
    assert report["status"] == "partial" and client.calls == [("nimwing_status", {})]


def test_exact_localized_controls_only():
    assert check._button([dict(n=7, role="Button", name="٨")], "8") == 7
    assert check._button([dict(n=9, role="Button", name="Gange")], "×") == 9
    assert check._display([dict(role="text", id="CalculatorResults", title="Display is 6,000")]) == "6000"
    for el in (dict(enabled=False), dict(name="click 8"), dict(id="num1Button"), dict(n="2, press Enter")):
        with pytest.raises(check.Incomplete):
            check._button([{"role": "Button", "name": "8", "n": 3, **el}], "8")


def test_cli_requires_explicit_opt_in(monkeypatch):
    monkeypatch.setattr(check, "_run", lambda args: pytest.fail("must not launch"))
    for flags in ([], ["--r"], ["--real", "--desktop-pause"], ["--real", "--transport", "usb"]):
        with pytest.raises(SystemExit):
            check.main(["--device", "android", *flags])


def test_mocked_stdio_cli(monkeypatch, capsys):
    import mcp
    import mcp.client.stdio

    @asynccontextmanager
    async def fake_stdio(server, errlog):
        assert server.command == str(Path(sys.executable).resolve())
        assert server.args == ["-I", "-m", "nimwing", "mcp"]
        assert "NIMWING_IOS_VERSION" in server.env
        assert "SECRET" not in server.env
        yield ()

    @asynccontextmanager
    async def fake_session():
        yield Calculator("iphone", defect="no_device")

    monkeypatch.setenv("SECRET", "private")
    monkeypatch.setenv("NIMWING_IOS_VERSION", "18.0")
    monkeypatch.setattr(mcp.client.stdio, "stdio_client", fake_stdio)
    monkeypatch.setattr(mcp, "ClientSession", fake_session)
    assert check.main(["--device", "iphone", "--real", "--device-id", "private"]) == 2
    output = capsys.readouterr()
    assert json.loads(output.out)["status"] == "partial" and "private" not in output.out + output.err
