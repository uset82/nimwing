"""The AirPlay adapter talks only to this in-memory substitute for Manina."""

import asyncio
import io
import json

import httpx
from PIL import Image
import pytest

from nimwing.mobile import airplay
from nimwing.mobile.contract import Action, Control
from nimwing.mobile.policy import prepare


def _screenshot():
    buf = io.BytesIO()
    Image.new("RGB", (320, 640), "#123456").save(buf, format="JPEG")
    return {
        "picture": buf.getvalue(),
        "mime": "image/jpeg",
        "text": [
            {"text": "Calculator", "words": [{"text": "Calculator", "x": 24, "y": 106, "w": 72, "h": 14}]},
            {"text": "Search", "words": [{"text": "Search", "x": 130, "y": 512, "w": 60, "h": 14}]},
        ],
    }


class _Bridge:
    def __init__(self):
        self.health = {"pid": 4231, "version": "0.2.20", "iphones": True, "tasks": 0}
        self.phone = {
            "name": "main",
            "paired": True,
            "keyboard": True,
            "mirroring": True,
            "pairingSeconds": 0,
            "pointerSeen": True,
            "pointer": {"travel": [-30, 940, 2150], "from": "measured"},
            "phoneIp": "192.0.2.1",
            "receiver": "private receiver",
            "model": "private model",
        }
        self.phones = [self.phone]
        self.screen = _screenshot()
        self.actions = []
        self.reply = None
        self.clients = []
        self.local = {"port": 50123, "pid": 4231, "token": "ab" * 24, "version": "0.2.20"}

    def handle(self, request):
        assert request.url.host == "127.0.0.1" and request.url.port == 50123 and request.url.scheme == "http"
        assert request.headers["authorization"] == "Bearer " + self.local["token"]
        assert request.headers["x-manina-stats-off"] == "1"
        assert request.headers["accept-encoding"] == "identity"
        assert 0 < request.extensions["timeout"]["read"] <= 12
        path = request.url.path
        if path == "/phones/act":
            assert request.method == "POST"
            body = json.loads(request.content)
            self.actions.append(body)
            if isinstance(self.reply, Exception):
                raise self.reply
            if self.reply is not None:
                return self.reply
            result = {"ok": True, "phone": body["phone"]}
            if "text" in body:
                result.update(text=body["text"], x=60, y=113)
            return httpx.Response(200, json=result)
        assert request.method == "GET"
        if path == "/iphone/screen":
            assert dict(request.url.params) == {"phone": "iphone:main"}
            return httpx.Response(200, content=self.screen["picture"], headers={"content-type": self.screen["mime"]})
        if path == "/iphones":
            return httpx.Response(200, json={"phones": self.phones})
        assert path == "/health"
        return httpx.Response(200, json=self.health)


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    server = _Bridge()

    async def ocr(image):
        return server.screen["text"]

    monkeypatch.setattr(airplay, "_read_text", ocr)
    config = tmp_path / "server.json"
    config.write_text(json.dumps(server.local))
    config.chmod(0o600)
    monkeypatch.setenv("MANINA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid")
    monkeypatch.setenv("MANINA_URL", "https://untrusted.invalid")
    client = httpx.AsyncClient

    def mocked_client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        value = client(**kwargs, transport=httpx.MockTransport(server.handle))
        server.clients.append(value)
        return value

    monkeypatch.setattr(httpx, "AsyncClient", mocked_client)
    return server


def _adapter(name=""):
    return airplay.AirPlayAdapter(name, lambda: None, lambda: None)


