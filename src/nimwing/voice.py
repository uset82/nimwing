"""Reviewed OpenRouter speech, optional offline playback and one-shot local dictation."""

from __future__ import annotations

import asyncio
import re
import sys
import threading
import time

import anyio

from . import playback, tts
from .session import Desktop, Ownership
from .speech import listen
from .team import _key, _text

_TOKENS = r"SOFTWARE\Microsoft\Speech\Voices\Tokens"
_ENGINES = {"{C64501F6-E6E6-451F-A150-25D0839BC510}", "{179F3D56-1B0B-42B2-A962-59B7EF59FE1B}"}
_ASYNC, _PURGE, _PLAIN_TEXT = 1, 2, 16
_LIMIT = 240


def _voices() -> dict[str, str]:
    if sys.platform != "win32":
        return {}
    import winreg

    voices = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _TOKENS) as root:
            for i in range(winreg.QueryInfoKey(root)[0]):
                try:
                    token = winreg.EnumKey(root, i)
                    if not token.startswith("TTS_MS_"):
                        continue
                    with winreg.OpenKey(root, token) as key:
                        if str(winreg.QueryValueEx(key, "CLSID")[0]).upper() not in _ENGINES:
                            continue
                        with winreg.OpenKey(key, "Attributes") as attr:
                            if winreg.QueryValueEx(attr, "Vendor")[0] != "Microsoft":
                                continue
                            name = str(winreg.QueryValueEx(attr, "Name")[0])
                            if re.fullmatch(r"Microsoft [\w -]{1,48} Desktop", name):
                                short = name.removeprefix("Microsoft ").removesuffix(" Desktop")
                                voices.setdefault(short, rf"HKEY_LOCAL_MACHINE\{_TOKENS}\{token}")
                except OSError:
                    continue
    except OSError:
        return {}
    return voices


def voice_status() -> dict:
    """Report configured options without contacting a provider or accessing audio devices."""
    names = list(_voices())
    configured = bool(_key())
    return dict(
        available=configured or bool(names),
        default_voice=tts.DEFAULT,
        voices=list(tts.VOICES),
        offline_voices=names,
        engine="OpenRouter",
        model=tts.MODEL,
        configured=configured,
        free_only=True,
        fallback=False,
        input="Windows Speech Recognition, one utterance after local approval",
        microphone=False,
        external_requests=0,
    )


async def listen_once(desktop: Desktop) -> dict:
    """The IDE only receives a transcript after the user reviews the local result."""
    async with desktop._serial() as epoch:
        if desktop.simulated or desktop.screen or desktop.session or desktop.proc:
            raise RuntimeError("Stop the current Nimwing session before using the microphone.")
        lease = Ownership()
        lease.take()
        try:
            await desktop._prompt(
                "Listen to one sentence?",
                "Windows will use the microphone once for up to 12 seconds. Speak after clicking Listen. "
                "You can review the words before sharing them with your IDE. No audio is uploaded.",
                "Listen once",
            )
            if epoch != desktop.epoch:
                raise RuntimeError("Voice request stopped.")
            recording = asyncio.create_task(listen())
            try:
                while not recording.done() and epoch == desktop.epoch:
                    await asyncio.wait({recording}, timeout=0.05)
                if epoch != desktop.epoch:
                    raise RuntimeError("Voice request stopped.")
                transcript = _text(recording.result(), 500)
            finally:
                recording.cancel()
                with anyio.CancelScope(shield=True):
                    await asyncio.gather(recording, return_exceptions=True)
            if epoch != desktop.epoch:
                raise RuntimeError("Voice request stopped.")
            await desktop._prompt(
                "Share this transcript?",
                "Check the words. Your IDE may send this text to its model provider. Cancel to discard it.",
                "Share text",
                transcript,
            )
            if epoch != desktop.epoch:
                raise RuntimeError("Voice request stopped.")
            return {"transcript": transcript, "external_requests": 0, "microphone": False}
        finally:
            lease.release()


