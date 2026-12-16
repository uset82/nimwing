"""Drive an in-memory Appium substitute. No iPhone, Appium server, or developer tools required."""

import asyncio
import base64
import io
import json
import logging

import httpx
import pytest
from PIL import Image

from nimwing.mobile.contract import Action, Control
from nimwing.mobile.policy import prepare
from nimwing.mobile.xcuitest import XCUITestAdapter

UDID = "00008020-0011223344556677"
SESSION = "/session/private-session"
SOURCE = """<?xml version="1.0" encoding="UTF-8"?>
<AppiumAUT>
 <XCUIElementTypeApplication name="Test">
  <XCUIElementTypeWindow visible="true">
   <XCUIElementTypeButton name="id-seven" label="7" enabled="true" visible="true" x="10" y="20" width="20" height="10"/>
   <XCUIElementTypeStaticText value="ignored" enabled="true" visible="false" x="5" y="5" width="1" height="1"/>
   <XCUIElementTypeTextField label="Memo" value="private value" enabled="true" visible="true"
        x="5" y="60" width="80" height="14"/>
   <XCUIElementTypeButton label="Edge" enabled="false" visible="true" x="-5" y="198" width="20" height="10"/>
  </XCUIElementTypeWindow>
 </XCUIElementTypeApplication>
</AppiumAUT>"""


def _png(size=(300, 600)):
    buf = io.BytesIO()
    Image.new("RGBA", size, "#808010").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _response(value, status=200, **headers):
    stream = httpx.ByteStream(json.dumps({"value": value}).encode())
    return httpx.Response(status, stream=stream, headers=headers)


class _Appium:
    def __init__(self):
        self.requests = []
        self.actions = []
        self.session = {"sessionId": "private-session", "capabilities": {"platformName": "iOS", "udid": UDID}}
        self.app = {"bundleId": "org.example.demo", "pid": 10, "processArguments": {"args": ["private arguments"]}}
        self.window = {"x": 0, "y": 0, "width": 100, "height": 200}
        self.locked = False
        self.active = "field"
        self.role = "XCUIElementTypeTextField"
        self.rect = {"x": 5, "y": 60, "width": 80, "height": 14}
        self.xml = SOURCE
        self.image = _png()
        self.overrides = {}
        self.switch = False

    def handle(self, request):
        assert request.url.scheme == "http" and request.url.host == "127.0.0.1" and request.url.port == 5171
        assert request.headers["Accept-Encoding"] == "identity"
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, body))
        if path in self.overrides:
            return self.overrides[path]
        if request.method == "POST" and path == "/session":
            return _response(self.session)
        if request.method == "DELETE" and path == SESSION:
            return _response(None)
        assert path.startswith(SESSION + "/")
        path = path[len(SESSION) :]
        if request.method == "GET":
            if path == "/element/active":
                if not self.active:
                    return _response({"error": "no such element"}, 404)
                return _response({"element-6066-11e4-a52e-4f735466cecf": self.active})
            if path == "/screenshot" and self.switch:
                self.app["pid"] += 1
            return _response(
                {
                    "/source": self.xml,
                    "/screenshot": self.image,
                    "/window/rect": self.window,
                    "/element/field/name": self.role,
                    "/element/field/rect": self.rect,
                }[path]
            )
        assert request.method == "POST"
        if path == "/execute/sync":
            if body["script"] == "mobile: activeAppInfo":
                return _response(self.app)
            if body["script"] == "mobile: isLocked":
                return _response(self.locked)
            if body["script"] == "mobile: launchApp" and not self.switch:
                self.app["bundleId"] = body["args"][0]["bundleId"]
        self.actions.append((path, body))
        return _response(None)


@pytest.fixture
def appium(monkeypatch):
    server = _Appium()
    monkeypatch.setenv("HTTP_PROXY", "https://proxy.invalid")
    monkeypatch.setenv("NIMWING_APPIUM_PORT", "5171")
    monkeypatch.setenv("NIMWING_IOS_VERSION", "18.6.1")
    monkeypatch.setenv("NIMWING_WDA_BUNDLE_ID", "org.example.Runner.xctrunner")

    def transport(**opts):
        assert opts["trust_env"] is False and opts["retries"] == 0
        return httpx.MockTransport(server.handle)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport)
    return server


def _adapter(udid=UDID):
    return XCUITestAdapter(udid, lambda: None, lambda: None)


