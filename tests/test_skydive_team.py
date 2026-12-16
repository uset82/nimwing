"""Persistent local task queues with no real provider access or Windows prompts."""

import asyncio
from contextlib import asynccontextmanager
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings
from mcp.shared.memory import create_connected_server_and_client_session

from freefall import skydive_team as team
from freefall.skydive_session import Desktop


def model_info(name="openrouter/free", **prices):
    return {
        "id": name,
        "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
        "pricing": {"prompt": "0", "completion": "0", **prices},
    }


def catalog_response(request, *models):
    assert request.method == "GET" and str(request.url) == "https://openrouter.ai/api/v1/models"
    assert "Authorization" not in request.headers and not request.content
    return httpx.Response(200, json={"data": models or [model_info()]})


def answer(content):
    return httpx.Response(200, json={"usage": {"cost": 0}, "choices": [{"message": {"content": content}}]})


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    from unittest.mock import Mock

    monkeypatch.setattr(team, "Ownership", Mock)
    path = tmp_path / "queue" / "tasks.sqlite3"
    monkeypatch.setattr(team, "_location", lambda: path)
    monkeypatch.setattr(team, "_key", lambda: "")
    real_client = httpx.AsyncClient

    def blocked(**kw):
        pytest.fail("Unexpected attempt to contact a provider")

    monkeypatch.setattr(httpx, "AsyncClient", blocked)

    def install(handler):
        def offline(**kw):
            assert kw.get("trust_env") is False and kw.get("follow_redirects") is False
            return real_client(transport=httpx.MockTransport(handler), **kw)

        monkeypatch.setattr(httpx, "AsyncClient", offline)

    return path, install


@asynccontextmanager
async def session(d):
    Settings.model_rebuild()
    server = FastMCP("test-sky-team", log_level="WARNING")
    team.register_team(server, d)
    async with create_connected_server_and_client_session(server) as client:

        async def call(action, error=False, **args):
            result = await client.call_tool("nimwing_team", {"action": action, **args})
            if error:
                assert result.isError
                return result.content[0].text
            assert not result.isError, result.content
            return result.structuredContent

        yield call


def test_queue_persists_across_clients_and_preserves_completed_results(isolated):
    async def check():
        tasks = [f"Review module {i}" for i in range(128)]
        async with session(Desktop()) as call:
            state = await call("status")
            assert state["task_limit"] == 128 and not state["configured"]
            assert not state["automatic_external_requests"] and not state["desktop_access"]
            assert not isolated[0].exists()
            await call("create", tasks=[], error=True)
            await call("create", tasks=tasks + ["one too many"], error=True)
            data = await call("create", tasks=tasks)
            assert len(data["tasks"]) == 128 and data["external_requests"] == 0
            key = data["team_id"]
            await call("complete", team_id=key, ids=[1], result="Not claimed", error=True)
            for ids in ([], [0], [1, 1], [129]):
                await call("claim", team_id=key, ids=ids, error=True)
            claimed = await call("claim", team_id=key, ids=[1, 128])
            assert [row["n"] for row in claimed["tasks"] if row["status"] == "claimed"] == [1, 128]
            await call("claim", team_id=key, ids=[1], error=True)
            await call("complete", team_id=key, ids=[1], result="Ready for review")
        async with session(Desktop()) as call:
            assert (await call("list"))["teams"] == [{"team_id": key, "total": 128, "completed": 1}]
            data = await call("read", team_id=key)
            assert [r["brief"] for r in data["tasks"]] == tasks
            assert data["tasks"][0]["result"] == "Ready for review"
            assert data["tasks"][127]["status"] == "claimed"
            await call("cancel", team_id=key, ids=[128])
            restored = await call("requeue", team_id=key, ids=[128])
            assert restored["tasks"][127]["status"] == "ready"
            for action in ("claim", "cancel", "requeue"):
                await call(action, team_id=key, ids=[1], error=True)

    asyncio.run(check())


def test_concurrent_claim_is_atomic():
    key = team._create(["first", "second"])
    stale = team._tasks(key)
    team._update(key, [stale[1]], "claimed")
    with pytest.raises(RuntimeError, match="changed"):
        team._update(key, stale, "claimed")
    assert [row["status"] for row in team._tasks(key)] == ["ready", "claimed"]