def _play(text, token_id, cancelled):
    import pythoncom
    from win32com.client import Dispatch

    pythoncom.CoInitialize()
    try:
        token = Dispatch("SAPI.SpObjectToken")
        token.SetId(token_id)
        speaker = Dispatch("SAPI.SpVoice")
        speaker.Voice = token
        if speaker.Voice.Id != token_id or cancelled():
            return False
        deadline = time.monotonic() + 45
        complete = False
        try:
            speaker.Speak(text, _PLAIN_TEXT | _ASYNC)
            while not cancelled() and time.monotonic() < deadline:
                if speaker.WaitUntilDone(50):
                    complete = True
                    return True
            return False
        finally:
            if not complete:
                speaker.Speak("", _PLAIN_TEXT | _ASYNC | _PURGE)
    finally:
        pythoncom.CoUninitialize()


async def speak(text: str, desktop: Desktop, *, voice: str = "") -> dict:
    """Review one short message locally. Return a receipt without the message."""
    if not isinstance(text, str) or not text.isprintable():
        raise ValueError("Use a single line of printable text.")
    try:
        text = _text(text, _LIMIT)
    except ValueError:
        raise ValueError(f"Use 1–{_LIMIT} characters without credentials.") from None
    async with desktop._serial() as epoch:
        if desktop.simulated or desktop.screen or desktop.session or desktop.proc:
            raise RuntimeError("Stop the current Nimwing session before speaking.")
        name = voice.casefold() if voice else tts.DEFAULT
        cloud = name in tts.VOICES
        if cloud:
            key = _key()
            if not key:
                raise RuntimeError(
                    "Run nimwing setup-key to configure OpenRouter or explicitly choose an offline voice."
                )
            title = f"Speak with {name.title()} via OpenRouter?"
            detail = (
                f"Send this text to OpenRouter and HeyGen using {tts.MODEL}. They may retain it. "
                "Nimwing checks free pricing before sending. No paid fallback. People nearby may hear this message."
            )
        else:
            voices = _voices()
            name = next((n for n in voices if n.casefold() == name), None)
            if not name:
                raise ValueError("Choose a listed OpenRouter or offline voice from nimwing_voice status.")
            title = "Read this aloud?"
            detail = f"Windows will speak once using Microsoft {name} offline. People nearby may hear this message."
        lease = Ownership()
        lease.take()
        cancel = threading.Event()

        def cancelled():
            return cancel.is_set() or desktop.epoch != epoch

        try:
            await desktop._prompt(title, detail, "Send and speak" if cloud else "Speak once", text)
            if cancelled():
                raise RuntimeError("Voice request stopped.")
            if cloud:
                request = asyncio.create_task(tts.synthesize(text, name, key, cancelled))
                try:
                    while not request.done() and not cancelled():
                        await asyncio.wait({request}, timeout=0.05)
                    if cancelled():
                        raise RuntimeError("Voice request stopped. Sent text cannot be recalled.")
                    audio, verified = request.result()
                finally:
                    request.cancel()
                    with anyio.CancelScope(shield=True):
                        await asyncio.gather(request, return_exceptions=True)
                play_coro = asyncio.to_thread(playback.play, audio, cancelled, encoding="pcm", sample_rate=tts.RATE)
            else:
                play_coro = asyncio.to_thread(_play, text, voices[name], cancelled)
            running = asyncio.create_task(play_coro)
            try:
                completed = await asyncio.shield(running)
            except asyncio.CancelledError:
                cancel.set()
                with anyio.CancelScope(shield=True):
                    await asyncio.gather(running, return_exceptions=True)
                raise
            except Exception:
                raise RuntimeError("Windows could not play the requested voice.") from None
            if not completed or cancelled():
                raise RuntimeError("Playback stopped, timed out or the selected voice is unavailable.")
            if cloud:
                return dict(
                    ok=True,
                    voice=name,
                    engine="OpenRouter",
                    model=tts.MODEL,
                    free_only=True,
                    zero_price_checked=True,
                    cost_receipt="zero" if verified else "unavailable",
                    generations=1,
                    microphone=False,
                )
            return dict(ok=True, voice=name, engine="Windows SAPI", external_requests=0, microphone=False)
        finally:
            cancel.set()
            lease.release()