def test_session_owns_only_its_approved_device_and_no_app(appium, caplog):
    caplog.set_level(logging.INFO)

    async def run():
        phone = _adapter()
        info = await phone.start()
        assert len(appium.requests) == 1
        caps = appium.requests[0][2]["capabilities"]["alwaysMatch"]
        assert caps["appium:udid"] == UDID and caps["appium:platformVersion"] == "18.6.1"
        assert caps["appium:usePreinstalledWDA"] is True
        assert caps["appium:updatedWDABundleId"] == "org.example.Runner.xctrunner"
        assert caps["appium:updatedWDABundleIdSuffix"] == ""
        assert caps["appium:autoLaunch"] is False and caps["appium:shouldTerminateApp"] is False
        assert caps["appium:skipLogCapture"] is True and caps["appium:noReset"] is True
        assert not {"appium:app", "appium:bundleId", "appium:webDriverAgentUrl"} & caps.keys()
        assert set(info["actions"]) == {"tap", "double", "swipe", "drag", "type", "home", "open"}
        assert UDID not in str(info) and "private" not in str(info)
        with pytest.raises(RuntimeError):
            await phone.start()
        with pytest.raises(RuntimeError):
            await phone.send(Action("home"))
        await phone.capture()
        await phone.close()
        await phone.close()
        assert [r for r in appium.requests if r[0] == "DELETE"] == [("DELETE", SESSION, None)]
        assert appium.actions == []
        assert "private" not in caplog.text and UDID not in caplog.text

    asyncio.run(run())


def test_controls_and_each_input_use_the_current_screen(appium):
    async def run():
        phone = _adapter()
        await phone.start()
        frame = await phone.capture()
        assert frame.app == "org.example.demo" and frame.orientation == "portrait"
        assert frame.image.mode == "RGB" and frame.image.size == (300, 600)
        assert frame.controls == [
            Control("Button", "7", 30, 60, 60, 30, id="id-seven"),
            Control("TextField", "Memo", 15, 180, 240, 42, focused=True, editable=True),
            Control("Button", "Edge", 0, 594, 45, 6, enabled=False),
        ]
        for command in [
            "click 7",
            "double 299 599",
            'type "Søknad 🚲"',
            "home",
            "open calculator",
            "open org.example.demo",
        ]:
            action, _ = prepare(command, await phone.capture())
            await phone.send(action)
            with pytest.raises(RuntimeError):
                await phone.send(action)
        assert appium.actions == [
            ("/execute/sync", {"script": "mobile: tap", "args": [{"x": 20, "y": 25}]}),
            ("/execute/sync", {"script": "mobile: doubleTap", "args": [{"x": 99, "y": 199}]}),
            ("/element/field/value", {"text": "Søknad 🚲"}),
            ("/execute/sync", {"script": "mobile: pressButton", "args": [{"name": "home"}]}),
            ("/execute/sync", {"script": "mobile: launchApp", "args": [{"bundleId": "com.apple.calculator"}]}),
            ("/execute/sync", {"script": "mobile: launchApp", "args": [{"bundleId": "org.example.demo"}]}),
        ]
        await phone.close()

    asyncio.run(run())


def test_scroll_and_drag_landscape(appium):
    async def run():
        phone = _adapter()
        await phone.start()
        appium.window.update(width=200, height=100)
        appium.image = _png((400, 200))
        for command in ["scroll down", "drag 200 150 200 50"]:
            frame = await phone.capture()
            assert frame.orientation == "landscape"
            await phone.send(prepare(command, frame)[0])
        for index, (path, body) in enumerate(appium.actions):
            assert path == "/actions"
            (finger,) = body["actions"]
            assert finger["parameters"] == {"pointerType": "touch"}
            steps = finger["actions"]
            assert [s["type"] for s in steps] == ["pointerMove", "pointerDown", "pause", "pointerMove", "pointerUp"]
            assert [(s["x"], s["y"]) for s in steps if "x" in s] == [(100, 75), (100, 25)]
            assert (steps[2]["duration"] >= 500) == bool(index)
        assert len(appium.actions) == 2
        await phone.close()

    asyncio.run(run())


@pytest.mark.parametrize("change", ["app", "lock", "pid", "size", "field"])
def test_changed_target_blocks_delivery(appium, change):
    async def run():
        phone = _adapter()
        await phone.start()
        await phone.capture()
        if change == "app":
            appium.app["bundleId"] = "org.example.other"
        elif change == "lock":
            appium.locked = True
        elif change == "pid":
            appium.app["pid"] += 1
        elif change == "size":
            appium.window.update(width=200, height=100)
        else:
            appium.active = "another-field"
        with pytest.raises(RuntimeError):
            await phone.send(Action("type", text="hi") if change == "field" else Action("tap", 3, 8))
        assert appium.actions == []
        await phone.close()

    asyncio.run(run())