def test_no_approval_bypass(monkeypatch):
    d = Desktop(from_ide=True)
    d._prompt = AsyncMock(side_effect=RuntimeError("Review declined"))

    async def check():
        async with session(d) as call:
            for secret in ("password=fixture", "Authorization Bearer fake", "api_key: sample"):
                await call("create", tasks=[secret], error=True)
            key = (await call("create", tasks=["a", "b", "c", "d", "e"]))["team_id"]
            args = dict(team_id=key, ids=[1], error=True)
            assert "NIMWING_OPENROUTER_API_KEY" in await call("consult", **args)
            monkeypatch.setattr(team, "_key", lambda: "fixture")
            await call("consult", team_id=key, ids=[1, 2, 3, 4, 5], error=True)
            d.screen = object()
            await call("consult", **args)
            d.screen = None
            d.session = {"app": "fake.exe"}
            await call("consult", **args)
            d.session = {}
            d._prompt.assert_not_awaited()
            assert "declined" in await call("consult", **args)

            def stop(*args):
                d.epoch += 1

            d._prompt.side_effect = stop
            assert "Stopped" in await call("consult", **args)
            assert all(row["status"] == "ready" for row in team._tasks(key))
        async with session(Desktop(simulated=True)) as call:
            await call("create", tasks=["sample"], error=True)
            await call("consult", **args)

    asyncio.run(check())


def test_approved_parallel_briefs_and_quota_retry(isolated, monkeypatch):
    d = Desktop(from_ide=True)
    d._prompt = AsyncMock()
    monkeypatch.setattr(team, "_key", lambda: "synthetic-credential")
    requests = []

    async def check():
        started = asyncio.Event()

        async def consult(request):
            d._prompt.assert_awaited_once()
            if request.method == "GET":
                return catalog_response(request)
            assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
            assert request.headers["Authorization"] == "Bearer synthetic-credential"
            payload = json.loads(request.content)
            assert payload["model"] == "openrouter/free" and "tools" not in payload
            assert "models" not in payload
            assert payload["provider"] == {
                "allow_fallbacks": False,
                "max_price": dict(prompt=0, completion=0, request=0, image=0),
            }
            assert payload["plugins"] == [{"id": "web", "enabled": False}]
            assert payload["usage"] == {"include": True}
            assert [m["role"] for m in payload["messages"]] == ["system", "user"]
            brief = payload["messages"][1]["content"]
            assert "never send this" not in request.content.decode()
            requests.append(brief)
            if len(requests) == 4:
                started.set()
            await asyncio.wait_for(started.wait(), timeout=2)
            if brief == "design":
                return httpx.Response(429, text="untrusted message")
            return answer("Notes on " + brief)

        isolated[1](consult)
        async with session(d) as call:
            key = (await call("create", tasks=["design", "review", "edit", "build", "never send this"]))["team_id"]
            result = await call("consult", team_id=key, ids=[1, 2, 3, 4])
            assert sorted(requests) == ["build", "design", "edit", "review"]
            assert result["external_requests"] == 4 and "quota" in result["errors"]["1"].lower()
            assert [r["status"] for r in result["tasks"]] == ["ready", "done", "done", "done", "ready"]
            assert result["tasks"][1]["result"] == "Notes on review"
            assert "synthetic-credential" not in json.dumps(result)
            assert "untrusted message" not in json.dumps(result)
            preview = d._prompt.await_args.args[-1]
            assert "never send this" not in preview and all(brief in preview for brief in requests)
            await call("consult", team_id=key, ids=[2], error=True)
            d._prompt.assert_awaited_once()

    asyncio.run(check())


def test_stop_cancels_wait_and_requeues_unfinished_tasks(isolated, monkeypatch):
    d = Desktop(from_ide=True)
    d._prompt = AsyncMock()
    monkeypatch.setattr(team, "_key", lambda: "synthetic-credential")

    async def check():
        started = asyncio.Event()
        canceled = asyncio.Event()

        async def delay(request):
            if request.method == "GET":
                return catalog_response(request)
            started.set()
            try:
                await asyncio.wait_for(asyncio.Event().wait(), timeout=3)
            except asyncio.CancelledError:
                canceled.set()
                raise

        isolated[1](delay)
        async with session(d) as call:
            key = (await call("create", tasks=["draft"]))["team_id"]
            pending = asyncio.create_task(call("consult", team_id=key, ids=[1], error=True))
            await asyncio.wait_for(started.wait(), timeout=2)
            assert team._tasks(key)[0]["status"] == "consulting"
            await d.stop()
            assert "stopped" in (await asyncio.wait_for(pending, timeout=2)).lower()
            assert canceled.is_set()
            row = team._tasks(key)[0]
            assert row["status"] == "ready" and not row["result"]

    asyncio.run(check())


