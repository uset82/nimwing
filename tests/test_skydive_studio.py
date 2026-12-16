"""Project and tool-level checks operate only on disposable directories and mocked approvals."""

import asyncio
from contextlib import asynccontextmanager
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.server import Settings
from mcp.shared.memory import create_connected_server_and_client_session

from freefall import skydive_studio as studio
from freefall import skydive_studio_mcp as tools
from freefall.elements import ElementTable
from freefall.skydive_session import Desktop


@pytest.fixture(autouse=True)
def root(monkeypatch, tmp_path):
    target = tmp_path / "projects"
    monkeypatch.setattr(studio, "projects_dir", lambda: target)
    return target


def project(**kwargs):
    return asyncio.run(studio.create_project("New board", "Fixture brief", **kwargs))


def cases():
    return [
        {"id": "base", "split": "baseline", "expected": True, "evidence": "Rule"},
        {"id": "extra", "split": "holdout", "expected": ["á", 2], "evidence": "Another rule"},
    ]


def test_templates_and_versioned_builds():
    assert studio.studio_status()["reconstruct_available"]
    for template in studio.TEMPLATES:
        p = project(template=template)
        root = Path(p["folder"])
        assert (root / "AGENTS.md").is_file() and (root / "CLAUDE.md").is_file()
        assert p["project_id"] in p["ide_prompt"]
        assert "Fixture brief" in (root / "target.md").read_text(encoding="utf8")
        if template == "blank":
            assert p["entrypoint"] is None
            with pytest.raises(ValueError, match="revision"):
                studio.verify_project(p["project_id"])
        else:
            assert Path(p["entrypoint"]).is_file()
            assert studio.verify_project(p["project_id"])["integrity_match"]
        a = studio.build_project(p["project_id"], {"index.html": "before", "src/a.js": "1"})
        b = studio.build_project(p["project_id"], {"index.html": "after"})
        assert a["revision"] != b["revision"] and not b["executed"]
        assert Path(a["entrypoint"]).read_text() == "before"
        check = studio.verify_project(p["project_id"])
        assert check["revision"] == b["revision"] and check["integrity_match"]
        assert not check["ok"] and check["behavior"] == "untested"
        Path(a["entrypoint"]).write_text("edited")
        assert studio.verify_project(p["project_id"], a["revision"])["changed"] == ["index.html"]
        (Path(b["folder"]) / "extra.html").touch()
        assert not studio.verify_project(p["project_id"])["integrity_match"]


@pytest.mark.parametrize(
    "name",
    [
        "../a.js",
        "../",
        "/a.js",
        "C:/doc.md",
        "a//b.ts",
        r"src\a.js",
        "con.txt",
        "NuL.js",
        "dir./a.js",
        "a.py:ads",
        "a.html.",
        "a.exe",
        "a.bat",
        ".skydive.json",
        "a/b/c/d/e/f/g.txt",
        "a~1.txt",
    ],
)
def test_untrusted_names(name):
    with pytest.raises(ValueError):
        studio.prepare_build({name: "text"}, name)


def test_build_limits_and_collision():
    for files in (
        {"index.html": "ok", "INDEX.HTML": "duplicate"},
        {"index.html": "ok", "INDEX.HTML/a.js": "duplicate"},
        {"index.html": "  "},
        {"index.html": "ok", "a.txt": "\0"},
        {"index.html": "é" * 530000},
        {"index.html": "ok", **{f"{i}.js": "1" for i in range(40)}},
        {"main.py": "0"},
    ):
        with pytest.raises(ValueError):
            studio.prepare_build(files, "index.html")
    with pytest.raises(ValueError):
        studio.verify_project("../thing")
    with pytest.raises(ValueError):
        studio.verify_project(project()["project_id"], "../thing")