@pytest.mark.parametrize("state", ["locked", "secure", "secure-focus"])
def test_never_capture_or_act_on_protected_screens(appium, state):
    async def run():
        phone = _adapter()
        await phone.start()
        if state == "locked":
            appium.locked = True
        elif state == "secure":
            appium.xml = SOURCE.replace("TextField", "SecureTextField")
        else:
            appium.role = "XCUIElementTypeSecureTextField"
        frame = await phone.capture()
        assert frame.protected and not frame.controls and frame.image.getbbox() is None
        assert not any(path.endswith("/screenshot") for _, path, _ in appium.requests)
        with pytest.raises(RuntimeError):
            await phone.send(Action("home"))
        assert appium.actions == []
        await phone.close()

    asyncio.run(run())


def test_refuses_unverified_focus_and_arbitrary_actions(appium):
    async def run():
        phone = _adapter()
        await phone.start()
        appium.active = None
        for action in [
            Action("type", text="hi"),
            Action("open", text="https://site.invalid"),
            Action("tap", -1, 0),
            Action("drag", 1, 1, 5, 600),
            Action("swipe", 0, 0, 1, 1),
            Action("shell"),
            Action("back"),
        ]:
            frame = await phone.capture()
            assert not any(c.focused for c in frame.controls)
            with pytest.raises(ValueError):
                await phone.send(action)
        assert appium.actions == []
        await phone.close()

    asyncio.run(run())


@pytest.mark.parametrize("case", ["xml", "doctype", "screenshot", "scale", "active-id", "switch", "oversize"])
def test_bad_observation_invalidates_any_earlier_capture(appium, case):
    async def run():
        phone = _adapter()
        await phone.start()
        await phone.capture()
        if case == "xml":
            appium.xml = "<app>private"
        elif case == "doctype":
            appium.xml = '<!DOCTYPE a [<!ENTITY b "private">]><XCUIElementTypeApplication/>'
        elif case == "screenshot":
            appium.image = "private"
        elif case == "scale":
            appium.image = _png((600, 300))
        elif case == "active-id":
            appium.active = "../private"
        elif case == "switch":
            appium.switch = True
        else:
            appium.overrides[SESSION + "/window/rect"] = _response(dict(appium.window, extra=" " * 131072))
        with pytest.raises(RuntimeError) as exc:
            await phone.capture()
        assert "private" not in str(exc.value)
        with pytest.raises(RuntimeError):
            await phone.send(Action("home"))
        assert appium.actions == []
        await phone.close()

    asyncio.run(run())


def test_unconfirmed_action_never_retried_or_logged(appium, caplog):
    async def run():
        phone = _adapter()
        await phone.start()
        await phone.capture()
        key = SESSION + "/element/field/value"
        appium.overrides[key] = _response({"error": "unknown error", "message": "private text"}, 500)
        action = Action("type", text="private text")
        with pytest.raises(RuntimeError, match="Unconfirmed") as exc:
            await phone.send(action)
        assert "private" not in str(exc.value) + caplog.text
        with pytest.raises(RuntimeError):
            await phone.send(action)
        assert sum(path == key for _, path, _ in appium.requests) == 1
        await phone.capture()
        appium.switch = True
        with pytest.raises(RuntimeError, match="Unconfirmed"):
            await phone.send(Action("open", text="calculator"))
        assert len(appium.actions) == 1
        await phone.close()

    asyncio.run(run())


def test_failed_start_cleans_only_valid_session_ids_and_never_redirects(appium):
    async def run():
        phone = _adapter()
        appium.session["capabilities"]["udid"] = "other"
        with pytest.raises(RuntimeError):
            await phone.start()
        assert appium.requests[-1] == ("DELETE", SESSION, None)
        appium.session["sessionId"] = "../other"
        with pytest.raises(RuntimeError):
            await phone.start()
        appium.overrides["/session"] = _response(appium.session, 307, Location="https://outside.invalid")
        with pytest.raises(RuntimeError):
            await phone.start()
        await phone.close()
        assert [m for m, _, _ in appium.requests] == ["POST", "DELETE", "POST", "POST"]

    asyncio.run(run())


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("NIMWING_APPIUM_PORT", "4723@other.invalid"),
        ("NIMWING_APPIUM_PORT", "65536"),
        ("NIMWING_IOS_VERSION", "17.9"),
        ("NIMWING_IOS_VERSION", ""),
        ("NIMWING_WDA_BUNDLE_ID", "com.app.id --argument"),
    ],
)
def test_bad_configuration_never_contacts_device(appium, monkeypatch, name, value):
    with pytest.raises(ValueError):
        asyncio.run(_adapter("auto").start())
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        asyncio.run(_adapter().start())
    assert not appium.requests