def test_named_target_ocr_and_pixel_actions(bridge):
    bridge.phones.insert(0, {**bridge.phone, "name": "another"})

    async def exercise():
        adapter = _adapter("iphone:main")
        metadata = await adapter.start()
        assert set(metadata["actions"]) == {"tap", "swipe", "drag", "home", "back", "open"}
        assert all(word not in str(metadata) for word in ("private", bridge.local["token"], bridge.phone["phoneIp"]))
        for command in ("tap #1", "swipe up", "drag 8 14 319 639", "back"):
            frame = await adapter.capture()
            assert frame.image.mode == "RGB" and frame.image.size == (320, 640)
            assert frame.orientation == "portrait" and frame.app == ""
            assert frame.controls[0] == Control("text", "Calculator", 24, 106, 72, 14)
            await adapter.send(prepare(command, frame)[0])
        await adapter.close()
        await adapter.close()
        with pytest.raises(RuntimeError):
            await adapter.capture()

    asyncio.run(exercise())
    assert bridge.actions == [
        {"op": "tap", "phone": "iphone:main", "x": 60, "y": 113},
        {"op": "drag", "phone": "iphone:main", "x": 160, "y": 480, "toX": 160, "toY": 160, "hold": 0},
        {"op": "drag", "phone": "iphone:main", "x": 8, "y": 14, "toX": 319, "toY": 639, "hold": 300},
        {"op": "back", "phone": "iphone:main"},
    ]
    assert bridge.clients[0].is_closed and "Authorization" not in bridge.clients[0].headers


def test_passive_frame_and_full_size_coordinate_conversion(bridge):
    async def exercise():
        buf = io.BytesIO()
        Image.new("RGB", (1200, 2400), "white").save(buf, format="JPEG")
        bridge.screen["picture"] = buf.getvalue()
        adapter = _adapter()
        await adapter.start()
        frame = await adapter.capture()
        assert frame.image.size == (1200, 2400)
        assert not bridge.actions
        assert frame.controls[0].x == round(24 * 1200 / 780)
        action = Action("tap", 600, 1200)
        adapter.validate(action, frame)
        await adapter.send(action)
        assert bridge.actions == [{"op": "tap", "phone": "iphone:main", "x": 390, "y": 780}]
        await adapter.close()

    asyncio.run(exercise())


@pytest.mark.parametrize("name", ["iphone:any", "all", "iphone:", "android:7", "http://localhost", "main?x=0"])
def test_no_wildcards_or_url_targets(name):
    with pytest.raises(ValueError):
        _adapter(name)


@pytest.mark.parametrize("patch", [{"version": "0.2.19"}, {"token": "\r\nprivate"}, {"port": True}, {"port": 65536}])
def test_invalid_private_server_file_is_never_used(bridge, tmp_path, patch):
    (tmp_path / "server.json").write_text(json.dumps({**bridge.local, **patch}))
    with pytest.raises(RuntimeError) as error:
        asyncio.run(_adapter().start())
    assert "private" not in str(error.value) and not bridge.clients


@pytest.mark.parametrize("patch", [{"version": "0.2.18"}, {"pid": 1}, {"iphones": False}, {"tasks": 1}])
def test_rejects_stale_incompatible_or_busy_server(bridge, patch):
    bridge.health.update(patch)
    with pytest.raises(RuntimeError):
        asyncio.run(_adapter().start())
    assert bridge.clients[0].is_closed


@pytest.mark.parametrize(
    "patch",
    [
        {"paired": False},
        {"keyboard": False},
        {"mirroring": False},
        {"otherPicture": "wrong"},
        {"pairingSeconds": 45},
        {"pointerSeen": False},
        {"pointer": None},
        {"pointer": {"travel": [0, 800, 1200], "from": "default"}},
        {"pointer": {"travel": [0, -1, 1200], "from": "saved"}},
    ],
)
def test_incomplete_or_uncalibrated_target_is_refused(bridge, patch):
    bridge.phone.update(patch)
    with pytest.raises(RuntimeError):
        asyncio.run(_adapter().start())
    assert not bridge.actions


