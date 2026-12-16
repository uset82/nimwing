"""The SkyDive installer must never replace a user's agents or their other MCPs."""

from __future__ import annotations

import asyncio
import json
import sys
import tomllib
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import skydive_clients as clients
finally:
    sys.path.pop(0)


@pytest.fixture
def profile(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    python = tmp_path / "SkyDive 测试" / "python.exe"
    python.parent.mkdir()
    python.touch()
    originals = {
        ".codex/config.toml": b'# preserve\r\n[mcp_servers.rea]\r\ncommand = "other" # keep\r\n',
        ".claude.json": b'{"preserve":1234,"mcpServers":{"rea":{"command":"other"}}}',
        ".workbuddy-ai/mcp.json": b'{"mcpServers":{"rea":{"command":"other","disabled":false}}}',
        ".dsh/cordis.patch.yml": b"# preserve\n- insert:\n    - id: rea-mcp\n      config: {serverName: rea}",
    }
    files = {tmp_path / name: data for name, data in originals.items()}
    for path, data in files.items():
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    return python, files


def test_add_verify_idempotent_and_backup(profile, monkeypatch, tmp_path):
    yaml = pytest.importorskip("yaml")
    python, files = profile
    probe = AsyncMock(return_value=5)
    monkeypatch.setattr(clients, "probe", probe)
    args = ["--python", str(python)]
    assert clients.main(args) == 0
    assert clients.main([*args, "--verify"]) == 1
    assert all(path.read_bytes() == data for path, data in files.items())
    assert not list(tmp_path.rglob("*.bak"))
    probe.assert_not_awaited()
    assert clients.main([*args, "--apply", "--verify"]) == 0
    probe.assert_awaited_once_with(python)
    for path, data in files.items():
        assert [b.read_bytes() for b in path.parent.glob(path.name + ".skydive-*.bak")] == [data]
        if path.suffix == ".json":
            cfg = json.loads(path.read_bytes())
            row = cfg["mcpServers"].pop("skydive")
            assert cfg == json.loads(data)
        elif path.suffix == ".toml":
            assert path.read_bytes().startswith(data)
            assert b"\n" not in path.read_bytes().replace(b"\r\n", b"")
            row = tomllib.loads(path.read_text(encoding="utf-8"))["mcp_servers"]["skydive"]
        else:
            assert path.read_bytes().startswith(data)
            entry = yaml.safe_load(path.read_bytes())[-1]["insert"][0]
            assert entry["name"] == "@deepseek-ai/dsh-mcp-client"
            row = entry["config"]
            assert (row["serverName"], row["transport"]) == ("skydive", "stdio")
        assert row["command"] == str(python)
        assert row["args"] == ["-I", "-m", "freefall.skydive", "mcp"]
    assert clients.main([*args, "--verify"]) == 0
    assert clients.main([*args, "--apply"]) == 0
    assert len(list(tmp_path.rglob("*.bak"))) == 4


def test_concurrent_edit_rolls_back_including_new_patch(profile, tmp_path):
    pytest.importorskip("yaml")
    python, files = profile
    patch = tmp_path / ".dsh/cordis.patch.yml"
    patch.unlink()
    plan = clients.plan(tmp_path, python)
    last = plan[-1].path
    last.write_bytes(b"changed elsewhere")
    with pytest.raises(clients.SetupError, match="Concurrent edit"):
        clients.apply(plan)
    assert last.read_bytes() == b"changed elsewhere"
    assert not patch.exists()
    assert all(path.read_bytes() == data for path, data in files.items() if path not in {patch, last})
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize(
    ("name", "contents"),
    [
        (".codex/config.toml", '[mcp_servers.skydive]\ncommand = "different"'),
        (".dsh/cordis.patch.yml", "- insert: [{id: skydive-mcp, name: different}]"),
        (".dsh/cordis.patch.yml", "- insert: [secret-content"),
        (".claude.json", '{"mcpServers": {}, "mcpServers": {"secret-content":{}}}'),
        (".workbuddy-ai/mcp.json", '{"mcpServers": {"skydive":{"command":"secret-content"}}}'),
    ],
)
def test_rejects_conflicts_and_never_logs_config(profile, tmp_path, capsys, name, contents):
    pytest.importorskip("yaml")
    python, files = profile
    (tmp_path / name).write_text(contents, encoding="utf-8")
    before = {path: path.read_bytes() for path in files}
    assert clients.main(["--python", str(python), "--apply"]) == 1
    output = capsys.readouterr()
    assert "secret-content" not in output.out + output.err
    assert all(path.read_bytes() == data for path, data in before.items())
    assert not list(tmp_path.rglob("*.bak"))


def test_failed_probe_never_writes_settings(profile, monkeypatch, tmp_path):
    pytest.importorskip("yaml")
    python, files = profile
    monkeypatch.setattr(clients, "probe", AsyncMock(side_effect=asyncio.TimeoutError))
    assert clients.main(["--python", str(python), "--apply", "--verify"]) == 1
    assert all(path.read_bytes() == data for path, data in files.items())
    assert not list(tmp_path.rglob("*.bak"))


def test_relative_launcher_rejected(tmp_path):
    with pytest.raises(clients.SetupError, match="absolute"):
        clients.plan(tmp_path, Path("python.exe"))


@pytest.mark.parametrize("extra", ["", ', "mcpServers" : { }'])
def test_json_edits_only_the_global_server_list(extra):
    prefix = r'{"projects":{"x":{"mcpServers":{}}},"note":"\u00e9","value":1.2500'
    original = prefix + extra + "}"
    launch = {"command": "python", "args": clients.ARGS}
    edited = clients._json(original, launch)
    assert edited.startswith(prefix)
    assert json.loads(edited) == {**json.loads(original), "mcpServers": {"skydive": launch}}


def test_selected_antigravity_profiles_and_recovery(profile, tmp_path, monkeypatch):
    python, old = profile
    paths = [tmp_path / rel for rel in clients.ANTIGRAVITY.values()]
    original = b'\xef\xbb\xbf{\r\n  "mcpServers": {"keep":{"args":[1.2500]}}\r\n}\r\n'
    for path in paths:
        path.parent.mkdir(parents=True)
        path.write_bytes(original)
    probe = AsyncMock(return_value=15)
    monkeypatch.setattr(clients, "probe", probe)
    args = [
        "--python",
        str(python),
        "--client",
        "Antigravity",
        "--client",
        "Antigravity IDE",
        "--client",
        "Antigravity",
    ]
    assert clients.main([*args, "--apply", "--verify"]) == 0
    probe.assert_awaited_once_with(python)
    assert len(list(tmp_path.rglob("*.bak"))) == 2
    assert all(path.read_bytes() == data for path, data in old.items())
    assert paths[-1].read_bytes() == original
    for path in paths[:2]:
        row = json.loads(path.read_bytes())["mcpServers"]
        assert row["skydive"] == {"command": str(python), "args": clients.ARGS}
        assert b"1.2500" in path.read_bytes()
        path.write_bytes(path.read_bytes().replace(b"1.2500", b"1.3750"))
    assert clients.main([*args, "--unregister"]) == 0
    assert all("skydive" in json.loads(p.read_bytes())["mcpServers"] for p in paths[:2])
    assert clients.main([*args, "--unregister", "--apply", "--verify"]) == 0
    assert clients.main([*args, "--unregister", "--apply"]) == 0
    probe.assert_awaited_once_with(python)
    assert len(list(tmp_path.rglob("*.bak"))) == 4
    for path in paths[:2]:
        assert json.loads(path.read_bytes()) == {"mcpServers": {"keep": {"args": [1.375]}}}
        assert path.read_bytes().startswith(b"\xef\xbb\xbf{\r\n")
        assert b"1.3750" in path.read_bytes()


def test_refuse_unrelated_removal(profile, tmp_path):
    python, old = profile
    args = ["--python", str(python), "--unregister", "--apply"]
    assert clients.main(args) == 1
    assert clients.main([*args, "--client", "Claude Code"]) == 1
    assert all(p.read_bytes() == data for p, data in old.items())
    path = tmp_path / clients.ANTIGRAVITY["Antigravity Legacy"]
    path.parent.mkdir(parents=True)
    args.extend(["--client", "Antigravity Legacy"])
    assert clients.main(args) == 0 and not path.exists()
    data = json.dumps(
        {"mcpServers": {"skydive": {"command": str(python), "args": clients.ARGS, "custom": True}}}
    ).encode()
    path.write_bytes(data)
    assert clients.main(args) == 1 and path.read_bytes() == data
    assert not list(tmp_path.rglob("*.bak"))


@pytest.mark.parametrize("index", [0, 1, 2, 3])
def test_remove_one_member_in_any_order(index):
    launch = {"command": "only-this", "args": clients.ARGS}
    servers = [("a", {"nested": {"skydive": True}}), ("b", [",", "{}", 1]), ("c", None)] if index < 3 else []
    others = dict(servers)
    servers.insert(index, ("skydive", launch))
    doc = {"nested": {"mcpServers": {"skydive": True}}, "mcpServers": dict(servers)}
    result = clients._remove_json(json.dumps(doc, indent=2), launch)
    assert json.loads(result) == {**doc, "mcpServers": others}
    assert clients._remove_json(result, launch) == result


def test_probe_requires_current_tools_and_version():
    assert clients._validate_probe(clients.TOOLS, {"version": clients.VERSION}) == 15
    with pytest.raises(clients.SetupError, match="skydive_team"):
        clients._validate_probe(clients.TOOLS - {"skydive_team"}, {"version": clients.VERSION})
    for response in (None, {}, {"version": "1.0.0"}, {"version": "2.0.0"}):
        with pytest.raises(clients.SetupError, match=clients.VERSION):
            clients._validate_probe(clients.TOOLS, response)


def test_probe_only_checks_tools_and_status(profile, monkeypatch):
    import mcp
    from mcp.client import stdio

    python, _ = profile
    names = [SimpleNamespace(name=name) for name in sorted(clients.TOOLS)]
    client = SimpleNamespace(
        initialize=AsyncMock(),
        list_tools=AsyncMock(
            side_effect=[
                SimpleNamespace(tools=names[:7], nextCursor="second"),
                SimpleNamespace(tools=names[7:], nextCursor=None),
            ]
        ),
        call_tool=AsyncMock(
            return_value=SimpleNamespace(isError=False, structuredContent={"version": clients.VERSION})
        ),
    )

    @asynccontextmanager
    async def mocked_transport(server, *, errlog):
        assert server.command == str(python) and server.args == clients.ARGS
        yield ("read", "write")

    @asynccontextmanager
    async def mocked_client(*args):
        assert args == ("read", "write")
        yield client

    monkeypatch.setattr(stdio, "stdio_client", mocked_transport)
    monkeypatch.setattr(mcp, "ClientSession", mocked_client)
    assert asyncio.run(clients.probe(python)) == 15
    client.call_tool.assert_awaited_once_with("skydive_status", {})