def test_catalog_text_only_zero_priced_routes(isolated):
    async def catalog(request):
        voice = model_info("v/audio:free")
        voice["architecture"]["output_modalities"] = ["audio"]
        missing = model_info("v/missing:free")
        del missing["pricing"]["completion"]
        return catalog_response(
            request,
            model_info(),
            model_info("v/a:free", prompt="0.0000"),
            model_info("v/paid"),
            model_info("v/a:free:online"),
            model_info("~v/latest:free"),
            model_info("v/b:free", request="0.00001"),
            model_info("v/c:free", prompt=False),
            model_info("v/d:free", completion="-1"),
            model_info("v/e:free", image="1e-4096"),
            model_info("v/f:free", extra=None),
            model_info("v/g:free", internal_reasoning="1"),
            model_info("v/duplicate:free"),
            model_info("v/duplicate:free", prompt=1),
            voice,
            missing,
        )

    async def check():
        isolated[1](catalog)
        async with session(Desktop()) as call:
            data = await call("models")
            assert data["models"] == ["openrouter/free", "v/a:free"]
            assert data["generations"] == 0 and not isolated[0].exists()

    asyncio.run(check())


@pytest.mark.parametrize("model", ["p/x", "v/x:free:online", "openrouter/auto", "../x:free", "v/x:online:free", ""])
def test_disallowed_models_never_reach_prompt_or_network(model, monkeypatch):
    d = Desktop()
    d._prompt = AsyncMock()
    monkeypatch.setattr(team, "_key", lambda: "synthetic")

    async def check():
        async with session(d) as call:
            key = (await call("create", tasks=["summary"]))["team_id"]
            await call("consult", team_id=key, ids=[1], models=[model], error=True)
            d._prompt.assert_not_awaited()

    asyncio.run(check())


@pytest.mark.parametrize("problem", ["billable", "missing", "redirect", "timeout", "malformed", "stopped"])
def test_all_tasks_held_if_pricing_unconfirmed(isolated, monkeypatch, problem):
    d = Desktop()
    d._prompt = AsyncMock()
    monkeypatch.setattr(team, "_key", lambda: "synthetic")
    requests = []

    async def blocked(request):
        requests.append(request.method)
        if problem == "redirect":
            return httpx.Response(302, headers={"Location": "https://invalid.example"})
        if problem == "timeout":
            raise httpx.ConnectTimeout("timeout")
        if problem == "malformed":
            return httpx.Response(200, text="invalid")
        if problem == "missing":
            return catalog_response(request)
        if problem == "stopped":
            await d.stop()
        return catalog_response(request, model_info(), model_info("v/x:free", request=int(problem == "billable")))

    async def check():
        isolated[1](blocked)
        async with session(d) as call:
            key = (await call("create", tasks=["first", "second"]))["team_id"]
            await call("consult", team_id=key, ids=[1, 2], models=["openrouter/free", "v/x:free"], error=True)
            assert requests == ["GET"]
            assert all(r["status"] == "ready" for r in team._tasks(key))

    asyncio.run(check())


def test_explicit_models_and_failed_cost_receipts(isolated, monkeypatch):
    d = Desktop()
    d._prompt = AsyncMock()
    monkeypatch.setattr(team, "_key", lambda: "synthetic")
    requests = {}

    async def consult(request):
        if request.method == "GET":
            return catalog_response(request, model_info(), model_info("v/x:free"))
        payload = json.loads(request.content)
        brief = payload["messages"][-1]["content"]
        requests[brief] = payload["model"]
        if brief == "good":
            return answer("review ok")
        meta = {"byok": {"cost": 0, "is_byok": True}, "unknown": {}, "nonzero": {"cost": 0.1}}
        return httpx.Response(200, json={"usage": meta[brief], "choices": [{"message": {"content": "discard"}}]})

    async def check():
        isolated[1](consult)
        async with session(d) as call:
            key = (await call("create", tasks=["byok", "good", "nonzero", "unknown"]))["team_id"]
            data = await call("consult", team_id=key, ids=[2, 4, 3, 1], models=["v/x:free"] + ["openrouter/free"] * 3)
            assert requests.pop("good") == "v/x:free" and set(requests.values()) == {"openrouter/free"}
            assert data["models"]["2"] == "v/x:free" and "v/x:free" in d._prompt.await_args.args[-1]
            assert set(data["errors"]) == {"1", "3", "4"} and "discard" not in str(data)
            assert data["tasks"][1]["result"] == "review ok"
            assert data["confirmed_zero_cost_ids"] == [2]

    asyncio.run(check())
