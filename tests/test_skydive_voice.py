"""Synthetic SAPI and consent tests. No real speakers, microphone, GUI or network."""

import asyncio
import sys
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from freefall import skydive_voice as voice
from freefall.skydive_session import Desktop


@pytest.fixture
def rig(monkeypatch):
    desktop = Desktop(from_ide=True)
    desktop._prompt = AsyncMock()
    lease = Mock()
    monkeypatch.setattr(voice, "Ownership", lambda: lease)
    monkeypatch.setattr(voice, "_key", lambda: "")
    monkeypatch.setattr(voice.tts, "synthesize", AsyncMock(side_effect=AssertionError("Unexpected cloud speech")))
    monkeypatch.setattr(voice, "_voices", lambda: {"David": "local-a", "Zira": "local-b"})
    token, speaker, com = Mock(), Mock(), Mock()
    token.SetId.side_effect = lambda id_: setattr(token, "Id", id_)
    speaker.WaitUntilDone.return_value = True

    def dispatch(name):
        desktop._prompt.assert_awaited_once()
        lease.take.assert_called_once()
        lease.release.assert_not_called()
        return {"SAPI.SpObjectToken": token, "SAPI.SpVoice": speaker}[name]

    monkeypatch.setitem(sys.modules, "pythoncom", com)
    monkeypatch.setitem(sys.modules, "win32com.client", SimpleNamespace(Dispatch=dispatch))
    return SimpleNamespace(d=desktop, speaker=speaker, token=token, com=com, lease=lease)


def test_transcript_needs_approval_before_and_after(rig, monkeypatch):
    async def capture():
        rig.d._prompt.assert_awaited_once()
        return "Select the chart"

    monkeypatch.setattr(voice, "listen", capture)
    result = asyncio.run(voice.listen_once(rig.d))
    assert rig.d._prompt.await_count == 2
    assert result == dict(transcript="Select the chart", microphone=False, external_requests=0)
    assert rig.d._prompt.await_args.args[-1] == result["transcript"]
    rig.lease.release.assert_called_once()


@pytest.mark.parametrize("step", ["before", "after", "during", "connected"])
def test_voice_input_respects_stop_and_decline(step, rig, monkeypatch):
    async def run():
        d = rig.d
        if step == "connected":
            d.session = {"mode": "drive"}
        if step in ("before", "after"):
            d._prompt.side_effect = [None] * int(step == "after") + [RuntimeError("Declined")]

        async def capture():
            if step == "during":
                await d.stop()
                await asyncio.sleep(5)
            return "never share this"

        mock = AsyncMock(side_effect=capture)
        monkeypatch.setattr(voice, "listen", mock)
        with pytest.raises(RuntimeError) as error:
            await asyncio.wait_for(voice.listen_once(d), timeout=1)
        assert "never share" not in str(error.value)
        assert mock.await_count == int(step in ("during", "after"))
        if step != "connected":
            rig.lease.release.assert_called_once()

    asyncio.run(run())


def test_voice_status_and_explicit_plain_text_only(rig):
    status = voice.voice_status()
    assert status["offline_voices"] == ["David", "Zira"] and status["available"]
    assert status["default_voice"] == "nadine" and not status["configured"]
    assert not status["microphone"] and not status["external_requests"]
    rig.com.CoInitialize.assert_not_called()
    spoken = '<voice required="Name=Other">Hello!</voice>'
    result = asyncio.run(voice.speak(spoken, rig.d, voice="zira"))
    assert result["ok"] and result["voice"] == "Zira" and spoken not in str(result)
    assert result["external_requests"] == 0 and result["microphone"] is False
    assert rig.d._prompt.await_args.args[3] == spoken and "Zira" in rig.d._prompt.await_args.args[1]
    rig.token.SetId.assert_called_once_with("local-b")
    rig.speaker.Speak.assert_called_once_with(spoken, 17)
    rig.com.CoUninitialize.assert_called_once()
    rig.lease.release.assert_called_once()


@pytest.mark.parametrize(
    "text", ["", "    ", "a" * 241, "hidden\nline", "bearer fixture", "password=fixture", "x\x00y"]
)
def test_reject_unsafe_text_before_review(rig, text):
    with pytest.raises(ValueError):
        asyncio.run(voice.speak(text, rig.d))
    rig.d._prompt.assert_not_awaited()
    rig.lease.take.assert_not_called()
    rig.speaker.Speak.assert_not_called()


@pytest.mark.parametrize("case", ["no-voices", "unknown", "app", "desktop", "simulation", "other-ide"])
def test_no_automatic_fallback_or_desktop_overlap(rig, monkeypatch, case):
    if case == "no-voices":
        monkeypatch.setattr(voice, "_voices", lambda: {})
        assert not voice.voice_status()["available"]
    elif case == "app":
        rig.d.session = {"connected": True}
    elif case == "desktop":
        rig.d.screen = object()
    elif case == "simulation":
        rig.d.simulated = True
    elif case == "other-ide":
        rig.lease.take.side_effect = RuntimeError("Already in use")
    with pytest.raises((RuntimeError, ValueError)):
        asyncio.run(voice.speak("Hello", rig.d, voice="remote" if case == "unknown" else "David"))
    rig.d._prompt.assert_not_awaited()
    rig.speaker.Speak.assert_not_called()


