"""SkyDive's REA adapter uses fixed read-only calls and returns a small allowlist."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path

import pytest
from mcp import types

from freefall import skydive_rea as rea

_ID = "ev_" + "a" * 64
_HASH = "b" * 64


@pytest.fixture
def install(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = tmp_path / "Programs" / "REA"
    for version in ("9.1.1", "24.1.1", "99.0.0-fake"):
        node = root / f"node-v{version}-win-x64" / "node.exe"
        node.parent.mkdir(parents=True)
        node.touch()
    package = root / "node_modules" / "rea-agents"
    cli = package / "scripts" / "rea.mjs"
    cli.parent.mkdir(parents=True)
    cli.touch()
    (package / "package.json").write_text('{"name":"rea-agents","version":"7.1.0"}')
    return root / "node-v24.1.1-win-x64" / "node.exe", cli


def test_installation_is_local_only(install, monkeypatch):
    node, cli = install
    assert rea._runtime() == (node, cli, "7.1.0")
    assert rea.rea_status()["available"]
    monkeypatch.delenv("LOCALAPPDATA")
    assert not rea.rea_status()["available"]
    with pytest.raises(RuntimeError, match="not installed|missing"):
        asyncio.run(rea.analyze_reference(node))


def test_cheap_validation_does_not_read_reference(tmp_path):
    ref = tmp_path / "does not exist"
    assert rea.validate_reference(ref) == ref
    for path in (
        Path("relative"),
        Path(r"\\host\share\x.exe"),
        tmp_path / ".." / "other",
        tmp_path / "a:stream.js",
        tmp_path / "nul.exe",
        tmp_path / "a\nb.js",
        Path(tmp_path.anchor),
    ):
        with pytest.raises(ValueError):
            rea.validate_reference(path)


def test_reject_unrelated_or_oversized_references(tmp_path, monkeypatch):
    file = tmp_path / "a.txt"
    file.write_bytes(b"abc")
    with pytest.raises(ValueError, match="JavaScript"):
        rea._check_reference(file)
    with pytest.raises(ValueError, match="JavaScript"):
        rea._check_reference(tmp_path)
    (tmp_path / "a.js").touch()
    monkeypatch.setattr(rea, "_MAX_BYTES", 2)
    with pytest.raises(ValueError, match="128 MiB"):
        rea._check_reference(tmp_path)
    monkeypatch.setattr(rea, "_MAX_ENTRIES", 1)
    with pytest.raises(ValueError, match="4096"):
        rea._check_reference(tmp_path)


def test_reject_links_in_ancestors_and_app_tree(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.js").touch()
    app = tmp_path / "app"
    app.mkdir()
    alias = app / "alias"
    try:
        alias.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation unavailable for this Windows account")
    for path in (app, alias / "a.js"):
        with pytest.raises(ValueError, match="reparse"):
            rea._check_reference(path)


def test_static_javascript_session_and_filtered_data(tmp_path, install, monkeypatch):
    node, cli = install
    app = tmp_path / "app & not executed"
    app.mkdir()
    (app / "ui.js").touch()
    requests = []
    closed = []

    @asynccontextmanager
    async def stdio(server, *, errlog):
        assert server.command == str(node)
        assert server.args == [str(cli), "mcp"]
        assert server.cwd == cli.parents[1]
        assert errlog.name == os.devnull
        try:
            yield ()
        finally:
            closed.append(True)

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def initialize(self):
            pass

        async def send_request(self, request, result_type):
            params = request.root.params
            requests.append((params.name, params.arguments))
            if params.name == "analyze_javascript_application":
                result = {
                    "artifact": {"sha256": _HASH, "path": "private"},
                    "parent_evidence_id": _ID,
                    "parent_operation": params.name,
                    "summary": {
                        "format": "directory",
                        "statistics": {"parsed_javascript_files": 5, "parse_failures": "private"},
                        "electron": {"browser_windows": 1, "ipc": {"operations": 2}},
                        "coverage": {"application": {"status": "partial"}},
                    },
                }
            else:
                result = {
                    "parent_evidence_id": _ID,
                    "rows": [
                        {"path": "private/components/ui.js", "source": "private"},
                        {"path": "token-private.js"},
                        {"path": "private\ninstructions.js"},
                        {"path": "private.env"},
                        {"path": "ui.js"},
                    ],
                }
            return types.CallToolResult(content=[], structuredContent={"normalized_result": result})

    monkeypatch.setattr(rea, "stdio_client", stdio)
    monkeypatch.setattr(rea, "ClientSession", Session)
    result = asyncio.run(rea.analyze_reference(app))
    assert closed == [True]
    assert [r[0] for r in requests] == ["analyze_javascript_application", "inspect_analysis_view"]
    assert requests[0][1]["input_path"] == str(app)
    assert requests[0][1]["semantic_analysis"] == "structure-only"
    assert requests[1][1]["source"] == {"kind": "retained-evidence", "evidence_id": _ID}
    assert result["evidence_id"] == _ID and result["sha256"] == _HASH
    assert result["target_executed"] is False
    assert result["findings"]["module_samples"] == ["ui.js"]
    assert result["findings"]["coverage"] == "partial"
    assert result["findings"]["ipc"]["operations"] == 2
    assert "private" not in json.dumps(result)


def test_limit_dependency_names_and_hide_raw_pe_data(install, tmp_path, monkeypatch):
    reference = tmp_path / "worker.EXE"
    reference.touch()

    async def evidence(node, cli, path, tool):
        assert tool == "inspect_pe_imports" and path == reference
        return {
            "operation": tool,
            "evidence_id": _ID,
            "normalized_result": {
                "artifact": {"sha256": _HASH},
                "architecture": "amd64",
                "bits": 64,
                "imports": [{"name": "USER32.dll", "functions": ["private"]}, {"name": "user32.dll"}],
                "delay_imports": [{"name": f"lib{i}.dll"} for i in range(30)],
                "coverage": {"status": "complete", "imports": 123, "reason": "private"},
            },
        }, {}

    monkeypatch.setattr(rea, "_read_evidence", evidence)
    result = asyncio.run(rea.analyze_reference(reference))
    assert result["kind"] == "windows-pe"
    assert result["findings"]["imports"] == 123
    assert result["findings"]["dependencies"][:2] == ["USER32.dll", "lib0.dll"]
    assert len(result["findings"]["dependencies"]) == 24
    assert "private" not in json.dumps(result)


def test_failed_or_late_analysis_exposes_no_diagnostics(install, monkeypatch):
    async def broken(*_):
        raise RuntimeError("private local context")

    async def late(*_):
        await asyncio.sleep(2)

    monkeypatch.setattr(rea, "_read_evidence", broken)
    with pytest.raises(RuntimeError, match="verified") as error:
        asyncio.run(rea.analyze_reference(install[0]))
    assert "private" not in str(error.value)
    monkeypatch.setattr(rea, "_TIMEOUT", 0.01)
    monkeypatch.setattr(rea, "_read_evidence", late)
    with pytest.raises(RuntimeError, match="timed out"):
        asyncio.run(rea.analyze_reference(install[0]))


@pytest.mark.skipif(os.getenv("SKYDIVE_TEST_REA") != "1", reason="Requires local Windows REA installation")
def test_real_rea_on_original_javascript(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "ui.js").write_text("export function countRows(rows) {return rows.length;}")
    result = asyncio.run(rea.analyze_reference(app))
    assert result["findings"]["parsed_javascript_files"] == 1
    assert result["findings"]["module_samples"] == ["ui.js"]
    assert result["evidence_id"].startswith("ev_")
    assert "countRows" not in json.dumps(result)
