"""Tests for Nimwing's 5-client MCP migrator: no duplicates, byte-exact backups, and rollback."""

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
    import nimwing_clients as clients
finally:
    sys.path.pop(0)


@pytest.fixture
def five_clients_with_skydive(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    python = tmp_path / "Programs" / "Nimwing" / "runtime" / "python" / "python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    old_py = str(tmp_path / "Programs" / "SkyDive" / "Scripts" / "python.exe")
    old_json = json.dumps({"command": old_py, "args": ["-I", "-m", "freefall.skydive", "mcp"]})
    originals = {
        ".codex/config.toml": (
            f'# preserve\r\n[mcp_servers.rea]\r\ncommand = "other"\r\n\r\n'
            f"[mcp_servers.skydive]\r\ncommand = {json.dumps(old_py)}\r\n"
            f'args = ["-I", "-m", "freefall.skydive", "mcp"]\r\n'
            f"startup_timeout_sec = 30\r\ntool_timeout_sec = 180\r\n"
        ).encode("utf-8"),
        ".claude.json": (
            f'{{"preserve":1234,"mcpServers":{{"rea":{{"command":"other"}},"skydive":{old_json}}}}}'
        ).encode("utf-8"),
        ".workbuddy-ai/mcp.json": (
            f'{{"mcpServers":{{"rea":{{"command":"other","disabled":false}},"skydive":{old_json}}}}}'
        ).encode("utf-8"),
        ".gemini/config/mcp_config.json": (
            f'\ufeff{{\r\n  "mcpServers": {{\r\n    "keep": {{"command": "other"}},\r\n    "skydive": {old_json}\r\n  }}\r\n}}\r\n'
        ).encode("utf-8"),
        ".dsh/cordis.patch.yml": (
            f"# preserve\n"
            f"- insert:\n"
            f"    - id: rea-mcp\n"
            f"      config: {{serverName: rea}}\n"
            f"- insert:\n"
            f"    - id: skydive-mcp\n"
            f"      name: '@deepseek-ai/dsh-mcp-client'\n"
            f"      config:\n"
            f"        serverName: skydive\n"
            f"        transport: stdio\n"
            f"        command: {json.dumps(old_py)}\n"
            f"        args: ['-I', '-m', 'freefall.skydive', 'mcp']\n"
        ).encode("utf-8"),
    }
    files = {tmp_path / name: data for name, data in originals.items()}
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return python, files


def test_migrates_all_five_clients_without_duplicates_and_rolls_back(five_clients_with_skydive, monkeypatch, tmp_path):
    yaml = pytest.importorskip("yaml")
    python, files = five_clients_with_skydive
    probe = AsyncMock(return_value=15)
    monkeypatch.setattr(clients, "probe", probe)
    backup_dir = tmp_path / "manifests"
    args = ["--python", str(python), "--backup-dir", str(backup_dir)]

    # Dry run changes nothing
    assert clients.main(args) == 0
    assert all(p.read_bytes() == raw for p, raw in files.items())

    # Apply + verify migrates all 5 clients cleanly
    assert clients.main([*args, "--apply", "--verify"]) == 0
    probe.assert_awaited_once_with(python)

    for path in files:
        if path.suffix == ".json":
            cfg = json.loads(path.read_bytes().decode("utf-8-sig"))
            servers = cfg["mcpServers"]
            assert "skydive" not in servers
            assert servers["nimwing"] == {"command": str(python), "args": clients.ARGS}
        elif path.suffix == ".toml":
            parsed = tomllib.loads(path.read_text(encoding="utf-8"))
            servers = parsed["mcp_servers"]
            assert "skydive" not in servers
            assert servers["nimwing"]["command"] == str(python)
            assert servers["nimwing"]["args"] == clients.ARGS
            assert servers["rea"]["command"] == "other"
            assert b"# preserve" in path.read_bytes()
        else:
            patches = yaml.safe_load(path.read_bytes())
            entries = [e for p in patches for e in p.get("insert", [])]
            names = [e.get("config", {}).get("serverName") for e in entries]
            assert "skydive" not in names
            assert names.count("nimwing") == 1
            assert "rea" in names

    # Second run is strictly idempotent
    assert clients.main([*args, "--apply", "--verify"]) == 0

    # Rollback restores all 5 files byte-for-byte
    manifests = list(backup_dir.glob("clients-backup-*.json"))
    assert len(manifests) == 1
    assert clients.main(["--rollback", str(manifests[0])]) == 0
    for path, original in files.items():
        assert path.read_bytes() == original


def test_probe_requires_15_nimwing_tools_and_4_2_0():
    assert len(clients.TOOLS) == 15
    assert clients._validate_probe(clients.TOOLS, {"version": "4.2.0"}) == 15
    with pytest.raises(clients.SetupError, match="nimwing_voice"):
        clients._validate_probe(clients.TOOLS - {"nimwing_voice"}, {"version": "4.2.0"})
    with pytest.raises(clients.SetupError, match="4.2.0"):
        clients._validate_probe(clients.TOOLS, {"version": "2.2.0"})


def test_probe_calls_nimwing_status(tmp_path, monkeypatch):
    import mcp
    from mcp.client import stdio

    python = tmp_path / "python.exe"
    python.touch()
    names = [SimpleNamespace(name=name) for name in sorted(clients.TOOLS)]
    client = SimpleNamespace(
        initialize=AsyncMock(),
        list_tools=AsyncMock(return_value=SimpleNamespace(tools=names, nextCursor=None)),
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
        yield client

    monkeypatch.setattr(stdio, "stdio_client", mocked_transport)
    monkeypatch.setattr(mcp, "ClientSession", mocked_client)
    assert asyncio.run(clients.probe(python)) == 15
    client.call_tool.assert_awaited_once_with("nimwing_status", {})


def test_normalizes_dotdot_python_command_paths_in_place(five_clients_with_skydive, monkeypatch, tmp_path):
    pytest.importorskip("yaml")
    python, files = five_clients_with_skydive
    dotdot = python.parent.parent.parent / "bin" / ".." / "runtime" / "python" / "python.exe"
    # Pre-seed WorkBuddy, Codex, and DeepSeek with unnormalized bin\..\runtime paths
    unnorm = str(dotdot)
    (tmp_path / ".workbuddy-ai/mcp.json").write_text(
        json.dumps(
            {"mcpServers": {"nimwing": {"command": unnorm, "args": clients.ARGS, "env": {"MODE": "test"}}}}, indent=2
        ),
        encoding="utf-8",
    )
    (tmp_path / ".codex/config.toml").write_text(
        f"[mcp_servers.nimwing]\ncommand = {json.dumps(unnorm)} # preserve\nargs = {json.dumps(clients.ARGS)}\ntool_timeout_sec = 49\n",
        encoding="utf-8",
    )
    probe = AsyncMock(return_value=15)
    monkeypatch.setattr(clients, "probe", probe)
    assert clients.main(["--python", unnorm, "--apply", "--verify"]) == 0
    probe.assert_awaited_once_with(python)
    wb = json.loads((tmp_path / ".workbuddy-ai/mcp.json").read_text(encoding="utf-8"))
    assert wb["mcpServers"]["nimwing"]["command"] == str(python)
    assert wb["mcpServers"]["nimwing"]["env"] == {"MODE": "test"}
    cx = tomllib.loads((tmp_path / ".codex/config.toml").read_text(encoding="utf-8"))
    assert cx["mcp_servers"]["nimwing"]["command"] == str(python)
    assert cx["mcp_servers"]["nimwing"]["tool_timeout_sec"] == 49
    assert "# preserve" in (tmp_path / ".codex/config.toml").read_text(encoding="utf-8")