@pytest.mark.parametrize("case", ["denied", "stopped", "cancelled"])
def test_cancelled_local_review_never_speaks(rig, case):
    if case == "denied":
        rig.d._prompt.side_effect = RuntimeError("Review declined")
    elif case == "cancelled":
        rig.d._prompt.side_effect = asyncio.CancelledError
    else:
        rig.d._prompt.side_effect = lambda *_: setattr(rig.d, "epoch", rig.d.epoch + 1)
    with pytest.raises((RuntimeError, asyncio.CancelledError)):
        asyncio.run(voice.speak("Hello", rig.d, voice="David"))
    rig.speaker.Speak.assert_not_called()
    rig.lease.release.assert_called_once()


def test_stop_purges_pending_speech(rig):
    def stop(_timeout):
        rig.d.epoch += 1
        return False

    rig.speaker.WaitUntilDone.side_effect = stop
    with pytest.raises(RuntimeError, match="stopped"):
        asyncio.run(voice.speak("Hello", rig.d, voice="David"))
    assert rig.speaker.Speak.call_args_list == [call("Hello", 17), call("", 19)]
    rig.com.CoUninitialize.assert_called_once()
    rig.lease.release.assert_called_once()


def test_mcp_cancellation_holds_lease_until_purge(rig):
    started = threading.Event()

    def wait(_timeout):
        started.set()
        return False

    def release():
        assert rig.speaker.Speak.call_args_list == [call("Hello", 17), call("", 19)]
        rig.com.CoUninitialize.assert_called_once()

    rig.speaker.WaitUntilDone.side_effect = wait
    rig.lease.release.side_effect = release

    async def run():
        pending = asyncio.create_task(voice.speak("Hello", rig.d, voice="David"))
        assert await asyncio.to_thread(started.wait, 3)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending

    asyncio.run(run())
    rig.lease.release.assert_called_once()


def test_sapi_failure_never_echoes_message_or_falls_back(rig):
    rig.speaker.WaitUntilDone.side_effect = OSError("Private content")
    with pytest.raises(RuntimeError, match="requested voice") as error:
        asyncio.run(voice.speak("Private content", rig.d, voice="David"))
    assert "Private content" not in str(error.value)
    assert rig.speaker.Speak.call_args_list == [call("Private content", 17), call("", 19)]
    rig.com.CoUninitialize.assert_called_once()
    rig.lease.release.assert_called_once()


@pytest.mark.parametrize("name", ["", "Bram", "Noelle"])
def test_cloud_voice_default_and_selection(rig, monkeypatch, name):
    selected = name.casefold() or "nadine"
    monkeypatch.setattr(voice, "_key", lambda: "fixture")

    async def generate(text, speaker, key, cancelled):
        rig.d._prompt.assert_awaited_once()
        title, body, accept, sample = rig.d._prompt.await_args.args
        assert selected.title() in title and "OpenRouter" in title and "HeyGen" in body
        assert "Send" in accept and text == sample == "Test sentence"
        assert speaker == selected and key == "fixture" and not cancelled()
        return b"\x00\x01", True

    monkeypatch.setattr(voice.tts, "synthesize", generate)
    play = Mock(return_value=True)
    monkeypatch.setattr(voice.playback, "play", play)
    result = asyncio.run(voice.speak("Test sentence", rig.d, voice=name))
    assert result["model"] == "heygen/heygen-voice-1-turbo:free"
    assert result["voice"] == selected and result["generations"] == 1
    assert result["cost_receipt"] == "zero" and "Test sentence" not in str(result)
    assert play.call_args.kwargs == dict(encoding="pcm", sample_rate=44100)
    rig.speaker.Speak.assert_not_called()
    rig.lease.release.assert_called_once()


@pytest.mark.parametrize("reason", ["key", "permission", "stopped", "denied", "quota"])
def test_no_silent_switch_to_sapi_or_repeat(rig, monkeypatch, reason):
    if reason != "key":
        monkeypatch.setattr(voice, "_key", lambda: "fixture")
    if reason == "permission":
        rig.d._prompt.side_effect = RuntimeError("Declined")
    if reason == "stopped":
        rig.d._prompt.side_effect = lambda *_: setattr(rig.d, "epoch", rig.d.epoch + 1)
    if reason == "denied":
        rig.lease.take.side_effect = RuntimeError("Already active")
    if reason == "quota":
        voice.tts.synthesize.side_effect = RuntimeError("Quota reached")
    with pytest.raises(RuntimeError):
        asyncio.run(voice.speak("Hello", rig.d))
    assert voice.tts.synthesize.await_count == int(reason == "quota")
    rig.speaker.Speak.assert_not_called()


def test_stop_during_cloud_synthesis(rig, monkeypatch):
    monkeypatch.setattr(voice, "_key", lambda: "fixture")
    play = Mock()
    monkeypatch.setattr(voice.playback, "play", play)

    async def run():
        started, ended = asyncio.Event(), asyncio.Event()

        async def blocked(*args):
            started.set()
            try:
                await asyncio.sleep(10)
            finally:
                ended.set()

        monkeypatch.setattr(voice.tts, "synthesize", blocked)
        pending = asyncio.create_task(voice.speak("Test", rig.d))
        await asyncio.wait_for(started.wait(), 1)
        await rig.d.stop()
        with pytest.raises(RuntimeError, match="stopped"):
            await asyncio.wait_for(pending, 1)
        assert ended.is_set()
        rig.lease.release.assert_called_once()
        play.assert_not_called()

    asyncio.run(run())