def test_cancelled_publish_leaves_no_revision():
    p = project()

    def cancel():
        raise RuntimeError("stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        studio.build_project(p["project_id"], {"index.html": "sample"}, check_cancel=cancel)
    assert list((Path(p["folder"]) / "build").iterdir()) == []


def test_integrity_and_held_out_results():
    p = project(template="board", cases=cases(), inputs={"base": 1, "extra": 2})
    key = p["project_id"]
    assert studio.verify_project(key)["behavior"] == "untested"
    actual = {"base": True, "extra": ["á", 2]}
    assert studio.verify_project(key, actual=actual)["ok"]
    for broken in ({"base": 1, "extra": ["á", 2]}, {"base": True}, {**actual, "surprise": 0}):
        report = studio.verify_project(key, actual=broken)
        assert report["integrity_match"] and not report["ok"]
        assert report["behavior"] == "fail"
    Path(p["entrypoint"]).write_text("replaced")
    check = studio.verify_project(key, actual=actual)
    assert check["behavior"] == "pass" and not check["integrity_match"] and not check["ok"]
    (Path(p["folder"]) / "tests" / "inputs.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        studio.verify_project(key, actual=actual)


def test_no_partial_invalid_case(root):
    for kw in (
        dict(inputs={"unknown": 1}),
        dict(cases=cases()[1:]),
        dict(cases=cases(), inputs={"base": 1}),
        dict(template="invalid"),
    ):
        with pytest.raises(ValueError):
            project(**kw)
    assert not root.exists()


def test_linked_paths_rejected(monkeypatch):
    p = project(template="web")
    mod, _ = studio._helpers()
    linked = mod.linked
    for path in [Path(p["folder"]), Path(p["folder"]) / "build", Path(p["entrypoint"])]:
        monkeypatch.setattr(mod, "linked", lambda item, deny=path: item == deny or linked(item))
        with pytest.raises(ValueError, match="links"):
            studio.verify_project(p["project_id"])


@asynccontextmanager
async def connection(d):
    Settings.model_rebuild()
    server = FastMCP("skydive")
    tools.register_studio(server, d)
    async with create_connected_server_and_client_session(server) as client:
        yield client


def test_live_mcp_contract(monkeypatch, tmp_path):
    d = Desktop(from_ide=True)
    d._prompt = AsyncMock()
    report = {"evidence_id": "ev_" + "b" * 64, "target_executed": False, "findings": {}}
    analyze = AsyncMock(return_value=report)
    monkeypatch.setattr(tools, "analyze_reference", analyze)

    async def test():
        async with connection(d) as client:

            async def call(name, **kw):
                result = await client.call_tool("nimwing_" + name, kw)
                assert not result.isError, result
                return result.structuredContent

            evidence = await call("rea", reference=str(tmp_path))
            assert evidence == report
            assert d._prompt.await_args.args[-1] == str(tmp_path)
            create = {"title": "Chart", "brief": "Export CSV", "evidence_id": evidence["evidence_id"], "cases": cases()}
            p = await call("create", **create)
            assert json.loads((Path(p["folder"]) / "evidence" / "rea.json").read_bytes()) == report
            analyze.assert_awaited_once_with(tmp_path)
            b = await call("build", project_id=p["project_id"], files={"index.html": "Example"})
            v = await call(
                "verify", project_id=p["project_id"], revision=b["revision"], actual={"base": True, "extra": ["á", 2]}
            )
            assert v["ok"] and v["comparison"]["holdout"]["status"] == "pass"
            assert d._prompt.await_count == 3
            await d.stop()
            assert (await client.call_tool("nimwing_create", create)).isError
            async with connection(Desktop()) as other:
                assert (await other.call_tool("nimwing_create", create)).isError

    asyncio.run(test())


def test_rejected_read_and_cancel(monkeypatch, tmp_path, root):
    d = Desktop(from_ide=True)
    d._prompt = AsyncMock(side_effect=RuntimeError("denied"))
    analyze = AsyncMock()
    monkeypatch.setattr(tools, "analyze_reference", analyze)

    async def test():
        async with connection(d) as client:
            assert (await client.call_tool("nimwing_rea", {"reference": str(tmp_path)})).isError
            analyze.assert_not_awaited()

            def cancel(*args):
                d.epoch += 1

            d._prompt.side_effect = cancel
            assert (await client.call_tool("nimwing_create", {"title": "a", "brief": "b"})).isError
            d.screen = object()
            assert (await client.call_tool("nimwing_create", {"title": "a", "brief": "b"})).isError
            assert d._prompt.await_count == 2
        async with connection(Desktop(simulated=True)) as client:
            assert (await client.call_tool("nimwing_create", {"title": "a", "brief": "b"})).isError

    asyncio.run(test())
    assert not root.exists()


def test_explicit_layout_one_use_only():
    d = Desktop()
    d.session = {"app": "secret"}
    d.proc = SimpleNamespace(returncode=None)
    d.observation = "one"
    d.table = ElementTable(
        "test",
        1,
        300,
        200,
        {
            1: dict(role="button", title="secret", value="secret", x=2, y=3, w=5, h=6),
            2: dict(role="secret", x=2, y=7, w=4, h=3),
        },
    )

    async def test():
        async with connection(d) as client:
            params = {"title": "Layout", "brief": "Blank", "observation": "one"}
            p = await client.call_tool("nimwing_create", params)
            assert not p.isError
            raw = (Path(p.structuredContent["folder"]) / "evidence" / "layout.json").read_text()
            assert "secret" not in raw
            assert json.loads(raw)["elements"][0] == dict(role="button", x=2, y=3, w=5, h=6)
            assert (await client.call_tool("nimwing_create", params)).isError

    asyncio.run(test())
