"""Free voice transport using synthetic catalog, speech and accounting responses."""

import asyncio
import json

import httpx
import pytest

from freefall import skydive_tts as tts


@pytest.fixture
def service(monkeypatch):
    model = "heygen/heygen-voice-1-turbo:free"
    listing = dict(
        id=model,
        pricing=dict(prompt="0", completion="0"),
        supported_voices=["nadine", "bram"],
        architecture=dict(input_modalities=["text"], output_modalities=["speech"]),
        endpoints=["/api/v1/audio/speech"],
    )
    endpoint = dict(model_id=model, tag="heygen", pricing=dict(prompt=0, completion=0, discount=0))
    replies = {
        "catalog": httpx.Response(200, json={"data": [listing]}),
        "endpoints": httpx.Response(200, json={"data": {"id": model, "endpoints": [endpoint]}}),
        "speech": httpx.Response(
            200, headers={"content-type": "audio/pcm", "x-generation-id": "gen-test"}, content=b"\x01\x00" * 100
        ),
        "cost": httpx.Response(200, json={"data": dict(id="gen-test", total_cost=0, is_byok=False)}),
    }
    events = []
    real = httpx.AsyncClient

    def handler(request):
        assert request.url.host == "openrouter.ai" and request.url.scheme == "https"
        route = {
            "/api/v1/models?output_modalities=speech": "catalog",
            "/api/v1/models/heygen/heygen-voice-1-turbo:free/endpoints": "endpoints",
            "/api/v1/audio/speech": "speech",
            "/api/v1/generation?id=gen-test": "cost",
        }[request.url.raw_path.decode()]
        if route in ("catalog", "endpoints"):
            assert "Authorization" not in request.headers and not request.content
        else:
            assert request.headers["Authorization"] == "Bearer synthetic"
        if route == "speech":
            assert sorted(events) == ["catalog", "endpoints"]
            assert request.method == "POST"
            assert json.loads(request.content) == {
                "model": model,
                "voice": "nadine",
                "input": "Hi",
                "response_format": "pcm",
                "provider": {"only": ["heygen"], "allow_fallbacks": False},
            }
        else:
            assert request.method == "GET"
        events.append(route)
        return replies[route]

    def client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    return replies, events


def clip(name="nadine", stopped=False):
    return asyncio.run(tts.synthesize("Hi", name, "synthetic", lambda: stopped))


def test_price_checked_before_voice_and_receipt_after(service):
    data, zero = clip()
    assert zero and data == b"\x01\x00" * 100
    assert service[1][-2:] == ["speech", "cost"]


@pytest.mark.parametrize(
    "case", ["unpriced", "paid", "extra", "alias", "provider", "duplicate", "missing", "redirect", "stopped"]
)
def test_price_or_identity_ambiguity_blocks_speech(service, case):
    responses, events = service
    catalog = responses["catalog"].json()
    endpoints = responses["endpoints"].json()
    entry = catalog["data"][0]
    target = endpoints["data"]["endpoints"][0]
    if case == "unpriced":
        del entry["pricing"]["completion"]
    if case == "paid":
        target["pricing"]["prompt"] = "0.000004"
    if case == "extra":
        entry["pricing"]["audio"] = "0.001"
    if case == "alias":
        target["model_id"] = tts.MODEL.removesuffix(":free")
    if case == "provider":
        target["tag"] = "other"
    if case == "duplicate":
        endpoints["data"]["endpoints"].append(target)
    if case == "missing":
        entry["supported_voices"] = []
    responses["catalog"] = httpx.Response(200, json=catalog)
    responses["endpoints"] = httpx.Response(200, json=endpoints)
    if case == "redirect":
        responses["catalog"] = httpx.Response(302, headers={"Location": "https://example.invalid"})
    with pytest.raises(RuntimeError):
        clip(stopped=case == "stopped")
    assert "speech" not in events


def test_arbitrary_voice_rejected_before_requests(service):
    with pytest.raises(ValueError):
        clip("custom/free")
    assert not service[1]


@pytest.mark.parametrize("case", [401, 402, 429, 503, 302, "malformed", "oversize", "json", "billing", "byok"])
def test_no_retry_or_fallback(service, case, monkeypatch):
    replies, events = service
    if isinstance(case, int):
        replies["speech"] = httpx.Response(case, text="untrusted details")
    if case == "malformed":
        replies["speech"] = httpx.Response(200, headers={"content-type": "audio/pcm"}, content=b"x")
    if case == "oversize":
        monkeypatch.setattr(tts, "_LIMIT", 20)
    if case == "json":
        replies["speech"] = httpx.Response(200, json={"detail": "untrusted details"})
    if case in ("billing", "byok"):
        replies["cost"] = httpx.Response(
            200, json={"data": dict(id="gen-test", total_cost=int(case == "billing"), is_byok=case == "byok")}
        )
    with pytest.raises(RuntimeError) as e:
        clip()
    assert events.count("speech") == 1 and "untrusted details" not in str(e.value)


def test_missing_receipt_never_claims_zero_cost(service):
    service[0]["cost"] = httpx.Response(403)
    data, confirmed = clip()
    assert data and not confirmed