def test_ambiguous_and_replaced_devices_fail_closed(bridge):
    async def exercise():
        bridge.phones.append({**bridge.phone, "name": "other"})
        with pytest.raises(RuntimeError):
            await _adapter().start()
        with pytest.raises(RuntimeError):
            await _adapter("missing").start()
        bridge.phones.pop()
        adapter = _adapter()
        await adapter.start()
        await adapter.capture()
        bridge.phone["phoneIp"] = "192.0.2.2"
        with pytest.raises(RuntimeError):
            await adapter.send(Action("tap", 5, 5))
        bridge.phone["name"] = "other"
        with pytest.raises(RuntimeError):
            await adapter.capture()
        await adapter.close()

    asyncio.run(exercise())
    assert not bridge.actions


@pytest.mark.parametrize(
    "patch",
    [
        {"mime": "text/html"},
        {"text": []},
        {"picture": b""},
        {"picture": "not a jpeg"},
        {"text": None},
        {"text": [{"text": "overshoot", "left": 1, "right": 321, "top": 12, "bottom": 15}]},
    ],
)
def test_bad_frames_invalidate_previous_coordinates(bridge, patch):
    async def exercise():
        adapter = _adapter()
        await adapter.start()
        await adapter.capture()
        bridge.screen.update(patch)
        with pytest.raises(RuntimeError):
            await adapter.capture()
        with pytest.raises(RuntimeError):
            await adapter.send(Action("tap", 5, 5))
        await adapter.close()

    asyncio.run(exercise())
    assert not bridge.actions


def test_no_typing_unchecked_coordinates_or_blind_launch(bridge):
    async def exercise():
        adapter = _adapter()
        await adapter.start()
        await adapter.capture()
        for action in (
            Action("type", text="private"),
            Action("double"),
            Action("tap", -1, 0),
            Action("tap", 320, 0),
            Action("drag", 0, 1, 2, 640),
            Action("swipe", 1, 1, 1, 1),
            Action("open", text="calculator"),
        ):
            with pytest.raises(ValueError):
                await adapter.send(action)
        await adapter.close()

    asyncio.run(exercise())
    assert not bridge.actions


@pytest.mark.parametrize("scenario", ["match", "duplicate", "no search", "absent", "different app"])
def test_open_is_a_separate_home_then_confirmed_label_tap(bridge, scenario):
    async def exercise():
        adapter = _adapter()
        await adapter.start()
        await adapter.capture()
        await adapter.send(Action("home"))
        labels = bridge.screen["text"]
        if scenario == "duplicate":
            labels.append(labels[0])
        elif scenario == "no search":
            labels.pop()
        elif scenario == "absent":
            labels.pop(0)
        frame = await adapter.capture()
        action = prepare("open com.other.app" if scenario == "different app" else "open calculator", frame)[0]
        if scenario == "match":
            await adapter.send(action)
        else:
            with pytest.raises(ValueError):
                await adapter.send(action)
        await adapter.close()

    asyncio.run(exercise())
    expected = [{"op": "home", "phone": "iphone:main"}]
    if scenario == "match":
        expected.append({"op": "tap", "text": "Calculator", "phone": "iphone:main"})
    assert bridge.actions == expected


@pytest.mark.parametrize(
    "reply",
    [
        httpx.ReadTimeout("private"),
        httpx.Response(307, headers={"Location": "http://untrusted.invalid"}),
        httpx.Response(500, json={"error": "private"}),
        httpx.Response(200, content=b"x" * 65537),
        httpx.Response(200, json={"ok": True, "phone": "iphone:other"}),
        httpx.Response(200, json={"ok": True, "phone": "iphone:main", "note": "private"}),
    ],
)
def test_uncertain_delivery_is_sanitized_and_never_replayed(bridge, reply):
    bridge.reply = reply

    async def exercise():
        adapter = _adapter()
        await adapter.start()
        await adapter.capture()
        with pytest.raises(RuntimeError, match="unconfirmed") as error:
            await adapter.send(Action("tap", 2, 3))
        assert "private" not in str(error.value)
        with pytest.raises(RuntimeError, match="Capture"):
            await adapter.send(Action("tap", 2, 3))
        await adapter.close()

    asyncio.run(exercise())
    assert bridge.actions == [{"op": "tap", "phone": "iphone:main", "x": 2, "y": 3}]
