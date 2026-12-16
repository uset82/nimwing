"""Single-provider OpenRouter speech. No arbitrary model, custom voice, file or URL input."""

from __future__ import annotations

import asyncio
from decimal import Decimal
import re

import httpx

from .free import _zero

MODEL = "heygen/heygen-voice-1-turbo:free"
VOICES = ("nadine", "tabitha", "bram", "gareth", "noelle", "meredith", "sabrina", "lucian", "weston", "vincent")
DEFAULT = VOICES[0]
RATE = 44100
_LIMIT = 45 * RATE * 2
_API = "https://openrouter.ai/api/v1"
_CATALOG = _API + "/models?output_modalities=speech"
_ENDPOINTS = _API + "/models/" + MODEL + "/endpoints"
_UNAVAILABLE = "Cannot verify this free voice and endpoint. No text was sent."


def _free(row):
    rates = row.get("pricing")
    return isinstance(rates, dict) and {"prompt", "completion"} <= rates.keys() and all(map(_zero, rates.values()))


async def _verify(client, voice):
    if voice not in VOICES:
        raise ValueError("Choose a stock voice from nimwing_voice status.")
    try:
        catalog, endpoints = await asyncio.gather(
            client.get(_CATALOG, headers={"Cache-Control": "no-cache"}),
            client.get(_ENDPOINTS, headers={"Cache-Control": "no-cache"}),
        )
        entries = catalog.raise_for_status().json(parse_float=Decimal)["data"]
        (item,) = [m for m in entries if m["id"] == MODEL]
        details = endpoints.raise_for_status().json(parse_float=Decimal)["data"]
        (endpoint,) = details["endpoints"]
        if (
            _free(item)
            and item["architecture"]["input_modalities"] == ["text"]
            and item["architecture"]["output_modalities"] == ["speech"]
            and "/api/v1/audio/speech" in item["endpoints"]
            and isinstance(item["supported_voices"], list)
            and voice in item["supported_voices"]
            and details["id"] == MODEL
            and endpoint["model_id"] == MODEL
            and endpoint["tag"] == "heygen"
            and _free(endpoint)
        ):
            return
    except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, httpx.HTTPError):
        pass
    raise RuntimeError(_UNAVAILABLE)


async def _receipt(client, headers, request_id):
    """Generation metadata can arrive after the audio. Never retry synthesis."""
    if not request_id or not re.fullmatch(r"gen-[a-zA-Z0-9_-]{1,128}", request_id):
        return False
    for delay in (0, 0.4, 0.8):
        if delay:
            await asyncio.sleep(delay)
        try:
            response = await client.get(_API + "/generation", params={"id": request_id}, headers=headers, timeout=3)
            if response.status_code == 404:
                continue
            info = response.raise_for_status().json(parse_float=Decimal)["data"]
            if not isinstance(info, dict) or info.get("id") != request_id or info.get("total_cost") is None:
                return False
            if not _zero(info["total_cost"]) or info.get("is_byok", False) is not False:
                raise RuntimeError("Unexpected voice billing. Check OpenRouter Activity before using speech again.")
            return True
        except (httpx.HTTPError, KeyError, TypeError, ValueError, ArithmeticError):
            return False
    return False


async def synthesize(text: str, voice: str, key: str, cancelled) -> tuple[bytes, bool]:
    """Generate one reviewed sentence. Do not return raw API errors, identifiers or credentials."""
    if not key:
        raise RuntimeError("Run nimwing setup-key to configure free OpenRouter voice.")
    headers = {"Authorization": "Bearer " + key}
    try:
        async with (
            asyncio.timeout(40),
            httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=20, headers={"Accept-Encoding": "identity"}
            ) as client,
        ):
            await _verify(client, voice)
            if cancelled():
                raise RuntimeError("Voice request stopped before sending.")
            async with client.stream(
                "POST",
                _API + "/audio/speech",
                headers=headers,
                json={
                    "model": MODEL,
                    "voice": voice,
                    "input": text,
                    "response_format": "pcm",
                    "provider": {"only": ["heygen"], "allow_fallbacks": False},
                },
            ) as response:
                if response.status_code == 429:
                    raise RuntimeError("Free speech quota reached. Try later. No fallback was used.")
                if response.status_code in (401, 403):
                    raise RuntimeError("OpenRouter declined voice access. Check your key and provider settings.")
                if response.status_code != 200:
                    raise RuntimeError(f"Free speech unavailable (HTTP {response.status_code}). No fallback was used.")
                mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
                if mime not in {"audio/pcm", "audio/x-pcm", "application/octet-stream"}:
                    raise RuntimeError("Expected raw PCM audio from the free voice service.")
                generation = response.headers.get("x-generation-id")
                audio = bytearray()
                async for block in response.aiter_bytes(chunk_size=32768):
                    if cancelled():
                        raise RuntimeError("Voice request stopped.")
                    if len(audio) + len(block) > _LIMIT:
                        raise RuntimeError("Voice response exceeded 45 seconds.")
                    audio.extend(block)
            if not audio or len(audio) % 2 or audio.startswith((b"RIFF", b"ID3", b"OggS", b"fLaC")):
                raise RuntimeError("No usable PCM audio received.")
            verified = await _receipt(client, headers, generation)
            return bytes(audio), verified
    except (httpx.HTTPError, TimeoutError, UnicodeError):
        raise RuntimeError("Free voice service could not be reached. No fallback was used.") from None
